"""What the window starts by itself (a detection, a reading after an opening, a page read
again) waits for a question whose answer starts a task, as it waits for a task: the answer goes
first. Checked in the source: every place that puts its work off while the window is busy puts
it off while such a question is open too (window_tasks.asking)."""

import ast
from pathlib import Path

GUI = Path(__file__).resolve().parent.parent / "openexpress" / "gui"
PUT_OFF = {"_refresh_pending", "_detect_after_task", "_reread_pending"}
# Places that wait for a free window and are no start of the window's own: why each.
NOT_ITS_OWN = {
    ("detection.py", "_poll_usb"): "the look at USB itself; what it finds is detected through "
                                   "detection_due, which waits",
    ("preferences.py", "login"): "the user's own sign-in, which waits for a free window",
    ("preferences.py", "on_ticket"): "the user's own sign-in, which waits for a free window",
    ("preferences.py", "start"): "the user's own sign-in, which waits for a free window",
}


def _puts_off_while_busy(fn) -> bool:
    """`fn` has an `if` on `.busy` that puts the work off: a timer, a flag the end of a task
    reads, or True from a timer that goes on."""
    for branch in ast.walk(fn):
        if not (isinstance(branch, ast.If) and any(
                isinstance(a, ast.Attribute) and a.attr == "busy" for a in ast.walk(branch.test))):
            continue
        for node in ast.walk(branch):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr in ("timeout_add", "timeout_add_seconds"):
                return True
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Attribute) and t.attr in PUT_OFF for t in node.targets):
                return True
            if isinstance(node, ast.Return) and isinstance(node.value, ast.Constant) \
                    and node.value.value is True:
                return True
    return False


def _asks(fn) -> bool:
    return any(isinstance(n, ast.Call) and (
        (isinstance(n.func, ast.Name) and n.func.id == "asking")
        or (isinstance(n.func, ast.Attribute) and n.func.attr == "asking")) for n in ast.walk(fn))


def test_what_the_window_puts_off_while_busy_waits_for_a_question_too():
    found, missing = [], []
    for path in sorted(GUI.glob("*.py")):
        for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(fn, ast.FunctionDef) and _puts_off_while_busy(fn):
                found.append((path.name, fn.name))
                if (path.name, fn.name) not in NOT_ITS_OWN and not _asks(fn):
                    missing.append(f"{path.name}:{fn.lineno} {fn.name}")
    assert missing == [], "puts its work off while busy, not while a question is open"
    assert set(NOT_ITS_OWN) <= set(found), "a place named above is gone: take it out"
