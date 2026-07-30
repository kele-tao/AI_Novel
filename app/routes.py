"""
HTTP routes.

Adds on top of v2:
  * SSE stream at /events/stream for live updates
  * Per-chapter retry / regenerate / pause / resume
  * Outline editing mid-run
  * Cost + price config
  * Topic seeds + novel templates
  * Single-chapter export (md / txt)
  * Public showcase share link
  * Worldview editor endpoint
  * Per-IP rate limiting
"""
import json
import logging
import os
import re
import secrets
import time
from collections import defaultdict, deque
from io import BytesIO
from typing import Optional

from flask import (
    Blueprint,
    Response,
    current_app,
    jsonify,
    render_template,
    request,
    send_file,
    stream_with_context,
)

from .config import (
    MIND_LIBRARY_DIR_NAME,
    MIND_LIBRARY_FILE_NAME,
    NOVEL_TEMPLATES,
    PUBLIC_BASE_URL,
    RATE_LIMIT_PER_MINUTE,
    TOPIC_SEEDS,
    WORKS_LIBRARY_PATH,
    WORLDVIEW_DIR_NAME,
    WORLDVIEW_FILE_NAME,
)
from .exceptions import LLMError
from .services.events import bus
from .services.task import Task
from .utils import (
    atomic_write_text,
    is_within_directory,
    markdown_to_docx,
    markdown_to_plain_text,
    sanitize_filename,
)

log = logging.getLogger(__name__)
bp = Blueprint("main", __name__)


# --------------------------------------------------------------------------
# Lightweight per-IP rate limiter (in-memory; OK for single-process dev)
# --------------------------------------------------------------------------

class _RateLimiter:
    def __init__(self):
        self._buckets: dict = defaultdict(deque)  # ip -> deque[timestamps]
        self._lock = __import__("threading").Lock()

    def allow(self, key: str) -> bool:
        now = time.time()
        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] < now - 60:
                bucket.popleft()
            if len(bucket) >= RATE_LIMIT_PER_MINUTE:
                return False
            bucket.append(now)
            return True


_limiter = _RateLimiter()


def _rate_limited():
    """Return a 429 response if the caller is over the limit."""
    # Trust X-Forwarded-For when behind a reverse proxy; otherwise use the socket peer.
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        ip = forwarded.split(",")[0].strip()
    else:
        ip = request.remote_addr or "anon"
    if not _limiter.allow(ip):
        return jsonify({"error": "Rate limit exceeded. Please slow down."}), 429
    return None


def _safe_name(name: str, max_length: int = 80) -> Optional[str]:
    """
    Reject names that could escape the library root or contain control chars.
    Returns the sanitized name, or None if rejected.
    """
    if not isinstance(name, str) or not name.strip():
        return None
    if len(name) > max_length:
        return None
    if any(ord(c) < 0x20 for c in name):
        return None
    return name.strip()


def _safe_outline(outline: str, max_length: int = 50_000) -> Optional[str]:
    if not isinstance(outline, str) or not outline.strip():
        return None
    if len(outline) > max_length:
        return None
    return outline


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _task_manager():
    return current_app.extensions["task_manager"]


def _generator():
    return current_app.extensions["content_generator"]


def _token_tracker():
    return current_app.extensions["token_tracker"]


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------

@bp.route("/")
def index():
    return render_template("index.html")


# --------------------------------------------------------------------------
# Outline & task creation
# --------------------------------------------------------------------------

@bp.route("/generate-outline", methods=["POST"])
def generate_outline_api():
    if (resp := _rate_limited()): return resp
    data = request.get_json() or {}
    structure = {
        "chapters": int(data.get("chapters", 10)),
        "sections": int(data.get("sections", 4)),
    }
    try:
        outline = _generator().generate_outline(
            data["topic"], data["outline_type"], structure
        )
    except (KeyError, LLMError) as e:
        return jsonify({"error": f"Failed to generate outline: {e}"}), 500
    return jsonify({"outline": outline})


@bp.route("/start-task", methods=["POST"])
def start_task_api():
    if (resp := _rate_limited()): return resp
    data = request.get_json() or {}
    outline = _safe_outline(data.get("outline") or "")
    original_topic = _safe_name(data.get("original_topic") or "", max_length=200)
    outline_type = data.get("outline_type")
    if not outline or not original_topic or outline_type not in ("novel", "course"):
        return jsonify({"status": "error", "error": "Missing or invalid data"}), 400

    # word_count must be sane.
    raw_wc = data.get("word_count")
    try:
        word_count = int(raw_wc) if raw_wc is not None else None
        if word_count is not None and not (100 <= word_count <= 50000):
            word_count = None
    except (TypeError, ValueError):
        word_count = None

    first_line = outline.split("\n", 1)[0]
    title_match = re.search(r"^(?:标题|书名)[：:]\s*(.+)", first_line.strip(), re.IGNORECASE)
    topic = title_match.group(1).strip() if title_match else sanitize_filename(original_topic, max_length=50)
    # Reject if topic sanitization gives nothing (e.g. all punctuation).
    if not topic:
        return jsonify({"status": "error", "error": "Topic resolves to empty string"}), 400

    if outline_type == "novel":
        log.info("Creating Worldview for %s", topic)
        try:
            initial_worldview = _generator().generate_initial_worldview(topic, outline)
        except LLMError as e:
            return jsonify({"status": "error", "error": f"Worldview generation failed: {e}"}), 500

        project_base_dir = os.path.join(WORKS_LIBRARY_PATH, "novel", sanitize_filename(topic))
        worldview_dir = os.path.join(project_base_dir, WORLDVIEW_DIR_NAME)
        os.makedirs(worldview_dir, exist_ok=True)
        atomic_write_text(os.path.join(worldview_dir, WORLDVIEW_FILE_NAME), initial_worldview)
        os.makedirs(os.path.join(project_base_dir, MIND_LIBRARY_DIR_NAME), exist_ok=True)

    try:
        task = Task(
            topic=topic,
            outline=outline,
            outline_type=outline_type,
            word_count=word_count,
            template_id=data.get("template_id"),
        )
    except ValueError as e:
        return jsonify({"status": "error", "error": str(e)}), 400

    # Detect duplicate (same topic + same outline_type already in the system).
    project_path = task.base_dir
    duplicate_warning = None
    if os.path.isdir(project_path) and any(
        f.endswith(".md")
        for f in os.listdir(project_path)
        if os.path.isfile(os.path.join(project_path, f))
    ):
        # Don't 409 — let users regenerate. Just include a flag so the UI can warn.
        duplicate_warning = "已存在同名项目；将以新内容覆盖（已生成的章节会重新生成）"

    _task_manager().add_task(task)
    payload = {"status": "success", "message": "Task added to queue", "task_id": task.id}
    if duplicate_warning:
        payload["warning"] = duplicate_warning
    return jsonify(payload)


# --------------------------------------------------------------------------
# Live event stream (SSE)
# --------------------------------------------------------------------------

@bp.route("/events/stream")
def events_stream():
    """
    Server-Sent Events. The browser subscribes once and gets:
      * log lines (from the log_queue)
      * task lifecycle (added / started / paused / done / failed / cancelled)
      * per-chapter progress + token stream while a chapter is being written

    Sends a heartbeat comment every 15s so reverse proxies don't kill the
    connection when the user is idle.
    """
    sub_id = secrets.token_urlsafe(8)
    try:
        bus.subscribe(sub_id)
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 503

    @stream_with_context
    def gen():
        last_log_ts = 0
        last_heartbeat = time.time()
        HEARTBEAT_INTERVAL = 15
        try:
            q = bus._subs[sub_id]  # the queue we just registered
            yield "event: hello\ndata: {\"sub_id\":\"" + sub_id + "\"}\n\n"
            log_q = current_app.extensions["log_queue"]
            while True:
                try:
                    ev = q.get(timeout=1)
                except Exception:
                    ev = None
                if ev is not None:
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    bus.touch(sub_id)
                # Drain log_queue
                while True:
                    try:
                        entry = log_q.get_nowait()
                    except Exception:
                        break
                    if entry.get("logger") in ("werkzeug", "urllib3", "requests.packages.urllib3"):
                        continue
                    if entry.get("timestamp", 0) > last_log_ts:
                        last_log_ts = entry["timestamp"]
                        yield f"event: log\ndata: {json.dumps(entry, ensure_ascii=False)}\n\n"
                # Heartbeat
                if time.time() - last_heartbeat > HEARTBEAT_INTERVAL:
                    yield ": ping\n\n"
                    last_heartbeat = time.time()
                    bus.touch(sub_id)
        except GeneratorExit:
            pass
        except Exception:
            log.exception("SSE stream error for %s", sub_id)
        finally:
            bus.unsubscribe(sub_id)

    return Response(
        gen(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",  # for nginx
            "Connection": "keep-alive",
        },
    )


# --------------------------------------------------------------------------
# Task control
# --------------------------------------------------------------------------

@bp.route("/status")
def status_api():
    q = current_app.extensions["log_queue"]
    logs = []
    while True:
        try:
            logs.append(q.get_nowait())
        except Exception:
            break
    return jsonify(logs)


@bp.route("/tasks")
def get_tasks_api():
    return jsonify(_task_manager().get_tasks_status())


@bp.route("/tasks/cancel/<task_id>", methods=["POST"])
def cancel_task_api(task_id):
    success, message = _task_manager().cancel_task(task_id)
    return (jsonify({"message": message}) if success else (jsonify({"error": message}), 400))


@bp.route("/tasks/<task_id>/pause", methods=["POST"])
def pause_task_api(task_id):
    success, message = _task_manager().pause_task(task_id)
    return (jsonify({"message": message}) if success else (jsonify({"error": message}), 400))


@bp.route("/tasks/<task_id>/resume", methods=["POST"])
def resume_task_api(task_id):
    success, message = _task_manager().resume_task(task_id)
    return (jsonify({"message": message}) if success else (jsonify({"error": message}), 400))


@bp.route("/tasks/<task_id>/retry/<int:chapter_index>", methods=["POST"])
def retry_chapter_api(task_id, chapter_index):
    body = request.get_json(silent=True) or {}
    new_title = body.get("title")
    if new_title:
        success, message = _task_manager().regenerate_chapter(task_id, chapter_index, new_title)
    else:
        success, message = _task_manager().retry_chapter(task_id, chapter_index)
    return (jsonify({"message": message}) if success else (jsonify({"error": message}), 400))


@bp.route("/tasks/<task_id>/outline", methods=["PUT"])
def update_outline_api(task_id):
    body = request.get_json(silent=True) or {}
    new_outline = body.get("outline", "")
    if not new_outline.strip():
        return jsonify({"error": "Empty outline"}), 400
    success, message = _task_manager().update_outline(task_id, new_outline)
    return (jsonify({"message": message}) if success else (jsonify({"error": message}), 400))


# --------------------------------------------------------------------------
# Library
# --------------------------------------------------------------------------

@bp.route("/library")
def get_library_api():
    library = {"course": [], "novel": []}
    for kind in ("course", "novel"):
        type_path = os.path.join(WORKS_LIBRARY_PATH, kind)
        if os.path.isdir(type_path):
            library[kind] = sorted(
                d for d in os.listdir(type_path)
                if os.path.isdir(os.path.join(type_path, d))
            )
    return jsonify(library)


@bp.route("/library/<type>/<project_name>")
def get_project_details_api(type, project_name):
    if type not in ("novel", "course"):
        return jsonify({"error": "Invalid type"}), 400
    if not _safe_name(project_name):
        return jsonify({"error": "Invalid name"}), 400
    project_path = os.path.join(WORKS_LIBRARY_PATH, type, project_name)
    if not is_within_directory(WORKS_LIBRARY_PATH, project_path):
        return jsonify({"error": "Invalid path"}), 400
    if not os.path.exists(project_path):
        return jsonify({"error": "Project not found"}), 404
    if type == "novel":
        files = sorted(f for f in os.listdir(project_path) if f.endswith(".md"))
        return jsonify({"name": project_name, "tree": files})
    tree = {}
    for chapter in sorted(
        d for d in os.listdir(project_path)
        if os.path.isdir(os.path.join(project_path, d)) and d != WORLDVIEW_DIR_NAME
    ):
        chapter_path = os.path.join(project_path, chapter)
        tree[chapter] = sorted(f for f in os.listdir(chapter_path) if f.endswith(".md"))
    return jsonify({"name": project_name, "tree": tree})


@bp.route("/library/content/<type>/<project_name>/<path:filepath>")
def get_file_content_api(type, project_name, filepath):
    if type not in ("novel", "course"):
        return jsonify({"error": "Invalid type"}), 400
    full_path = os.path.normpath(
        os.path.join(WORKS_LIBRARY_PATH, type, project_name, filepath)
    )
    if not is_within_directory(WORKS_LIBRARY_PATH, full_path):
        return jsonify({"error": "Invalid path"}), 400
    if not os.path.exists(full_path):
        return jsonify({"error": "File not found"}), 404
    with open(full_path, "r", encoding="utf-8") as f:
        return jsonify({"content": f.read()})


@bp.route("/library/content/<type>/<project_name>/<path:filepath>", methods=["PUT"])
def save_file_content_api(type, project_name, filepath):
    """Save edited chapter content back to disk."""
    if type not in ("novel", "course"):
        return jsonify({"error": "Invalid type"}), 400
    full_path = os.path.normpath(
        os.path.join(WORKS_LIBRARY_PATH, type, project_name, filepath)
    )
    if not is_within_directory(WORKS_LIBRARY_PATH, full_path):
        return jsonify({"error": "Invalid path"}), 400
    body = request.get_json(silent=True) or {}
    content = body.get("content", "")
    if not isinstance(content, str):
        return jsonify({"error": "content must be a string"}), 400
    if len(content) > 1_000_000:  # 1 MB cap
        return jsonify({"error": "content too large"}), 413
    try:
        atomic_write_text(full_path, content)
    except OSError as e:
        return jsonify({"error": f"Write failed: {e}"}), 500
    return jsonify({"ok": True})


# --------------------------------------------------------------------------
# Single-chapter export (Batch 2)
# --------------------------------------------------------------------------

@bp.route("/library/export/<type>/<project_name>/<path:filepath>")
def export_chapter_api(type, project_name, filepath):
    """Export one chapter as md / txt / docx (via ?format=)."""
    if type not in ("novel", "course"):
        return jsonify({"error": "Invalid type"}), 400
    full_path = os.path.normpath(
        os.path.join(WORKS_LIBRARY_PATH, type, project_name, filepath)
    )
    if not is_within_directory(WORKS_LIBRARY_PATH, full_path):
        return jsonify({"error": "Invalid path"}), 400
    if not os.path.exists(full_path):
        return jsonify({"error": "File not found"}), 404
    fmt = request.args.get("format", "md").lower()
    if fmt not in ("md", "txt", "docx"):
        return jsonify({"error": "Unsupported format"}), 400
    with open(full_path, "r", encoding="utf-8") as f:
        md = f.read()
    # Sanitize filename for Content-Disposition to avoid header injection.
    base = sanitize_filename(os.path.splitext(os.path.basename(filepath))[0], max_length=80)
    if fmt == "txt":
        return Response(
            markdown_to_plain_text(md),
            mimetype="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{base}.txt"'},
        )
    if fmt == "docx":
        buf = markdown_to_docx(md)
        return send_file(buf, download_name=f"{base}.docx", as_attachment=True)
    # default: raw markdown
    return Response(
        md, mimetype="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{base}.md"'},
    )


@bp.route("/download/zip/<type>/<project_name>")
def download_project_zip_api(type, project_name):
    import shutil

    project_path = os.path.join(WORKS_LIBRARY_PATH, type, project_name)
    if not os.path.exists(project_path):
        return jsonify({"error": "Project not found"}), 404
    memory_file = BytesIO()
    with __import__("shutil").ZipFile(memory_file, "w", __import__("shutil").ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(project_path):
            if WORLDVIEW_DIR_NAME in root or MIND_LIBRARY_DIR_NAME in root:
                continue
            for fname in files:
                fp = os.path.join(root, fname)
                arc = os.path.relpath(fp, os.path.join(project_path, ".."))
                zf.write(fp, arc)
    memory_file.seek(0)
    return send_file(memory_file, download_name=f"{project_name}.zip", as_attachment=True)


# --------------------------------------------------------------------------
# Worldview / Mind-library / Showcase
# --------------------------------------------------------------------------

@bp.route("/api/worldview/<project_name>")
def worldview_api(project_name):
    if not _safe_name(project_name):
        return jsonify({"error": "Invalid name"}), 400
    fpath = os.path.join(
        WORKS_LIBRARY_PATH, "novel", project_name, WORLDVIEW_DIR_NAME, WORLDVIEW_FILE_NAME
    )
    if not is_within_directory(WORKS_LIBRARY_PATH, fpath):
        return jsonify({"error": "Invalid path"}), 400
    if os.path.exists(fpath):
        with open(fpath, "r", encoding="utf-8") as f:
            return jsonify({"content": f.read()})
    return jsonify({"content": ""})


@bp.route("/api/worldview/<project_name>", methods=["PUT"])
def save_worldview_api(project_name):
    """Edit the worldview manually mid-run; subsequent chapters use the new version."""
    if not _safe_name(project_name):
        return jsonify({"error": "Invalid name"}), 400
    body = request.get_json(silent=True) or {}
    content = body.get("content", "")
    if not isinstance(content, str):
        return jsonify({"error": "content must be a string"}), 400
    if len(content) > 5_000_000:
        return jsonify({"error": "content too large"}), 413
    fpath = os.path.join(
        WORKS_LIBRARY_PATH, "novel", project_name, WORLDVIEW_DIR_NAME, WORLDVIEW_FILE_NAME
    )
    if not is_within_directory(WORKS_LIBRARY_PATH, fpath):
        return jsonify({"error": "Invalid path"}), 400
    os.makedirs(os.path.dirname(fpath), exist_ok=True)
    try:
        atomic_write_text(fpath, content)
    except OSError as e:
        return jsonify({"error": str(e)}), 500
    return jsonify({"ok": True})


@bp.route("/api/mind-library/<project_name>")
def mind_library_api(project_name):
    if not _safe_name(project_name):
        return jsonify({"error": "Invalid name"}), 400
    fpath = os.path.join(
        WORKS_LIBRARY_PATH, "novel", project_name,
        MIND_LIBRARY_DIR_NAME, MIND_LIBRARY_FILE_NAME,
    )
    if not is_within_directory(WORKS_LIBRARY_PATH, fpath):
        return jsonify({"error": "Invalid path"}), 400
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                return jsonify({"library": json.load(f)})
        except (json.JSONDecodeError, OSError):
            return jsonify({"library": []})
    return jsonify({"library": []})


@bp.route("/api/token-stats")
def token_stats_api():
    cost, currency = _token_tracker().estimate_cost()
    return jsonify({
        **_token_tracker().get_stats(),
        "estimated_cost": cost,
        "currency": currency,
    })


# --------------------------------------------------------------------------
# Showcase + public share
# --------------------------------------------------------------------------

_SHARE_TOKENS: dict = {}  # token -> {project_name, created_at}
_SHARE_TOKEN_TTL = 7 * 24 * 3600  # 7 days
_MAX_SHARE_TOKENS = 500


def _gc_share_tokens():
    """Drop expired share tokens; cap total to avoid unbounded growth."""
    now = time.time()
    expired = [t for t, info in _SHARE_TOKENS.items() if now - info["created_at"] > _SHARE_TOKEN_TTL]
    for t in expired:
        _SHARE_TOKENS.pop(t, None)
    if len(_SHARE_TOKENS) > _MAX_SHARE_TOKENS:
        # Drop the oldest until we're under the cap.
        ordered = sorted(_SHARE_TOKENS.items(), key=lambda kv: kv[1]["created_at"])
        for t, _ in ordered[: len(_SHARE_TOKENS) - _MAX_SHARE_TOKENS]:
            _SHARE_TOKENS.pop(t, None)


@bp.route("/api/showcase-sequence/<project_name>/<path:section_name>")
def get_showcase_sequence_api(project_name, section_name):
    if not _safe_name(project_name):
        return jsonify({"error": "Invalid name"}), 400
    project_path = os.path.join(WORKS_LIBRARY_PATH, "novel", project_name)
    if not is_within_directory(WORKS_LIBRARY_PATH, project_path):
        return jsonify({"error": "Invalid path"}), 400
    if not os.path.exists(project_path):
        return jsonify({"error": "Project not found"}), 404
    all_chapters = sorted(f for f in os.listdir(project_path) if f.endswith(".md"))
    try:
        start_idx = all_chapters.index(section_name)
    except ValueError:
        return jsonify({"error": "Starting chapter not found"}), 404
    sections = []
    for fname in all_chapters[start_idx:]:
        with open(os.path.join(project_path, fname), "r", encoding="utf-8") as f:
            sections.append({"name": fname, "content": f.read()})
    return jsonify({"sections": sections})


@bp.route("/api/share/<project_name>", methods=["POST"])
def create_share_link_api(project_name):
    if not _safe_name(project_name):
        return jsonify({"error": "Invalid name"}), 400
    _gc_share_tokens()
    token = secrets.token_urlsafe(10)
    _SHARE_TOKENS[token] = {
        "project_name": project_name,
        "created_at": time.time(),
    }
    url = f"{PUBLIC_BASE_URL}/share/{token}"
    return jsonify({"url": url, "token": token})


@bp.route("/api/share/<token>")
def get_share_info_api(token):
    if not token or len(token) > 64:
        return jsonify({"error": "Invalid token"}), 400
    _gc_share_tokens()
    info = _SHARE_TOKENS.get(token)
    if not info:
        return jsonify({"error": "Link expired or invalid"}), 404
    out = {
        "project_name": info["project_name"],
        "public_url": f"{PUBLIC_BASE_URL}/share/{token}",
    }
    return jsonify(out)


@bp.route("/share/<token>")
def share_page(token):
    """Public read-only showcase. No sidebar / tools — just the prose."""
    if not token or len(token) > 64:
        return Response("<h1>链接已失效</h1>", status=404, mimetype="text/html; charset=utf-8")
    _gc_share_tokens()
    info = _SHARE_TOKENS.get(token)
    if not info:
        return Response("<h1>链接已失效</h1>", status=404, mimetype="text/html; charset=utf-8")
    return render_template("share.html", project_name=info["project_name"], token=token)


@bp.route("/api/share/<token>/chapters")
def get_share_chapters_api(token):
    if not token or len(token) > 64:
        return jsonify({"error": "Invalid token"}), 400
    _gc_share_tokens()
    info = _SHARE_TOKENS.get(token)
    if not info:
        return jsonify({"error": "Invalid token"}), 404
    project_path = os.path.join(WORKS_LIBRARY_PATH, "novel", info["project_name"])
    if not is_within_directory(WORKS_LIBRARY_PATH, project_path):
        return jsonify({"error": "Invalid path"}), 400
    if not os.path.exists(project_path):
        return jsonify({"error": "Project gone"}), 404
    files = sorted(f for f in os.listdir(project_path) if f.endswith(".md"))
    chapters = []
    for fname in files:
        with open(os.path.join(project_path, fname), "r", encoding="utf-8") as f:
            chapters.append({"name": fname, "content": f.read()})
    return jsonify({"project_name": info["project_name"], "chapters": chapters})


# --------------------------------------------------------------------------
# Static config (templates, seeds, pricing) — small JSON for the front-end
# --------------------------------------------------------------------------

@bp.route("/api/config")
def get_config_api():
    return jsonify({
        "topic_seeds": TOPIC_SEEDS,
        "novel_templates": NOVEL_TEMPLATES,
        "pricing": _token_tracker().estimate_cost(),  # current accumulated cost
        "currency": current_app.extensions["token_tracker"].estimate_cost()[1],
    })


@bp.route("/api/rewrite", methods=["POST"])
def rewrite_paragraph_api():
    """In-showcase paragraph rewrite: 'AI, make this better / shorter / etc.'"""
    if (resp := _rate_limited()): return resp
    body = request.get_json(silent=True) or {}
    text = (body.get("text") or "").strip()
    instruction = (body.get("instruction") or "").strip()
    if not text or not instruction:
        return jsonify({"error": "Need both 'text' and 'instruction'"}), 400
    prompt = (
        "你是中文小说编辑。请按以下要求重写下面这段文字。\n"
        f"要求：{instruction}\n\n"
        f"原文：\n{text}\n\n"
        "只输出重写后的正文，不要任何解释或标题。"
    )
    try:
        new_text = _generator().llm.chat(prompt, max_tokens=2000, temperature=0.8)
    except LLMError as e:
        return jsonify({"error": str(e)}), 500
    return jsonify({"text": new_text})
