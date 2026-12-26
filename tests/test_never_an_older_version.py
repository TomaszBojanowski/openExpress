"""An offer is an update only when the device lists its component at a lower version than the
one offered (GarminDevice.xml; the device's own software: its SoftwareVersion), or, when it lists
no version of it, when its file is not on the device. Any other offer is not shown and not
installed with "all"; one chosen by its part number is the user's own choice.

A watch that has just been plugged in may leave some of its components out of its
GarminDevice.xml for a while (the map support files, while it checks its maps); Garmin's update
server then offers them as if the watch had none, and it does not always answer from its newest
list: the version it offers may be older than the file on the device. Everything here is made
up."""

import ast
import hashlib
import logging
from pathlib import Path

import pytest

from openexpress import download, hidden_folders, updates
from openexpress.cli import main
from openexpress.connect import GarminClient, lower_keys
from openexpress.device.storage import LocalStorage

PART, NAME, FOLDER, FILE = "006-DA699-00", "Map support file", "Garmin/SID", "DA69900.sid"
MODEL, SOFTWARE = "006-B0000-10", "24.20"  # the made-up watch and the version it lists
# The file on the device (a newer version, which the device does not list now) and the file of
# the older version Garmin's older list offers: of other sizes.
NEWER = b"a newer map support file, " * 400
OLDER = b"an older one " * 300
FIRMWARE = b"made-up watch software " * 200


def _entry(data: bytes, version: str, reinstall: bool = False, part: str = PART,
           folder: str = FOLDER, filename: str = FILE, primary: bool = False) -> dict:
    return {
        "partNumber": part, "productName": NAME if part == PART else "Watch software",
        "displayVersion": version, "severity": "Recommended", "dataType": "Firmware",
        "releaseState": "live", "isPrimaryFirmware": primary,
        "deliverable": {"downloadUrl": "https://example.org/" + filename,
                        "md5": hashlib.md5(data).hexdigest().upper(), "sizeInBytes": len(data)},
        "installation": {"path": folder, "fileName": filename, "isReinstall": reinstall,
                         "isProductInstalled": True, "order": 0},
    }


def _software(version: str) -> dict:
    """An update of the made-up watch's own software, as the server offers it (not a
    reinstall)."""
    return _entry(FIRMWARE, version, part=MODEL, folder="Garmin", filename="GUPDATE.GCD",
                  primary=True)


def _xml(listed: str | None) -> str:
    """The made-up watch's GarminDevice.xml; with `listed` (a version, "2.80") it lists the
    component, else it leaves it out as the watch does while it checks its maps."""
    component = "" if listed is None else (
        f"<UpdateFile><PartNumber>{PART}</PartNumber><Version><Major>{listed.split('.')[0]}"
        f"</Major><Minor>{listed.split('.')[1]}</Minor></Version><Path>{FOLDER}</Path>"
        f"<FileName>{FILE}</FileName></UpdateFile>")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Device xmlns="http://www.garmin.com/xmlschemas/GarminDevice/v2">
 <Model><PartNumber>{MODEL}</PartNumber><SoftwareVersion>{SOFTWARE.replace('.', '')}</SoftwareVersion>
  <Description>Made-up Watch</Description></Model>
 <Id>1234</Id>
 <MassStorageMode>
  <UpdateFile><PartNumber>006-D0000-00</PartNumber><Version><Major>1</Major><Minor>00</Minor>
   </Version><Path>Garmin/FNT</Path><FileName>made-up.fnt</FileName></UpdateFile>
  {component}
 </MassStorageMode>
</Device>
"""


@pytest.fixture
def watch(tmp_path, monkeypatch):
    """The made-up watch as the command line opens it, and the server's answer it is given:
    `watch(listed, on_device, offers, offered)` sets them; returns the file of the component."""
    from openexpress import cli

    root = tmp_path / "device"
    (root / "Garmin" / "SID").mkdir(parents=True)
    (root / "Garmin" / "FNT").mkdir()
    storage = LocalStorage(root)
    monkeypatch.setattr(cli, "open_storage", lambda args: storage)
    monkeypatch.setattr(GarminClient, "unit_info", lambda self, unit_id, part_number: {})
    contents = {FILE: OLDER, "GUPDATE.GCD": FIRMWARE}

    def fetch(urls, dest, size, md5, session=None, progress=None):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(contents[dest.name])
        return dest

    monkeypatch.setattr(updates, "cache_path", lambda u: tmp_path / "cache" / u.filename)
    monkeypatch.setattr(download, "fetch", fetch)
    sid = root / "Garmin" / "SID" / FILE

    def set_up(listed: str | None, on_device: bytes | None, offers: list[dict],
               offered: bytes = OLDER):
        (root / "Garmin" / "GarminDevice.xml").write_text(_xml(listed))
        if on_device is None:
            sid.unlink(missing_ok=True)
        else:
            sid.write_bytes(on_device)
        contents[FILE] = offered
        monkeypatch.setattr(GarminClient, "software_updates",
                            lambda self, raw, include_reinstalls=False: lower_keys(
                                {"updates": offers}))
        return sid

    return set_up


# --- the file on the device, its component not listed ---------------------------------------------

def test_install_all_leaves_a_file_of_a_version_not_known(watch, capsys):
    """The watch leaves the component out of its list, its file is there in another size, and
    the server offers an older version (its MD5 right): "all" does not write it."""
    sid = watch(None, NEWER, [_entry(OLDER, "2.70")])
    assert main(["updates", "--install", "all"]) == 0  # the trial run
    assert "To install:" not in capsys.readouterr().out
    assert main(["updates", "--install", "all", "--apply"]) == 0
    assert sid.read_bytes() == NEWER


def test_a_file_of_a_version_not_known_is_not_listed_as_an_update(watch, capsys):
    watch(None, NEWER, [_entry(OLDER, "2.70")])
    assert main(["updates"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert not any(PART in line for line in out), out
    assert not any(line.startswith("Available updates:") for line in out), out


def test_the_log_says_the_components_listed_and_why_an_offer_is_passed_over(watch, capsys,
                                                                           caplog):
    watch(None, NEWER, [_entry(OLDER, "2.70")])
    with caplog.at_level(logging.INFO, logger="openexpress"):
        assert main(["updates"]) == 0
    said = [r.getMessage() for r in caplog.records]
    listed = [line for line in said if line.startswith("updates: GarminDevice.xml lists ")]
    assert len(listed) == 1 and listed[0].startswith("updates: GarminDevice.xml lists 1 "
                                                     "components (list "), said
    assert (f"updates: not an update: {PART} 2.70 (its file is on the device, and "
            "GarminDevice.xml lists no version of it)") in said, said


def test_a_file_of_a_version_not_known_chosen_by_itself_is_written(watch, capsys):
    """Its part number given: the user's own choice."""
    sid = watch(None, NEWER, [_entry(OLDER, "2.70")])
    assert main(["updates", "--install", PART, "--apply"]) == 0
    assert sid.read_bytes() == OLDER


def test_in_a_folder_read_through_its_own_session_the_size_alone_decides(watch, monkeypatch):
    """A folder the device hides, read by name and size: another size there, a part number
    not listed - the same rule."""
    from openexpress.device.storage import Entry, connection
    from openexpress.device.xmldevice import parse

    sid = watch(None, NEWER, [_entry(OLDER, "2.70")])
    sid.unlink()  # the file manager does not show it; the session found it, of another size
    storage = LocalStorage(sid.parents[2])
    monkeypatch.setitem(hidden_folders._kept, connection(storage), hidden_folders.Listing(
        folders={FOLDER.casefold(): (FOLDER, [Entry(FILE, False, len(NEWER))])}))
    device = parse((sid.parents[1] / "GarminDevice.xml").read_bytes())
    (u,) = updates.offered(storage, lower_keys({"updates": [_entry(OLDER, "2.70")]}), device)
    assert u.file_hidden
    assert updates.pending([u]) == []


# --- an offer not higher than the version the device lists --------------------------------------------

@pytest.mark.parametrize("offered", ["2.70", "2.80"], ids=["lower", "the-same"])
def test_an_offer_not_higher_than_the_component_the_device_lists_is_no_update(watch, capsys,
                                                                              offered):
    """The server calls it an update, not a reinstall; the device lists 2.80."""
    sid = watch("2.80", NEWER, [_entry(OLDER, offered)])
    assert main(["updates"]) == 0
    assert not any(PART in line for line in capsys.readouterr().out.splitlines())
    assert main(["updates", "--install", "all", "--apply"]) == 0
    assert sid.read_bytes() == NEWER


def test_an_offer_lower_than_the_device_s_own_software_is_no_update(watch, capsys):
    """The device's own software: its SoftwareVersion decides; its file is not on the device."""
    sid = watch(None, None, [_software("24.10")])
    assert main(["updates"]) == 0
    assert not any(MODEL in line for line in capsys.readouterr().out.splitlines())
    assert main(["updates", "--install", "all", "--apply"]) == 0
    assert not (sid.parents[1] / "GUPDATE.GCD").exists()


# --- real updates still go on -------------------------------------------------------------------------

def test_a_component_new_to_the_device_is_still_installed(watch, capsys):
    """Not listed and not on the device: a component the device gets for the first time."""
    sid = watch(None, None, [_entry(OLDER, "2.70")])
    assert main(["updates", "--install", "all", "--apply"]) == 0
    assert sid.read_bytes() == OLDER


def test_an_update_of_a_component_the_device_lists_is_still_installed(watch, capsys):
    """The device lists 2.70 and has its file; the server offers 2.80."""
    sid = watch("2.70", OLDER, [_entry(NEWER, "2.80")], offered=NEWER)
    assert main(["updates", "--install", "all", "--apply"]) == 0
    assert sid.read_bytes() == NEWER


def test_an_update_of_the_device_s_own_software_is_still_installed(watch, capsys):
    sid = watch(None, None, [_software("24.30")])
    assert main(["updates"]) == 0
    assert any(line.split()[:2] == [MODEL, "24.30"]
               for line in capsys.readouterr().out.splitlines())
    assert main(["updates", "--install", "all", "--apply"]) == 0
    assert (sid.parents[1] / "GUPDATE.GCD").read_bytes() == FIRMWARE


# --- the background service ---------------------------------------------------------------------------


# --- what the command line says of the offers left out for their version ------------------------

LEFT_OUT = "Left out 1 offer: the device has the same or a newer version."


def test_install_all_says_the_offer_left_out_and_never_that_every_file_is_there(watch, capsys):
    """The device has the component's very file, and Garmin's server offers its own software at
    a lower version than the one it has, whose file is not there: "all" writes nothing, says so
    of the file on the device and of the offer left out, and never that every file offered is
    on the device."""
    sid = watch("2.80", NEWER, [_entry(NEWER, "2.80"), _software("24.10")], offered=NEWER)
    assert main(["updates", "--install", "all", "--apply"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "Skipped 1 file that is already on the device." in out, out
    assert LEFT_OUT in out, out
    assert not any(line.startswith("Nothing to install") for line in out), out
    assert sid.read_bytes() == NEWER and not (sid.parents[1] / "GUPDATE.GCD").exists()


@pytest.mark.parametrize("command", [["updates"], ["updates", "--install", "all"]],
                         ids=["list", "install-all"])
def test_an_offer_left_out_for_its_version_is_counted_under_up_to_date(watch, capsys, command):
    watch(None, None, [_software("24.10")])
    assert main(command) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-2:] == ["Software is up to date.", LEFT_OUT], out


def test_an_offer_whose_component_has_no_version_listed_is_not_counted(watch, capsys):
    """Left out because its file is on the device while GarminDevice.xml lists no version of
    it: the line counts only the offers left out for their version."""
    watch(None, NEWER, [_entry(OLDER, "2.70")])
    assert main(["updates"]) == 0
    assert not any(line.startswith("Left out") for line in capsys.readouterr().out.splitlines())


def test_every_file_offered_on_the_device_is_said_so_without_a_line_left_out(watch, capsys):
    watch("2.80", NEWER, [_entry(NEWER, "2.80")], offered=NEWER)
    assert main(["updates", "--install", "all"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "Nothing to install: every offered file is already on the device." in out, out
    assert not any(line.startswith("Left out") for line in out), out


def test_the_line_left_out_in_polish(watch, capsys):
    """Two offers left out: the software at a lower version, the component at a lower version
    than the one the device lists."""
    from fakes import in_language

    watch("2.80", NEWER, [_software("24.10"), _entry(OLDER, "2.70")])
    with in_language("en"):  # English again after it
        assert main(["--lang", "pl", "updates"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "Pominięto 2 oferty: urządzenie ma tę samą lub nowszą wersję.", out


BACKGROUND = ("watch.py", "service.py", "sync.py", "satellite.py")


def test_the_background_service_never_installs_an_offer():
    """The background service syncs without asking anyone: nothing it runs installs a software
    update or a map (it writes the files of Garmin Connect's queue, apps from that queue and
    satellite data, none of them offers of the update or map servers)."""
    root = Path(updates.__file__).parent
    called = []
    for name in BACKGROUND:
        for node in ast.walk(ast.parse((root / name).read_text())):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                    and node.value.id in ("updates", "upd", "maps")
                    and node.attr in ("install", "_install", "install_all")):
                called.append(f"{name}: {node.value.id}.{node.attr}")
            if isinstance(node, ast.ImportFrom) and node.module in ("openexpress.updates",
                                                                     "openexpress.maps"):
                called += [f"{name}: from {node.module} import {a.name}" for a in node.names
                           if "install" in a.name]
    assert called == []


# --- the folder of the file could not be read -----------------------------------------------------


def _not_read(monkeypatch, tmp_path, times=None):
    from fakes import unread

    from openexpress import cli

    monkeypatch.setattr(cli, "open_storage",
                        lambda args: unread(tmp_path / "device", "Garmin/SID", times=times))


def test_an_offer_whose_folder_could_not_be_read_is_not_taken_for_an_update(watch, monkeypatch,
                                                                           tmp_path, capsys):
    """The watch leaves the component out of its list and its file is there, newer than the
    offer: with its folder not read the check stops, it does not call the offer an update."""
    from fakes import NOT_READ

    watch(None, NEWER, [_entry(OLDER, "2.70")])
    _not_read(monkeypatch, tmp_path)
    assert main(["updates"]) == 1
    said = capsys.readouterr()
    assert said.err.splitlines()[-1] == "Error: " + NOT_READ.format(folder="Garmin/SID")
    assert "Available updates:" not in said.out and "up to date" not in said.out


def test_install_all_writes_nothing_over_a_file_in_a_folder_that_could_not_be_read(
        watch, monkeypatch, tmp_path, capsys):
    """The folder does not list for the check and lists again for a write: the file of the
    device, newer than the offer, is not written over."""
    sid = watch(None, NEWER, [_entry(OLDER, "2.70")])
    _not_read(monkeypatch, tmp_path, times=1)
    assert main(["updates", "--install", "all", "--apply"]) == 1
    assert sid.read_bytes() == NEWER
