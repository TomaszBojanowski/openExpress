"""Garmin's safety cameras as the user comes to them: `openexpress safety-cameras` on a made-up
navigator in a folder (Navigator), with a made-up server of Garmin's (CameraServer). Every name,
part number, size, address and file is made up."""

import hashlib
import posixpath

import pytest
import requests
from fakes import DEVICE_UNIT, RecordingSession, response, xml_with

from openexpress import safety_cameras as sc
from openexpress.cli import main
from openexpress.device.storage import DeviceError, LocalStorage
from openexpress.device.xmldevice import parse
from openexpress.download import DownloadError

CAMERAS = """  <DataType><Name>Safety_Cameras_PROM_Provider_1</Name>
   <File><Location><Path>POI</Path><FileExtension>gpi</FileExtension></Location>
    <TransferDirection>InputToUnit</TransferDirection></File>
  </DataType>
"""
SUBSCRIPTION = "010-D9000-00"
ADDRESS = "https://example.org/cameras/{part}?token=made-up-token"
LICENSE = "https://example.org/license"


def region(number: int, data: bytes, reinstall: bool = False,
           datatype: str = "Safety_Cameras_PROM_Provider_1") -> dict:
    """A region as Garmin's list of updates gives it, and `data`, what its file holds."""
    part = f"006-D9{number:03}-00"
    return {"$id": str(number + 2), "ContentPartNumber": part, "DeviceNodes": [datatype],
            "SizeInBytes": len(data), "TokenizedDownloadUrl": ADDRESS.format(part=part),
            "IsReinstall": reinstall, "RegionId": number, "data": data}


class CameraServer(RecordingSession):
    """Garmin's server of safety cameras, made up, as the HTTP session of GarminClient: one
    subscription with `regions` (as region makes them). `files`: what is there to download, by
    part number (an exception: it is raised); `asked`: what was asked, in order ("list",
    "get PART")."""

    def __init__(self, *regions):
        super().__init__()
        self.files = {r["ContentPartNumber"]: r["data"] for r in regions}
        listed = [{name: value for name, value in r.items() if name != "data"} for r in regions]
        self.subscriptions = [{"$id": "2", "RegionsUpdateDetails": listed,
                               "PartNumber": SUBSCRIPTION, "EulaUrl": LICENSE,
                               "Name": "Made-up Cameras"}] if regions else []
        self.asked = []
        self.handlers["/products/updates/"] = self._list
        self.handlers["https://example.org/cameras/"] = self._file

    def _list(self, method, kw):
        self.asked.append("list")
        return response(body={"$id": "1", "SafetyCameraUpdateDetails": self.subscriptions,
                              "DownloadableContents": [], "PremiumUnlockDetails": []})

    def _file(self, method, kw):
        part = self.sent[-1]["url"].split("?")[0].rsplit("/", 1)[-1]
        self.asked.append(f"get {part}")
        if isinstance(self.files[part], Exception):
            raise self.files[part]
        answer = response(body=self.files[part])
        assert answer.content == self.files[part]  # read: now it is given in pieces too
        return answer


class Navigator(LocalStorage):
    """The made-up device. `breaks`: what fails next as a connection that breaks, once each
    ("read NAME", "write NAME"); `cut`: the names of the files read a byte short."""

    def __init__(self, root):
        super().__init__(root)
        self.breaks, self.cut = set(), set()

    def _broken(self, action: str, real_path: str) -> None:
        what = f"{action} {posixpath.basename(real_path)}"
        if what in self.breaks:
            self.breaks.discard(what)
            raise DeviceError("the made-up connection broke")

    def _read(self, real_path):
        self._broken("read", real_path)
        data = super()._read(real_path)
        return data[:-1] if posixpath.basename(real_path) in self.cut else data

    def _replace(self, real_path, chunks, progress=None, total=0):
        self._broken("write", real_path)
        super()._replace(real_path, chunks, progress, total)


@pytest.fixture
def navigator(monkeypatch, xdg, device_root):
    """navigator(server): the command line opens a made-up device that takes safety cameras in
    its folder POI (navigator.device, a Navigator), and asks `server`. Gives the folder POI."""
    from openexpress import cli, connect

    xml_with(device_root, CAMERAS)
    device, found = Navigator(device_root), cli.open_storage
    monkeypatch.setattr(cli, "open_storage", lambda args: found(args) if args.path else device)

    def serve(server):
        monkeypatch.setattr(connect, "user_agent_session", lambda: server)
        return device_root / "POI"

    serve.device = device
    return serve


def _regions(device, server) -> list:
    """The regions `server` lists, on `device`."""
    from openexpress.connect import GarminClient
    from openexpress.settings import Settings

    answer = GarminClient(Settings(), session=server).safety_camera_updates(DEVICE_UNIT)
    return sc.listed(device, parse(device.read("GARMIN/GarminDevice.xml")),
                     sc.subscriptions(answer))


def _files(folder) -> dict:
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


# --- the list -----------------------------------------------------------------------------------


def test_the_list_names_each_region_with_its_state(navigator, capsys):
    folder = navigator(CameraServer(
        region(1, b"new north " * 120), region(2, b"same south"),
        region(3, b"flagged", reinstall=True), region(4, b"other", datatype="Made_Up_Type")))
    folder.mkdir()
    (folder / "006-D9001-00.gpi").write_bytes(b"old north")
    (folder / "006-D9002-00.gpi").write_bytes(b"same south")
    assert main(["safety-cameras"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Safety cameras for Test watch:",
        "Made-up Cameras (010-D9000-00)",
        "  region   1  006-D9001-00     1.2 kB  update available",
        "  region   2  006-D9002-00       10 B  up to date",
        "  region   3  006-D9003-00        7 B  marked to reinstall; left out",
        "  region   4  006-D9004-00        5 B  not for this device",
        "Folder on the device: POI",
        "1 region to update, 1.2 kB.",
        f"License (EULA): {LICENSE}",
    ]


def test_the_list_in_polish(navigator, capsys):
    navigator(CameraServer(region(1, b"north"), region(2, b"south"),
                           region(3, b"flagged", reinstall=True)))
    assert main(["--lang", "pl", "safety-cameras"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "Fotoradary dla Test watch:"
    assert out[2].endswith("dostępna aktualizacja")
    assert out[4].endswith("oznaczony do ponownej instalacji; pomijany")
    assert out[-2] == "2 regiony do aktualizacji, 10 B."


def test_the_list_is_one_request_by_the_unit_id_without_an_account(navigator, capsys):
    server = CameraServer(region(1, b"north"))
    navigator(server)
    assert main(["safety-cameras"]) == 0
    (sent,) = server.sent
    assert (sent["method"], sent["url"]) == (
        "GET", f"https://omt.garmin.com/Rce/ProtobufApi/Units/{DEVICE_UNIT}/products/updates/en-US")
    assert "Authorization" not in sent["headers"]


def test_a_device_that_takes_no_safety_cameras_is_not_asked_about(monkeypatch, xdg, device_root,
                                                                   capsys):
    from openexpress import cli, connect

    server = CameraServer(region(1, b"north"))
    monkeypatch.setattr(cli, "open_storage", lambda args: LocalStorage(device_root))
    monkeypatch.setattr(connect, "user_agent_session", lambda: server)
    assert main(["safety-cameras"]) == 0
    assert capsys.readouterr().out == "This device takes no safety cameras from Garmin.\n"
    assert server.sent == []


def test_a_device_without_a_subscription_is_told_so(navigator, capsys):
    navigator(CameraServer())
    assert main(["safety-cameras"]) == 0
    assert capsys.readouterr().out == (
        "Garmin's server lists no safety camera subscription for this device.\n")


def test_neither_the_output_nor_the_log_names_the_device_or_a_download_address(
        navigator, capsys, log_file):
    navigator(CameraServer(region(1, b"north")))
    assert main(["safety-cameras"]) == 0
    said = capsys.readouterr()
    for text in (said.out, said.err, log_file.read_text()):
        assert str(DEVICE_UNIT) not in text
        assert "made-up-token" not in text and "example.org/cameras" not in text


def test_a_region_that_does_not_read_as_one_refuses_the_whole_answer(navigator, capsys):
    odd = region(1, b"north") | {"ContentPartNumber": "../006-D9001-00"}
    navigator(CameraServer(odd))
    assert main(["safety-cameras"]) == 1
    assert capsys.readouterr().err.strip() == (
        "Server error: Safety camera check: Garmin's server gave an answer openExpress does not "
        "understand; try again later")


# --- the download -------------------------------------------------------------------------------


def test_the_file_of_each_region_is_downloaded_once_into_the_run(navigator):
    server = CameraServer(region(1, b"north " * 50), region(2, b"south"))
    navigator(server)
    run = sc.Run.begin(DEVICE_UNIT)
    sc.fetch(server, _regions(navigator.device, server), run)
    assert _files(run.new) == {"006-D9001-00.gpi": b"north " * 50, "006-D9002-00.gpi": b"south"}
    assert server.asked == ["list", "get 006-D9001-00", "get 006-D9002-00"]


def test_a_download_of_another_size_stops_the_rest_and_names_only_the_host(navigator):
    server = CameraServer(region(1, b"north"), region(2, b"south"))
    server.files["006-D9001-00"] = b"cut"
    navigator(server)
    run = sc.Run.begin(DEVICE_UNIT)
    with pytest.raises(DownloadError) as stopped:
        sc.fetch(server, _regions(navigator.device, server), run)
    assert str(stopped.value) == ("Could not download the file:\n"
                                  "  example.org: size 3 instead of 5")
    assert _files(run.new) == {} and server.asked == ["list", "get 006-D9001-00"]


def test_a_download_cut_by_the_network_names_only_the_host(navigator):
    server = CameraServer(region(1, b"north"))
    server.files["006-D9001-00"] = requests.ConnectionError(
        f"{ADDRESS.format(part='006-D9001-00')} is out of reach")
    navigator(server)
    with pytest.raises(DownloadError) as stopped:
        sc.fetch(server, _regions(navigator.device, server), sc.Run.begin(DEVICE_UNIT))
    assert str(stopped.value) == "Could not download the file:\n  example.org: no connection"


# --- the copy of the device's folder ------------------------------------------------------------

OLD = {"006-D9001-00.gpi": b"old north", "006-D9001-00.unl": b"old code of the north",
       "Other.gpi": b"points of the user's own"}


def _put(folder, files: dict):
    folder.mkdir(exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return folder


def _mode(path) -> int:
    return path.stat().st_mode & 0o777


def test_the_copy_holds_every_file_of_the_folder_with_its_size_and_checksum(navigator):
    folder = _put(navigator(CameraServer()), OLD)
    (folder / "Inside").mkdir()
    run = sc.Run.begin(DEVICE_UNIT)
    assert sc.copy_folder(navigator.device, "POI", run) == (3, sum(map(len, OLD.values())))
    assert _files(run.copy) == OLD
    copied = run.copied()
    assert copied["folder"] == "POI" and copied["files"] == {
        name: {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        for name, data in OLD.items()}


def test_the_copy_is_open_to_this_user_only(navigator):
    _put(navigator(CameraServer()), OLD)
    run = sc.Run.begin(DEVICE_UNIT)
    sc.copy_folder(navigator.device, "POI", run)
    assert {_mode(path) for path in (run.where.parent, run.where, run.copy)} == {0o700}
    assert {_mode(path) for path in (*run.copy.iterdir(), run.where / sc.COPY_LIST)} == {0o600}


def test_a_folder_that_is_not_on_the_device_is_a_whole_copy_of_no_file(navigator):
    navigator(CameraServer())
    run = sc.Run.begin(DEVICE_UNIT)
    assert sc.copy_folder(navigator.device, "POI", run) == (0, 0)
    assert run.copied()["files"] == {}


@pytest.mark.parametrize("how", ["breaks", "cut"])
def test_a_copy_that_does_not_read_a_file_whole_is_not_a_copy(navigator, how):
    """The connection breaks, or the file reads shorter than the device lists it."""
    _put(navigator(CameraServer()), OLD)
    if how == "breaks":
        navigator.device.breaks.add("read 006-D9001-00.unl")
    else:
        navigator.device.cut.add("006-D9001-00.unl")
    run = sc.Run.begin(DEVICE_UNIT)
    with pytest.raises(sc.SafetyCameraError) as stopped:
        sc.copy_folder(navigator.device, "POI", run)
    reason = ("the made-up connection broke" if how == "breaks"
              else "one of its files could not be read whole")
    assert str(stopped.value) == (f"The folder POI could not be copied to this computer "
                                  f"({reason}). Nothing was activated or written.")
    assert run.copied() is None and sc.Run.latest(DEVICE_UNIT) is None


# --- putting the copied files back --------------------------------------------------------------

NEW = {"006-D9001-00.gpi": b"new north, longer", "006-D9001-00.unl": b"new code of the north",
       "006-D9001-00.gma": b"new unlock file"}


@pytest.fixture
def updated(navigator, clock):
    """The device after an update of region 1 wrote NEW over OLD in its folder; the copy made
    before it is on this computer. Gives the folder and the server, which nothing asks from
    then on."""
    server = CameraServer(region(1, NEW["006-D9001-00.gpi"]))
    folder = _put(navigator(server), OLD)
    run = sc.Run.begin(DEVICE_UNIT)
    sc.copy_folder(navigator.device, "POI", run)
    run.note(_regions(navigator.device, server)[0], "activated")
    _put(folder, NEW)
    server.sent.clear()
    return folder, server


def test_restore_without_apply_lists_what_differs_and_changes_nothing(updated, capsys):
    folder, _server = updated
    assert main(["safety-cameras", "restore"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Restoring from the copy of 2026-10-21 12:00: 3 files",
        "  + POI/006-D9001-00.gpi",
        "  + POI/006-D9001-00.unl",
        "  - POI/006-D9001-00.gma",
        "Dry run: nothing was changed. Add --apply.",
    ]
    assert _files(folder) == OLD | NEW


def test_restore_puts_back_the_old_file_with_its_old_unlocks_without_the_server(updated, capsys):
    folder, server = updated
    assert main(["safety-cameras", "restore", "--apply"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "The files are as they were before the update.")
    assert _files(folder) == OLD and server.sent == []


def test_restore_done_again_finds_nothing_to_do(updated, capsys):
    folder, _server = updated
    assert main(["safety-cameras", "restore", "--apply"]) == 0
    capsys.readouterr()
    assert main(["safety-cameras", "restore", "--apply"]) == 0
    assert capsys.readouterr().out == ("The safety camera files on the device are as in the copy "
                                       "of 2026-10-21 12:00: nothing to restore.\n")
    assert _files(folder) == OLD


def test_restore_cut_by_the_connection_goes_on_where_it_stopped(updated, navigator, capsys):
    folder, _server = updated
    navigator.device.breaks.add("write 006-D9001-00.unl")
    assert main(["safety-cameras", "restore", "--apply"]) == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "Error: Not every file could be put back (the made-up connection broke). Run the "
        "command again: it goes on where it stopped.")
    assert main(["safety-cameras", "restore", "--apply"]) == 0
    assert capsys.readouterr().out.splitlines()[:3] == [
        "Restoring from the copy of 2026-10-21 12:00: 2 files",
        "  + POI/006-D9001-00.unl",
        "  - POI/006-D9001-00.gma",
    ]
    assert _files(folder) == OLD


def test_restore_leaves_a_file_that_is_of_no_region_as_it_is_now(updated):
    folder, _server = updated
    (folder / "Other.gpi").write_bytes(b"changed by the user since")
    (folder / "Added.gpi").write_bytes(b"added by the user since")
    assert main(["safety-cameras", "restore", "--apply"]) == 0
    assert _files(folder) == OLD | {"Other.gpi": b"changed by the user since",
                                    "Added.gpi": b"added by the user since"}


def test_restore_without_a_copy_on_this_computer_is_refused(navigator, capsys):
    navigator(CameraServer())
    assert main(["safety-cameras", "restore", "--apply"]) == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "Error: This computer has no copy of the device's safety camera files: openExpress has "
        "not updated them.")


def test_a_folder_given_with_path_is_never_written_to(updated, device_root, capsys):
    folder, _server = updated
    assert main(["--path", str(device_root), "safety-cameras", "restore", "--apply"]) == 1
    assert capsys.readouterr().err.strip() == (
        "Error: With --path, safety cameras are only listed; update or restore them on the "
        "connected device.")
    assert _files(folder) == OLD | NEW
