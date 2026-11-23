"""Shared API helpers: response envelopes, error mapping, pagination, lookups."""
from __future__ import annotations

import logging
from functools import wraps

from flask import current_app, jsonify, request
from sqlalchemy import select

from ..domain.errors import AppError, ErrorCode, NotFoundError, ValidationError
from ..models import Chapter, GenerationTask, NovelProject

log = logging.getLogger("app.api")


def db():
    return current_app.extensions["db"]


def gateway():
    return current_app.extensions["gateway"]


def worker():
    return current_app.extensions.get("worker")


def ok(payload=None, status: int = 200):
    if payload is None:
        return "", status
    return jsonify(payload), status


def listed(items, *, total=None, page=1, page_size=20):
    return jsonify({
        "items": items,
        "total": total if total is not None else len(items),
        "page": page,
        "page_size": page_size,
    })


def pagination():
    try:
        page = max(int(request.args.get("page", 1)), 1)
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = min(max(int(request.args.get("page_size", 20)), 1), 100)
    except (TypeError, ValueError):
        page_size = 20
    return page, page_size


def body() -> dict:
    data = request.get_json(silent=True)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValidationError("请求体必须是 JSON 对象")
    return data


def api_route(rule: str, methods: list[str], **kwargs):
    """Decorator: registers the route on the shared blueprint with error mapping."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kw):
            try:
                return func(*args, **kw)
            except AppError as exc:
                log.info("api error %s %s -> %s", request.method, request.path, exc.code.value)
                return jsonify(exc.to_dict()), exc.http_status
        wrapper.__name__ = func.__name__
        wrapper.__api_rule__ = (rule, methods, kwargs)
        return wrapper
    return decorator


def register_routes(blueprint, module):
    import inspect

    for name, obj in list(vars(module).items()):
        if name.startswith("__") or not inspect.isfunction(obj):
            continue
        rule = obj.__dict__.get("__api_rule__")
        if rule is None:
            continue
        path, methods, kwargs = rule
        blueprint.add_url_rule(path, view_func=obj, methods=methods, **kwargs)


# ----------------------------------------------------------------- lookups
def get_project(project_id: int) -> NovelProject:
    with db().session() as session:
        project = session.get(NovelProject, project_id)
        if project is None or project.deleted_at is not None:
            raise NotFoundError("作品不存在或已删除：" + str(project_id),
                                code=ErrorCode.PROJECT_NOT_FOUND)
        session.expunge(project)
        return project


def get_chapter(chapter_id: int) -> Chapter:
    with db().session() as session:
        chapter = session.get(Chapter, chapter_id)
        if chapter is None or chapter.deleted_at is not None:
            raise NotFoundError("章节不存在：" + str(chapter_id),
                                code=ErrorCode.CHAPTER_NOT_FOUND)
        session.expunge(chapter)
        return chapter


def get_task(task_id: int) -> GenerationTask:
    with db().session() as session:
        task = session.get(GenerationTask, task_id)
        if task is None:
            raise NotFoundError("任务不存在：" + str(task_id), code=ErrorCode.TASK_NOT_FOUND)
        session.expunge(task)
        return task


def idempotency_key() -> str | None:
    key = request.headers.get("Idempotency-Key")
    return key[:96] if key else None
