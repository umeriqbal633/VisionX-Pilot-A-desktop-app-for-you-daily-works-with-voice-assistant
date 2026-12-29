"""Summarize a file or answer a question about it. The file's contents go to Gemini."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from assistant.core import files
from assistant.skills import _gemini
from assistant.skills.base import Result, Skill

TEXT = {".txt", ".md", ".csv", ".log", ".json", ".xml", ".html", ".htm", ".py", ".js", ".ts", ".css", ".java", ".c",
        ".cpp", ".cs", ".php", ".sql", ".yaml", ".yml", ".ini", ".srt"}
MAX_BYTES = 20 * 1024 * 1024
MAX_TEXT = 200_000
MAX_INNER = 40 * 1024 * 1024


def _tag(element: Any) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _paragraphs(xml: bytes) -> str:
    lines = []
    for p in ElementTree.fromstring(xml).iter():
        if _tag(p) == "p":
            lines.append("".join(t.text or "" for t in p.iter() if _tag(t) == "t"))
    return "\n".join(line for line in lines if line.strip())


def _sheet(xml: bytes, shared: list[str]) -> str:
    rows = []
    for row in ElementTree.fromstring(xml).iter():
        if _tag(row) != "row":
            continue
        cells = []
        for cell in row:
            text = "".join(t.text or "" for t in cell.iter() if _tag(t) in ("v", "t"))
            cells.append(shared[int(text)] if cell.get("t") == "s" and text.isdigit() and int(text) < len(shared) else text)
        rows.append("\t".join(cells))
    return "\n".join(r for r in rows if r.strip())


def office_text(path: Path) -> str:
    """The words in a .docx, .pptx or .xlsx file."""
    with zipfile.ZipFile(path) as z:
        def read(name: str) -> bytes:
            if z.getinfo(name).file_size > MAX_INNER:
                raise ValueError("too big")
            return z.read(name)

        def numbered(pattern: str) -> list[str]:
            names = [n for n in z.namelist() if re.fullmatch(pattern, n)]
            return sorted(names, key=lambda n: int(re.findall(r"\d+", n)[-1]))

        if path.suffix.lower() == ".docx":
            return _paragraphs(read("word/document.xml"))
        if path.suffix.lower() == ".pptx":
            return "\n\n".join(f"Slide {i}:\n{_paragraphs(read(n))}"
                               for i, n in enumerate(numbered(r"ppt/slides/slide\d+\.xml"), 1))
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            shared = ["".join(t.text or "" for t in s.iter() if _tag(t) == "t")
                      for s in ElementTree.fromstring(read("xl/sharedStrings.xml")) if _tag(s) == "si"]
        return "\n\n".join(f"Sheet {i}:\n{_sheet(read(n), shared)}"
                           for i, n in enumerate(numbered(r"xl/worksheets/sheet\d+\.xml"), 1))


def plain_text(path: Path) -> str:
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


class ReadFile(Skill):
    name = "read_file"
    description = ("Read a file and summarize it or answer a question about it: PDF, Word, Excel, PowerPoint, text or "
                   "picture, e.g. 'is PDF ka summary do', 'invoice mein total kitna hai'.")
    parameters = {
        "type": "object",
        "properties": {**files.FILE_PARAMS,
                       "question": {"type": ["string", "null"], "description": "The user's own words, e.g. 'is PDF ka summary do'."}},
    }

    def _pick(self, **which: Any) -> tuple[Any, Any]:
        given = files.last.given
        if given and files.last.path == given and not any(which.values()) and given.is_file():
            info = given.stat()
            return files.Item(given, False, info.st_mtime, info.st_size), None
        return files.pick(self.config, **which)

    def check(self, question: str | None = None, **which: Any) -> str | None:
        item, ask = self._pick(**which)
        if item and item.is_dir:
            return f"{item.name} is a folder, so which file in it should I read?"
        return ask

    def describe(self, question: str | None = None, **which: Any) -> str:
        return f"read {files.describe(**which)}"

    def run(self, question: str | None = None, **which: Any) -> Result:
        item, ask = self._pick(**which)
        if item is None or item.is_dir:
            return Result(False, ask or "Which file should I read?")
        files.last.path = item.path
        if item.size > MAX_BYTES:
            return Result(False, f"{item.name} is too big for me to read; my limit is 20 MB.")
        kind, note = item.path.suffix.lower(), ""
        try:
            if kind == ".pdf":
                part = _gemini.data_part("application/pdf", item.path.read_bytes())
            elif kind in files.KINDS["image"]:
                from PIL import Image
                with Image.open(item.path) as image:
                    part = _gemini.picture_part(image)
            elif kind in TEXT or kind in (".docx", ".pptx", ".xlsx"):
                text = plain_text(item.path) if kind in TEXT else office_text(item.path)
                if not text.strip():
                    return Result(False, f"{item.name} has no text I can read.")
                note = " I read only the first part, because it's long." if len(text) > MAX_TEXT else ""
                part = {"text": f"Contents of the file {item.name}:\n{text[:MAX_TEXT]}"}
            else:
                return Result(False, f"I can't read {kind or 'that kind of'} files yet.")
        except Exception:                                 # damaged, locked or password-protected
            return Result(False, f"I couldn't open {item.name}; it may be damaged or in use.")
        try:
            return Result(True, _gemini.ask(self.config, [part], question or "Summarize this file.") + note)
        except _gemini.CantAnswer as e:
            return Result(False, str(e))
