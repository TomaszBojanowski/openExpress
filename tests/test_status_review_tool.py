"""tools/status-review.py: what it does with the folder it is given."""

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _tool():
    spec = importlib.util.spec_from_file_location("status_review",
                                                  ROOT / "tools" / "status-review.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_review_into_a_folder_keeps_the_files_that_are_not_its_own(tmp_path, monkeypatch):
    """The folder may hold other work (mockups, renders of a design): a review writes its
    pictures and its index there again and leaves the rest as it was."""
    tool = _tool()
    others = {"mockup.png": b"m", "notes.txt": b"n", "renders/step-c.png": b"r"}
    for name, data in others.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(data)
    (tmp_path / "bike-pl-narrow-02-question.png").write_bytes(b"an earlier review")
    (tmp_path / "index.html").write_text("an earlier review")
    monkeypatch.setattr(tool.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(
        a, 0, "21 passed in 1.00s\n", ""))
    monkeypatch.setattr(sys, "argv", ["status-review.py", str(tmp_path)])

    assert tool.main() == 0
    left = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file())
    assert left == ["index.html", "mockup.png", "notes.txt", "renders/step-c.png"]
    assert all((tmp_path / name).read_bytes() == data for name, data in others.items())
    assert "an earlier review" not in (tmp_path / "index.html").read_text()


def test_a_failed_review_prints_the_whole_trace_before_its_summary(tmp_path, monkeypatch, capsys):
    """Where a failure came from (each line of its trace, not only its last), then the summary
    and the pictures' line last, as the log of a review is read."""
    tool = _tool()
    out = ("F\n=== FAILURES ===\n>       texture = renderer.render_texture(node, bounds)\n"
           "E       TypeError: Argument 1 does not allow None as a value\n"
           "tests/fakes.py:805: TypeError\nFAILED tests/test_status_review.py::test_a - TypeError\n"
           "1 failed in 1.00s\n")
    monkeypatch.setattr(tool.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(
        a, 1, out, "a warning on stderr\n"))
    monkeypatch.setattr(sys, "argv", ["status-review.py", str(tmp_path)])

    assert tool.main() == 1
    printed = capsys.readouterr().out.splitlines()
    assert ">       texture = renderer.render_texture(node, bounds)" in printed
    assert "tests/fakes.py:805: TypeError" in printed
    assert "a warning on stderr" in printed
    assert printed[-2] == "1 failed in 1.00s"
    assert printed[-1].startswith("0 pictures: ")
