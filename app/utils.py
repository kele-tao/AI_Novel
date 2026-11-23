"""
Small shared helpers: atomic writes, text metrics, markdown conversion.

Deliberately dependency-light so the domain layer can import it without
pulling in Flask.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from typing import Iterable

_CJK = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[A-Za-z0-9_]+")


def atomic_write_text(path: str | os.PathLike, content: str, encoding: str = "utf-8") -> None:
    """Write to a sibling temp file, fsync, then atomically replace."""
    path = os.fspath(path)
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def atomic_write_bytes(path: str | os.PathLike, payload: bytes) -> None:
    path = os.fspath(path)
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def count_words(text: str) -> int:
    """Mixed CJK/Latin word count. 1 CJK char = 1 word, latin runs = 1 word each."""
    if not text:
        return 0
    return len(_CJK.findall(text)) + len(_WORD.findall(text))


def estimate_tokens(text: str) -> int:
    """Cheap, dependency-free token estimate (CJK ~1 token/char, latin ~4 chars)."""
    if not text:
        return 0
    cjk = len(_CJK.findall(text))
    other = max(len(text) - cjk, 0)
    return int(cjk + other / 3.5) + 1


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def short_hash(text: str, size: int = 16) -> str:
    return sha256(text)[:size]


def sanitize_filename(name: str, max_length: int = 100) -> str:
    name = re.sub(r"^\d+[.、]\s*", "", str(name or "")).strip()
    name = name.replace("**", "").replace("\n", " ")
    name = re.sub(r'[\\/*?:"><|\r\t]', "_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:max_length] or "untitled"


def first_line(text: str, fallback: str = "") -> str:
    for line in (text or "").splitlines():
        cleaned = line.strip().lstrip("#").strip()
        if cleaned:
            return cleaned
    return fallback


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def chunked(items: Iterable, size: int):
    batch = []
    for item in items:
        batch.append(item)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def markdown_to_plain_text(md_content: str) -> str:
    """Strip markdown syntax without external deps (used by txt export)."""
    text = re.sub(r"^#{1,6}\s*", "", md_content or "", flags=re.MULTILINE)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1", text)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^>\s?", "", text, flags=re.MULTILINE)
    text = re.sub(r"^[-*_]\s*$", "", text, flags=re.MULTILINE)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def markdown_to_html(md_content: str) -> str:
    """Minimal, dependency-free markdown -> HTML used for the reading view."""
    import html as _html

    lines = (md_content or "").replace("\r\n", "\n").split("\n")
    out: list[str] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            body = "<br>".join(_html.escape(x) for x in paragraph)
            out.append(f"<p>{body}</p>")
            paragraph.clear()

    for raw in lines:
        line = raw.rstrip()
        if not line.strip():
            flush()
            continue
        if line.startswith("### "):
            flush(); out.append(f"<h3>{_html.escape(line[4:])}</h3>")
        elif line.startswith("## "):
            flush(); out.append(f"<h2>{_html.escape(line[3:])}</h2>")
        elif line.startswith("# "):
            flush(); out.append(f"<h1>{_html.escape(line[2:])}</h1>")
        elif line.startswith("> "):
            flush(); out.append(f"<blockquote>{_html.escape(line[2:])}</blockquote>")
        elif line.strip() in ("---", "***"):
            flush(); out.append("<hr>")
        else:
            paragraph.append(line)
    flush()
    return "\n".join(out)
