import os
from pathlib import Path

from dotenv import dotenv_values

# Populate only Docker PostgreSQL connection env vars from the repository root
# .env when running pytest directly on the host, without leaking GitHub App
# secrets into isolated test Settings instances.
_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"
if _ROOT_ENV.is_file():
    _env_values = dotenv_values(_ROOT_ENV)
    for _key in ("DB_PASSWORD", "DOCKER_DB_PORT"):
        if _key not in os.environ and _env_values.get(_key):
            os.environ[_key] = _env_values[_key]
