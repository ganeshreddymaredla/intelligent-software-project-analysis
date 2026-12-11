import os
from pathlib import Path
import signal
import socket
import time

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.database.session import SessionLocal, init_db_engine, reset_db_engine
from app.services.sync_worker_service import SyncWorkerService

HEARTBEAT_FILE = Path("/tmp/worker_heartbeat")


def _touch_heartbeat() -> None:
    try:
        HEARTBEAT_FILE.parent.mkdir(parents=True, exist_ok=True)
        HEARTBEAT_FILE.write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass


def run_worker_loop() -> None:
    """Poll PostgreSQL for repository synchronization jobs independently of FastAPI requests."""
    settings = get_settings()
    configure_logging(settings.effective_log_level)
    logger = get_logger(__name__)

    init_db_engine(settings.resolved_database_url)
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    poll_interval = float(settings.SYNC_WORKER_POLL_INTERVAL_SECONDS)
    stopping = False

    def _handle_signal(_signum, _frame) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info("Repository synchronization worker started (worker_id=%s).", worker_id)
    _touch_heartbeat()

    try:
        while not stopping:
            _touch_heartbeat()
            try:
                db = SessionLocal()
                try:
                    service = SyncWorkerService(db=db, settings=settings)
                    claimed = service.process_next_pending_job(worker_id=worker_id)
                finally:
                    db.close()
            except Exception as exc:
                logger.exception("Worker iteration encountered an error (%s).", type(exc).__name__)
                claimed = None

            _touch_heartbeat()
            if claimed is None and not stopping:
                time.sleep(poll_interval)
    finally:
        reset_db_engine()
        logger.info("Repository synchronization worker stopped (worker_id=%s).", worker_id)


if __name__ == "__main__":
    run_worker_loop()
