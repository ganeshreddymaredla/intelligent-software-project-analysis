import os
import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.base import Base
from app.models.user import ALLOWED_USER_STATUSES, User, normalize_email


@contextmanager
def docker_postgres_rolled_back_session():
    """Open a session against Docker PostgreSQL (port 5433) and always roll back."""
    get_settings.cache_clear()
    settings = get_settings()
    if not settings.DB_PASSWORD:
        pytest.skip("DB_PASSWORD not configured; skipping Docker PostgreSQL integration test.")

    docker_url = URL.create(
        drivername="postgresql+psycopg",
        username=settings.DB_USER,
        password=settings.DB_PASSWORD,
        host="localhost",
        port=int(os.getenv("DOCKER_DB_PORT", "5433")),
        database=settings.DB_NAME,
    )
    engine = create_engine(docker_url, future=True)
    try:
        with engine.connect() as conn:
            transaction = conn.begin()
            try:
                ver = conn.execute(text("SELECT version()")).scalar_one()
                if "PostgreSQL 16." not in ver:
                    pytest.skip("Docker PostgreSQL 16 container not reachable on port 5433.")
                session = Session(bind=conn)
                try:
                    yield session
                finally:
                    session.close()
            finally:
                transaction.rollback()
    finally:
        engine.dispose()
        get_settings.cache_clear()


def test_user_model_metadata_and_defaults():
    """Verify User table registration, columns, constraints, and email normalization."""
    assert "users" in Base.metadata.tables
    table = Base.metadata.tables["users"]

    expected_columns = {
        "id",
        "name",
        "email",
        "password_hash",
        "status",
        "created_at",
        "updated_at",
        "last_login_at",
    }
    assert expected_columns.issubset(set(table.columns.keys()))
    assert table.c.id.primary_key is True
    assert table.c.last_login_at.nullable is True
    assert table.c.status.default.arg == "active"

    constraint_names = {c.name for c in table.constraints if c.name}
    assert "uq_users_email" in constraint_names
    assert "ck_users_status" in constraint_names

    index_names = {idx.name for idx in table.indexes}
    assert {"ix_users_email_lower", "ix_users_status", "ix_users_created_at"}.issubset(index_names)

    user = User(
        name="Ada Lovelace",
        email="  ADA@Example.COM ",
        password_hash="argon2id-placeholder-hash",
    )
    assert user.email == "ada@example.com"
    assert "argon2id-placeholder-hash" not in repr(user)


def test_normalize_email_validation():
    """Verify email normalization strips whitespace, lowercases, and rejects empty strings."""
    assert normalize_email("  Dev.User@Example.COM  ") == "dev.user@example.com"
    with pytest.raises(ValueError):
        normalize_email("   ")


def test_user_model_database_constraints_on_docker_postgres():
    """Verify UUID PK generation, default status, valid/invalid status CHECK, and case-insensitive email uniqueness."""
    with docker_postgres_rolled_back_session() as db:
        # Default status ('active') and auto-generated UUID + timestamps
        default_user = User(
            name="Default Status User",
            email=f"Phase22_default_{uuid.uuid4().hex[:8]}@Example.COM",
            password_hash="argon2id-hash-placeholder",
        )
        db.add(default_user)
        db.flush()
        assert isinstance(default_user.id, uuid.UUID)
        assert default_user.status == "active"
        assert default_user.created_at is not None
        assert default_user.updated_at is not None
        assert default_user.last_login_at is None
        assert default_user.email == default_user.email.lower()

        # Insert valid active, inactive, and suspended users inside rolled-back tx
        for status in ALLOWED_USER_STATUSES:
            u = User(
                name=f"Test {status}",
                email=f"Phase22_{status}_{uuid.uuid4().hex[:8]}@Example.COM",
                password_hash="argon2id-hash-placeholder",
                status=status,
            )
            db.add(u)
            db.flush()
            assert u.status == status

        # Invalid status must fail PostgreSQL CHECK constraint ck_users_status
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.add(
                    User(
                        name="Invalid Status",
                        email=f"invalid_{uuid.uuid4().hex[:8]}@example.com",
                        password_hash="argon2id-hash-placeholder",
                        status="deleted",
                    )
                )
                db.flush()

        # Case-insensitive duplicate email must fail PostgreSQL unique constraints
        unique_local = f"dup_{uuid.uuid4().hex[:8]}"
        db.add(
            User(
                name="First User",
                email=f"{unique_local}@example.com",
                password_hash="argon2id-hash-placeholder",
            )
        )
        db.flush()

        with pytest.raises(IntegrityError):
            with db.begin_nested():
                # Bypass Python validator via raw SQL INSERT to test DB-level LOWER(email) unique index directly
                db.execute(
                    text(
                        "INSERT INTO users (id, name, email, password_hash, status) "
                        "VALUES (:id, :name, :email, :password_hash, :status)"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "name": "Duplicate Case User",
                        "email": f"{unique_local.upper()}@EXAMPLE.COM",
                        "password_hash": "argon2id-hash-placeholder",
                        "status": "active",
                    },
                )
                db.flush()
