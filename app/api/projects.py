"""Project, volume and chapter-tree endpoints."""
from __future__ import annotations

from sqlalchemy import select

from ..application.generation_service import GenerationService
from ..application.project_service import ProjectService, project_view
from ..domain.errors import ErrorCode, NotFoundError, ValidationError
from ..domain.planning.digest import compute_impact
from ..models import Chapter, ChapterVersion, NovelProject, Volume
from .common import (api_route, body, db, gateway, get_chapter, get_project,
                     idempotency_key, listed, ok, pagination)


@api_route("/projects", ["GET"])
def list_projects():
    page, page_size = pagination()
    kind = request_arg("kind")
    status = request_arg("status")
    q = request_arg("q")
    with db().session() as session:
        stmt = select(NovelProject).where(NovelProject.deleted_at.is_(None))
        if kind:
            stmt = stmt.where(NovelProject.kind == kind)
        if status:
            stmt = stmt.where(NovelProject.status == status)
        if q:
            stmt = stmt.where(NovelProject.title.like("%" + q + "%"))
        rows = list(session.execute(stmt.order_by(NovelProject.id.desc())).scalars())
        items = []
        for project in rows:
            view = project_view(project)
            chapters = list(session.execute(
                select(Chapter).where(Chapter.project_id == project.id,
                                      Chapter.deleted_at.is_(None))).scalars())
            view["chapter_count"] = len(chapters)
            view["written_count"] = sum(1 for c in chapters if c.status in ("ready", "reviewed"))
            version_ids = [c.current_version_id for c in chapters if c.current_version_id]
            words = 0
            if version_ids:
                for version in session.execute(
                        select(ChapterVersion).where(ChapterVersion.id.in_(version_ids))).scalars():
                    words += version.word_count or 0
            view["word_count"] = words
            items.append(view)
    start = (page - 1) * page_size
    return listed(items[start:start + page_size], total=len(items), page=page, page_size=page_size)


@api_route("/projects", ["POST"])
def create_project():
    payload = body()
    if not payload.get("title") and not payload.get("topic"):
        raise ValidationError("必须提供 title 或 topic")
    with db().session() as session:
        service = ProjectService(session)
        project = service.create(payload)
        chapters = payload.get("chapters") or payload.get("target_chapters")
        if chapters:
            GenerationService(session, gateway())._create_chapter_skeleton(project, int(chapters))
        session.flush()
        return ok(project_view(project), 201)


@api_route("/projects/<int:project_id>", ["GET"])
def get_project_detail(project_id):
    with db().session() as session:
        project = session.get(NovelProject, project_id)
        if project is None or project.deleted_at is not None:
            raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        view = project_view(project)
        impact = compute_impact(session, project.id)
        view["impact"] = {"total": impact["total"]}
        chapters = list(session.execute(
            select(Chapter).where(Chapter.project_id == project.id,
                                  Chapter.deleted_at.is_(None))).scalars())
        view["chapter_count"] = len(chapters)
        view["written_count"] = sum(1 for c in chapters if c.status in ("ready", "reviewed"))
        view["volumes"] = len(list(session.execute(
            select(Volume).where(Volume.project_id == project.id)).scalars()))
    return ok(view)


@api_route("/projects/<int:project_id>", ["PATCH"])
def update_project(project_id):
    payload = body()
    with db().session() as session:
        project = session.get(NovelProject, project_id)
        if project is None or project.deleted_at is not None:
            raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        ProjectService(session).update(project, payload)
        return ok(project_view(project))


@api_route("/projects/<int:project_id>", ["DELETE"])
def delete_project(project_id):
    with db().session() as session:
        project = session.get(NovelProject, project_id)
        if project is None:
            raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        ProjectService(session).soft_delete(project)
    return ok(None, 204)


@api_route("/projects/<int:project_id>/tree", ["GET"])
def project_tree(project_id):
    with db().session() as session:
        project = session.get(NovelProject, project_id)
        if project is None or project.deleted_at is not None:
            raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        return ok(ProjectService(session).tree(project))


@api_route("/projects/<int:project_id>/outline/generate", ["POST"])
def generate_outline(project_id):
    payload = body()
    with db().session() as session:
        project = session.get(NovelProject, project_id)
        if project is None:
            raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        service = GenerationService(session, gateway())
        task_id = service.start_outline(project, chapters=payload.get("chapters"),
                                        idempotency_key=idempotency_key())
    return ok({"task_id": task_id, "status": "queued"}, 202)


@api_route("/projects/<int:project_id>/write", ["POST"])
def write_project(project_id):
    payload = body()
    with db().session() as session:
        project = session.get(NovelProject, project_id)
        if project is None:
            raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        service = GenerationService(session, gateway())
        task_id = service.start_write(project, from_seq=payload.get("from_seq"),
                                      count=payload.get("count"),
                                      force=bool(payload.get("force")),
                                      idempotency_key=idempotency_key())
    return ok({"task_id": task_id, "status": "queued"}, 202)


@api_route("/projects/<int:project_id>/volumes", ["GET"])
def list_volumes(project_id):
    with db().session() as session:
        rows = list(session.execute(
            select(Volume).where(Volume.project_id == project_id).order_by(Volume.seq)).scalars())
        return listed([{"id": v.id, "seq": v.seq, "title": v.title, "intent": v.intent,
                        "arc": v.arc, "climax": v.climax, "revision": v.revision,
                        "status": v.status} for v in rows])


@api_route("/projects/<int:project_id>/volumes", ["POST"])
def create_volume(project_id):
    payload = body()
    with db().session() as session:
        project = session.get(NovelProject, project_id)
        if project is None:
            raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        volume = ProjectService(session).add_volume(
            project, title=payload.get("title") or "新卷",
            intent=payload.get("intent"), arc=payload.get("arc"),
            climax=payload.get("climax"))
        return ok({"id": volume.id, "seq": volume.seq, "title": volume.title}, 201)


@api_route("/volumes/<int:volume_id>", ["PATCH"])
def update_volume(volume_id):
    payload = body()
    with db().session() as session:
        volume = session.get(Volume, volume_id)
        if volume is None:
            raise NotFoundError("卷不存在", code=ErrorCode.NODE_NOT_FOUND)
        expected = payload.get("expected_revision")
        if expected is not None and int(expected) != int(volume.revision):
            from ..domain.errors import ConflictError
            raise ConflictError("卷规划已被更新",
                                code=ErrorCode.VALIDATION_REVISION_CONFLICT,
                                details={"expected_revision": expected,
                                         "current_revision": volume.revision})
        for field in ("title", "intent", "arc", "climax", "synopsis", "status"):
            if payload.get(field) is not None:
                setattr(volume, field, payload[field])
        volume.revision = int(volume.revision or 1) + 1
        return ok({"id": volume.id, "revision": volume.revision, "title": volume.title})


@api_route("/volumes/<int:volume_id>", ["DELETE"])
def delete_volume(volume_id):
    with db().session() as session:
        volume = session.get(Volume, volume_id)
        if volume is None:
            raise NotFoundError("卷不存在", code=ErrorCode.NODE_NOT_FOUND)
        chapters = list(session.execute(select(Chapter).where(
            Chapter.volume_id == volume.id)).scalars())
        if chapters:
            raise ValidationError("卷内仍有章节，无法删除")
        session.delete(volume)
    return ok(None, 204)


@api_route("/projects/<int:project_id>/chapters", ["GET"])
def list_chapters(project_id):
    with db().session() as session:
        rows = list(session.execute(
            select(Chapter).where(Chapter.project_id == project_id,
                                  Chapter.deleted_at.is_(None)).order_by(Chapter.seq)).scalars())
        return listed([chapter_view(session, c) for c in rows])


@api_route("/projects/<int:project_id>/chapters", ["POST"])
def create_chapter(project_id):
    payload = body()
    with db().session() as session:
        project = session.get(NovelProject, project_id)
        if project is None:
            raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        chapter = ProjectService(session).add_chapter(
            project, title=payload.get("title") or "",
            volume_id=payload.get("volume_id"), target_words=payload.get("target_words"))
        return ok(chapter_view(session, chapter), 201)


def chapter_view(session, chapter: Chapter) -> dict:
    version = None
    if chapter.current_version_id:
        version = session.get(ChapterVersion, chapter.current_version_id)
    return {
        "id": chapter.id, "project_id": chapter.project_id, "volume_id": chapter.volume_id,
        "seq": chapter.seq, "title": chapter.title, "status": chapter.status,
        "revision": chapter.revision, "target_words": chapter.target_words,
        "current_version_id": chapter.current_version_id,
        "word_count": version.word_count if version else 0,
        "has_content": bool(version and version.content_md),
        "stale_reason": chapter.stale_reason,
        "last_error_code": chapter.last_error_code,
    }


def request_arg(name: str, default=None):
    from flask import request
    value = request.args.get(name)
    return value if value not in (None, "") else default
