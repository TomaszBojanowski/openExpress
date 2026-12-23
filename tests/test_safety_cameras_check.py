"""tools/safety_cameras_check.py, the read-only check of Garmin's safety cameras on a device,
without a device and without the network: what it says of the device's GarminDevice.xml, of the
safety camera folder by the ordinary listing and by a USB session, and of two answers of Garmin's
update server; what it never shows; and that it only reads. The device, its files, the answers
and their field names are made up."""

import contextlib
import datetime
import importlib.util
import sys
from pathlib import Path

import pytest
from fakes import RecordingSession, response, xml_with
from ptp_fake import FakeDevice

from openexpress.connect import GarminClient
from openexpress.device import ptp
from openexpress.device.storage import LocalStorage
from openexpress.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
TYPE = "Safety_Cameras_PROM_Provider_1"
UNIT = 1234567890  # conftest.DEVICE_XML
UPDATES, ASSIGNED = "products/updates", "Products/Associated"
EXPIRES = datetime.datetime(2027, 3, 1, tzinfo=datetime.UTC)

DECLARED = """<DataType><Name>Safety_Cameras_PROM_Provider_1</Name>
 <File><Location><Path>{folder}</Path><FileExtension>gpi</FileExtension>
   <CardPlace>made-up/card/place</CardPlace></Location>
  <TransferDirection>InputToUnit</TransferDirection></File></DataType>
<DataType><Name>PreProgrammedNamedMaps</Name>
 <File><Location><Path>Map</Path><FileExtension>img</FileExtension></Location>
  <TransferDirection>InputOutput</TransferDirection></File></DataType>"""

NO_SUBSCRIPTION = {"SafetyCameraSubscriptions": [], "Products": [], "Unlocks": []}
OFFERED = {"SafetyCameraSubscriptions": [{
    "Name": "Made-up Cameras Europe", "PartNumber": "010-D7000-00",
    "LicenseUrl": "https://files.example.org/license?token=LICENSETOKEN",
    "Regions": [
        {"ContentPartNumber": "006-D7001-00", "DataTypeNames": [TYPE], "IsReinstall": False,
         "RegionId": 12, "Size": 23456789, "Checksum": "made-up-sum",
         "Url": "https://files.example.org/west.gpi?token=FILETOKEN"},
        {"ContentPartNumber": "006-D7002-00", "DataTypeNames": [TYPE], "IsReinstall": True,
         "RegionId": 13, "Size": 3456789,
         "Url": "https://files.example.org/east.gpi?token=FILETOKEN"}]}],
    "Products": [], "Unlocks": []}
OWNED = {"SafetyCameraSubscriptions": [{
    "State": "Active", "ActivationDate": "2026-03-01T09:30:00.1234567Z",
    "ExpirationDate": f"/Date({int(EXPIRES.timestamp() * 1000)})/",
    "OwnerEmail": "person@example.org", "UnitId": UNIT, "SerialNumber": "3ZZ123456",
    "Product": {"Name": "Made-up Cameras Europe", "DurationInDays": 365, "IsTrial": False}}]}


@pytest.fixture
def check(monkeypatch):
    spec = importlib.util.spec_from_file_location("safety_cameras_check",
                                                  ROOT / "tools" / "safety_cameras_check.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "safety_cameras_check", module)  # as when it runs
    spec.loader.exec_module(module)
    return module


class Device(LocalStorage):
    """The made-up device: its folder is what the ordinary listing shows; `fake` answers a USB
    session of the program's own (None: none can be opened). Every file read is noted in
    `reads`; anything that would change the device fails the test."""

    def __init__(self, root, fake=None, blocked=False):
        super().__init__(root)
        self.usb = None
        self.fake, self.blocked, self.reads = fake, blocked, []

    def usb_blocked(self):
        return self.blocked

    def exclusive_ptp(self):
        if self.fake is None:
            return None

        @contextlib.contextmanager
        def opened():
            self.fake.reconnect()
            with ptp.Session(self.fake) as session:
                yield session

        return opened()

    def _read(self, real_path):
        self.reads.append(real_path)
        return super()._read(real_path)

    def _changed(self, *args, **kw):
        raise AssertionError("the check changed the device")

    _write = _write_file = _delete = _mkdir = _rmdir = _changed


def declaring(device_root, folder="Garmin/POI"):
    xml_with(device_root, DECLARED.format(folder=folder))
    return device_root


@pytest.fixture
def visible(device_root):
    """A device that keeps safety cameras in a folder the file manager shows: one camera file
    with both unlock files, and files that are none of them."""
    poi = declaring(device_root) / "GARMIN" / "POI"
    poi.mkdir()
    (poi / "006-D7001-00.gpi").write_bytes(b"c" * 2048)
    (poi / "006-D7001-00.unl").write_text("MADE-UP-UNLOCK-CODE")
    (poi / "006-D7001-00.gma").write_bytes(b"made-up unlock file")
    (poi / "notes.txt").write_text("not a camera file")
    (poi / "Old").mkdir()
    (device_root / "Map").mkdir()
    (device_root / "Map" / ".express").write_text("made-up mark")
    return Device(device_root)


@pytest.fixture
def hiding(device_root):
    """A device that keeps safety cameras in a folder only a USB session shows."""
    fake = FakeDevice()
    fake.add("GARMIN/GarminDevice.xml", b"<Device/>")
    for folder in (".System", ".System/POI"):
        fake.add(folder, hidden=True)
    fake.add(".System/POI/006-D7001-00.gpi", b"c" * 4096, hidden=True)
    fake.add(".System/POI/006-D7001-00.unl", b"MADE-UP-UNLOCK-CODE", hidden=True)
    return Device(declaring(device_root, ".System/POI"), fake)


def client(updates=NO_SUBSCRIPTION, assigned=NO_SUBSCRIPTION):
    """A client whose two questions are answered with these (a response, or its body)."""
    def answer(said):
        return said if hasattr(said, "status_code") else response(body=said)

    http = RecordingSession(**{UPDATES: answer(updates), ASSIGNED: answer(assigned)})
    return GarminClient(Settings(), session=http)


def text_of(check, storage, asked=None) -> str:
    return "\n".join(check.report(storage, asked))


def section(text: str, title: str) -> str:
    """The lines from the one that starts with `title` to the next empty line."""
    return text[text.index("\n" + title):].split("\n\n")[0].strip("\n")


# --- GarminDevice.xml --------------------------------------------------------------------------


def test_the_place_of_safety_cameras_is_said_with_other_elements_by_name_only(check, visible):
    text = text_of(check, visible)
    assert section(text, "GarminDevice.xml") == "\n".join([
        "GarminDevice.xml",
        f"{TYPE}: declared, 1 place(s)",
        "  folder Garmin/POI, extension gpi, direction InputToUnit",
        "    other elements, names only: CardPlace",
        "Map data types:",
        "  PreProgrammedNamedMaps: folder Map, extension img, direction InputOutput"])
    assert "made-up/card/place" not in text


def test_a_device_without_the_safety_camera_type_says_so_and_lists_no_folder(check, device_root):
    text = text_of(check, Device(device_root))
    assert f"{TYPE}: not declared" in text
    assert "Map data types: none declared" in text
    assert "\nFolder " not in text


# --- the folder --------------------------------------------------------------------------------


def test_a_folder_the_file_manager_shows_lists_camera_and_unlock_files_only(check, visible):
    lines = section(text_of(check, visible), "Folder Garmin/POI").splitlines()
    assert lines[:3] == ["Folder Garmin/POI", "  ordinary listing: read",
                         "  USB session: not read: no USB session of its own here"]
    assert [line.split()[:3] for line in lines[3:6]] == [
        ["006-D7001-00.gma", "19", "B"], ["006-D7001-00.gpi", "2048", "B"],
        ["006-D7001-00.unl", "19", "B"]]
    assert lines[6] == "  3 file(s) listed; 1 other file(s) and 1 folder(s) not listed"


def test_a_folder_the_device_hides_is_listed_by_the_usb_session(check, hiding):
    assert section(text_of(check, hiding), "Folder .System/POI") == "\n".join([
        "Folder .System/POI",
        "  ordinary listing: does not show it",
        "  USB session: read",
        "  006-D7001-00.gpi  4096 B  no date  (only the USB session shows it)",
        "  006-D7001-00.unl  19 B  no date  (only the USB session shows it)",
        "  2 file(s) listed; 0 other file(s) and 0 folder(s) not listed"])


def test_a_flatpak_without_usb_says_why_the_session_read_nothing(check, device_root):
    storage = Device(declaring(device_root, ".System/POI"), blocked=True)
    assert ("  USB session: not read: this Flatpak has no access to USB devices (it needs "
            "Flatpak 1.16)") in text_of(check, storage)


def test_the_mark_of_garmin_express_in_a_map_folder_is_said(check, visible):
    lines = section(text_of(check, visible), "The mark of Garmin Express").splitlines()
    assert lines[1].startswith("  Map: .express  12 B  ")
    (visible.root / "Map" / ".express").unlink()
    assert section(text_of(check, visible), "The mark of Garmin Express").splitlines()[1] == (
        "  Map: no .express")


# --- Garmin's server ---------------------------------------------------------------------------


def test_a_subscription_is_said_with_its_state_dates_regions_parts_and_sizes(check, visible):
    text = text_of(check, visible, client(OFFERED, OWNED))
    offered = section(text, "Garmin's server, the list of updates")
    assert "  GET Rce/ProtobufApi/Units/<unit ID>/products/updates/en-US" in offered
    assert "  SafetyCameraSubscriptions: 1 item(s)" in offered
    assert "      PartNumber: 010-D7000-00" in offered
    assert "      Regions: 2 item(s)" in offered
    for line in ("ContentPartNumber: 006-D7001-00", "Size: 23456789 B", "RegionId: 12",
                 "IsReinstall: no", "ContentPartNumber: 006-D7002-00", "Size: 3456789 B",
                 "IsReinstall: yes", f"1. {TYPE}"):
        assert f"          {line}" in offered
    owned = section(text, "Garmin's server, the content assigned to the device")
    for line in ("State: Active", "ActivationDate: 2026-03-01 09:30:00",
                 "ExpirationDate: 2027-03-01 00:00 UTC"):
        assert f"      {line}" in owned
    assert "        DurationInDays: 365" in owned
    assert "        IsTrial: no" in owned


def test_a_device_without_a_subscription_shows_the_empty_lists(check, visible):
    lines = section(text_of(check, visible, client()),
                    "Garmin's server, the list of updates").splitlines()
    assert lines[2].startswith("  HTTP 200, ")
    assert lines[3:] == ["  SafetyCameraSubscriptions: 0 item(s)", "  Products: 0 item(s)",
                         "  Unlocks: 0 item(s)"]


def test_an_error_of_the_server_is_said_by_its_code_without_its_body(check, visible):
    failed = response(500, b"made-up error page")
    text = text_of(check, visible, client(updates=failed))
    assert section(text, "Garmin's server, the list of updates").splitlines()[2:] == [
        "  HTTP 500, 18 B"]
    assert "made-up error page" not in text
    assert "  SafetyCameraSubscriptions: 0 item(s)" in section(
        text, "Garmin's server, the content assigned to the device")


def test_a_field_the_check_does_not_know_is_named_without_its_value(check, visible):
    text = text_of(check, visible, client(OFFERED))
    assert "          Checksum: (not shown)" in text
    assert "made-up-sum" not in text


def test_the_text_names_no_unit_serial_email_or_address(check, visible):
    text = text_of(check, visible, client(OFFERED, OWNED))
    for private in (str(UNIT), f"{UNIT:x}", "3ZZ123456", "person@example.org", "example.org",
                    "TOKEN", "MADE-UP-UNLOCK-CODE"):
        assert private not in text
    for line in ("LicenseUrl: (an address, not shown)", "Url: (an address, not shown)",
                 "OwnerEmail: (not shown)", "UnitId: (not shown)", "SerialNumber: (not shown)"):
        assert line in text
    assert check.mask(f"unit {UNIT}, USB 0000{UNIT:08x}, person@example.org, 6553600 B") == (
        "unit <masked>, USB <masked>, <email>, 6553600 B")


# --- it only reads -----------------------------------------------------------------------------


def test_the_check_only_reads_and_asks_only_its_two_questions(check, hiding):
    asked = client(OFFERED, OWNED)
    before = sorted((str(p), p.read_bytes() if p.is_file() else None)
                    for p in hiding.root.rglob("*"))
    objects = dict(hiding.fake.objects)
    text_of(check, hiding, asked)
    assert sorted((str(p), p.read_bytes() if p.is_file() else None)
                  for p in hiding.root.rglob("*")) == before
    assert hiding.fake.objects == objects
    assert hiding.reads == ["GARMIN/GarminDevice.xml"]  # no camera or unlock file is opened
    assert set(hiding.fake.operations) <= {
        ptp.OPEN_SESSION, ptp.CLOSE_SESSION, ptp.GET_DEVICE_INFO, ptp.GET_STORAGE_IDS,
        ptp.GET_OBJECT_HANDLES, ptp.GET_OBJECT_INFO, ptp.GARMIN_GET_OBJECT_IDS}
    assert [(sent["method"], sent["url"]) for sent in asked.http.sent] == [
        ("GET", f"https://omt.garmin.com/Rce/ProtobufApi/Units/{UNIT}/products/updates/en-US"),
        ("GET", f"https://omt.garmin.com/Rce/ProtobufApi/Units/{UNIT}/Products/Associated/en-US")]


def test_without_live_or_a_folder_nothing_is_opened_or_asked(check, monkeypatch, capsys):
    from openexpress import service

    def opened(*args, **kw):
        raise AssertionError("a device was opened without --live")

    monkeypatch.setattr(service, "open_device_or_drive", opened)
    for argv in ([], ["--live", "--path", "x"]):
        with pytest.raises(SystemExit) as stopped:
            check.main(argv)
        assert stopped.value.code == 2
    assert "give --live or --path FOLDER" in capsys.readouterr().err


def test_a_folder_given_is_read_without_asking_the_server(check, visible, capsys):
    assert check.main(["--path", str(visible.root)]) == 0
    said = capsys.readouterr().out
    assert "Garmin's server: not asked" in said
    assert said.rstrip().endswith(check.NOTHING_DONE)
