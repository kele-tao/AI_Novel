"""Render prose markdown for HTML reading (headings -> paragraphs, no external deps)."""
from __future__ import annotations

import re

_ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}


def escape(value: str) -> str:
    return "".join(_ESC.get(ch, ch) for ch in str(value or ""))


def prose_to_html(markdown_text: str) -> str:
    """Convert generated prose markdown into semantic HTML for the reader view."""
    text = (markdown_text or "").replace("\r\n", "\n")
    lines = text.split("\n")
    out: list[str] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            body = "<br>".join(escape(line) for line in paragraph)
            out.append('<p class="prose-p">' + body + "</p>")
            paragraph.clear()

    # Generated prose sometimes repeats the chapter title as a leading heading;
    # the reader already renders it, so drop a leading heading line.
    trimmed = list(lines)
    while trimmed and not trimmed[0].strip():
        trimmed.pop(0)
    if trimmed and trimmed[0].startswith("#"):
        trimmed.pop(0)
        while trimmed and not trimmed[0].strip():
            trimmed.pop(0)
    lines = trimmed

    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        if stripped.startswith("#"):
            level = min(len(stripped) - len(stripped.lstrip("#")), 4)
            flush()
            out.append("<h" + str(level) + ' class="prose-h">' +
                       escape(stripped.lstrip("#").strip()) + "</h" + str(level) + ">")
        elif stripped in ("---", "***", "___"):
            flush()
            out.append('<hr class="prose-hr">')
        elif stripped.startswith(">"):
            flush()
            out.append('<blockquote class="prose-quote">' + escape(stripped.lstrip("> ")) + "</blockquote>")
        else:
            paragraph.append(line)
    flush()
    return "\n".join(out)


def strip_leading_title(markdown_text: str, title: str) -> str:
    """Drop a leading line that merely repeats the chapter title.

    Generated prose is stored with its title on line 1 (useful for export), but
    the reader renders the title itself, so rendering strips the duplicate.
    """
    text = markdown_text or ""
    lines = text.split("\n")
    index = 0
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index >= len(lines):
        return text
    candidate_raw = lines[index].strip().lstrip("#").strip()
    candidate = " ".join(candidate_raw.split())
    normalized = " ".join(str(title or "").split())
    if not normalized:
        return text
    if candidate == normalized or (candidate and normalized.endswith(candidate)):
        rest = "\n".join(lines[index + 1:])
        return rest.lstrip("\n")
    return text


def plain_text(markdown_text: str) -> str:
    text = markdown_text or ""
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub("`([^`]*)`", r"\1", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()
