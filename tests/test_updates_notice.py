"""The notification after updates started from the window were copied, or were not: one, with two
texts, taken back when the device is unplugged and as the next write begins (made-up data; the
drive ejected for real is in test_detection)."""
import types

import pytest
from fakes import RunNow, device_session, in_language, software_update, told_notices
from fakes import window as stand_in
from test_page_after_failure import APP, _account, _map, _window

from openexpress import ciq, maps
from openexpress.updates import InstallReport

GOOD_TEXT = ("The updates have been copied. The device will finish installing them after you unplug "
             "it and may restart.")
GOOD = ("You can now unplug Made-up Watch", GOOD_TEXT)
BAD = ("Some updates were not installed", "Open openExpress to see what to do.")

WATCH = device_session(mass_storage=False,
                       device=types.SimpleNamespace(description="Made-up Watch"))


@pytest.fixture
def notices(monkeypatch):
    return told_notices(monkeypatch)


def _shown(notices) -> list:
    return list(notices.values())


def _named(win, drive=False):
    win.session.device = types.SimpleNamespace(**{**vars(win.session.device),
                                                  "description": "Made-up Watch"})
    win.session.mass_storage = drive
    return win


GOOD_TEXT_PL = ("Skopiowano aktualizacje. Urządzenie dokończy ich instalację po odłączeniu i\u00a0może "
                "się uruchomić ponownie.")


@pytest.mark.parametrize(("ok", "words"), [
    (True, ("Możesz już odłączyć urządzenie Made-up Watch", GOOD_TEXT_PL)),
    (False, ("Nie zainstalowano niektórych aktualizacji",
             "Otwórz openExpress, aby zobaczyć, co zrobić."))])
def test_in_polish(notices, ok, words):
    from openexpress.gui.window_tasks import tell_updates_end

    with in_language("pl"):
        tell_updates_end(WATCH, ok)
    assert _shown(notices) == [words]


# --- the software, over MTP ---------------------------------------------------------------------

def _software(monkeypatch, in_the_window, rep):
    """Updates installed over MTP by the window, with `rep` (or the error it is) as the end."""
    from openexpress.gui.updates_page import _install_task

    def install(*args, **kw):
        if isinstance(rep, Exception):
            raise rep
        return rep

    in_the_window("install_updates", install)
    in_the_window("inform", lambda *a, **kw: None)
    win = _named(stand_in(session=device_session(
        mass_storage=False, device=types.SimpleNamespace()), updates_cache=[],
                          progress=None, error=lambda title, text: None, run_task=RunNow(),
                          _show_installed=lambda s, written: None))
    work, done, failed = _install_task(win, win.session, [software_update()])
    win.run_task("Installing Update…", work, done, failed)


def test_software_copied_whole_or_in_part(monkeypatch, in_the_window, notices):
    u = software_update()
    _software(monkeypatch, in_the_window, InstallReport(written=[u]))
    assert _shown(notices) == [GOOD]
    _software(monkeypatch, in_the_window, InstallReport(written=[u], failed=[(u, "refused")]))
    assert _shown(notices) == [BAD]


def test_software_not_copied(monkeypatch, in_the_window, notices):
    from openexpress.device.storage import DeviceError

    _software(monkeypatch, in_the_window, DeviceError("made up"))
    assert _shown(notices) == [BAD]


# --- the maps ---------------------------------------------------------------------------------

@pytest.mark.parametrize(("installed", "fails", "drive", "said"), [
    (True, False, False, [GOOD]), (True, True, False, [BAD]),
    (False, False, False, []), (False, True, False, []),  # a new map, not an update
    (True, False, True, []), (True, True, True, [BAD])])  # a drive is not ejected after a map
def test_one_map(monkeypatch, notices, installed, fails, drive, said):
    from openexpress.gui.app import MainWindow

    win = _named(_window(monkeypatch), drive)
    m = _map(1000)
    m.state = 1 if installed else 0
    assert m.installed == installed
    monkeypatch.setattr(maps, "install", win.fails if fails else lambda *a, **kw: None)
    MainWindow._ask_install_map(win, m, 1000, 1000, 10**9, [])
    assert _shown(notices) == said


@pytest.mark.parametrize(("failing", "drive", "said"), [
    ([], False, [GOOD]), (["B"], False, [BAD]), (["A", "B"], False, [BAD]),
    ([], True, []), (["B"], True, [BAD])])
def test_every_map(monkeypatch, notices, failing, drive, said):
    from openexpress import updates
    from openexpress.gui.maps_page import confirm_update_all

    win = _named(_window(monkeypatch), drive)
    monkeypatch.setattr(updates, "gone", lambda storage: False)
    monkeypatch.setattr(maps, "install", lambda m, *a, **kw: win.fails()
                        if m.name in failing else None)
    confirm_update_all(win, [types.SimpleNamespace(name=name, size=1, version="1", eula_urls=[])
                             for name in "AB"])
    assert _shown(notices) == said


def test_every_map_with_the_device_lost(monkeypatch, notices):
    from openexpress.device.storage import DeviceDisconnected
    from openexpress.gui.maps_page import confirm_update_all

    def lost(*args, **kw):
        raise DeviceDisconnected

    win = _named(_window(monkeypatch))
    monkeypatch.setattr(maps, "install", lost)
    confirm_update_all(win, [types.SimpleNamespace(name=name, size=1, version="1", eula_urls=[])
                             for name in "AB"])
    assert _shown(notices) == [BAD]


# --- the apps --------------------------------------------------------------------------------

UPDATED = dict(installed=["Face It"], direct=["Face It"], updated=["Face It"])


@pytest.mark.parametrize(("rep", "said"), [
    (UPDATED, [GOOD]),
    ({"for_phone": ["Face It"]}, [BAD]), ({"not_queued": ["Face It"]}, [BAD]),
    ({**UPDATED, "failed": [("Other", "refused")]}, [BAD]), (None, [BAD])])
@pytest.mark.parametrize("asks", [False, True], ids=["at-once", "after-its-permissions"])
def test_apps_updated(monkeypatch, notices, rep, said, asks):
    from openexpress.gui.app import MainWindow

    win = _named(_window(monkeypatch))
    win._for_phone_text = MainWindow._for_phone_text
    win.confirm_permissions = types.MethodType(MainWindow.confirm_permissions, win)
    _account(monkeypatch)
    monkeypatch.setattr(ciq, "needs_consent", lambda apps: apps if asks else [])
    monkeypatch.setattr(ciq, "permissions_text", lambda app: "made up")
    if asks:
        from test_page_after_failure import Answering

        monkeypatch.setattr(Answering, "answer", "allow")
    monkeypatch.setattr(ciq, "install_apps", win.fails if rep is None else
                        lambda *a, **kw: ciq.IqInstallReport(**rep))
    MainWindow.install_apps(win, [APP], updating=True)
    assert _shown(notices) == said


def test_a_new_app_is_no_update(monkeypatch, notices):
    from openexpress.gui.app import MainWindow

    win = _named(_window(monkeypatch))
    _account(monkeypatch)
    monkeypatch.setattr(ciq, "install_apps",
                        lambda *a, **kw: ciq.IqInstallReport(installed=["Face It"]))
    MainWindow.install_apps(win, [APP])
    assert _shown(notices) == []


# --- taken back -------------------------------------------------------------------------------

@pytest.mark.needs_display
@pytest.mark.parametrize("writes", [True, False])
def test_the_next_write_takes_it_back_as_it_begins(notices, writes):
    from fakes import turn_until
    from test_window_device_calls import _task_window

    from openexpress.gui.tasks import writes_to_device
    from openexpress.gui.window_tasks import tell_updates_end

    tell_updates_end(WATCH, True)
    during = []

    def work():
        during.append(_shown(notices))

    win = _task_window()
    win.run_task("Made up", writes_to_device(work) if writes else work)
    assert turn_until(lambda: not win.busy)
    assert during == [[] if writes else [GOOD]]
