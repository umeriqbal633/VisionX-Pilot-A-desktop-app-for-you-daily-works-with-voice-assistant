"""The programs in this PC's Start menu, read through the Windows shell (names stay on this PC;
they are never sent to the LLM). Used when an app isn't in apps.yaml."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache

from assistant.core.matching import normalize, similarity

FUZZY = 0.78
_NOT_APPS = re.compile(r"\b(uninstall|documentation|manuals?|website|faqs?|release notes|readme)\b", re.I)
_MAKERS = ("microsoft ", "google ", "windows ", "adobe ")


@dataclass(frozen=True)
class InstalledApp:
    name: str
    app_id: str


@lru_cache(maxsize=1)
def installed() -> tuple[InstalledApp, ...]:
    """Every Start menu app, or () if Windows won't say."""
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        folder = win32com.client.Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
        found = [InstalledApp(str(i.Name).strip(), str(i.Path)) for i in folder.Items()]
    except Exception:
        return ()
    return tuple(a for a in found if a.name and not _NOT_APPS.search(a.name)
                 and not a.app_id.lower().startswith(("http:", "https:")))


def short_name(name: str) -> str:
    """'Microsoft Excel 2016' -> 'excel': what people actually say."""
    text = normalize(name)
    text = re.sub(r"\s+(19|20)\d\d$", "", text)
    for maker in _MAKERS:
        if text.startswith(maker) and len(text) > len(maker):
            return text[len(maker):]
    return text


def best_names(spoken: str, names: list[str]) -> tuple[list[str], bool]:
    """(names, sure). sure=True means one clear match: the same name, the same name without
    its maker or year, or the only name containing every spoken word. Otherwise they are
    suggestions to ask about (possibly none)."""
    wanted = normalize(spoken)
    names = list(dict.fromkeys(names))
    if not wanted:
        return [], False
    for same in (lambda n: normalize(n) == wanted, lambda n: short_name(n) == short_name(wanted)):
        hits = [n for n in names if same(n)]
        if hits:
            return hits, len(hits) == 1
    words = set(wanted.split())
    hits = [n for n in names if words <= set(normalize(n).split())]
    if hits:
        return hits, len(hits) == 1
    scored = sorted(((max(similarity(spoken, n), similarity(spoken, short_name(n))), n) for n in names),
                    reverse=True)
    return [n for score, n in scored if score >= FUZZY], False


def launch(app: InstalledApp) -> None:
    os.startfile("shell:AppsFolder\\" + app.app_id)
