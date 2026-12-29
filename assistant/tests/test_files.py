"""Files, reading, wallpaper and looking. Only temporary folders; nothing real is touched or sent."""
import os
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from PIL import Image

from assistant.core import files
from assistant.core.undo import history
from assistant.skills import _gemini, change_file, find_file, look, wallpaper
from assistant.skills.change_file import ChangeFile
from assistant.skills.delete_file import DeleteFile
from assistant.skills.find_file import FindFile
from assistant.skills.look import Look
from assistant.skills.read_file import ReadFile, office_text
from assistant.skills.tidy_folder import TidyFolder
from assistant.skills.wallpaper import Wallpaper


@pytest.fixture
def pc(config, tmp_path):
    down, docs = tmp_path / "Downloads", tmp_path / "Documents"
    down.mkdir(), docs.mkdir()
    for name in ("Invoice March.pdf", "invoice april.pdf", "setup.exe", "cat photo.jpg", ".env", "notes.txt"):
        (down / name).write_text(f"content of {name}")
    (docs / "Resume Saad.docx").write_text("x")
    (docs / "Old").mkdir()
    (tmp_path / "secret.pdf").write_text("outside")
    config.settings["files"] = {"folders": [str(down), str(docs)]}
    files.last.path = None
    yield config
    files.last.path = None


def names(result):
    return [i.name for i in result[0]]


# --- finding ---

def test_only_approved_visible_files_are_found(pc, tmp_path):
    everything = names(files.find(pc))
    assert "Invoice March.pdf" in everything and "Resume Saad.docx" in everything
    assert ".env" not in everything and "secret.pdf" not in everything
    assert files.find(pc, name="secret")[0] == []
    assert files.allowed(pc, tmp_path / "Downloads" / "notes.txt")
    for bad in (tmp_path / "secret.pdf", tmp_path / "Downloads" / ".env", tmp_path / "Downloads",
                tmp_path / "Downloads" / ".." / "secret.pdf"):
        assert not files.allowed(pc, bad), bad


def test_visionx_and_the_folders_holding_it_cannot_be_changed(config, tmp_path):
    holder = tmp_path / "Downloads" / "holder"
    own = holder / "Hey VisionX"
    own.mkdir(parents=True)
    (own / "plan.txt").write_text("x")
    config.settings["files"] = {"folders": [str(tmp_path / "Downloads")]}
    with patch.object(files, "PROJECT_DIR", own.resolve()):
        assert files.find(config, name="plan")[0] == []
        assert not files.allowed(config, own / "plan.txt") and not files.allowed(config, holder)
        result = ChangeFile(config).run(action="rename", name="holder", kind="folder", new_name="other")
        assert not result.ok and holder.exists()
        DeleteFile(config).run(name="holder", kind="folder")       # the fixture fails the test if it recycles
        assert holder.exists()


def test_code_projects_are_not_searched_inside(pc, tmp_path):
    project = tmp_path / "Documents" / "app"
    (project / ".git").mkdir(parents=True)
    (project / "keys.txt").write_text("x")
    assert files.find(pc, name="keys")[0] == []
    assert files.find(pc, name="app", kind="folder")[0]


def test_filters(pc, tmp_path):
    old = time.time() - 40 * 86400
    path = tmp_path / "Downloads" / "Invoice March.pdf"
    os.utime(path, (old, old))
    assert set(names(files.find(pc, kind="pdf"))) == {"Invoice March.pdf", "invoice april.pdf"}
    assert names(files.find(pc, kind="document", folder="documents")) == ["Resume Saad.docx"]
    assert "cat photo.jpg" in names(files.find(pc, when="today")) and files.find(pc, when="yesterday")[0] == []


def test_pick_asks_instead_of_guessing(pc):
    item, question = files.pick(pc, name="invoice")
    assert item is None and "Invoice March.pdf" in question and "invoice april.pdf" in question
    assert files.pick(pc, name="invoice", newest=True)[0]
    assert files.pick(pc, name="resume")[0].name == "Resume Saad.docx"
    assert files.pick(pc, name="Resume Sad")[1] == "Did you mean Resume Saad.docx in Documents?"
    assert files.pick(pc)[1] == "Which file do you mean?"
    assert "can't find" in files.pick(pc, name="zebra")[1]


def test_find_then_open_it(pc):
    with patch.object(find_file, "_open") as opened:
        skill = FindFile(pc)
        assert skill.run(action="find", name="resume").reply == "Found Resume Saad.docx in Documents."
        assert skill.check(action="open") is None
        assert skill.run(action="open").ok
    assert opened.call_args.args[0].name == "Resume Saad.docx"


def test_programs_are_shown_never_started(pc):
    with patch.object(find_file, "_open") as opened, patch.object(find_file, "_show") as shown:
        assert "don't start programs" in FindFile(pc).run(action="open", name="setup").reply
    opened.assert_not_called()
    shown.assert_called_once()


# --- changing ---

def test_move_copy_rename_and_undo(pc, tmp_path):
    down, docs = tmp_path / "Downloads", tmp_path / "Documents"
    skill = ChangeFile(pc)
    assert skill.run(action="move", name="notes", to_folder="documents").reply == "Moved notes.txt to Documents."
    assert (docs / "notes.txt").exists() and not (down / "notes.txt").exists()
    assert history.pop().restore() is True and (down / "notes.txt").exists()

    (docs / "notes.txt").write_text("another")
    assert "notes (2).txt" in skill.run(action="copy", name="notes", folder="downloads", to_folder="documents").reply
    assert (docs / "notes.txt").read_text() == "another"               # never overwritten

    assert skill.run(action="rename", name="cat photo", new_name="billi").reply == "Renamed it to billi.jpg."
    history.pop().restore()
    assert (down / "cat photo.jpg").exists()


def test_new_folder_and_bad_names(pc, tmp_path):
    skill = ChangeFile(pc)
    assert skill.run(action="new_folder", new_name="Bills", to_folder="documents").ok
    assert (tmp_path / "Documents" / "Bills").is_dir()
    assert "already" in skill.check(action="new_folder", new_name="Bills", to_folder="documents")
    history.pop().restore()
    assert not (tmp_path / "Documents" / "Bills").exists()
    assert files.clean_name(r"..\..\evil") == "evil" and files.clean_name("CON") == ""
    skill.run(action="rename", name="notes", new_name=r"..\..\out")
    assert not (tmp_path / "out.txt").exists()


def test_change_questions(pc):
    skill = ChangeFile(pc)
    assert skill.check(action="move", name="notes") == "Which folder should notes.txt go to?"
    assert "already in Downloads" in skill.check(action="move", name="notes", to_folder="downloads")
    assert "can't find a folder" in skill.check(action="move", name="notes", to_folder="Windows")
    assert "already a" in skill.check(action="rename", name="Invoice March", new_name="invoice april")


def test_delete_confirms_and_deletes_the_file_it_named(pc, tmp_path):
    skill = DeleteFile(pc)
    assert skill.risk == "confirm"
    which = {"name": "invoice", "newest": True}
    assert skill.check(**which) is None
    prompt = skill.confirm_prompt(**which)
    newer = tmp_path / "Downloads" / "invoice new.pdf"                  # arrives while waiting for the yes
    newer.write_text("x")
    os.utime(newer, (time.time() + 60,) * 2)
    with patch.object(files, "recycle", return_value=True) as recycle:
        assert skill.run(**which).ok
    assert recycle.call_args.args[0].name in prompt and recycle.call_args.args[0] != newer
    assert history.pop().restore is None


def test_tidy_and_undo(pc, tmp_path):
    down = tmp_path / "Downloads"
    before = sorted(p.name for p in down.iterdir())
    skill = TidyFolder(pc)
    assert skill.risk == "confirm" and "Sort 5 loose files in Downloads" in skill.confirm_prompt(folder="downloads")
    assert skill.run(folder="downloads").ok
    assert (down / "Documents" / "notes.txt").exists() and (down / ".env").exists()
    assert "already tidy" in skill.check(folder="downloads")
    assert history.pop().restore() is True
    assert sorted(p.name for p in down.iterdir()) == before


# --- reading and looking ---

def ask_returning(answer="Total is 500."):
    return patch.object(_gemini, "ask", return_value=answer)


def test_read_file_sends_the_right_part(pc):
    with ask_returning() as ask:
        assert ReadFile(pc).run(name="march", question="total kitna hai?").reply == "Total is 500."
        assert ask.call_args.args[1][0]["inlineData"]["mimeType"] == "application/pdf"
        assert ask.call_args.args[2] == "total kitna hai?"
        ReadFile(pc).run(name="notes")
        assert "content of notes.txt" in ask.call_args.args[1][0]["text"]
        ask.reset_mock()
        assert "can't read .exe" in ReadFile(pc).run(name="setup").reply
        assert "couldn't open" in ReadFile(pc).run(name="resume").reply      # not a real .docx
        ask.assert_not_called()


def test_office_text(tmp_path):
    ns = 'xmlns:w="w" xmlns:a="a"'
    doc, deck, book = tmp_path / "a.docx", tmp_path / "a.pptx", tmp_path / "a.xlsx"
    with zipfile.ZipFile(doc, "w") as z:
        z.writestr("word/document.xml", f"<w:d {ns}><w:p><w:r><w:t>Hello </w:t></w:r><w:r><w:t>world</w:t></w:r></w:p></w:d>")
    with zipfile.ZipFile(deck, "w") as z:
        for n in (10, 2):
            z.writestr(f"ppt/slides/slide{n}.xml", f"<a:d {ns}><a:p><a:t>S{n}</a:t></a:p></a:d>")
    with zipfile.ZipFile(book, "w") as z:
        z.writestr("xl/sharedStrings.xml", "<sst><si><t>Rent</t></si></sst>")
        z.writestr("xl/worksheets/sheet1.xml", '<s><row><c t="s"><v>0</v></c><c><v>500</v></c></row></s>')
    assert office_text(doc) == "Hello world"
    assert office_text(deck).index("S2") < office_text(deck).index("S10")
    assert "Rent\t500" in office_text(book)


def test_gemini_ask(pc):
    pc.secrets["GEMINI_API_KEY"] = "k"
    with patch.object(_gemini, "generate", return_value=[{"text": "Ek\nbilli."}]):
        assert _gemini.ask(pc, [], "kya hai?") == "Ek billi."
    del pc.secrets["GEMINI_API_KEY"]
    with pytest.raises(_gemini.CantAnswer):
        _gemini.ask(pc, [], "kya hai?")


def test_slow_gemini_says_so():
    from assistant.core.providers.gemini import GeminiError, generate

    def slow(request):
        raise httpx.ReadTimeout("slow")
    with httpx.Client(transport=httpx.MockTransport(slow)) as client, pytest.raises(GeminiError, match="too long"):
        generate(client, "k", "m", {})


def test_look(pc):
    image = Image.new("RGB", (3000, 2000), "white")
    with ask_returning("An error.") as ask, patch.object(look, "grab_screen", return_value=image):
        assert Look(pc).run(source="screen", question="yeh kya hai").reply == "An error."
    assert ask.call_args.args[1][0]["inlineData"]["mimeType"] == "image/jpeg"
    assert "can't find a camera" in Look(pc).run(source="camera", question="?").reply
    with patch.object(look, "camera_name", return_value="Cam"), patch.object(look, "grab_camera", side_effect=OSError):
        assert "another app may be using it" in Look(pc).run(source="camera", question="?").reply


def test_wallpaper(pc):
    with patch.object(wallpaper, "_set", return_value=True) as put, patch.object(wallpaper, "_current", return_value="old.jpg"):
        assert Wallpaper(pc).run(name="cat").ok
        assert Path(put.call_args.args[0]).name == "cat photo.jpg"
        history.pop().restore()
        assert put.call_args.args[0] == "old.jpg"
    assert "can't find" in Wallpaper(pc).check(name="invoice")          # pictures only
