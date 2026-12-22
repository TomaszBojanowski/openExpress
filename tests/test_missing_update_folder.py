"""An update into a folder the device names for its components but does not have yet: the
folder is made through openExpress's own USB session, as Garmin Express makes it, and the file
written there. A made-up watch whose GarminDevice.xml names Garmin/ASR/Updates for three speech
models; neither its ordinary listing nor Garmin's shows that folder. All devices, files and
answers here are made up."""

import types

import pytest
from fakes import offered_update, ptp_opened, xml_with
from ptp_fake import FakeDevice

from openexpress import download, hidden_folders, updates
from openexpress.connect import lower_keys
from openexpress.device import ptp
from openexpress.device.storage import LocalStorage

SOFTWARE = b"made-up watch software"
MODELS = {"006-D0101-00": ("Made-up Model, English", "en_US.srd", b"made-up English model"),
          "006-D0101-01": ("Made-up Model, French", "fr_FR.srd", b"made-up French model"),
          "006-D0101-02": ("Made-up Model, Polish", "pl_PL.srd", b"made-up Polish model")}
META = b"made-up information about a model"
FOLDER = "Garmin/ASR/Updates"

# The folder the watch names for its speech models, at the version before the one offered.
COMPONENTS = "".join(
    f"""  <UpdateFile><PartNumber>{part}</PartNumber><Version><Major>1</Major>
   <Minor>22</Minor></Version><Path>{FOLDER}</Path><FileName>{filename}</FileName>
  </UpdateFile>
""" for part, (_name, filename, _data) in MODELS.items())


def server_answer():
    return {"updates": [
        offered_update("006-B0000-00", "Made-up Watch", "Garmin", "GUPDATE.GSP", SOFTWARE,
                       version="23.40", primary=True),
        *(offered_update(part, name, "Garmin\\ASR\\Updates", filename, data, version="1.24")
          for part, (name, filename, data) in MODELS.items()),
        # The information of each model, named by the server as the model itself.
        *(offered_update(f"{part}-META", name, "Garmin\\UpdateMetadata", f"{part}.json", META,
                         version="1.24") for part, (name, _filename, _data) in MODELS.items()),
    ]}


class _Watch(FakeDevice):
    """The watch's own session; `steps`: the folders made and what changed or read a file, in
    order."""

    def __init__(self):
        super().__init__()
        self.steps = []
        self.add("GARMIN/GarminDevice.xml", b"<Device/>")

    def _handle(self, operation, params, data):
        if operation == ptp.SEND_OBJECT_INFO:
            described = ptp.parse_object_info(0, data)
            self.steps.append(f"make {described.name}" if described.is_dir else "info")
        elif operation in (ptp.SEND_OBJECT, ptp.GET_OBJECT, ptp.DELETE_OBJECT):
            self.steps.append({ptp.SEND_OBJECT: "send", ptp.GET_OBJECT: "read",
                               ptp.DELETE_OBJECT: "delete"}[operation])
        return super()._handle(operation, params, data)

    def file(self, path: str):
        handle = self.handle(path)
        return self.objects[handle].data if handle is not None else None


class _OverUsb(LocalStorage):
    """The made-up watch over MTP: ordinary MTP shows its folder; `fake` answers a session of
    its own; `sessions` counts them."""

    def __init__(self, root, fake):
        super().__init__(root)
        self.device_uri = "mtp://made-up-watch/"
        self.usb = types.SimpleNamespace(bus=1, address=7, usb_id="091e:0000")
        self.fake, self.sessions = fake, 0

    def usb_blocked(self):
        return False

    def exclusive_ptp(self):
        self.sessions += 1
        return ptp_opened(self.fake)


@pytest.fixture
def watch(device_root):
    xml_with(device_root, COMPONENTS)
    fake = _Watch()
    return _OverUsb(device_root, fake), fake


@pytest.fixture
def downloads(monkeypatch, tmp_path):
    content = {"GUPDATE.GSP": SOFTWARE, **{f"{part}.json": META for part in MODELS},
               **{filename: data for _name, filename, data in MODELS.values()}}

    def fetch(urls, dest, size, md5, session=None, progress=None):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content[dest.name])
        return dest

    monkeypatch.setattr(updates, "cache_path", lambda u: tmp_path / "cache" / u.filename)
    monkeypatch.setattr(download, "fetch", fetch)


def _offered(storage):
    from openexpress import service

    device = service.read_device(storage, found_now=False)
    items = updates.offered(storage, lower_keys(server_answer()), device, forget_installed=False)
    return {u.part_number: u for u in items}


REFUSED = "The device did not let openExpress create the folder Garmin/ASR/Updates."
PROBE = ["info", "send", "read", "delete"]  # the test file written, read back, deleted
FILE = ["info", "send", "read"]  # the file of an update written and read back


def _log(caplog, start: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(start)]


# --- the folder is made, then the file written ---------------------------------------------------


def test_a_folder_in_neither_listing_is_made_and_the_file_written(watch, downloads, caplog):
    storage, fake = watch
    by = _offered(storage)
    assert by["006-D0101-00"].hidden_inside == FOLDER
    with caplog.at_level("INFO"):
        report = updates.install([by["006-D0101-00"]], storage)
    assert fake.steps == ["make ASR", "make Updates", *PROBE, *FILE]
    assert fake.file("GARMIN/ASR/Updates/en_US.srd") == MODELS["006-D0101-00"][2]
    assert [u.part_number for u in report.written] == ["006-D0101-00"] and not report.failed
    assert _log(caplog, "hidden folders: created") == [
        "hidden folders: created ASR in GARMIN", "hidden folders: created Updates in GARMIN/ASR"]


def test_the_new_folder_is_in_the_ordinary_listing_only(watch, downloads):
    storage, fake = watch
    updates.install([_offered(storage)["006-D0101-00"]], storage)
    assert fake.names("GARMIN", hidden=False) == ["ASR", "GarminDevice.xml"]
    assert fake.names("GARMIN", hidden=True) == [] and fake.names("GARMIN/ASR") == ["Updates"]


def test_under_a_folder_the_device_hides_only_the_missing_part_is_made(watch, downloads):
    storage, fake = watch
    hidden = fake.add("GARMIN/asr", hidden=True)
    updates.install([_offered(storage)["006-D0101-00"]], storage)
    assert fake.steps == ["make Updates", *PROBE, *FILE]
    assert fake.objects[fake.handle("GARMIN/asr/Updates")].parent == hidden
    assert fake.file("GARMIN/asr/Updates/en_US.srd") == MODELS["006-D0101-00"][2]


def test_several_files_into_the_new_folder_make_it_once(watch, downloads):
    storage, fake = watch
    by = _offered(storage)
    report = updates.install(list(by.values()), storage)
    assert [s for s in fake.steps if s.startswith("make")] == ["make ASR", "make Updates"]
    assert fake.names("GARMIN/ASR/Updates") == ["en_US.srd", "fr_FR.srd", "pl_PL.srd"]
    assert len(report.written) == 7 and not report.failed


def test_a_folder_the_device_refuses_is_said_and_nothing_is_written(watch, downloads, caplog):
    storage, fake = watch
    fake.refuse_names["Updates"] = ptp.ACCESS_DENIED
    with caplog.at_level("INFO"), pytest.raises(updates.UpdateError) as refused:
        updates.install([_offered(storage)["006-D0101-00"]], storage)
    assert str(refused.value) == REFUSED
    assert fake.steps == ["make ASR", "make Updates"] and fake.names("GARMIN/ASR") == []
    assert _log(caplog, "hidden folders: the device refused") == [
        "hidden folders: the device refused to create Updates in GARMIN/ASR (AccessDenied)"]


def test_a_file_at_the_place_of_a_part_of_the_path_is_a_refusal(watch, downloads):
    storage, fake = watch
    fake.add("GARMIN/ASR", b"a file, not a folder")
    with pytest.raises(updates.UpdateError) as refused:
        updates.install([_offered(storage)["006-D0101-00"]], storage)
    assert str(refused.value) == ("The folder Garmin/ASR/Updates is not on the device, and "
                                  "openExpress does not create folders there.")
    assert fake.steps == []


def test_a_write_not_told_to_make_folders_makes_none(watch, tmp_path):
    storage, fake = watch
    local = tmp_path / "x.bin"
    local.write_bytes(b"x")
    with pytest.raises(hidden_folders.WriteRefused, match="does not create folders there"):
        hidden_folders.write(storage, "Garmin/ASR/Updates/x.bin", local, None, "X", margin=0)
    assert fake.steps == []


# --- the device refuses the folder: said once, not asked of it again -----------------------------


@pytest.fixture
def refusing(watch):
    storage, fake = watch
    fake.refuse_names["Updates"] = ptp.ACCESS_DENIED
    return storage, fake


def test_after_a_refusal_the_others_into_that_folder_are_not_tried(refusing, downloads):
    storage, fake = refusing
    report = updates.install(list(_offered(storage).values()), storage)
    assert fake.steps == ["make ASR", "make Updates"]
    assert [u.part_number for u in report.written] == ["006-B0000-00"]
    assert [(u.part_number, why) for u, why in report.failed] == [(p, REFUSED) for p in MODELS]
    assert not (storage.root / "GARMIN" / "UpdateMetadata").exists()


def test_those_not_installed_for_one_reason_are_said_in_one_line(refusing, downloads):
    storage, _fake = refusing
    report = updates.install(list(_offered(storage).values()), storage)
    assert updates.failed_text(report) == (
        "3 updates were not installed:\nMade-up Model, English 1.24 and 2 more: " + REFUSED)


def test_the_log_says_the_refusal_once_and_counts_the_rest(refusing, downloads, caplog):
    storage, _fake = refusing
    with caplog.at_level("INFO"):
        updates.install(list(_offered(storage).values()), storage)
    assert len(_log(caplog, "hidden folders: the device refused")) == 1
    assert _log(caplog, "software update: 006-D0101") == [
        "software update: 006-D0101-00 1.24 not installed (UpdateError), the others go on"]
    assert _log(caplog, "software update: 2 into") == [
        ("software update: 2 into Garmin/ASR/Updates not tried and 3 -META entries left out: "
         "the device refused the folder")]


def test_those_of_a_folder_refused_before_the_install_are_all_counted_as_not_tried(
        refusing, downloads, caplog):
    storage, _fake = refusing
    with pytest.raises(updates.UpdateError):
        updates.install([_offered(storage)["006-D0101-00"]], storage)
    again = _offered(storage)
    with caplog.at_level("INFO"), pytest.raises(updates.UpdateError):
        updates.install([again["006-D0101-01"], again["006-D0101-02"]], storage)
    assert _log(caplog, "software update: 2 into") == [
        ("software update: 2 into Garmin/ASR/Updates not tried and 0 -META entries left out: "
         "the device refused the folder")]


def test_the_folder_alone_refused_is_one_error_with_the_sentence(refusing, downloads):
    storage, _fake = refusing
    by = _offered(storage)
    with pytest.raises(updates.UpdateError) as refused:
        updates.install([by[p] for p in MODELS], storage)
    assert str(refused.value) == REFUSED


def test_every_update_into_the_folder_refused_is_marked_not_only_the_one_chosen(refusing,
                                                                                 downloads):
    storage, _fake = refusing
    by = _offered(storage)
    with pytest.raises(updates.UpdateError):
        updates.install([by["006-D0101-00"]], storage, offered=list(by.values()))
    assert [u.part_number for u in by.values() if u.folder_refused] == list(MODELS)
    assert [u.part_number for u in updates.installable(list(by.values()))
            if not u.is_metadata] == ["006-B0000-00"]


def test_a_folder_refused_is_not_asked_of_the_device_again_in_this_connection(refusing,
                                                                               downloads):
    storage, fake = refusing
    with pytest.raises(updates.UpdateError):
        updates.install([_offered(storage)["006-D0101-00"]], storage)
    asked = list(fake.steps)
    again = _offered(storage)  # the next check of this connection
    assert all(again[p].folder_refused for p in MODELS)
    with pytest.raises(updates.UpdateError) as refused:
        updates.install([again["006-D0101-01"]], storage)
    assert str(refused.value) == ("1 update was not installed:\nMade-up Model, French 1.24: "
                                  + REFUSED)
    assert fake.steps == asked


def test_checked_again_the_folder_is_asked_of_the_device_anew(refusing, downloads):
    storage, fake = refusing
    with pytest.raises(updates.UpdateError):
        updates.install([_offered(storage)["006-D0101-00"]], storage)
    hidden_folders.forget(storage)  # Check Again, Refresh
    del fake.refuse_names["Updates"]
    again = _offered(storage)
    assert not any(u.folder_refused for u in again.values())
    updates.install([again["006-D0101-00"]], storage)
    assert fake.file("GARMIN/ASR/Updates/en_US.srd") == MODELS["006-D0101-00"][2]


@pytest.mark.parametrize(("others", "said"), [
    (1, "A 1.0 i\u00a01 inna: why"), (2, "A 1.0 i\u00a02 inne: why"),
    (5, "A 1.0 i\u00a05 innych: why"), (16, "A 1.0 i\u00a016 innych: why"),
    (22, "A 1.0 i\u00a022 inne: why")])
def test_the_line_of_several_in_polish_by_count(others, said):
    from fakes import in_language

    report = updates.InstallReport()
    report.failed = [(types.SimpleNamespace(title="A", version="1.0"), "why")] * (others + 1)
    with in_language("pl"):
        assert updates.failed_text(report).splitlines()[1] == said


# --- the window ----------------------------------------------------------------------------------

ROW_LINE = "The device did not allow creating the folder"


def _model_rows(win):
    from gi.repository import Adw

    titles = {name for name, _filename, _data in MODELS.values()}
    return [r for g in win.sections["updates"].groups for r in g.rows
            if isinstance(r, Adw.ActionRow) and r.get_title() in titles]


def _buttons_on(rows) -> list[bool]:
    from fakes import descendants
    from gi.repository import Gtk

    return [w.get_sensitive() for row in rows for w in descendants(row)
            if isinstance(w, Gtk.Button)]


@pytest.mark.needs_display
def test_after_a_refusal_the_rows_of_the_folder_say_why_with_their_buttons_off(
        refusing, downloads, in_the_window):
    from fakes import updates_window

    from openexpress.gui.updates_page import _install_task

    said = []
    in_the_window("inform", lambda win, name, heading, body, **kw: said.append(body))
    storage, _fake = refusing
    by = _offered(storage)
    win, s = updates_window(storage, list(by.values()))
    assert _buttons_on(_model_rows(win)) == [True, True, True]
    work, done, _failed = _install_task(win, s, list(by.values()))
    done(work())
    rows = _model_rows(win)
    assert [r.get_subtitle().splitlines()[-1] for r in rows] == [ROW_LINE] * 3
    assert _buttons_on(rows) == [False, False, False]
    assert not [g.description for g in win.sections["updates"].groups if g.description]
    assert "Made-up Model, English 1.24 and 2 more: " + REFUSED in said[0]


@pytest.mark.needs_display
def test_a_refusal_of_all_that_was_chosen_is_one_error_and_no_done(refusing, downloads,
                                                                  in_the_window):
    """Only the models and their information chosen, as Install All takes them when nothing
    else is offered: nothing is written, so the window says an error with the one reason, not
    Done with the steps to finish an installation."""
    from fakes import updates_window

    from openexpress.gui.updates_page import _install_task

    told = []
    in_the_window("inform", lambda win, name, heading, body, **kw: told.append(heading))
    storage, _fake = refusing
    by = _offered(storage)
    chosen = [u for u in by.values() if u.part_number != "006-B0000-00"]
    win, s = updates_window(storage, chosen)
    errors = []
    win.error = lambda heading, body: errors.append((heading, body))
    work, _done, failed = _install_task(win, s, chosen)
    with pytest.raises(updates.UpdateError) as refused:
        work()
    failed(refused.value)
    assert errors == [("Update Not Installed", REFUSED)] and told == []
    assert not (storage.root / "GARMIN" / "UpdateMetadata").exists()


@pytest.mark.needs_display
def test_a_refusal_with_nothing_written_is_an_error_and_the_rows_lose_their_buttons(
        refusing, downloads):
    from fakes import updates_window

    from openexpress.gui.updates_page import _install_task

    storage, _fake = refusing
    by = _offered(storage)
    win, s = updates_window(storage, list(by.values()))
    errors = []
    win.error = lambda heading, body: errors.append((heading, body))
    work, _done, failed = _install_task(win, s, [by["006-D0101-00"]])
    with pytest.raises(updates.UpdateError) as refused:
        work()
    assert failed(refused.value) is True
    assert errors == [("Update Not Installed", REFUSED)]
    assert _buttons_on(_model_rows(win)) == [False, False, False]
