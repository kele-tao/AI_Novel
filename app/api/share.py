"""Share links + public read-only view."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..config import settings
from ..domain.errors import ErrorCode, NotFoundError
from ..models import Chapter, ChapterVersion, NovelProject, ShareLink
from ..textutils import prose_to_html, strip_leading_title
from .common import api_route, body, db, listed, ok


@api_route("/projects/<int:project_id>/share-links", ["POST"])
def create_share(project_id):
    payload = body()
    days = int(payload.get("expires_days") or 7)
    with db().session() as session:
        project = session.get(NovelProject, project_id)
        if project is None:
            raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        link = ShareLink(project_id=project_id, token=secrets.token_urlsafe(12),
                         expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=days))
        session.add(link)
        session.flush()
        return ok({"token": link.token,
                   "url": settings.public_base_url + "/api/v1/public/share/" + link.token,
                   "page_url": settings.public_base_url + "/share/" + link.token,
                   "expires_at": link.expires_at.isoformat()}, 201)


@api_route("/projects/<int:project_id>/share-links", ["GET"])
def list_shares(project_id):
    with db().session() as session:
        rows = list(session.execute(
            select(ShareLink).where(ShareLink.project_id == project_id,
                                    ShareLink.revoked_at.is_(None))).scalars())
        return listed([{"token": r.token, "expires_at": r.expires_at.isoformat() if r.expires_at else None,
                        "view_count": r.view_count,
                        "created_at": r.created_at.isoformat() if r.created_at else None}
                       for r in rows])


@api_route("/share-links/<string:token>", ["DELETE"])
def revoke_share(token):
    from ..models.base import now_utc
    with db().session() as session:
        link = session.execute(select(ShareLink).where(ShareLink.token == token)).scalars().first()
        if link is None:
            raise NotFoundError("分享链接不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        link.revoked_at = now_utc()
    return ok(None, 204)


@api_route("/public/share/<string:token>", ["GET"])
def public_share(token):
    from ..models.base import now_utc
    now = now_utc()
    with db().session() as session:
        link = session.execute(select(ShareLink).where(ShareLink.token == token)).scalars().first()
        if link is None or link.revoked_at is not None or (link.expires_at and link.expires_at < now):
            raise NotFoundError("分享链接已失效", code=ErrorCode.PROJECT_NOT_FOUND)
        project = session.get(NovelProject, link.project_id)
        if project is None:
            raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
        link.view_count = int(link.view_count or 0) + 1
        chapters = list(session.execute(
            select(Chapter).where(Chapter.project_id == project.id,
                                  Chapter.deleted_at.is_(None)).order_by(Chapter.seq)).scalars())
        items = []
        for chapter in chapters:
            if not chapter.current_version_id:
                continue
            version = session.get(ChapterVersion, chapter.current_version_id)
            if version is None or not version.content_md:
                continue
            items.append({"id": chapter.id, "seq": chapter.seq, "title": chapter.title,
                          "content_html": prose_to_html(
                              strip_leading_title(version.content_md, chapter.title)),
                          "word_count": version.word_count})
        return ok({"project": {"title": project.title, "synopsis": project.synopsis,
                               "genre": project.genre},
                   "chapters": items, "total": len(items)})
