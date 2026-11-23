"""Usage / cost endpoints."""
from __future__ import annotations

from flask import Response

from ..application.usage_service import UsageService
from .common import api_route, db, ok


@api_route("/usage/summary", ["GET"])
def usage_summary():
    from flask import request
    project_id = request.args.get("project_id")
    days = int(request.args.get("days", 30) or 30)
    group_by = request.args.get("group_by", "purpose")
    with db().session() as session:
        data = UsageService(session).summary(
            project_id=int(project_id) if project_id else None,
            days=days, group_by=group_by)
        data["recent"] = UsageService(session).recent_calls(20)
    return ok(data)


@api_route("/usage/export", ["GET"])
def usage_export():
    from flask import request
    project_id = request.args.get("project_id")
    with db().session() as session:
        csv_text = UsageService(session).export_csv(
            project_id=int(project_id) if project_id else None)
    return Response(csv_text, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="usage.csv"'})


@api_route("/ops/health", ["GET"])
def health():
    from ..config import settings
    with db().session() as session:
        from ..models import GenerationTask
        from sqlalchemy import func, select
        depth = session.execute(select(func.count()).select_from(GenerationTask)
                                .where(GenerationTask.status == "queued")).scalar()
        running = session.execute(select(func.count()).select_from(GenerationTask)
                                  .where(GenerationTask.status == "running")).scalar()
        failed = session.execute(select(func.count()).select_from(GenerationTask)
                                 .where(GenerationTask.status == "failed")).scalar()
    from flask import current_app
    worker = current_app.extensions.get("worker")
    return ok({
        "status": "ok", "mode": settings.mode, "mock_mode": settings.mock_mode,
        "version": settings.version,
        "database": settings.resolved_db_url,
        "worker": {"running": bool(worker and worker.running),
                   "id": getattr(worker, "worker_id", None),
                   "processed": getattr(worker, "processed", 0)},
        "queue": {"depth": int(depth or 0), "running": int(running or 0),
                  "failed": int(failed or 0)},
        "llm": {"mock": settings.mock_mode, "model": settings.llm_model},
    })


@api_route("/ops/metrics", ["GET"])
def metrics():
    from sqlalchemy import func, select
    from ..models import GenerationTask, LLMCallLog, TaskStep
    with db().session() as session:
        total_tasks = session.execute(select(func.count()).select_from(GenerationTask)).scalar() or 0
        failed = session.execute(select(func.count()).select_from(GenerationTask)
                                 .where(GenerationTask.status == "failed")).scalar() or 0
        calls = session.execute(select(func.count()).select_from(LLMCallLog)).scalar() or 0
        avg_latency = session.execute(select(func.avg(LLMCallLog.latency_ms))).scalar() or 0
        steps = session.execute(select(func.count()).select_from(TaskStep)).scalar() or 0
    return ok({
        "tasks": {"total": int(total_tasks), "failed": int(failed),
                  "failure_rate": round(failed / total_tasks, 4) if total_tasks else 0.0},
        "steps": {"total": int(steps)},
        "llm": {"calls": int(calls), "avg_latency_ms": int(avg_latency or 0)},
    })
