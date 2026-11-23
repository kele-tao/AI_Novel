"""
Legacy import (REQ-BIZ-05 / 设计_存量导入与导出).

`works_library/` holds Markdown works written by the previous version.  We scan
them, create one project per directory, one chapter per .md file, and import the
legacy `_worldview/worldview.md` as bible entities (best-effort, regex on the
known headings only — never used for generation-critical JSON).
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime

from sqlalchemy import select

from ..config import settings
from ..domain.errors import ErrorCode, ValidationError
from ..models import Chapter, ImportBatch, NovelProject
from ..models.base import now_utc
from ..utils import count_words, sanitize_filename

log = logging.getLogger(__name__)

WORLDVIEW_DIR = "_worldview"
WORLDVIEW_FILE = "worldview.md"
MIND_DIR = "_mind_library"


class ImportService:
    def __init__(self, session):
        self.session = session

    # --------------------------------------------------------------- scan
    def scan(self, source_path: str | None = None) -> dict:
        root = self._root(source_path)
        plan = {"source": str(root), "projects": [], "warnings": []}
        if not root.exists():
            raise ValidationError("导入来源不存在：" + str(root),
                                  code=ErrorCode.IMPORT_SOURCE_INVALID)
        for kind in ("novel", "course"):
            kind_dir = root / kind
            if not kind_dir.is_dir():
                continue
            for entry in sorted(kind_dir.iterdir()):
                if not entry.is_dir():
                    continue
                files = sorted(p.name for p in entry.iterdir()
                               if p.is_file() and p.suffix == ".md")
                if not files:
                    plan["warnings"].append({"path": entry.name, "reason": "没有 Markdown 章节"})
                    continue
                already = self.session.execute(
                    select(NovelProject).where(NovelProject.import_source_rel == kind + "/" + entry.name)
                ).scalar_one_or_none()
                plan["projects"].append({
                    "kind": kind, "name": entry.name, "chapters": len(files),
                    "files": files[:50], "imported_project_id": already.id if already else None,
                    "worldview": (entry / WORLDVIEW_DIR / WORLDVIEW_FILE).exists(),
                })
        return plan

    # -------------------------------------------------------------- apply
    def import_all(self, source_path: str | None = None, batch_id: int | None = None) -> dict:
        plan = self.scan(source_path)
        root = self._root(source_path)
        batch = self.session.get(ImportBatch, batch_id) if batch_id else None
        if batch is None:
            batch = ImportBatch(source_kind="works_library", source_path=plan["source"],
                                status="running")
            self.session.add(batch)
            self.session.flush()
        report = {"projects": [], "chapters": 0, "skipped": [], "warnings": plan["warnings"]}
        for item in plan["projects"]:
            if item["imported_project_id"]:
                report["skipped"].append({"name": item["name"], "reason": "already_imported",
                                          "project_id": item["imported_project_id"]})
                continue
            project = self._import_project(item, root)
            report["chapters"] += item.get("chapters", 0)
            report["projects"].append({"name": item["name"], "id": project.id,
                                       "chapters": item.get("chapters", 0)})
        batch.status = "done"
        batch.report = report
        batch.project_count = len(report["projects"])
        batch.chapter_count = sum(p.get("chapters", 0) for p in report["projects"])
        batch.warning_count = len(report["warnings"]) + len(report["skipped"])
        batch.finished_at = now_utc()
        log.info("import finished: %s projects, %s chapters", batch.project_count, batch.chapter_count)
        return report

    def _import_project(self, item: dict, root=None) -> NovelProject:
        from .project_service import ProjectService
        service = ProjectService(self.session)
        project = service.create({"title": item["name"], "kind": item["kind"],
                                  "topic": item["name"], "target_chapters": item["chapters"]})
        project.import_source_rel = item["kind"] + "/" + item["name"]
        project.status = "done"
        root = root or self._root(None)
        folder = root / item["kind"] / item["name"]
        chapter_files = sorted(p for p in folder.iterdir()
                               if p.is_file() and p.suffix == ".md")
        item["chapters"] = len(chapter_files)
        for index, path in enumerate(chapter_files, start=1):
            filename = path.name
            try:
                content = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                log.warning("skip unreadable %s: %s", path, exc)
                continue
            chapter = Chapter(project_id=project.id, seq=index,
                              title=filename[:-3], status="planned",
                              target_words=count_words(content) or 2000)
            self.session.add(chapter)
            self.session.flush()
            from ..domain.generation.versioning import commit_version
            commit_version(self.session, chapter=chapter, content=content,
                           source="imported", plan_digest=None)

        self._import_worldview(project, folder)
        return project

    def _import_worldview(self, project: NovelProject, folder) -> None:
        path = folder / WORLDVIEW_DIR / WORLDVIEW_FILE
        if not path.exists():
            return
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return
        from ..models import BibleEntity
        names = re.findall(r"^#{2,3}\s*([^\n]{2,24})$", text, flags=re.MULTILINE)
        created = 0
        for name in names[:40]:
            clean = name.strip(" *：:#")
            if not clean or len(clean) < 2:
                continue
            exists = self.session.execute(select(BibleEntity).where(
                BibleEntity.project_id == project.id, BibleEntity.name == clean
            )).scalar_one_or_none()
            if exists is not None:
                continue
            self.session.add(BibleEntity(project_id=project.id, entity_type="concept",
                                         name=clean, summary="从旧版世界观导入",
                                         attributes={}, aliases=[], importance="minor",
                                         status="active", locked_fields=[]))
            created += 1
        project.bible_state = "ready" if created else project.bible_state
        project.bible_revision = int(project.bible_revision or 0) + (1 if created else 0)

    # -------------------------------------------------------------- utils
    @staticmethod
    def _root(source_path: str | None):
        from pathlib import Path
        if source_path:
            candidate = Path(source_path).resolve()
        else:
            candidate = Path(settings.works_library_path).resolve()
        return candidate
