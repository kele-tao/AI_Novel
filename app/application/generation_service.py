"""
Generation orchestration (M5) — the only place that turns a user intent into a
durable task with checkpointed steps.

Task types:
    outline  : book plan (volumes + chapters + foreshadow ledger) for a project
    write    : produce N chapters from a start seq (resumable, idempotent)
    chapter  : regenerate one chapter
    rewrite  : rewrite one chapter with an instruction
    review   : re-run review on the current version
    export   : package the project as a zip
"""
from __future__ import annotations

import logging

from sqlalchemy import select

from ..domain.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from ..domain.generation.pipeline import GenerationPipeline
from ..domain.planning.digest import book_digest, chapter_digest, volume_digest
from ..models import Chapter, ChapterVersion, NovelProject, TaskStep, Volume
from ..models.base import now_utc
from .project_service import ProjectService
from .task_service import TaskService

log = logging.getLogger(__name__)


class GenerationService:
    def __init__(self, session, gateway):
        self.session = session
        self.gateway = gateway
        self.tasks = TaskService(session)
        self.projects = ProjectService(session)

    # ------------------------------------------------------------ outline
    def start_outline(self, project: NovelProject, *, chapters: int | None = None,
                      idempotency_key: str | None = None) -> int:
        from .planning_service import PlanningService
        planning = PlanningService(self.session, self.gateway)
        task = self.tasks.enqueue(
            project=project, task_type="outline",
            payload={"chapters": chapters or project.target_chapters or 12},
            steps=[("outline_book", None)],
            idempotency_key=idempotency_key,
        )
        return task.id

    # -------------------------------------------------------------- write
    def start_write(self, project: NovelProject, *, from_seq: int | None = None,
                    count: int | None = None, force: bool = False,
                    idempotency_key: str | None = None) -> int:
        chapters = self._chapters(project.id)
        if not chapters:
            self._create_chapter_skeleton(project, count or project.target_chapters or 6)
            chapters = self._chapters(project.id)
        pending = [c for c in chapters if from_seq is None or c.seq >= from_seq]
        if not force:
            pending = [c for c in pending if c.status not in ("ready", "reviewed")]
        if count:
            pending = pending[:count]
        if not pending:
            raise ConflictError("没有需要生成的章节（可在写作台选中章节后点「生成本章」重写）",
                                code=ErrorCode.PLAN_INCOMPLETE)
        steps = [("chapter_generate", c.id) for c in pending]
        task = self.tasks.enqueue(project=project, task_type="write",
                                  payload={"chapter_ids": [c.id for c in pending],
                                           "from_seq": from_seq, "count": len(pending),
                                           "force": force},
                                  steps=steps, idempotency_key=idempotency_key)
        return task.id

    def start_chapter(self, project: NovelProject, chapter: Chapter, *,
                      force: bool = True, idempotency_key: str | None = None) -> int:
        task = self.tasks.enqueue(project=project, task_type="chapter",
                                  payload={"chapter_id": chapter.id, "force": force},
                                  steps=[("chapter_generate", chapter.id)],
                                  idempotency_key=idempotency_key)
        return task.id

    def start_rewrite(self, project: NovelProject, chapter: Chapter, instruction: str,
                      *, idempotency_key: str | None = None) -> int:
        if not instruction.strip():
            raise ValidationError("改写要求不能为空")
        task = self.tasks.enqueue(project=project, task_type="rewrite",
                                  payload={"chapter_id": chapter.id, "instruction": instruction},
                                  steps=[("chapter_rewrite", chapter.id)],
                                  idempotency_key=idempotency_key)
        return task.id

    def start_review(self, project: NovelProject, chapter: Chapter,
                     *, idempotency_key: str | None = None) -> int:
        task = self.tasks.enqueue(project=project, task_type="review",
                                  payload={"chapter_id": chapter.id},
                                  steps=[("chapter_review", chapter.id)],
                                  idempotency_key=idempotency_key)
        return task.id

    # ------------------------------------------------------------- export
    def start_export(self, project: NovelProject, *, fmt: str = "zip",
                     idempotency_key: str | None = None) -> int:
        task = self.tasks.enqueue(project=project, task_type="export",
                                  payload={"format": fmt},
                                  steps=[("export_package", None)],
                                  idempotency_key=idempotency_key)
        return task.id

    # --------------------------------------------------------------- misc
    def _chapters(self, project_id: int) -> list[Chapter]:
        return list(self.session.execute(
            select(Chapter).where(Chapter.project_id == project_id,
                                  Chapter.deleted_at.is_(None)).order_by(Chapter.seq)
        ).scalars())

    def _create_chapter_skeleton(self, project: NovelProject, count: int) -> None:
        from ..models import PlanNode
        book = self.session.execute(select(PlanNode).where(
            PlanNode.project_id == project.id, PlanNode.node_type == "book")).scalars().first()
        volumes = list(self.session.execute(
            select(Volume).where(Volume.project_id == project.id).order_by(Volume.seq)).scalars())
        total = min(max(int(count or 6), 1), 200)
        per_volume = max(total // max(len(volumes), 1), 1) if volumes else total
        for seq in range(1, total + 1):
            volume_id = None
            if volumes:
                volume_id = volumes[min((seq - 1) // per_volume, len(volumes) - 1)].id
            self.session.add(Chapter(
                project_id=project.id, volume_id=volume_id, seq=seq,
                title="第" + str(seq) + "章", status="planned",
                target_words=project.target_words or 2200,
            ))
        self.session.flush()


# ---------------------------------------------------------------------------
# Step handlers (executed by the worker; each returns a checkpoint dict)
# ---------------------------------------------------------------------------

def register_handlers() -> None:
    """Wire generation step handlers into the worker registry (idempotent)."""
    from ..workers.protocol import _REGISTRY, register
    if "chapter_generate" in _REGISTRY:
        return
    from ..workers.protocol import StepContext

    @register("chapter_generate")
    def _chapter_generate(ctx: StepContext) -> dict:
        chapter = ctx.session.get(Chapter, ctx.step.target_chapter_id)
        if chapter is None:
            raise NotFoundError("章节不存在", code=ErrorCode.CHAPTER_NOT_FOUND)
        project = ctx.session.get(NovelProject, chapter.project_id)
        pipeline = GenerationPipeline(ctx.session, ctx.workspace.gateway,
                                      on_event=ctx.emit)
        force = bool((ctx.task.payload or {}).get("force"))
        result = pipeline.generate_chapter(project, chapter, task_id=ctx.task.id,
                                           step_id=ctx.step.id, force=force)
        _stamp_plan_revisions(ctx.session, chapter)
        return {"version_id": result.version_id, "words": result.words,
                "review_id": result.review_id, "issues": result.issues,
                "bible_patch_id": result.bible_patch_id,
                "context": result.context_stats}

    @register("chapter_rewrite")
    def _chapter_rewrite(ctx: StepContext) -> dict:
        chapter = ctx.session.get(Chapter, ctx.step.target_chapter_id)
        if chapter is None:
            raise NotFoundError("章节不存在", code=ErrorCode.CHAPTER_NOT_FOUND)
        project = ctx.session.get(NovelProject, chapter.project_id)
        pipeline = GenerationPipeline(ctx.session, ctx.workspace.gateway, on_event=ctx.emit)
        result = pipeline.rewrite(project, chapter,
                                  instruction=(ctx.task.payload or {}).get("instruction", ""),
                                  task_id=ctx.task.id)
        return {"version_id": result.version_id, "words": result.words}

    @register("chapter_review")
    def _chapter_review(ctx: StepContext) -> dict:
        chapter = ctx.session.get(Chapter, ctx.step.target_chapter_id)
        if chapter is None:
            raise NotFoundError("章节不存在", code=ErrorCode.CHAPTER_NOT_FOUND)
        if not chapter.current_version_id:
            raise ConflictError("该章节还没有正文，无法审校", code=ErrorCode.PLAN_INCOMPLETE)
        project = ctx.session.get(NovelProject, chapter.project_id)
        version = ctx.session.get(ChapterVersion, chapter.current_version_id)
        pipeline = GenerationPipeline(ctx.session, ctx.workspace.gateway, on_event=ctx.emit)
        run, issues = pipeline.review_chapter(project, chapter, version, task_id=ctx.task.id)
        return {"review_id": run.id, "issues": issues, "scores": run.scores}

    @register("outline_book")
    def _outline_book(ctx: StepContext) -> dict:
        from .planning_service import PlanningService
        project = ctx.session.get(NovelProject, ctx.task.project_id)
        planning = PlanningService(ctx.session, ctx.workspace.gateway)
        node = planning.generate_book_plan(project, task_id=ctx.task.id)
        chapters = int((ctx.task.payload or {}).get("chapters") or project.target_chapters or 12)
        if not list(ctx.session.execute(select(Chapter).where(
                Chapter.project_id == project.id)).scalars()):
            GenerationService(ctx.session, ctx.workspace.gateway)._create_chapter_skeleton(project, chapters)
        return {"book_revision": node.revision, "chapters": chapters}

    @register("export_package")
    def _export_package(ctx: StepContext) -> dict:
        from .export_service import ExportService
        project = ctx.session.get(NovelProject, ctx.task.project_id)
        service = ExportService(ctx.session)
        artifact = service.build_zip(project, task_id=ctx.task.id)
        return {"artifact_id": artifact.id, "path": artifact.path, "size": artifact.size_bytes}

    @register("import_library")
    def _import_library(ctx: StepContext) -> dict:
        from .import_service import ImportService
        service = ImportService(ctx.session)
        report = service.import_all(source_path=(ctx.task.payload or {}).get("path"),
                                   batch_id=(ctx.task.payload or {}).get("batch_id"))
        return report


def _stamp_plan_revisions(session, chapter: Chapter) -> None:
    from ..models import PlanNode
    try:
        book = session.execute(select(PlanNode).where(
            PlanNode.project_id == chapter.project_id,
            PlanNode.node_type == "book")).scalars().first()
        chapter.plan_book_rev = book.revision if book else 0
        volume = session.get(Volume, chapter.volume_id) if chapter.volume_id else None
        chapter.plan_volume_rev = volume.revision if volume else 0
        node = session.get(PlanNode, chapter.plan_node_id) if chapter.plan_node_id else None
        chapter.plan_chapter_rev = node.revision if node else 0
        chapter.stale_reason = None
    except Exception:  # pragma: no cover - defensive
        log.exception("failed to stamp plan revisions for chapter %s", chapter.id)
