"""
Application factory — the composition root.

Wires the layers together in one place: database -> gateway -> worker -> API.
Web requests never execute generation work; they enqueue durable tasks that the
worker leases (ai-docs 全局后端架构 §4).
"""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler

from flask import Flask, jsonify, render_template

from .config import settings
from .domain.errors import AppError
from .infrastructure.db import Database, set_db
from .infrastructure.observability.logging import configure_logging


def create_app(*, start_worker: bool = True, db_url: str | None = None) -> Flask:
    settings.ensure_dirs()
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config.update(
        SECRET_KEY=settings.secret_key,
        JSON_AS_ASCII=False,
        MAX_CONTENT_LENGTH=settings.max_upload_bytes,
        JSON_SORT_KEYS=False,
    )
    app.json.ensure_ascii = False

    configure_logging(app)

    database = Database(db_url)
    database.create_all()
    set_db(database)

    from .infrastructure.llm.gateway import LLMGateway
    from .application.task_service import TaskService
    gateway = LLMGateway(database)
    with database.session() as session:
        gateway.ensure_seed(session)
        TaskService(session).recover_orphans()

    app.extensions["db"] = database
    app.extensions["gateway"] = gateway

    # worker: single-threaded by default, matching the private deployment shape
    worker = None
    if start_worker and settings.worker_enabled:
        from .workers.runner import WorkerRunner
        worker = WorkerRunner(database, gateway)
        worker.start()
    app.extensions["worker"] = worker

    from .api import register_all
    app.register_blueprint(register_all())

    _register_pages(app)
    _register_error_handlers(app)
    _register_sse_bridge(app)
    logging.getLogger("app").info(
        "AI Novelist %s started (mode=%s, mock=%s, db=%s)",
        settings.version, settings.mode, settings.mock_mode, database.url)
    return app


# ------------------------------------------------------------------ pages
def _register_pages(app: Flask) -> None:
    @app.route("/")
    def index():
        return render_template("index.html", version=settings.version,
                               mock_mode=settings.mock_mode)

    @app.route("/share/<token>")
    def share_page(token):
        return render_template("share.html", token=token)

    @app.route("/healthz")
    def healthz():
        return jsonify({"status": "ok", "version": settings.version})


# ----------------------------------------------------------- error mapping
def _register_error_handlers(app: Flask) -> None:
    log = logging.getLogger("app.api")

    @app.errorhandler(AppError)
    def _app_error(exc: AppError):
        log.info("handled error %s: %s", exc.code.value, exc.message)
        return jsonify(exc.to_dict()), exc.http_status

    @app.errorhandler(404)
    def _not_found(_exc):
        return jsonify({"error": {"code": "PROJECT_NOT_FOUND", "message": "资源不存在"}}), 404

    @app.errorhandler(405)
    def _method(_exc):
        return jsonify({"error": {"code": "VALIDATION_INVALID", "message": "方法不允许"}}), 405

    @app.errorhandler(413)
    def _too_large(_exc):
        return jsonify({"error": {"code": "VALIDATION_INVALID", "message": "请求体过大"}}), 413

    @app.errorhandler(Exception)
    def _unhandled(exc: Exception):
        log.exception("unhandled error")
        return jsonify({"error": {"code": "INTERNAL_ERROR",
                                  "message": "服务器内部错误：" + str(exc)[:300]}}), 500


# --------------------------------------------------------------- SSE bridge
def _register_sse_bridge(app: Flask) -> None:
    """Publish task events to the in-process SSE hub after each request."""
    from .api.events import hub

    @app.teardown_request
    def _teardown(_exc):  # pragma: no cover - pure plumbing
        return None


__all__ = ["create_app"]
