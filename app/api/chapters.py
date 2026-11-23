"""Chapter detail, generation triggers, versions and reviews."""
from __future__ import annotations

from sqlalchemy import select

from ..application.export_service import ExportService
from ..application.generation_service import GenerationService
from ..application.project_service import ProjectService
from ..application.review_service import ReviewService
from ..domain.context.assembler import ContextAssembler
from ..domain.errors import ErrorCode, NotFoundError, ValidationError
from ..domain.generation.versioning import commit_version, diff_versions, restore_version
from ..models import Chapter, ChapterVersion, NovelProject, ReviewIssue, ReviewRun
from ..textutils import prose_to_html, strip_leading_title
from .common import (api_route, body, db, gateway, idempotency_key, listed, ok,
                     pagination)


def _chapter(session, chapter_id: int) -> Chapter:
    chapter = session.get(Chapter, chapter_id)
    if chapter is None or chapter.deleted_at is not None:
        raise NotFoundError("章节不存在：" + str(chapter_id), code=ErrorCode.CHAPTER_NOT_FOUND)
    return chapter


def _version_view(version: ChapterVersion, include_content: bool = False) -> dict:
    data = {
        "id": version.id, "chapter_id": version.chapter_id, "version_no": version.version_no,
        "word_count": version.word_count, "char_count": version.char_count,
        "source": version.source, "parent_version_id": version.parent_version_id,
        "restored_from_version_id": version.restored_from_version_id,
        "bible_revision": version.bible_revision,
        "committed_at": version.committed_at.isoformat() if version.committed_at else None,
        "created_at": version.created_at.isoformat() if version.created_at else None,
        "review_summary": version.review_summary,
        "rewrite_scope": version.rewrite_scope,
    }
    if include_content:
        data["content_md"] = version.content_md
        data["content_html"] = prose_to_html(version.content_md)
    return data


@api_route("/chapters/<int:chapter_id>", ["GET"])
def get_chapter(chapter_id):
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        version = session.get(ChapterVersion, chapter.current_version_id) if chapter.current_version_id else None
        project = session.get(NovelProject, chapter.project_id)
        data = {
            "id": chapter.id, "project_id": chapter.project_id, "volume_id": chapter.volume_id,
            "seq": chapter.seq, "title": chapter.title, "status": chapter.status,
            "revision": chapter.revision, "target_words": chapter.target_words,
            "current_version_id": chapter.current_version_id,
            "plan_node_id": chapter.plan_node_id, "stale_reason": chapter.stale_reason,
            "last_error_code": chapter.last_error_code,
            "project_title": project.title if project else "",
            "word_count": version.word_count if version else 0,
            "content_md": version.content_md if version else "",
            "content_html": (prose_to_html(strip_leading_title(version.content_md, chapter.title))
                             if version else ""),
            "updated_at": chapter.updated_at.isoformat() if chapter.updated_at else None,
        }
    return ok(data)


@api_route("/chapters/<int:chapter_id>", ["PATCH"])
def update_chapter(chapter_id):
    payload = body()
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        expected = payload.get("expected_revision")
        if expected is not None and int(expected) != int(chapter.revision):
            from ..domain.errors import ConflictError
            raise ConflictError("章节已被其他操作更新",
                                code=ErrorCode.VALIDATION_REVISION_CONFLICT,
                                details={"expected_revision": expected,
                                         "current_revision": chapter.revision})
        for field in ("title", "status"):
            if payload.get(field) is not None:
                setattr(chapter, field, payload[field])
        if payload.get("target_words") is not None:
            chapter.target_words = int(payload["target_words"])
        if "volume_id" in payload:
            chapter.volume_id = payload["volume_id"]
        chapter.revision = int(chapter.revision or 1) + 1
        return ok({"id": chapter.id, "revision": chapter.revision, "title": chapter.title})


@api_route("/chapters/<int:chapter_id>", ["DELETE"])
def delete_chapter(chapter_id):
    from ..models.base import now_utc
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        chapter.deleted_at = now_utc()
        chapter.status = "deleted"
    return ok(None, 204)


@api_route("/chapters/<int:chapter_id>/plan", ["GET"])
def chapter_plan(chapter_id):
    from ..application.planning_service import PlanningService
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        return ok(PlanningService(session, gateway()).resolve_for_chapter(chapter))


@api_route("/chapters/<int:chapter_id>/context", ["GET"])
def chapter_context(chapter_id):
    from ..application.planning_service import PlanningService
    from ..models import PlanNode
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        project = session.get(NovelProject, chapter.project_id)
        plan_node = session.get(PlanNode, chapter.plan_node_id) if chapter.plan_node_id else None
        assembler = ContextAssembler(session)
        bundle = assembler.build(project=project, chapter=chapter,
                                 chapter_plan=plan_node.content if plan_node else None,
                                 budget_tokens=int(_arg("budget", 12000) or 12000),
                                 recent_count=int(_arg("recent", 2) or 2),
                                 retrieval_top_k=int(_arg("top_k", 6) or 6))
        return ok({"stats": bundle.stats(), "sections": bundle.render()})


@api_route("/chapters/<int:chapter_id>/generate", ["POST"])
def generate_chapter(chapter_id):
    payload = body()
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        project = session.get(NovelProject, chapter.project_id)
        task_id = GenerationService(session, gateway()).start_chapter(
            project, chapter, force=bool(payload.get("force", True)),
            idempotency_key=idempotency_key())
    return ok({"task_id": task_id, "status": "queued"}, 202)


@api_route("/chapters/<int:chapter_id>/rewrite", ["POST"])
def rewrite_chapter(chapter_id):
    payload = body()
    instruction = (payload.get("instruction") or "").strip()
    if not instruction:
        raise ValidationError("必须提供改写要求 instruction")
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        project = session.get(NovelProject, chapter.project_id)
        task_id = GenerationService(session, gateway()).start_rewrite(
            project, chapter, instruction, idempotency_key=idempotency_key())
    return ok({"task_id": task_id, "status": "queued"}, 202)


# ------------------------------------------------------------------ versions
@api_route("/chapters/<int:chapter_id>/versions", ["GET"])
def list_versions(chapter_id):
    with db().session() as session:
        _chapter(session, chapter_id)
        rows = list(session.execute(
            select(ChapterVersion).where(ChapterVersion.chapter_id == chapter_id)
            .order_by(ChapterVersion.version_no.desc())).scalars())
        return listed([_version_view(v) for v in rows])


@api_route("/chapters/<int:chapter_id>/versions", ["POST"])
def save_version(chapter_id):
    payload = body()
    content = payload.get("content_md")
    if not isinstance(content, str) or not content.strip():
        raise ValidationError("content_md 不能为空")
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        expected = payload.get("expected_version_id")
        if expected is not None and chapter.current_version_id and int(expected) != int(chapter.current_version_id):
            from ..domain.errors import ConflictError
            raise ConflictError("章节当前版本已变化",
                                code=ErrorCode.VERSION_CONFLICT,
                                details={"expected_version_id": expected,
                                         "current_version_id": chapter.current_version_id})
        version = commit_version(session, chapter=chapter, content=content, source="manual")
        return ok(_version_view(version, include_content=True), 201)


@api_route("/chapters/<int:chapter_id>/versions/<int:version_id>", ["GET"])
def get_version(chapter_id, version_id):
    with db().session() as session:
        _chapter(session, chapter_id)
        version = session.get(ChapterVersion, version_id)
        if version is None or version.chapter_id != chapter_id:
            raise NotFoundError("版本不存在", code=ErrorCode.VERSION_NOT_FOUND)
        return ok(_version_view(version, include_content=True))


@api_route("/chapters/<int:chapter_id>/versions/<int:version_id>/diff", ["GET"])
def diff_version(chapter_id, version_id):
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        version = session.get(ChapterVersion, version_id)
        if version is None or version.chapter_id != chapter_id:
            raise NotFoundError("版本不存在", code=ErrorCode.VERSION_NOT_FOUND)
        base_id = _arg("base_version_id") or chapter.current_version_id
        base = session.get(ChapterVersion, int(base_id)) if base_id else None
        hunks = diff_versions(base.content_md if base else "", version.content_md)
        return ok({"base_version_id": base.id if base else None,
                   "target_version_id": version.id, "hunks": hunks,
                   "stats": {"added": sum(1 for h in hunks for l in h["lines"] if l["kind"] == "add"),
                             "removed": sum(1 for h in hunks for l in h["lines"] if l["kind"] == "remove")}})


@api_route("/chapters/<int:chapter_id>/versions/<int:version_id>/restore", ["POST"])
def restore(chapter_id, version_id):
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        version = restore_version(session, chapter=chapter, version_id=version_id)
        return ok(_version_view(version, include_content=True), 201)


def content_disposition(filename: str) -> str:
    """RFC 5987 header: non-ASCII filenames must not go into the raw header.

    Werkzeug/WSGI encodes headers as latin-1, so a Chinese chapter title would
    raise UnicodeEncodeError and kill the connection mid-response.
    """
    from urllib.parse import quote

    ascii_fallback = filename.encode("ascii", "replace").decode("ascii").replace("?", "_")
    return 'attachment; filename="' + ascii_fallback + '"; filename*=UTF-8\'\'' + quote(filename)


@api_route("/chapters/<int:chapter_id>/export", ["GET"])
def export_chapter(chapter_id):
    from flask import Response, send_file
    import io
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        fmt = (_arg("format", "md") or "md").lower()
        version_id = _arg("version_id")
        payload, filename, mimetype = ExportService(session).render_chapter(
            chapter, fmt, int(version_id) if version_id else None)
    disposition = content_disposition(filename)
    if fmt == "docx":
        return send_file(io.BytesIO(payload), as_attachment=True,
                         download_name=filename, mimetype=mimetype)
    return Response(payload, mimetype=mimetype,
                    headers={"Content-Disposition": disposition})


# ------------------------------------------------------------------- review
@api_route("/chapters/<int:chapter_id>/reviews", ["GET"])
def list_reviews(chapter_id):
    with db().session() as session:
        _chapter(session, chapter_id)
        rows = list(session.execute(
            select(ReviewRun).where(ReviewRun.chapter_id == chapter_id)
            .order_by(ReviewRun.id.desc())).scalars())
        return listed([{"id": r.id, "kind": r.kind, "status": r.status, "scores": r.scores,
                        "summary": r.summary, "version_id": r.version_id,
                        "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows])


@api_route("/chapters/<int:chapter_id>/reviews", ["POST"])
def create_review(chapter_id):
    with db().session() as session:
        chapter = _chapter(session, chapter_id)
        project = session.get(NovelProject, chapter.project_id)
        task_id = GenerationService(session, gateway()).start_review(
            project, chapter, idempotency_key=idempotency_key())
    return ok({"task_id": task_id, "status": "queued"}, 202)


@api_route("/reviews/<int:review_id>", ["GET"])
def get_review(review_id):
    with db().session() as session:
        review = session.get(ReviewRun, review_id)
        if review is None:
            raise NotFoundError("审校记录不存在", code=ErrorCode.REVIEW_NOT_FOUND)
        return ok(ReviewService(session).detail(review))


@api_route("/reviews/<int:review_id>/issues", ["GET"])
def review_issues(review_id):
    with db().session() as session:
        review = session.get(ReviewRun, review_id)
        if review is None:
            raise NotFoundError("审校记录不存在", code=ErrorCode.REVIEW_NOT_FOUND)
        return ok(ReviewService(session).issues(review, severity=_arg("severity"),
                                               category=_arg("category")))


@api_route("/reviews/<int:review_id>/issues/<int:issue_id>", ["PATCH"])
def update_issue(review_id, issue_id):
    payload = body()
    with db().session() as session:
        issue = session.get(ReviewIssue, issue_id)
        if issue is None or issue.review_id != review_id:
            raise NotFoundError("审校问题不存在", code=ErrorCode.REVIEW_NOT_FOUND)
        if payload.get("status"):
            issue.status = payload["status"]
        return ok({"id": issue.id, "status": issue.status})


def _arg(name: str, default=None):
    from flask import request
    value = request.args.get(name)
    return value if value not in (None, "") else default
