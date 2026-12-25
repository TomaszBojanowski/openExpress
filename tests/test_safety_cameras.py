"""Garmin's safety cameras as the user comes to them: `openexpress safety-cameras` on a made-up
navigator in a folder (Navigator), with a made-up server of Garmin's (CameraServer). Every name,
part number, size, address and file is made up."""

import base64
import hashlib
import posixpath
from datetime import UTC, datetime, timedelta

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


def unlock_of(number: int) -> dict:
    """What Garmin's server answers the activation of a region: both kinds of unlock."""
    return {"$id": "1", "Gma": base64.b64encode(b"unlock file of region %d" % number).decode(),
            "Unlock": f"code of region {number}"}


def written(number: int, data: bytes) -> dict:
    """The files of a region after its update: `data` and what unlock_of answers."""
    part = f"006-D9{number:03}-00"
    return {f"{part}.gpi": data, f"{part}.unl": b"code of region %d" % number,
            f"{part}.gma": b"unlock file of region %d" % number}


class CameraServer(RecordingSession):
    """Garmin's server of safety cameras, made up, as the HTTP session of GarminClient: one
    subscription with `regions` (as region makes them). `files`: what is there to download, by
    part number (an exception: it is raised); `activations`: what the activation of a region
    answers, by its number (an HTTP status, an exception or the fields of an answer; by default
    a code and an unlock file that name the region); `before_activation`: called before each is
    answered; `asked`: what was asked, in order ("list", "get PART", "activate NUMBER")."""

    def __init__(self, *regions):
        super().__init__()
        self.files = {r["ContentPartNumber"]: r["data"] for r in regions}
        listed = [{name: value for name, value in r.items() if name != "data"} for r in regions]
        self.subscriptions = [{"$id": "2", "RegionsUpdateDetails": listed,
                               "PartNumber": SUBSCRIPTION, "EulaUrl": LICENSE,
                               "Name": "Made-up Cameras"}] if regions else []
        self.asked, self.activations, self.before_activation = [], {}, lambda: None
        self.handlers["/activate/"] = self._activate
        self.handlers["/products/updates/"] = self._list
        self.handlers["https://example.org/cameras/"] = self._file

    def _list(self, method, kw):
        self.asked.append("list")
        return response(body={"$id": "1", "SafetyCameraUpdateDetails": self.subscriptions,
                              "DownloadableContents": [], "PremiumUnlockDetails": []})

    def _activate(self, method, kw):
        number = kw["json"]["regionId"]
        self.asked.append(f"activate {number}")
        self.before_activation()
        answer = self.activations.get(number, unlock_of(number))
        if isinstance(answer, Exception):
            raise answer
        return response(answer, b"") if isinstance(answer, int) else response(body=answer)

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
    ("read NAME", "write NAME"); `cut`: the names of the files read a byte short; `free`: its
    free space, when a test sets it."""

    def __init__(self, root):
        super().__init__(root)
        self.breaks, self.cut, self.free = set(), set(), None

    def free_space(self):
        return super().free_space() if self.free is None else self.free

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


def _put(folder, files: dict):
    folder.mkdir(exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return folder


# --- the list -----------------------------------------------------------------------------------


def test_the_list_names_each_region_with_its_state(navigator, capsys):
    folder = navigator(CameraServer(
        region(1, b"new north " * 120), region(2, b"same south"),
        region(3, b"flagged", reinstall=True), region(4, b"other", datatype="Made_Up_Type")))
    folder.mkdir()
    _put(folder, {"006-D9001-00.gpi": b"old north", "006-D9002-00.gpi": b"same south",
                  "006-D9002-00.unl": b"code", "006-D9002-00.gma": b"unlock file"})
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


@pytest.mark.parametrize("missing", ["unl", "gma"])
def test_a_region_of_garmin_s_size_without_one_of_its_unlock_files_is_not_up_to_date(
        navigator, capsys, missing):
    folder = navigator(CameraServer(region(2, b"same south")))
    _put(folder, {"006-D9002-00.gpi": b"same south", "006-D9002-00.unl": b"code",
                  "006-D9002-00.gma": b"unlock file"})
    (folder / f"006-D9002-00.{missing}").unlink()
    assert main(["safety-cameras"]) == 0
    assert capsys.readouterr().out.splitlines()[2].endswith("update available")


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


def _mode(path) -> int:
    return path.stat().st_mode & 0o777


def test_the_copy_holds_every_file_of_the_folder_with_its_size_and_checksum(navigator):
    folder = _put(navigator(CameraServer()), OLD)
    (folder / "Inside").mkdir()
    run = sc.Run.begin(DEVICE_UNIT)
    sc.copy_folder(navigator.device, "POI", run)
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
    sc.copy_folder(navigator.device, "POI", run)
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
    assert run.copied() is None and sc.Run.all(DEVICE_UNIT) == []


# --- putting the copied files back --------------------------------------------------------------

NEW = written(1, b"new north, longer")


@pytest.fixture
def updated(navigator, clock, capsys):
    """The device after an update of region 1 wrote NEW over OLD in its folder; the copy made
    before it is on this computer. Gives the folder and the server, which nothing asks from
    then on."""
    server = CameraServer(region(1, NEW["006-D9001-00.gpi"]))
    folder = _put(navigator(server), OLD)
    assert main(["safety-cameras", "update", "--apply", "--accept-license"]) == 0
    assert _files(folder) == OLD | NEW
    capsys.readouterr()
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


def test_restore_leaves_a_file_that_is_of_no_region_as_it_is_now(updated, capsys):
    """One the copy has, changed since, is not looked at; one the copy has not is named."""
    folder, _server = updated
    (folder / "Other.gpi").write_bytes(b"changed by the user since")
    (folder / "Added.gpi").write_bytes(b"added by the user since")
    assert main(["safety-cameras", "restore", "--apply"]) == 0
    assert capsys.readouterr().out.splitlines()[4:6] == [
        "Neither in the copy nor written by the update, left as it is: 1 file",
        "  POI/Added.gpi"]
    assert _files(folder) == OLD | {"Other.gpi": b"changed by the user since",
                                    "Added.gpi": b"added by the user since"}


def test_restore_removes_only_a_file_the_update_wrote(navigator, clock, capsys):
    """The update wrote no unlock file of the region; one that came from elsewhere since, under
    the region's name, stays and is named."""
    server = CameraServer(region(1, b"new north, longer"))
    server.activations[1] = {"Unlock": "the code alone", "Gma": None}
    folder = _put(navigator(server), OLD)
    assert main(["safety-cameras", "update", "--apply", "--accept-license"]) == 0
    (folder / "006-D9001-00.gma").write_bytes(b"written by another program since")
    capsys.readouterr()
    assert main(["safety-cameras", "restore", "--apply"]) == 0
    assert capsys.readouterr().out.splitlines()[:5] == [
        "Restoring from the copy of 2026-10-21 12:00: 2 files",
        "  + POI/006-D9001-00.gpi",
        "  + POI/006-D9001-00.unl",
        "Neither in the copy nor written by the update, left as it is: 1 file",
        "  POI/006-D9001-00.gma"]
    assert _files(folder) == OLD | {"006-D9001-00.gma": b"written by another program since"}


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


# --- an update: what it would do ----------------------------------------------------------------

NORTH, SOUTH, WEST = b"new north, longer", b"south", b"new west!!"
BEFORE = {
    "006-D9001-00.gpi": b"old north", "006-D9001-00.unl": b"old code 1",
    "006-D9001-00.gma": b"old unlock file 1",
    "006-D9002-00.gpi": b"old south!", "006-D9002-00.unl": b"old code 2",
    "006-D9002-00.gma": b"old unlock file 2",
    "Other.gpi": b"points of the user's own",
}
NOTICE = [
    "This is an experimental feature.",
    ("It has been tried on one car navigator model so far. openExpress first copies the device's "
     "POI folder to this computer, and `openexpress safety-cameras restore` writes those files "
     "back. An activation stays on Garmin's server."),
]
MORE = ("{} more regions have an update. Check on the device that the updated region works. "
        "Then update the rest: openexpress safety-cameras update --all")
UNPLUG = "Unplug the device and check that its safety cameras work."


@pytest.fixture
def cameras(navigator, clock):
    """A device with the files BEFORE in its folder and a server with an update of three regions:
    1 (NORTH) and 2 (SOUTH, the smallest), which the device has, and 3 (WEST), which it has not.
    Gives the folder and the server."""
    server = CameraServer(region(1, NORTH), region(2, SOUTH), region(3, WEST))
    return _put(navigator(server), BEFORE), server


def _update(*options) -> int:
    return main(["safety-cameras", "update", *options])


def _apply(*options) -> int:
    """An update for real, the license accepted."""
    return _update(*options, "--apply", "--accept-license")


def _runs(xdg) -> list:
    return sorted((xdg / "data").rglob("safety-cameras/*"))


def test_update_without_apply_says_what_it_would_do_and_only_asks_for_the_list(cameras, xdg,
                                                                              capsys):
    folder, server = cameras
    assert _update() == 0
    assert capsys.readouterr().out.splitlines() == [
        *NOTICE,
        "Updating safety cameras: 1 region, download 5 B",
        "  + POI/006-D9002-00.gpi  5 B  (region 2)",
        MORE.format(2),
        f"License (EULA): {LICENSE}",
        ("Dry run: nothing was downloaded, activated or written. Add --apply, and "
         "--accept-license to accept the license above."),
    ]
    assert server.asked == ["list"] and _files(folder) == BEFORE and _runs(xdg) == []


def test_update_without_apply_in_polish(cameras, capsys):
    assert main(["--lang", "pl", "safety-cameras", "update"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "To funkcja eksperymentalna."
    assert out[1] == (
        "Dotąd sprawdzono ją na jednym modelu nawigacji samochodowej. openExpress najpierw kopiuje "
        "folder POI z urządzenia na ten komputer, a `openexpress safety-cameras restore` zapisuje "
        "te pliki z powrotem. Aktywacja zostaje na serwerze Garmina.")
    assert out[2] == "Aktualizacja fotoradarów: 1 region, pobieranie 5 B"
    assert out[3] == "  + POI/006-D9002-00.gpi  5 B  (region 2)"
    assert out[-1] == ("Tryb próbny: niczego nie pobrano, nie aktywowano ani nie zapisano. "
                       "Dodaj --apply oraz --accept-license, aby zaakceptować powyższą licencję.")


# --- an update: what it does --------------------------------------------------------------------


def test_the_first_update_on_a_device_takes_the_smallest_region_alone(cameras, capsys):
    folder, server = cameras
    assert _apply() == 0
    assert server.asked == ["list", "get 006-D9002-00", "activate 2"]
    assert _files(folder) == BEFORE | written(2, SOUTH)
    assert capsys.readouterr().out.splitlines()[-3:] == [
        "Region 2: updated.", UNPLUG, MORE.format(2)]


def test_all_is_refused_until_openexpress_has_updated_one_region_on_the_device(cameras, capsys):
    folder, server = cameras
    assert _apply("--all") == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "Error: openExpress has not updated safety cameras on this device yet, and the first "
        "time it updates one region only: leave out --all.")
    assert server.asked == ["list"] and _files(folder) == BEFORE


def test_all_updates_every_other_region_each_activated_once(cameras, capsys):
    folder, server = cameras
    assert _apply() == 0
    assert _apply("--all") == 0
    assert server.asked == [
        "list", "get 006-D9002-00", "activate 2",
        "list", "get 006-D9003-00", "get 006-D9001-00", "activate 3", "activate 1"]
    assert _files(folder) == BEFORE | written(1, NORTH) | written(2, SOUTH) | written(3, WEST)
    assert capsys.readouterr().out.splitlines()[-3:] == [
        "Region 3: updated.", "Region 1: updated.", UNPLUG]


def test_region_names_the_one_region_to_update(cameras):
    folder, server = cameras
    assert _apply("--region", "1") == 0
    assert server.asked == ["list", "get 006-D9001-00", "activate 1"]
    assert _files(folder) == BEFORE | written(1, NORTH)


def test_an_activation_names_the_subscription_the_region_and_the_moment_as_windows_does(
        cameras, clock):
    _folder, server = cameras
    moment = datetime.fromtimestamp(clock.current.timestamp(), UTC).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    assert _apply() == 0
    (sent,) = [r for r in server.sent if r["method"] == "POST"]
    assert sent["url"] == (f"https://omt.garmin.com/Rce/ProtobufApi/units/{DEVICE_UNIT}/"
                           f"safetycameras/{SUBSCRIPTION}/activate/en-US")
    assert sent["body"] == repr((None, {"regionId": 2, "downloadDateTimeUtc": moment}, None))
    assert "Authorization" not in sent["headers"]


def test_only_the_kind_of_unlock_the_answer_holds_is_written(cameras):
    """A code alone: the unlock file of the region stays the one the device had."""
    folder, server = cameras
    server.activations[2] = {"Unlock": "the code alone", "Gma": None}
    assert _apply() == 0
    assert _files(folder) == BEFORE | {"006-D9002-00.gpi": SOUTH,
                                       "006-D9002-00.unl": b"the code alone"}


def test_a_region_marked_to_reinstall_is_never_downloaded_or_activated(navigator, clock):
    server = CameraServer(region(1, NORTH), region(2, SOUTH, reinstall=True))
    folder = _put(navigator(server), BEFORE)
    assert _apply() == 0
    assert _apply("--all") == 0
    assert server.asked == ["list", "get 006-D9001-00", "activate 1", "list"]
    assert _files(folder) == BEFORE | written(1, NORTH)
    assert _apply("--region", "2") == 1


def test_no_region_is_activated_before_the_copy_of_the_folder_is_whole(cameras):
    folder, server = cameras
    copies = []
    server.before_activation = lambda: copies.append(_files(sc.Run.all(DEVICE_UNIT)[-1].copy))
    assert _apply() == 0
    assert copies == [BEFORE]


def test_a_copy_that_fails_activates_and_writes_nothing(cameras, navigator, xdg, capsys):
    folder, server = cameras
    navigator.device.breaks.add("read Other.gpi")
    assert _apply() == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "Error: The folder POI could not be copied to this computer (the made-up connection "
        "broke). Nothing was activated or written.")
    assert server.asked == ["list", "get 006-D9002-00"]
    assert _files(folder) == BEFORE and _runs(xdg) == []


def test_a_download_that_fails_copies_and_activates_nothing(cameras, xdg, capsys):
    folder, server = cameras
    server.files["006-D9002-00"] = b"cut"
    assert _apply() == 1
    assert "size 3 instead of 5" in capsys.readouterr().err
    assert server.asked == ["list", "get 006-D9002-00"]
    assert _files(folder) == BEFORE and _runs(xdg) == []


def test_apply_without_accept_license_shows_the_license_and_does_nothing(cameras, xdg, capsys):
    folder, server = cameras
    assert _update("--apply") == 1
    said = capsys.readouterr()
    assert said.out.splitlines()[-1] == f"License (EULA): {LICENSE}"
    assert said.err.splitlines()[-1] == (
        "Error: The license was not accepted, so nothing was downloaded, copied or activated. "
        "Read it at the address above, then add --accept-license.")
    assert server.asked == ["list"] and _files(folder) == BEFORE and _runs(xdg) == []


def test_a_subscription_without_a_license_is_updated_with_apply_alone(cameras):
    folder, server = cameras
    server.subscriptions[0]["EulaUrl"] = ""
    assert _update("--apply") == 0
    assert _files(folder) == BEFORE | written(2, SOUTH)


def test_a_device_without_room_for_the_regions_is_refused_before_the_copy(cameras, navigator,
                                                                         xdg, capsys):
    folder, server = cameras
    navigator.device.free = 1000
    assert _apply() == 1
    assert capsys.readouterr().err.splitlines()[-1].startswith(
        "Error: Not enough space on the device:")
    assert "activate 2" not in server.asked and _runs(xdg) == []


def test_a_folder_the_file_manager_does_not_show_is_never_written_to(navigator, clock, capsys):
    server = CameraServer(region(1, NORTH))
    folder = navigator(server)
    assert _apply() == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "Error: The device's POI folder is hidden from the file manager or not there yet: "
        "openExpress does not write safety cameras there.")
    assert server.asked == ["list"] and not folder.exists()


def test_a_folder_inside_a_folder_that_is_seen_is_made_for_the_first_region(
        navigator, device_root, clock):
    xml = device_root / "GARMIN" / "GarminDevice.xml"
    xml.write_text(xml.read_text().replace("<Path>POI</Path>", "<Path>Garmin/POI</Path>"))
    navigator(CameraServer(region(1, NORTH)))
    assert _apply() == 0
    assert _files(device_root / "GARMIN" / "POI") == written(1, NORTH)
    assert main(["safety-cameras", "restore", "--apply"]) == 0
    assert _files(device_root / "GARMIN" / "POI") == {}


# --- an activation that fails -------------------------------------------------------------------

NO_USE = ("Error: The activation of region 2 got no answer openExpress can use ({}), so it is "
          "not known whether Garmin's server counted it. Nothing of it was written to the "
          "device, and openExpress does not send it again on its own.")


def test_a_refused_activation_is_sent_once_and_writes_nothing(cameras, xdg, capsys):
    folder, server = cameras
    server.activations[2] = 403
    assert _apply() == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "Error: Garmin's server refused to activate region 2 (HTTP 403). Nothing of it was "
        "written to the device.")
    assert server.asked == ["list", "get 006-D9002-00", "activate 2"]
    assert _files(folder) == BEFORE and _runs(xdg) == []


@pytest.mark.parametrize("answer, reason", [
    (requests.ReadTimeout("made-up: no answer in time"), "no connection"),
    ({"Unlock": " ", "Gma": None}, "the answer holds no unlock"),
    ({"Unlock": "", "Gma": "not base64!"}, "the answer holds no unlock"),
], ids=["no-answer", "no-unlock", "unreadable-unlock"])
def test_an_activation_without_a_usable_answer_is_never_sent_again_on_its_own(
        cameras, capsys, answer, reason):
    folder, server = cameras
    server.activations[2] = answer
    assert _apply() == 1
    assert capsys.readouterr().err.splitlines()[-1] == NO_USE.format(reason)
    assert _files(folder) == BEFORE
    assert main(["safety-cameras"]) == 0
    assert capsys.readouterr().out.splitlines()[3] == (
        "  region   2  006-D9002-00        5 B  activation sent before, outcome not known; "
        "left out")
    assert _apply() == 0  # the next smallest
    assert server.asked.count("activate 2") == 1 and server.asked[-1] == "activate 3"


def test_an_activation_is_sent_again_only_when_the_user_asks_for_just_that(cameras, capsys):
    folder, server = cameras
    server.activations[2] = requests.ReadTimeout("made-up: no answer in time")
    assert _apply() == 1
    del server.activations[2]
    capsys.readouterr()
    assert _apply("--region", "2") == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "Error: The activation of region 2 was sent before and its outcome is not known: "
        "Garmin's server may have counted it. To send it again: openexpress safety-cameras "
        "update --activate-again 2")
    assert server.asked.count("activate 2") == 1
    assert _apply("--activate-again", "2") == 0
    assert server.asked.count("activate 2") == 2
    assert _files(folder) == BEFORE | written(2, SOUTH)


# --- a write that is cut ------------------------------------------------------------------------

NOT_WRITTEN = ("Error: Region 2 could not be written ({}). Its files on the device may be "
               "incomplete. Run the command again to write them without another activation, or "
               "put the previous files back: openexpress safety-cameras restore --apply")
CUTS = pytest.mark.parametrize("cut", [
    "write 006-D9002-00.gpi", "write 006-D9002-00.unl", "write 006-D9002-00.gma",
    "read 006-D9002-00.gma"])


@pytest.fixture
def cut_update(cameras, navigator, capsys):
    """cut_update(cut): an update of region 2 whose connection breaks at `cut`, after the
    activation: while a file is written or while it is read back. Gives what `cameras` does."""
    def run(cut):
        folder, server = cameras
        (folder / "006-D9002-00.gma").unlink()  # so that its first read is the one after the write
        navigator.device.breaks.add(cut)
        assert _apply() == 1
        assert capsys.readouterr().err.splitlines()[-1] == NOT_WRITTEN.format(
            "the made-up connection broke")
        return cameras

    return run


@CUTS
def test_an_update_cut_after_the_activation_is_finished_without_another_activation(
        cut_update, capsys, cut):
    folder, server = cut_update(cut)
    assert main(["safety-cameras"]) == 0
    assert capsys.readouterr().out.splitlines()[3].endswith("activated, waits to be written")
    assert _update() == 0
    assert capsys.readouterr().out.splitlines() == [
        ("Region 2 was activated before and its files wait on this computer: they are written "
         "without another activation."),
        "Dry run: nothing was changed. Add --apply.",
    ]
    assert _update("--apply") == 0
    assert capsys.readouterr().out.splitlines()[-2:] == ["Region 2: updated.", UNPLUG]
    assert server.asked == ["list", "get 006-D9002-00", "activate 2", "list", "list", "list"]
    assert _files(folder) == BEFORE | written(2, SOUTH)


@CUTS
def test_restore_after_a_cut_update_gives_the_folder_as_it_was(cut_update, cut):
    folder, _server = cut_update(cut)
    assert main(["safety-cameras", "restore", "--apply"]) == 0
    before = {name: data for name, data in BEFORE.items() if name != "006-D9002-00.gma"}
    assert _files(folder) == before


def test_a_region_read_back_with_other_bytes_is_not_taken_for_updated(cameras, navigator, capsys):
    folder, server = cameras
    (folder / "006-D9002-00.gma").unlink()  # so that the copy before reads none short
    navigator.device.cut.add("006-D9002-00.gma")
    assert _apply() == 1
    assert capsys.readouterr().err.splitlines()[-1].startswith("Error: Region 2 could not be")
    assert main(["safety-cameras"]) == 0
    assert capsys.readouterr().out.splitlines()[3].endswith("activated, waits to be written")


def test_a_cut_stops_the_regions_after_it(cameras, navigator):
    folder, server = cameras
    assert _apply() == 0
    navigator.device.breaks.add("write 006-D9003-00.unl")
    assert _apply("--all") == 1
    assert server.asked[-3:] == ["get 006-D9003-00", "get 006-D9001-00", "activate 3"]
    assert _files(folder) == BEFORE | written(2, SOUTH) | {"006-D9003-00.gpi": WEST}
    assert _files(sc.Run.all(DEVICE_UNIT)[-1].new) == written(3, WEST)


def test_a_cut_keeps_the_regions_updated_before_it(cameras, navigator, capsys):
    folder, server = cameras
    assert _apply() == 0
    navigator.device.breaks.add("write 006-D9001-00.gpi")
    assert _apply("--all") == 1
    assert capsys.readouterr().out.splitlines()[-1] == "Region 3: updated."
    assert _files(folder) == BEFORE | written(2, SOUTH) | written(3, WEST)


def test_the_new_unlock_stays_on_this_computer_only_until_the_region_is_read_back(cut_update):
    cut_update("write 006-D9002-00.gma")
    run = sc.Run.all(DEVICE_UNIT)[-1]
    assert _files(run.new) == written(2, SOUTH)
    assert {_mode(run.new / f"006-D9002-00.{kind}") for kind in sc.UNLOCKS} == {0o600}
    assert _apply() == 0
    assert _files(run.new) == {}


# --- putting back an earlier copy ---------------------------------------------------------------

OLDER = ["Older copies on this computer:",
         "  2: 2026-10-21 12:00, before the update of 1 region",
         "To restore one of them: openexpress safety-cameras restore --copy N"]
DRY_RUN = "Dry run: nothing was changed. Add --apply."
TWICE = BEFORE | written(1, NORTH) | written(2, SOUTH) | written(3, WEST)


@pytest.fixture
def twice(cameras, clock, capsys):
    """The device after two updates an hour apart: of region 2, then of regions 3 and 1. This
    computer has two copies of its folder: 1, the newest, made before the second update, and 2,
    made before the first. Gives the folder."""
    folder, _server = cameras
    assert _apply() == 0
    clock.current += timedelta(hours=1)
    assert _apply("--all") == 0
    assert _files(folder) == TWICE
    capsys.readouterr()
    return folder


def _restore(*options) -> int:
    return main(["safety-cameras", "restore", *options])


def test_restore_without_copy_puts_back_the_copy_made_before_the_last_update(twice, capsys):
    assert _restore("--apply") == 0
    assert capsys.readouterr().out.splitlines()[0] == (
        "Restoring from the copy of 2026-10-21 13:00: 6 files")
    assert _files(twice) == BEFORE | written(2, SOUTH)


def test_a_dry_run_names_the_older_copies_and_how_to_restore_one(twice, capsys):
    assert _restore() == 0
    assert capsys.readouterr().out.splitlines()[-4:] == [*OLDER, DRY_RUN]
    assert _restore("--copy", "2") == 0  # the oldest: none is older
    said = capsys.readouterr().out.splitlines()
    assert (said[0], said[-1]) == ("Restoring from the copy of 2026-10-21 12:00: 9 files", DRY_RUN)
    assert OLDER[0] not in said
    assert _files(twice) == TWICE


def test_the_older_copies_are_named_in_polish(twice, capsys):
    assert main(["--lang", "pl", "safety-cameras", "restore"]) == 0
    assert capsys.readouterr().out.splitlines()[-4:-1] == [
        "Starsze kopie na tym komputerze:",
        "  2: 2026-10-21 12:00, przed aktualizacją 1 regionu",
        "Aby przywrócić jedną z nich: openexpress safety-cameras restore --copy N"]


def test_an_earlier_copy_gives_the_folder_as_it_was_before_its_update(twice, capsys):
    assert _restore("--copy", "2", "--apply") == 0
    assert capsys.readouterr().out.splitlines()[0] == (
        "Restoring from the copy of 2026-10-21 12:00: 9 files")
    assert _files(twice) == BEFORE  # the files of region 3, which a later update added, are gone


def test_an_earlier_copy_removes_no_file_that_no_update_wrote(twice, capsys):
    mine = {"Mine.gpi": b"added by the user after the updates",
            "006-D9009-00.gpi": b"named like a region, of no update"}
    _put(twice, mine)
    assert _restore("--copy", "2", "--apply") == 0
    said = capsys.readouterr().out.splitlines()
    assert said[10:13] == [
        "Neither in the copy nor written by the update, left as they are: 2 files",
        "  POI/006-D9009-00.gpi", "  POI/Mine.gpi"]
    assert _files(twice) == BEFORE | mine


def test_an_earlier_copy_cut_by_the_connection_goes_on_where_it_stopped(twice, navigator, capsys):
    navigator.device.breaks.add("write 006-D9001-00.unl")
    assert _restore("--copy", "2", "--apply") == 1
    assert capsys.readouterr().err.splitlines()[-1].startswith(
        "Error: Not every file could be put back (the made-up connection broke).")
    assert _restore("--copy", "2", "--apply") == 0
    assert _files(twice) == BEFORE
    assert _restore("--copy", "2", "--apply") == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "The safety camera files on the device are as in the copy of 2026-10-21 12:00: nothing "
        "to restore.")


def test_the_newest_copy_with_nothing_to_restore_still_names_the_older_ones(twice, capsys):
    assert _restore("--apply") == 0
    capsys.readouterr()
    assert _restore() == 0
    assert capsys.readouterr().out.splitlines() == [
        ("The safety camera files on the device are as in the copy of 2026-10-21 13:00: nothing "
         "to restore."), *OLDER]


@pytest.mark.parametrize("number", ["0", "3"])
def test_a_copy_this_computer_does_not_have_is_refused(twice, capsys, number):
    assert _restore("--copy", number, "--apply") == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        f"Error: This computer has no copy {number} of the device's safety camera files.")
    assert _files(twice) == TWICE


def test_restore_after_one_update_names_no_older_copy(updated, capsys):
    assert _restore() == 0
    assert OLDER[0] not in capsys.readouterr().out


# --- what an update does, for the command and for the window alike ---------------------------------


def _plan(device, server, **options) -> sc.Plan:
    """What an update of `device` does with the regions `server` lists (sc.planned)."""
    from openexpress.connect import GarminClient
    from openexpress.settings import Settings

    found = sc.subscriptions(
        GarminClient(Settings(), session=server).safety_camera_updates(DEVICE_UNIT))
    regions = sc.listed(device, parse(device.read("GARMIN/GarminDevice.xml")), found)
    return sc.planned(found, regions, DEVICE_UNIT, **options)


def test_the_plan_of_a_first_update_is_the_smallest_region_the_rest_and_the_license(
        cameras, navigator):
    _folder, server = cameras
    plan = _plan(navigator.device, server)
    numbers = [r.region.number for r in plan.regions]
    assert (plan.finish, numbers, plan.left, plan.licenses) == ([], [2], 2, [LICENSE])


def test_the_plan_takes_every_region_only_once_one_was_updated_on_the_device(cameras, navigator):
    _folder, server = cameras
    assert not sc.updated_before(DEVICE_UNIT)
    with pytest.raises(sc.SafetyCameraError):
        _plan(navigator.device, server, everything=True)
    assert _apply() == 0
    assert sc.updated_before(DEVICE_UNIT)
    plan = _plan(navigator.device, server, everything=True)
    numbers = [r.region.number for r in plan.regions]
    assert (numbers, plan.left) == ([3, 1], 0)


def test_the_plan_after_a_cut_update_is_to_finish_it_and_nothing_else(cut_update, navigator):
    folder, server = cut_update("write 006-D9002-00.unl")
    plan = _plan(navigator.device, server, everything=True)  # no option is looked at
    numbers = [r.region.number for r in plan.finish]
    assert (numbers, plan.regions, plan.left, plan.licenses) == ([2], [], 0, [])
    sc.finish(navigator.device, plan.finish)
    assert server.asked.count("activate 2") == 1
    assert _files(folder) == BEFORE | written(2, SOUTH)


def test_a_region_that_is_not_written_says_which_and_why_apart_from_its_words(
        cut_update, navigator):
    _folder, server = cut_update("write 006-D9002-00.unl")
    navigator.device.breaks.add("write 006-D9002-00.gma")
    with pytest.raises(sc.RegionNotWritten) as stopped:
        sc.finish(navigator.device, _plan(navigator.device, server).finish)
    said = (stopped.value.number, stopped.value.error, f"Error: {stopped.value}")
    assert said == (2, "the made-up connection broke",
                    NOT_WRITTEN.format("the made-up connection broke"))


def test_files_that_are_not_put_back_say_why_apart_from_their_words(updated, navigator):
    navigator.device.breaks.add("write 006-D9001-00.unl")
    run = sc.Run.all(DEVICE_UNIT)[-1]
    with pytest.raises(sc.NotRestored) as stopped:
        sc.restore(navigator.device, run, sc.to_restore(navigator.device, run))
    assert stopped.value.error == "the made-up connection broke"


def test_an_update_shows_and_logs_no_unlock_no_address_and_no_unit_id(cameras, capsys, log_file):
    assert _apply() == 0
    said = capsys.readouterr()
    for text in (said.out, said.err, log_file.read_text()):
        assert "code of region" not in text and "unlock file of region" not in text
        assert str(DEVICE_UNIT) not in text and "made-up-token" not in text


SERIAL = "MADE-UP-SERIAL-7"


def _out_of_reach() -> requests.ConnectionError:
    """A request that reached no server, in words that name its address whole, as requests'
    do: the device in its path, the token in its query."""
    return requests.ConnectionError(
        f"https://example.org/cameras/units/{DEVICE_UNIT}?token=made-up-token is out of reach")


def _no_list(method, kw):
    raise _out_of_reach()


FAILURES = {
    "no-list": lambda server, device: server.handlers.update({"/products/updates/": _no_list}),
    "list-refused": lambda server, device: server.handlers.update(
        {"/products/updates/": lambda method, kw: response(500, b"")}),
    "no-download": lambda server, device: server.files.update({"006-D9002-00": _out_of_reach()}),
    "no-activation": lambda server, device: server.activations.update({2: _out_of_reach()}),
    "activation-refused": lambda server, device: server.activations.update({2: 403}),
    "write-cut": lambda server, device: device.breaks.add("write 006-D9002-00.gpi"),
}


@pytest.mark.parametrize("fail", FAILURES.values(), ids=FAILURES)
def test_an_update_that_fails_shows_no_serial_number_no_unit_id_and_no_address_with_a_token(
        cameras, navigator, capsys, fail):
    from openexpress.device.gio_storage import GarminUsb

    _folder, server = cameras
    device = navigator.device
    device.usb = GarminUsb("5000", 1, 9, serial=SERIAL)
    device.device_uri = f"mtp://Garmin_DriveSmart_76_{SERIAL}/"
    fail(server, device)
    _update()
    assert _apply() == 1
    said = capsys.readouterr()
    for private in (SERIAL, str(DEVICE_UNIT), "made-up-token", "example.org/cameras"):
        assert private not in said.out + said.err
