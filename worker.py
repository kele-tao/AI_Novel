"""Standalone worker process (SaaS shape): python worker.py"""
from __future__ import annotations

import signal
import time

from app.config import settings
from app.infrastructure.db import Database, set_db
from app.infrastructure.llm.gateway import LLMGateway
from app.infrastructure.observability.logging import configure_logging
from app.workers.runner import WorkerRunner


def main() -> None:
    configure_logging()
    settings.ensure_dirs()
    db = Database()
    db.create_all()
    set_db(db)
    gateway = LLMGateway(db)
    runner = WorkerRunner(db, gateway)
    runner.start()
    stopping = {"flag": False}

    def _stop(*_args):
        stopping["flag"] = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    print("worker started: " + runner.worker_id)
    try:
        while not stopping["flag"]:
            time.sleep(0.5)
    finally:
        runner.stop()
        print("worker stopped")


if __name__ == "__main__":
    main()
