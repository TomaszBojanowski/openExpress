"""The window may be closed while it reads the device: only a task that writes, or that takes the
device from the file manager, keeps it open. Every device is made up."""

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest
import separate_bus
from conftest import DEVICE_XML

ROOT = Path(__file__).resolve().parent.parent
# The tasks closing the window asks about, besides those that write to the device: why each.
KEEPS_THE_WINDOW = {
    "add_to_account": "changes the account",
    "confirm_forget_app.forget": "changes the account",
    "set_primary_training": "changes the account",
    "set_primary_wearable": "changes the account",
    "login.on_ticket.start": "signs in",
    "choose_dll.taken": "writes the setup the user waits for",
    "clear_cache": "removes files of this computer",
    "copy_crash_logs": "takes the device from the file manager",
    "hidden_reading._start": "takes the device from the file manager",
    "copy_dumps": "writes files the user waits for",
    "_export.taken": "writes a file the user waits for",
    "get_picture_from_account": "asks the account, not the device",
    "eject_device": "the device is being ejected",
}

# The program in a process of its own, on a made-up watch in a folder: "reading" lists the
# activities until the file go-on is there, and its window is closed meanwhile; "again" is an
# ordinary start, its window closed once the watch is open in it. Nothing of this computer's
# devices or network is seen.
PROGRAM = """
import os, socket, sys, threading, time
from pathlib import Path
folder, reading = Path(sys.argv[1]), sys.argv[2] == "reading"
sys.path[:0] = ["tests", "."]
from fakes import make_client
from gi.repository import Gio, GLib
from openexpress import cli, service
from openexpress.device import gio_storage
from openexpress.device.storage import LocalStorage
from openexpress.gui import detection
from openexpress.gui.app import MainWindow
from openexpress.settings import Settings

limit = threading.Timer(40, os._exit, (9,))  # whatever goes wrong, no process is left
limit.daemon = True
limit.start()

def refused(*args, **kwargs):
    raise OSError("no network in this test")

socket.getaddrinfo = refused
gio_storage.SYSFS_USB = folder / "no-usb"
MainWindow._poll_usb = lambda self, clock=None: False

class Watch(LocalStorage):
    def _list(self, path):
        if reading and path.endswith("Activity") and (folder / "chosen").exists():
            (folder / "listing").touch()
            while not (folder / "go-on").exists():
                time.sleep(0.02)
        return super()._list(path)

def detect(current_uri=None):
    storage = Watch(folder / "device")
    client = make_client()
    client.software_updates = lambda raw, include_reinstalls=False: {}
    return service.DeviceSession(storage, service.read_device(storage, found_now=True), Settings(), client)

detection.detect_devices = detect

def drive():
    win = next(iter(Gio.Application.get_default().get_windows()), None)
    if win is None or win.session is None or win.busy and not (folder / "listing").exists():
        return True
    if reading and not (folder / "chosen").exists():
        (folder / "chosen").touch()
        win.select_section("activities")
        return True
    if reading and not (folder / "listing").exists():
        return True
    print("shown" if win.get_mapped() else "not shown", flush=True)
    win.close()
    print("asked" if win.get_visible_dialog() else "closed", flush=True)
    return False

GLib.timeout_add(50, drive)
sys.exit(cli.main(["gui"]))
"""

# Both on one bus: the second one starts while the first one's reading still keeps its process.
BOTH = """
import json, subprocess, sys
from pathlib import Path
program, folder = sys.argv[1:]
run = [sys.executable, program, folder]
first = subprocess.Popen([*run, "reading"], stdout=subprocess.PIPE, text=True)
said = [first.stdout.readline().strip(), first.stdout.readline().strip()]
again = subprocess.run([*run, "again"], stdout=subprocess.PIPE, text=True, timeout=60)
still = first.poll() is None
(Path(folder) / "go-on").touch()
code = first.wait(60)
print(json.dumps({"first": said, "still reading": still, "again": again.stdout.split("\\n")[:2],
                  "codes": [code, again.returncode]}))
"""


@pytest.mark.needs_display
def test_the_program_opens_anew_while_a_closed_window_still_reads(tmp_path):
    """The window closed while a page reads the device: the process may last until the answer of
    the device, and the program started again meanwhile opens its window as ever."""
    if not separate_bus.available():
        pytest.skip("no dbus-run-session")
    activities = tmp_path / "device" / "GARMIN" / "Activity"
    activities.mkdir(parents=True)
    (activities.parent / "GarminDevice.xml").write_text(DEVICE_XML)
    program = tmp_path / "program.py"
    program.write_text(PROGRAM)
    env = separate_bus.environment(tmp_path / "bus") | {"GIO_USE_VOLUME_MONITOR": "unix"}
    done = subprocess.run(
        separate_bus.command([sys.executable, "-c", BOTH, str(program), str(tmp_path)],
                             tmp_path / "bus"),
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=110, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout.splitlines()[-1]) == {
        "first": ["shown", "closed"], "still reading": True, "again": ["shown", "closed"],
        "codes": [0, 0]}


def _tasks():
    """(the function that starts it, the marks of its work) of every run_task of the window."""
    for path in sorted((ROOT / "openexpress" / "gui").glob("*.py")):
        def look(node, inside, path=path):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.FunctionDef):
                    yield from look(child, [*inside, child.name])
                    continue
                if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute) \
                        and child.func.attr == "run_task":
                    work = ast.unparse(child.args[1])
                    yield (path.stem, ".".join(inside)), [
                        mark for mark in ("writes_to_device", "lets_the_window_close")
                        if work.startswith(f"{mark}(")]
                yield from look(child, inside)

        yield from look(ast.parse(path.read_text(encoding="utf-8")), [])


def test_every_task_of_the_window_says_whether_closing_the_window_may_end_it():
    unsaid, named = [], set()
    for (module, name), marks in _tasks():
        why = next((k for k in (name, f"{module}.{name}") if k in KEEPS_THE_WINDOW), None)
        if why is not None:
            named.add(why)
        if (len(marks) == 1) == (why is not None):
            unsaid.append(f"{module}.{name}: {marks or 'no mark'}")
    assert unsaid == []
    assert named == set(KEEPS_THE_WINDOW), "a task named above is gone: take it out"
