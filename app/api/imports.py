"""Legacy works_library import + export package endpoints."""
from __future__ import annotations

import os

from flask import send_file

from ..application.export_service import ExportService
from ..application.generation_service import GenerationService
from ..application.import_service import ImportService
from ..domain.errors import ErrorCode, NotFoundError, ValidationError
from ..models import ExportArtifact, GenerationTask, ImportBatch, NovelProject
from .common import api_route, body, db, gateway, idempotency_key, listed, ok


@api_route("/imports/scan", ["POST"])
def scan_imports():
    payload = body()
    with db().session() as session:
        plan = ImportService(session).scan(payload.get("path"))
        return ok(plan)


@api_route("/imports", ["POST"])
def start_import():
    payload = body()
    with db().session() as session:
        batch = ImportBatch(source_kind="works_library",
                            source_path=str(payload.get("path") or ""), status="running")
        session.add(batch)
        session.flush()
        report = ImportService(session).import_all(source_path=payload.get("path"),
                                                   batch_id=batch.id)
        return ok({"batch_id": batch.id, "report": report}, 201)


@api_route("/imports", ["GET"])
def list_imports():
    with db().session() as session:
        rows = list(session.execute(
            __import__("sqlalchemy").select(ImportBatch).order_by(ImportBatch.id.desc())
            .limit(50)).scalars())
        return listed([{"id": b.id, "source_path": b.source_path, "status": b.status,
                        "project_count": b.project_count, "chapter_count": b.chapter_count,
                        "warning_count": b.warning_count,
                        "created_at": b.created_at.isoformat() if b.created_at else None}
                       for b in rows])


@api_route("/imports/<int:batch_id>", ["GET"])
def get_import(batch_id):
    with db().session() as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None:
            raise NotFoundError("导入批次不存在", code=ErrorCode.IMPORT_SOURCE_INVALID)
        return ok({"id": batch.id, "status": batch.status, "report": batch.report,
                   "project_count": batch.project_count,
                   "chapter_count": batch.chapter_count,
                   "warning_count": batch.warning_count})


@api_route("/projects/<int:project_id>/exports", ["POST"])
def start_export(project_id):
    payload = body()
    with db().session() as session:
        project = session.get(NovelProject, project_id)
        if project is None:
            raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        task_id = GenerationService(session, gateway()).start_export(
            project, fmt=payload.get("format") or "zip", idempotency_key=idempotency_key())
    return ok({"task_id": task_id, "status": "queued"}, 202)


@api_route("/exports/<int:task_id>/download", ["GET"])
def download_export(task_id):
    with db().session() as session:
        artifact = session.execute(
            __import__("sqlalchemy").select(ExportArtifact).where(
                ExportArtifact.task_id == task_id).order_by(ExportArtifact.id.desc())
        ).scalars().first()
        if artifact is None:
            raise NotFoundError("导出产物尚未生成，请稍后重试", code=ErrorCode.EXPORT_NOT_READY)
        path = artifact.path
        if not os.path.isabs(path):
            from ..config import BASE_DIR
            path = str((BASE_DIR / path).resolve())
        if not os.path.exists(path):
            raise NotFoundError("导出文件已丢失，请重新导出", code=ErrorCode.EXPORT_NOT_READY)
        filename = artifact.filename
    return send_file(path, download_name=filename, as_attachment=True)
