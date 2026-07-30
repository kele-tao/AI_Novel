"""
Flask application factory.
"""
import logging
import os
import queue
from logging.handlers import RotatingFileHandler

from flask import Flask

from .config import (
    LLM_API_URL, SERVED_MODEL_IDENTIFIER, API_HEADERS,
    TOKEN_STATS_FILE, WORKS_LIBRARY_PATH,
)
from .routes import bp as routes_bp
from .services.events import EventBus, bus
from .services.generator import ContentGenerator
from .services.llm import LLMClient
from .services.task import TaskManager
from .services.token_tracker import TokenTracker


def _setup_logging(app: Flask) -> None:
    level = logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    log_path = os.path.join("logs", "app.log")
    os.makedirs("logs", exist_ok=True)
    handler = RotatingFileHandler(log_path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    app.logger.addHandler(handler)


def create_app() -> Flask:
    app = Flask(__name__, static_folder="static", template_folder="templates")

    for d in (
        WORKS_LIBRARY_PATH,
        os.path.join(WORKS_LIBRARY_PATH, "course"),
        os.path.join(WORKS_LIBRARY_PATH, "novel"),
    ):
        os.makedirs(d, exist_ok=True)

    _setup_logging(app)

    log_q: "queue.Queue" = queue.Queue(maxsize=2000)  # bounded
    app.extensions["log_queue"] = log_q

    token_tracker = TokenTracker(TOKEN_STATS_FILE)
    llm = LLMClient(LLM_API_URL, API_HEADERS, SERVED_MODEL_IDENTIFIER, token_tracker=token_tracker)
    generator = ContentGenerator(llm)
    # Share the module-level bus so SSE route + TaskManager see the same one.
    app.extensions["event_bus"] = bus
    task_manager = TaskManager(generator, bus_=bus)
    task_manager.start()

    app.extensions["token_tracker"] = token_tracker
    app.extensions["content_generator"] = generator
    app.extensions["task_manager"] = task_manager

    app.register_blueprint(routes_bp)

    # Tail-attach the log_queue to logging so the SSE stream sees it.
    # Filter out noisy framework loggers (werkzeug, urllib3) so the UI
    # log panel stays focused on what the app itself is doing.
    class _QueueHandler(logging.Handler):
        def emit(self, record):
            try:
                if log_q.qsize() >= 1990:
                    try:
                        log_q.get_nowait()
                    except Exception:
                        pass
                log_q.put_nowait({
                    "timestamp": record.created,
                    "message": self.format(record),
                    "task_id": None,
                    "level": record.levelname,
                    "logger": record.name,
                })
            except Exception:
                pass
    qh = _QueueHandler()
    qh.setLevel(logging.INFO)
    qh.setFormatter(logging.Formatter("%(message)s"))
    # Only attach to our app loggers, not werkzeug / urllib3 / etc.
    for name in ("app", "app.services", "app.routes"):
        logging.getLogger(name).addHandler(qh)

    return app
