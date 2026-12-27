"""Garmin's safety cameras as the user comes to them: `openexpress safety-cameras` on a made-up
navigator in a folder and a made-up server of Garmin's (fakes: camera_navigator, CameraServer). Every name,
part number, size, address and file is made up."""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
import requests
from fakes import CAMERA_ADDRESS as ADDRESS
from fakes import CAMERA_LICENSE as LICENSE
from fakes import CAMERA_SUBSCRIPTION as SUBSCRIPTION
from fakes import CAMERAS, DEVICE_UNIT, CameraServer, camera_navigator, response, xml_with
from fakes import camera_files as written
from fakes import camera_region as region

from openexpress import paths
from openexpress import safety_cameras as sc
from openexpress.cli import main
from openexpress.device.storage import LocalStorage
from openexpress.device.xmldevice import parse
from openexpress.download import DownloadError


@pytest.fixture
def navigator(monkeypatch, xdg, device_root):
    """navigator(server): the command line opens a made-up device that takes safety cameras in
    its folder POI (navigator.device: fakes.camera_navigator), and asks `server`. Gives the folder POI."""
    from openexpress import cli, connect

    xml_with(device_root, CAMERAS)
    device, found = camera_navigator(device_root), cli.open_storage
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


ACTIVATIONS_STAY = ("Activations on Garmin's server stay: updating a restored region again takes "
                    "another activation.")


def test_restore_without_apply_lists_what_differs_and_changes_nothing(updated, capsys):
    folder, _server = updated
    assert main(["safety-cameras", "restore"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Restoring from the copy of 2026-10-21 12:00: 3 files",
        "  + POI/006-D9001-00.gpi",
        "  + POI/006-D9001-00.unl",
        "  - POI/006-D9001-00.gma",
        ACTIVATIONS_STAY,
        "Dry run: nothing was changed. Add --apply.",
    ]
    assert _files(folder) == OLD | NEW


def test_restore_puts_back_the_old_file_with_its_old_unlocks_without_the_server(updated, capsys):
    folder, server = updated
    assert main(["safety-cameras", "restore", "--apply"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert ACTIVATIONS_STAY in out and out[-1] == "The files are as they were before the update."
    assert _files(folder) == OLD and server.sent == []


def test_restore_says_in_polish_that_another_update_takes_another_activation(updated, capsys):
    from fakes import in_language

    with in_language("pl"):
        assert main(["safety-cameras", "restore"]) == 0
    assert capsys.readouterr().out.splitlines()[-2] == (
        "Aktywacje na serwerze Garmina zostają: ponowna aktualizacja przywróconego regionu wymaga "
        "kolejnej aktywacji.")  # the command line keeps ordinary spaces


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
    assert capsys.readouterr().out.splitlines()[5:7] == [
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
    assert capsys.readouterr().out.splitlines()[:6] == [
        "Restoring from the copy of 2026-10-21 12:00: 2 files",
        "  + POI/006-D9001-00.gpi",
        "  + POI/006-D9001-00.unl",
        ACTIVATIONS_STAY,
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


# --- how far an update is -----------------------------------------------------------------------


def _bar(told: list) -> list:
    """The steps a task told, as the window's bar shows them: each head once, in order, with
    how full the bar is at its first step and at its last."""
    heads = list(dict.fromkeys(step.head for step in told))
    return [(head, *(round(of[n].fraction, 3) for n in (0, -1)))
            for head in heads for of in [[step for step in told if step.head == head]]]


def _updating(navigator, server, **which) -> list:
    """An update as the command does it; gives the steps it told."""
    from openexpress.connect import GarminClient
    from openexpress.settings import Settings

    storage, client = navigator.device, GarminClient(Settings(), session=server)
    device = parse(storage.read("GARMIN/GarminDevice.xml"))
    found = sc.subscriptions(client.safety_camera_updates(DEVICE_UNIT))
    plan = sc.planned(found, sc.listed(storage, device, found), DEVICE_UNIT, **which)
    told = []
    sc.update(storage, device, plan.regions, http=client.http, progress=told.append,
              activate=lambda region: client.activate_safety_cameras(
                  DEVICE_UNIT, region.subscription, region.number))
    return told


def test_the_bar_of_an_update_of_one_region_goes_step_by_step_and_is_never_full_before_the_end(
        cameras, navigator):
    """Five steps: the download, the copy, the activation, the write, the read back. The words
    of a step count its own ("1 of 1"); the bar is the whole update's."""
    _folder, server = cameras
    told = _updating(navigator, server)
    assert _bar(told) == [
        ("Downloading safety cameras", 0.2, 0.2),  # one piece: its step is done
        ("Copying the folder POI to this computer", 0.2, round((1 + 6 / 7) / 5, 3)),
        ("Activating region 2", 0.4, 0.4),
        ("Writing region 2 to the device", 0.6, 0.6),
        ("Checking region 2 on the device", 0.8, 0.8),
    ]
    assert str(told[-1]) == "Checking region 2 on the device\u00a0· 1 of 1"
    fractions = [step.fraction for step in told]
    assert fractions == sorted(fractions) and not any(step.last for step in told)


def test_the_bar_of_an_update_of_several_regions_counts_three_steps_for_each(cameras, navigator):
    _folder, server = cameras
    _updating(navigator, server)
    told = _updating(navigator, server, everything=True)
    assert [(head, first) for head, first, _last in _bar(told)[2:]] == [
        ("Activating region 3", 2 / 8), ("Writing region 3 to the device", 3 / 8),
        ("Checking region 3 on the device", 4 / 8),
        ("Activating region 1", 5 / 8), ("Writing region 1 to the device", 6 / 8),
        ("Checking region 1 on the device", 7 / 8),
    ]
    assert not any(step.last for step in told)


def test_the_bar_of_a_write_finished_later_and_of_a_restore_is_not_full_before_the_end(
        cut_update, navigator):
    _folder, server = cut_update("write 006-D9002-00.unl")
    storage, told = navigator.device, []
    sc.finish(storage, [r for r in _regions(storage, server) if r.state == sc.WAITS],
              told.append)
    assert _bar(told) == [("Writing region 2 to the device", 0.0, 0.0),
                          ("Checking region 2 on the device", 0.5, 0.5)]
    (run,) = sc.Run.all(DEVICE_UNIT)
    plan, told = sc.to_restore(storage, run), []
    count = len(plan.back) + len(plan.remove)
    sc.restore(storage, run, plan, told.append)
    assert len(plan.back) > 1
    assert [step.fraction for step in told] == [n / count for n in range(len(plan.back))]


# --- an activation that fails -------------------------------------------------------------------

NO_USE = ("Error: The activation of region 2 got no answer openExpress can use ({}), so it is "
          "not known whether Garmin's server counted it. Nothing of it was written to the "
          "device, and openExpress does not send it again on its own.")


@pytest.mark.parametrize("status", [403, 499])
def test_a_refused_activation_is_sent_once_and_writes_nothing(cameras, xdg, capsys, status):
    folder, server = cameras
    server.activations[2] = status
    assert _apply() == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        f"Error: Garmin's server refused to activate region 2 (HTTP {status}). Nothing of it "
        "was written to the device.")
    assert server.asked == ["list", "get 006-D9002-00", "activate 2"]
    assert _files(folder) == BEFORE and _runs(xdg) == []


@pytest.mark.parametrize("answer, reason", [
    (requests.ReadTimeout("made-up: no answer in time"), "no connection"),
    (500, "server error (HTTP 500)"),  # the server may have counted it before it failed
    (503, "server error (HTTP 503)"),
    ({"Unlock": " ", "Gma": None}, "the answer holds no unlock"),
    ({"Unlock": "", "Gma": "not base64!"}, "the answer holds no unlock"),
], ids=["no-answer", "server-error-500", "server-error-503", "no-unlock", "unreadable-unlock"])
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


def test_activate_again_without_apply_only_says_what_it_would_do(cameras, capsys):
    """What the window gives to copy for such a region, and says beside it."""
    folder, server = cameras
    server.activations[2] = requests.ReadTimeout("made-up: no answer in time")
    assert _apply() == 1
    capsys.readouterr()
    assert _update("--activate-again", "2") == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "Dry run: nothing was downloaded, activated or written. Add --apply, and "
        "--accept-license to accept the license above.")
    assert server.asked.count("activate 2") == 1 and _files(folder) == BEFORE


# --- a record of an update that is damaged ------------------------------------------------------

DAMAGED = ("Error: {}, the record of an earlier safety camera update, is damaged. Fix it or move "
           "it away; until then openExpress updates and restores no safety cameras on this "
           "device.")


NOTED = '{{"regions": {{"006-D9002-00": {{"path": "POI/a.gpi", "step": {}, "written": {}}}}}}}'


@pytest.mark.parametrize("name, now", [
    ("copy.json", "{"), ("copy.json", "[]"), ("copy.json", "{}"),
    ("copy.json", '{"folder": "POI", "at": "then", "files": {}}'),
    ("copy.json", '{"folder": "POI", "at": 1, "files": {"a.gpi": {"size": 1}}}'),
    ("state.json", "{"), ("state.json", "[]"), ("state.json", "{}"),
    ("state.json", '{"regions": {"006-D9002-00": {}}}'),
    ("state.json", NOTED.format('"done"', "[]")),
    ("state.json", NOTED.format('"sent"', '"POI/a.gpi"')),
])
@pytest.mark.parametrize("command", [
    ["safety-cameras"], ["safety-cameras", "update", "--apply", "--accept-license"],
    ["safety-cameras", "update", "--all", "--apply", "--accept-license"],
    ["safety-cameras", "update", "--activate-again", "2", "--apply", "--accept-license"],
    ["safety-cameras", "restore", "--apply"],
], ids=["list", "update", "update-all", "activate-again", "restore"])
def test_a_damaged_record_of_an_update_stops_every_command_and_is_left_as_it_is(
        cameras, xdg, capsys, name, now, command):
    """What the update it belongs to did is then not known: an activation of it may wait, or
    have an outcome nobody knows. Nothing is activated, written or put back, and the file is
    not the program's to remove."""
    folder, server = cameras
    assert _apply() == 0
    (run,) = _runs(xdg)
    (run / name).write_text(now)
    kept, asked, on_device = _kept(run), list(server.asked), _files(folder)
    capsys.readouterr()
    assert main(command) == 1
    said = capsys.readouterr()
    # Where the file is, without the Unit ID the device's folder is named after: people paste
    # what they are told into public places.
    assert said.err.splitlines()[-1] == DAMAGED.format(
        f"{paths.shown_path(run.parents[2])}/<this device's Unit ID>/safety-cameras/"
        f"{run.name}/{name}")
    assert run.parents[1].name == str(DEVICE_UNIT)
    assert str(DEVICE_UNIT) not in said.err + said.out
    assert _kept(run) == kept and _files(folder) == on_device
    assert [what for what in server.asked[len(asked):] if what != "list"] == []


def _kept(run) -> dict:
    return {str(p.relative_to(run)): p.read_bytes() for p in sorted(run.rglob("*"))
            if p.is_file()}


def test_an_update_whose_copy_was_cut_has_no_list_of_it_and_is_passed_over(cameras, xdg, capsys):
    """A copy without its list is not whole, which is no damage: its update activated
    nothing."""
    folder, server = cameras
    assert _apply() == 0
    (run,) = _runs(xdg)
    (run / "copy.json").unlink()
    assert main(["safety-cameras"]) == 0
    assert main(["safety-cameras", "restore"]) == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "Error: This computer has no copy of the device's safety camera files: openExpress has "
        "not updated them.")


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
    assert said[11:14] == [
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


# --- a region is looked at again just before its activation --------------------------------------

NOT_UPDATED = "Region 2 is not updated: {}."


def _listed_now(navigator, server, **which) -> tuple:
    """What an update takes of the device as it is listed now: the storage, the device, the
    client and the regions."""
    from openexpress.connect import GarminClient
    from openexpress.settings import Settings

    storage, client = navigator.device, GarminClient(Settings(), session=server)
    device = parse(storage.read("GARMIN/GarminDevice.xml"))
    found = sc.subscriptions(client.safety_camera_updates(DEVICE_UNIT))
    plan = sc.planned(found, sc.listed(storage, device, found), DEVICE_UNIT, **which)
    return storage, device, client, plan.regions


def _update_of(storage, device, client, regions) -> None:
    sc.update(storage, device, regions, http=client.http,
              activate=lambda region: client.activate_safety_cameras(
                  DEVICE_UNIT, region.subscription, region.number))


def test_a_region_updated_since_it_was_listed_is_not_activated_a_second_time(cameras, navigator,
                                                                             xdg):
    """A window lists the regions when its page is read; the command line may update one before
    Update is pressed there."""
    folder, server = cameras
    *device, listed_before = _listed_now(navigator, server)
    assert _apply() == 0  # region 2, by another list
    runs = _runs(xdg)
    with pytest.raises(sc.SafetyCameraError) as error:
        _update_of(*device, listed_before)
    assert str(error.value) == NOT_UPDATED.format("up to date")
    assert server.asked.count("activate 2") == 1
    assert _files(folder) == BEFORE | written(2, SOUTH)
    assert _runs(xdg) == runs  # the update refused leaves no copy of its own


def test_a_region_whose_activation_got_no_answer_meanwhile_is_not_activated_again(cameras,
                                                                                  navigator):
    folder, server = cameras
    *device, listed_before = _listed_now(navigator, server)
    server.activations[2] = requests.ReadTimeout("made-up: no answer in time")
    assert _apply() == 1
    del server.activations[2]
    with pytest.raises(sc.SafetyCameraError) as error:
        _update_of(*device, listed_before)
    assert str(error.value) == NOT_UPDATED.format(
        "activation sent before, outcome not known; left out")
    assert server.asked.count("activate 2") == 1 and _files(folder) == BEFORE


def test_a_region_activated_meanwhile_that_waits_to_be_written_is_not_activated_again(
        cut_update, navigator):
    folder, server = cut_update("write 006-D9002-00.gpi")
    storage, device, client, _waiting = _listed_now(navigator, server)
    navigator.device.breaks.clear()
    # As a list from before that update had it: to update.
    (stale,) = [sc.Listed(r.region, r.path, r.there, r.unlocked)
                for r in _regions(storage, server) if r.region.number == 2]
    assert stale.state == sc.TO_UPDATE
    with pytest.raises(sc.SafetyCameraError) as error:
        _update_of(storage, device, client, [stale])
    assert str(error.value) == NOT_UPDATED.format("activated, waits to be written")
    assert server.asked.count("activate 2") == 1


def test_a_region_whose_state_cannot_be_read_is_not_activated(cameras, navigator, monkeypatch):
    """The folder is listed once for the copy and once more just before the activation: a
    device that does not list it then is not asked to take anything."""
    from openexpress.device.storage import DeviceError

    folder, server = cameras
    storage, device, client, regions = _listed_now(navigator, server)
    list_at, listings = storage.list_at, []

    def listing(real):
        listings.append(real)
        if len(listings) > 1:
            raise DeviceError("made-up: the folder is not listed")
        return list_at(real)

    monkeypatch.setattr(storage, "list_at", listing)
    with pytest.raises(DeviceError, match="the folder is not listed"):
        _update_of(storage, device, client, regions)
    assert not [asked for asked in server.asked if asked.startswith("activate")]
    assert _files(folder) == BEFORE


def test_a_region_listed_with_an_unknown_outcome_is_activated_again_when_asked_for_just_that(
        cameras, navigator):
    """--activate-again: the region is as it was listed, so the activation the user asked for
    is sent."""
    folder, server = cameras
    server.activations[2] = requests.ReadTimeout("made-up: no answer in time")
    assert _apply() == 1
    del server.activations[2]
    storage, device, client, regions = _listed_now(navigator, server, again=2)
    _update_of(storage, device, client, regions)
    assert server.asked.count("activate 2") == 2
    assert _files(folder) == BEFORE | written(2, SOUTH)


# --- the folder not read, or the device gone, after the activation ---------------------------------


def test_a_folder_not_read_after_the_activation_is_said_and_finished_without_another(
        cameras, navigator, capsys):
    from fakes import NOT_READ, unread

    folder, server = cameras
    failing, sent = [True], []
    server.before_activation = lambda: sent.append(1)
    unread(navigator.device, "POI", when=lambda: failing[0] and bool(sent))
    assert _apply() == 1
    assert capsys.readouterr().err.splitlines()[-1] == NOT_WRITTEN.format(
        NOT_READ.format(folder="POI"))
    failing[0] = False
    assert _apply() == 0
    assert server.asked.count("activate 2") == 1
    assert _files(folder) == BEFORE | written(2, SOUTH)


def test_a_device_disconnected_after_the_activation_is_said_and_finished_later(
        cameras, navigator, capsys):
    from openexpress.device.storage import DeviceDisconnected

    folder, server = cameras
    device, gone = navigator.device, []
    plain = device._list
    server.before_activation = lambda: gone.append(1)

    def lists(real_path):
        if gone:
            raise DeviceDisconnected
        return plain(real_path)

    device._list = lists
    assert _apply() == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "Error: The device was disconnected while openExpress was working with it. Plug it back "
        "in and try again.")
    assert _files(folder) == BEFORE
    server.before_activation = lambda: None
    gone.clear()
    assert main(["safety-cameras"]) == 0
    assert "activated, waits to be written" in capsys.readouterr().out.splitlines()[3]
    assert _apply() == 0
    assert server.asked.count("activate 2") == 1
    assert _files(folder) == BEFORE | written(2, SOUTH)


NOT_YET = ("The other regions were not updated this time. Run the command again to update "
           "them.")


@CUTS
@pytest.mark.parametrize("asked", [("--region", "3"), ("--all",)], ids=["region", "all"])
def test_a_region_asked_for_and_put_off_is_said(cut_update, capsys, cut, asked):
    """Only the region that waited was written: the one asked for needs another run."""
    cut_update(cut)
    assert _update(*asked, "--apply") == 1
    said = capsys.readouterr()
    assert "Region 2: updated." in said.out and said.err.splitlines()[-1].endswith(NOT_YET)


@CUTS
def test_the_region_asked_for_that_waited_is_done(cut_update, capsys, cut):
    cut_update(cut)
    assert _update("--region", "2", "--apply") == 0
    assert "Error" not in capsys.readouterr().err


def test_a_region_whose_activation_is_not_known_is_named_when_there_is_no_update(
        cameras, monkeypatch, capsys):
    from openexpress import safety_cameras as sc

    monkeypatch.setattr(sc, "planned", lambda *a, **kw: sc.Plan([], [], 0, []))
    monkeypatch.setattr(sc.Listed, "state", property(lambda self: sc.UNANSWERED
                                                     if self.region.number == 3 else "current"),
                        raising=False)
    assert _update() == 0 and _update("--all") == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == ("Region 3 is not updated: activation sent before, outcome not known; left "
                       "out.") and "No region has an update." not in out
