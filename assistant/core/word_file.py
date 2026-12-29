"""Writes a simple Word document: a title, headings ("## ..."), paragraphs and links as text."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from assistant.core.script import has_arabic

_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
          'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType='
          '"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/'
         '2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
         'officeDocument" Target="word/document.xml"/></Relationships>')


def _paragraph(text: str, size: int, bold: bool = False, before: int = 0) -> str:
    text = "".join(c for c in text if c >= " ")                     # control characters would make the file unreadable
    right, runs = has_arabic(text), []
    for i, piece in enumerate(re.split(r"\*\*(.+?)\*\*", text)):    # odd pieces were between ** and **
        if piece:
            look = ("<w:b/><w:bCs/>" if bold or i % 2 else "") + f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>' + ("<w:rtl/>" if right else "")
            runs.append(f'<w:r><w:rPr><w:rFonts w:ascii="Segoe UI" w:hAnsi="Segoe UI" w:cs="Segoe UI"/>{look}</w:rPr>'
                        f'<w:t xml:space="preserve">{escape(piece)}</w:t></w:r>')
    keep = "<w:keepNext/>" if bold else ""
    return (f'<w:p><w:pPr>{keep}{"<w:bidi/>" if right else ""}<w:spacing w:before="{before}" w:after="120"/></w:pPr>{"".join(runs)}</w:p>')


def write(path: Path, title: str, text: str) -> None:
    body = [_paragraph(title, 36, bold=True)]
    for line in filter(None, (part.strip() for part in text.splitlines())):
        heading = re.match(r"#+\s*(.+)", line)
        if heading:
            body.append(_paragraph(heading[1].replace("*", ""), 26, bold=True, before=240))
        else:
            body.append(_paragraph(re.sub(r"^[-*•]\s+", "• ", line), 22))
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
                f'wordprocessingml/2006/main"><w:body>{"".join(body)}</w:body></w:document>')
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as z:     # "x": never over an existing file
        z.writestr("[Content_Types].xml", _TYPES)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/document.xml", document)
