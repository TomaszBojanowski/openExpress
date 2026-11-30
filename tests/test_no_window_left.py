"""The check after each test that it left no window on the screen (conftest.no_window_left): the
test that did fails, named with the titles of its windows, and no other."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent

MADE_UP = '''
import pytest
from gi.repository import Gtk

pytestmark = pytest.mark.needs_display


def shown(title=None, **fields):
    window = Gtk.Window(title=title, **fields)
    window.present()
    return window


def test_leaves_two():
    parent = shown()
    shown("made up", modal=True, transient_for=parent)


def test_after_it():
    assert [w for w in Gtk.Window.get_toplevels() if w.get_mapped()] == []


def test_closes_its_own():
    shown("closed").destroy()


def test_never_shows_one():
    Gtk.Window(title="never shown")


@pytest.fixture
def a_window():
    window = shown("of a fixture")
    yield window
    window.destroy()


def test_of_a_fixture(a_window):
    assert a_window.get_mapped()
'''


@pytest.mark.needs_display
def test_the_test_that_leaves_a_window_fails_and_no_other(tmp_path):
    """Run as tests are, on the same screen: its windows named and gone before the next test;
    one closed, one never shown and one its fixture closes are no such windows."""
    (tmp_path / "test_made_up.py").write_text(MADE_UP)
    env = {**os.environ, "OPENEXPRESS_TESTS_ON_SCREEN": "1",
           "PYTHONPATH": os.pathsep.join([str(TESTS), str(TESTS.parent)])}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "conftest",
         "-c", str(TESTS.parent / "pyproject.toml"), "--rootdir", str(tmp_path),
         str(tmp_path / "test_made_up.py")],
        env=env, cwd=TESTS.parent, capture_output=True, text=True, timeout=120, check=False)
    said = done.stdout
    assert done.returncode == 1, said + done.stderr
    assert "5 passed, 1 error" in said
    (error,) = [line for line in said.splitlines() if line.startswith("ERROR ")]
    assert error.endswith("test_made_up.py::test_leaves_two")
    assert ("test_made_up.py::test_leaves_two left 2 on the screen: "
            "a Window without a title, made up") in said
