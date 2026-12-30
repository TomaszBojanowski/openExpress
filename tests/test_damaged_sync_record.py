"""The record of what was uploaded (state.json) that does not read: the sync is not stopped by it
for ever. The file is moved aside, never deleted, and the next sync asks how to begin, as the
first one does. All answers and file names here are made up."""

import pytest
from fakes import SyncAccount

from openexpress import service, since_last, sync
from openexpress.cli import FIRST_SYNC_CHOICE, main
from openexpress.device.storage import LocalStorage
from openexpress.device.xmldevice import parse
from openexpress.settings import Settings

UNIT = SyncAccount.UNIT
DAMAGED = ["", "{", "[]", '{"completed": 3}', '{"completed": {"FIT_TYPE_4": "a.fit"}}',
           '{"singleton_md5": []}', '{"rejected": {"FIT_TYPE_4": [1]}}', b"\xff\xfe\x00"]


@pytest.fixture(params=DAMAGED, ids=repr)
def damaged(request, xdg):
    """Its state.json, with what it holds."""
    path = sync.state_path(UNIT)
    path.parent.mkdir(parents=True)
    held = request.param if isinstance(request.param, bytes) else request.param.encode()
    path.write_bytes(held)
    return path, held


def session(device_root, account):
    st = LocalStorage(device_root)
    return service.DeviceSession(st, parse(st.read("GARMIN/GarminDevice.xml")), Settings(),
                                 account)


def test_the_sync_asks_how_to_begin_and_the_file_is_kept(device_root, damaged):
    path, held = damaged
    s = session(device_root, SyncAccount(verified_unit_id=None))
    for _again in range(2):  # also after a Cancel
        with pytest.raises(service.FirstSyncChoiceNeeded) as asked:
            service.run_sync(s, options=service.SyncOptions())
        assert asked.value.suggested == "all"
    assert not path.exists()
    (aside,) = path.parent.glob("state-damaged-*.json")
    assert aside.read_bytes() == held


def test_the_sync_then_runs_and_its_record_reads(device_root, damaged):
    account = SyncAccount(verified_unit_id=None)
    s = session(device_root, account)
    summary = service.run_sync(s, options=service.SyncOptions(first_run="all"))
    assert summary.uploaded == 3 and not summary.errors
    again = service.run_sync(s, options=service.SyncOptions())
    assert again.uploaded == 0 and len(account.uploads) == 3


def test_what_only_shows_the_record_leaves_the_file_and_does_not_fail(device_root, damaged):
    path, held = damaged
    st = LocalStorage(device_root)
    assert sync.activities_to_sync(parse(st.read("GARMIN/GarminDevice.xml")), st) is None
    assert since_last.upload_records(UNIT) == (set(), set(), set())
    assert path.read_bytes() == held


@pytest.mark.parametrize("argv", [["sync"], ["sync", "--all"], ["baseline"]])
def test_a_dry_run_leaves_the_damaged_record_where_it_is(device_root, damaged, fake_client,
                                                         capsys, argv):
    """And shows what a first sync would do."""
    path, held = damaged
    assert main(["--path", str(device_root), *argv]) == 0
    assert "Dry run" in capsys.readouterr().out
    assert [p.name for p in path.parent.iterdir()] == ["state.json"]
    assert path.read_bytes() == held


def test_marking_the_files_as_uploaded_keeps_the_damaged_record_aside(device_root, damaged,
                                                                      fake_client):
    path, held = damaged
    assert main(["--path", str(device_root), "baseline", "--apply"]) == 0
    (aside,) = path.parent.glob("state-damaged-*.json")
    assert aside.read_bytes() == held
    assert sync.synced_here(UNIT) and sync.state_of(UNIT).completed


def test_what_garmin_connect_has_already_is_not_sent_twice(device_root, damaged):
    """An activity found in Connect is not sent; a file refused there as a duplicate is done."""
    account = SyncAccount(verified_unit_id=None, matches={"1100000000"},
                          statuses={"https://up.example/monitor": 409})
    s = session(device_root, account)
    service.run_sync(s, options=service.SyncOptions(first_run="all"))
    sent = len(account.uploads)
    service.run_sync(s, options=service.SyncOptions())
    assert len(account.uploads) == sent == 2


def test_a_record_that_cannot_be_opened_stays_where_it_is(device_root, xdg, monkeypatch):
    """It may be whole: nothing is moved, and the sync says why it cannot run."""
    path = sync.state_path(UNIT)
    path.parent.mkdir(parents=True)
    path.write_text("{}")

    def refused(*a, **kw):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(type(path), "read_text", refused)
    with pytest.raises(PermissionError):
        session(device_root, SyncAccount(verified_unit_id=None)).state  # noqa: B018 - it is read
    assert [p.name for p in path.parent.iterdir()] == ["state.json"]


def test_the_command_line_says_what_happened_and_recommends_everything(
        device_root, damaged, fake_client, capsys, log_file):
    assert main(["--path", str(device_root), "sync", "--apply"]) == FIRST_SYNC_CHOICE
    assert "WARNING" in log_file.read_text() and "is damaged" in log_file.read_text()
    assert capsys.readouterr().err == (
        "\nThe record of what was already uploaded from this device was damaged. openExpress has "
        "set it aside and will start a new one.\n"
        "  openexpress sync --apply --all uploads everything (recommended; Garmin Connect rejects "
        "duplicates)\n"
        "  openexpress baseline --apply   marks current files as uploaded, even those that were "
        "never uploaded\n")


def test_the_command_line_recommends_new_data_only_at_a_first_sync(device_root, xdg, fake_client,
                                                                   capsys):
    assert main(["--path", str(device_root), "sync", "--apply"]) == FIRST_SYNC_CHOICE
    assert capsys.readouterr().err.endswith(
        "\nThis is the first sync with this program. If the device also syncs via your phone, "
        "most files are already in Garmin Connect.\n"
        "  openexpress baseline --apply   marks current files as uploaded (recommended)\n"
        "  openexpress sync --apply --all uploads everything (Garmin Connect rejects "
        "duplicates)\n")


def test_the_first_sync_of_a_device_suggests_new_data_only(device_root, xdg):
    with pytest.raises(service.FirstSyncChoiceNeeded) as asked:
        service.run_sync(session(device_root, SyncAccount(verified_unit_id=None)),
                         options=service.SyncOptions())
    assert asked.value.suggested == "baseline"


@pytest.mark.needs_display
@pytest.mark.parametrize("suggested", ["baseline", "all"])
def test_the_question_has_what_is_suggested_as_its_default(in_the_window, suggested):
    from openexpress.gui.app import MainWindow

    asked = []
    in_the_window("confirm", lambda *a, **kw: asked.append((a[4:], kw["default"])))
    MainWindow.ask_first_sync(None, suggested)
    ((answers, default),) = asked
    assert default == suggested
    assert [a.id for a in answers if a.look == "suggested"] == [suggested]
