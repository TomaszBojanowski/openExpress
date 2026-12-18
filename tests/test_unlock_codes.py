"""The unlock codes of Garmin's activation (`maps.install`): a code goes beside the file of the
map it unlocks, as an unlock file of its own, next to the unlock data. A device of the older
family of maps has no data type for an unlock file of its own and is authenticated by the code,
so a map without its code is not authenticated: the watch says "Cannot authenticate maps".
Garmin Express writes the code the same way (`TransferExtensions.GetUnlockTransferables`). Every
map, part number, name and code is made up."""
import json
from pathlib import Path

import pytest
from fakes import MapServer, offered_map

NORTH = "Made-up North"
IMAGE = ("Garmin/gmapprom7.img", "006-D9001-43", b"made-up image " * 40)
TERRAIN = ("Garmin/gmapdem1.img", "006-D2222-30", b"made-up terrain " * 30)
# The file of the same map on the device in an older version: a map written over it takes its
# name, and the unlock files take the name of the path written to.
OLDER = ("Garmin/gmapsup4.img", "006-D9001-20")
CODE = "MADEUPCODEMADEUPCODEMADEUP1"


def activation(*codes):
    """The answer of an activation with one unlock of a map and the codes given with it: each
    code with the part numbers of the files of the map it unlocks."""
    unlock = {"filename": "Garmin/gmapprom7.gma", "gma": "VU5MT0NL"}
    if codes:
        unlock["codes"] = [{"code": code, "partnumbers": [number]} for number, code in codes]
    return json.dumps({"unlocks": [unlock]})


@pytest.fixture
def served(monkeypatch, xdg):
    """served(server): the command line asks `server`, and is set up to download maps."""
    from openexpress import connect, settings

    def serve(server):
        monkeypatch.setattr(connect, "user_agent_session", lambda: server)
        settings.save_consumer(settings.Consumer("made-up-key", "made-up-secret", "madeupsalt"))
        return server

    return serve


def install(server, device_root) -> int:
    from openexpress.cli import main

    return main(["--path", str(device_root), "maps", "install", NORTH, "--apply"])


def device_lists(device_root: Path, *entries: tuple[str, int, int, str, str]) -> None:
    """The device's own list of files (its GarminDevice.xml): each entry a part number, a
    version, a folder and a file name, as the device lists what it holds."""
    xml = (device_root / "GARMIN" / "GarminDevice.xml").read_text()
    held = "".join(f"<UpdateFile><PartNumber>{pn}</PartNumber>"
                   f"<Version><Major>{major}</Major><Minor>{minor:02d}</Minor></Version>"
                   f"<Path>{path}</Path><FileName>{name}</FileName></UpdateFile>"
                   for pn, major, minor, path, name in entries)
    (device_root / "GARMIN" / "GarminDevice.xml").write_text(
        xml.replace("</MassStorageMode>", held + "</MassStorageMode>"))


def test_a_code_is_written_beside_the_file_it_unlocks(served, device_root):
    """The activation gives a code with the part number of the map's file: the code goes under
    that file's name, so the device can authenticate the map it was written to."""
    server = served(MapServer([offered_map(NORTH, [IMAGE], state=1)],
                              activations=[activation(
                                  ("006-D9001-43", CODE)).encode()]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapprom7.unl").read_bytes() == CODE.encode()
    assert (garmin / "gmapprom7.gma").read_bytes() == b"UNLOCK"


def test_a_code_takes_the_name_of_the_file_written_over(served, device_root):
    """A map written over the file of an older version takes that file's name, and its code the
    name of the path written to, as Garmin Express names the unlock after the path."""
    server = served(MapServer([offered_map(NORTH, [IMAGE], state=1, remove=[OLDER])],
                              activations=[activation(
                                  ("006-D9001-43", CODE)).encode()]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapsup4.unl").read_bytes() == CODE.encode()
    assert not (garmin / "gmapprom7.unl").exists()


def test_every_file_of_a_map_has_its_own_code(served, device_root):
    """A map of two files is unlocked by a code of each of its files, by their part numbers:
    the device authenticates every file of the map, and one code for one file leaves the other
    without one."""
    offer = offered_map(NORTH, [IMAGE, TERRAIN], state=1)
    answer = activation(("006-D9001-43", CODE), ("006-D2222-30", "MADEUPCODE2"))
    server = served(MapServer([offer], activations=[answer.encode()]).holds(IMAGE, TERRAIN))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapprom7.unl").read_bytes() == CODE.encode()
    assert (garmin / "gmapdem1.unl").read_bytes() == b"MADEUPCODE2"


def test_a_code_of_no_file_of_the_map_is_left_out(served, device_root):
    """A code whose part number is no file of this map has no file to go beside: nothing is
    written for it, rather than a file of its own beside the map."""
    other = ("006-E1111-11", "MADEUPCODE3MADEUPCODE3MADEU")
    server = served(MapServer([offered_map(NORTH, [IMAGE], state=1)],
                              activations=[activation(*[other]).encode()]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert not list(garmin.glob("*.unl"))
    assert (garmin / "gmapprom7.gma").read_bytes() == b"UNLOCK"


def test_a_map_without_codes_keeps_its_unlock_file_only(served, device_root):
    """A map whose activation gives no code (the base maps, as far as the server's answers
    show) is written as it always was: the map and its unlock file, nothing else."""
    server = served(MapServer([offered_map(NORTH, [IMAGE], state=1)],
                              activations=[activation().encode()]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapprom7.gma").read_bytes() == b"UNLOCK"
    assert not list(garmin.glob("*.unl"))


def test_the_device_says_where_a_map_with_its_code_goes(served, device_root: Path):
    """Where the device lists the file of a map under its part number, the map and its code go
    there: the device is what says where its maps are, as Garmin Express reads it."""
    xml = (device_root / "GARMIN" / "GarminDevice.xml").read_text()
    (device_root / "GARMIN" / "GarminDevice.xml").write_text(
        xml.replace("</MassStorageMode>",
                    "<UpdateFile><PartNumber>006-D9001-43</PartNumber>"
                    "<Version><Major>26</Major><Minor>20</Minor></Version><Path>Garmin</Path>"
                    "<FileName>gmapsup6.img</FileName></UpdateFile></MassStorageMode>"))
    server = served(MapServer([offered_map(NORTH, [IMAGE], state=1)],
                              activations=[activation(
                                  ("006-D9001-43", CODE)).encode()]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapsup6.unl").read_bytes() == CODE.encode()
    assert (garmin / "gmapsup6.img").read_bytes() == IMAGE[2]


def test_a_code_the_answer_repeats_is_written_once(served, device_root, capsys):
    """The answer may give the same code twice, with the unlock and on its own: one code is one
    file, and the count of the unlock files says so."""
    answer = {"unlocks": [{"filename": "Garmin/gmapprom7.gma", "gma": "VU5MT0NL", "codes": [
        {"code": CODE, "partnumbers": ["006-D9001-43"]}]}],
        "codes": [{"code": CODE, "partnumbers": ["006-D9001-43"]}]}
    server = served(MapServer([offered_map(NORTH, [IMAGE], state=1)],
                              activations=[json.dumps(answer).encode()]).holds(IMAGE))
    assert install(server, device_root) == 0
    assert (device_root / "GARMIN" / "gmapprom7.unl").read_bytes() == CODE.encode()
    assert "Unlock files written: 2" in capsys.readouterr().out


def test_a_code_on_its_own_in_the_answer_is_written(served, device_root):
    """Codes of their own in the answer, not with an unlock: they unlock the map the same way."""
    answer = {"codes": [{"code": CODE, "partnumbers": ["006-D9001-43"]}]}
    server = served(MapServer([offered_map(NORTH, [IMAGE], state=1)],
                              activations=[json.dumps(answer).encode()]).holds(IMAGE))
    assert install(server, device_root) == 0
    assert (device_root / "GARMIN" / "gmapprom7.unl").read_bytes() == CODE.encode()


def test_an_unlock_that_is_no_file_of_the_map_is_said(served, device_root, caplog):
    """An unlock whose name is no file of the map cannot take the name of the file an install
    writes to: it stays under the name the answer gives, and the log says so, naming the map."""
    unlock = {"filename": "Garmin/UNLOCK.gma", "gma": "VU5MT0NL",
              "codes": [{"code": CODE, "partnumbers": ["006-D9001-43"]}]}
    server = served(MapServer([offered_map(NORTH, [IMAGE], state=1)],
                              activations=[json.dumps({"unlocks": [unlock]}).encode()])
                    .holds(IMAGE))
    device_lists(device_root, ("006-D9001-43", 26, 20, "Garmin", "gmapsup6.img"))
    assert install(server, device_root) == 0
    assert (device_root / "GARMIN" / "gmapsup6.unl").read_bytes() == CODE.encode()
    said = [line for line in caplog.text.splitlines() if "no file of it" in line]
    assert said, "the log does not say it"
    assert NORTH in said[0] and "UNLOCK.gma" in said[0], said
