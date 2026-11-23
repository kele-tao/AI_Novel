"""Export: single chapter (md/txt/docx) + project package zip (REQ-BIZ-05)."""
from __future__ import annotations

import io
import logging
import os
import zipfile

from sqlalchemy import select

from ..config import settings
from ..models import Chapter, ChapterVersion, ExportArtifact, NovelProject, Volume
from ..textutils import plain_text
from ..utils import atomic_write_bytes, sanitize_filename

log = logging.getLogger(__name__)


def markdown_to_docx_bytes(markdown_text: str) -> bytes:
    """Render markdown prose to a .docx using python-docx (graceful if missing)."""
    try:
        from docx import Document
    except ImportError:  # pragma: no cover - optional dependency
        raise RuntimeError("未安装 python-docx，无法导出 docx")
    document = Document()
    for raw in (markdown_text or "").splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("### "):
            document.add_heading(stripped[4:], level=3)
        elif stripped.startswith("## "):
            document.add_heading(stripped[3:], level=2)
        elif stripped.startswith("# "):
            document.add_heading(stripped[2:], level=1)
        else:
            document.add_paragraph(stripped)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


class ExportService:
    def __init__(self, session):
        self.session = session

    # ------------------------------------------------------------ chapter
    def chapter_content(self, chapter: Chapter, version_id: int | None = None) -> str:
        target_id = version_id or chapter.current_version_id
        if not target_id:
            return ""
        version = self.session.get(ChapterVersion, target_id)
        return version.content_md if version else ""

    def render_chapter(self, chapter: Chapter, fmt: str = "md",
                       version_id: int | None = None) -> tuple[bytes, str, str]:
        content = self.chapter_content(chapter, version_id)
        base = sanitize_filename(chapter.title or ("chapter-" + str(chapter.seq)), 80)
        if fmt == "txt":
            return plain_text(content).encode("utf-8"), base + ".txt", "text/plain; charset=utf-8"
        if fmt == "docx":
            return (markdown_to_docx_bytes(content), base + ".docx",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        return content.encode("utf-8"), base + ".md", "text/markdown; charset=utf-8"

    # ------------------------------------------------------------ project
    def build_zip(self, project: NovelProject, *, task_id: int | None = None) -> ExportArtifact:
        chapters = list(self.session.execute(
            select(Chapter).where(Chapter.project_id == project.id,
                                  Chapter.deleted_at.is_(None)).order_by(Chapter.seq)).scalars())
        volumes = {v.id: v for v in self.session.execute(
            select(Volume).where(Volume.project_id == project.id)).scalars()}
        buffer = io.BytesIO()
        total_words = 0
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            toc = ["# " + project.title, ""]
            if project.synopsis:
                toc.extend(["## 简介", project.synopsis, ""])
            for chapter in chapters:
                content = self.chapter_content(chapter)
                if not content:
                    continue
                version = self.session.get(ChapterVersion, chapter.current_version_id)
                total_words += version.word_count if version else 0
                volume = volumes.get(chapter.volume_id) if chapter.volume_id else None
                prefix = ("卷" + str(volume.seq) + "/") if volume else ""
                name = str(chapter.seq).zfill(3) + "-" + sanitize_filename(chapter.title, 60) + ".md"
                archive.writestr(prefix + name, content)
                toc.append(str(chapter.seq) + ". " + chapter.title)
            archive.writestr("目录.md", "\n".join(toc))
        payload = buffer.getvalue()
        settings.ensure_dirs()
        filename = sanitize_filename(project.title, 60) + ".zip"
        path = (settings.data_dir / "exports" / (str(project.id) + "-" + filename)).resolve()
        atomic_write_bytes(path, payload)
        artifact = ExportArtifact(project_id=project.id, task_id=task_id, filename=filename,
                                  path=str(path), size_bytes=len(payload), status="ready")
        self.session.add(artifact)
        self.session.flush()
        log.info("export ready project=%s bytes=%s words=%s", project.id, len(payload), total_words)
        return artifact
