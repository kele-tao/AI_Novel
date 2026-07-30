"""
Misc helpers: filename sanitization, markdown->docx, atomic file writes.

atomic_write() guarantees readers never see a half-written file:
we write to <name>.tmp in the same directory, fsync, then os.replace().
"""
import os
import re
import tempfile
from io import BytesIO

from bs4 import BeautifulSoup
from docx import Document
from markdown import markdown as md_lib


def sanitize_filename(name: str, max_length: int = 100) -> str:
    name = re.sub(r"^\d+\.\s*", "", name)
    name = name.replace("**", "")
    name = re.sub(r'[\\/*?:"<>|]', "_", name)
    return name[:max_length]


def atomic_write_text(path: str, content: str, encoding: str = "utf-8") -> None:
    """Write text to a temp file in the same dir, fsync, then replace."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # NamedTemporaryFile + delete=False keeps the filename predictable for debugging.
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding=encoding) as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        # Clean up the half-written temp file.
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def is_within_directory(directory: str, target: str) -> bool:
    """Case-insensitive containment check for Windows + POSIX safety."""
    abs_dir = os.path.normcase(os.path.abspath(directory))
    abs_target = os.path.normcase(os.path.abspath(target))
    try:
        return os.path.commonpath([abs_target, abs_dir]) == abs_dir
    except ValueError:
        # Different drives on Windows — commonpath raises.
        return False


def markdown_to_plain_text(md_content: str) -> str:
    content = re.sub(r"^# .*\n", "", md_content, flags=re.MULTILINE)
    content = re.sub(r"^## .*\n", "", content, flags=re.MULTILINE)
    html = md_lib(content)
    return BeautifulSoup(html, "html.parser").get_text()


def markdown_to_docx(md_content: str) -> BytesIO:
    document = Document()
    html = md_lib(md_content)
    soup = BeautifulSoup(html, "html.parser")
    for element in soup.contents:
        if not getattr(element, "name", None):
            continue
        if element.name == "h1":
            document.add_heading(element.text, level=1)
        elif element.name == "h2":
            document.add_heading(element.text, level=2)
        elif element.name == "h3":
            document.add_heading(element.text, level=3)
        elif element.name == "p":
            document.add_paragraph(element.text)
        elif element.name in ("ul", "ol"):
            for li in element.find_all("li"):
                document.add_paragraph(li.text, style="List Bullet")
        elif element.name == "pre":
            document.add_paragraph(element.text)
    file_stream = BytesIO()
    document.save(file_stream)
    file_stream.seek(0)
    return file_stream
