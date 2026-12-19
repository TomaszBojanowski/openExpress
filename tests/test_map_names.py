"""The names a map's files go to on the device (`maps.install`): the ones Garmin's server gives,
or the ones of the file the map replaces, as Garmin Express writes over the map on the device. A
watch has a slot for every map it was sold with and none for the name a downloaded map is given,
and a map written under that name is not authenticated by it: such a watch says "Cannot
authenticate maps". Every map, part number, name and code is made up."""
from pathlib import Path

import pytest
from fakes import MapServer, offered_map

NORTH = "Made-up North"
# The map as the server names it, and the file of the same map on the device: the beginning of
# the part number is the map's, its end the version.
IMAGE = ("Garmin/gmapprom7.img", "006-D9001-43", b"made-up image " * 40)
ON_THE_DEVICE = ("Garmin/gmapsup4.img", "006-D9001-20")
OTHER_MAP = ("Garmin/gmapdem9.img", "006-E1111-11")
# The terrain file of the map: another family of the part number, as Garmin's own files are.
SHARED = ("Garmin/gmapdem1.img", "006-D2222-30", b"made-up terrain " * 30)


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


def test_a_map_is_written_over_the_file_of_the_same_map_on_the_device(served, device_root):
    """Garmin's server names a downloaded map under a name a watch has no slot for; the answer
    lists the older version of the same map among its files to remove, and the map is written
    over that file, as Garmin Express does, so the watch takes it in."""
    server = served(MapServer([offered_map(NORTH, [IMAGE], state=1,
                                           remove=[ON_THE_DEVICE])]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapsup4.img").read_bytes() == IMAGE[2]
    assert not (garmin / "gmapprom7.img").exists()


def test_the_unlock_file_takes_the_name_of_the_file_it_unlocks(served, device_root):
    """Garmin Express names the unlock file after the map file it is written to; the activation
    names it after the name the server gives the map, so it goes under the other one."""
    offer = offered_map(NORTH, [IMAGE], state=1, remove=[ON_THE_DEVICE])
    answer = '{"unlocks": [{"filename": "Garmin/gmapprom7.gma", "gma": "VU5MT0NL"}]}'
    server = served(MapServer([offer], activations=[answer.encode()]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapsup4.gma").read_bytes() == b"UNLOCK"
    assert not (garmin / "gmapprom7.gma").exists()


def test_a_file_that_replaces_nothing_keeps_the_name_the_server_gives(served, device_root):
    """A file of no other map on the device (another part number) is written under the name the
    server gives it, and the unlock file keeps the name of the activation."""
    server = served(MapServer([offered_map(NORTH, [IMAGE], state=1,
                                           remove=[OTHER_MAP])]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapprom7.img").read_bytes() == IMAGE[2]
    assert (garmin / "UNLOCK.gma").read_bytes() == b"UNLOCK"


def test_a_file_newer_on_the_device_is_not_written_over(served, device_root):
    """Never over a newer version of a file: the answer lists a file of the same map in a later
    version than the one it offers, and the map keeps the name the server gives it."""
    offer = offered_map(NORTH, [IMAGE], state=1,
                        remove=[("Garmin/gmapsup4.img", "006-D9001-99")])
    offer["installOptions"][0]["files"][0]["partNumber"] = "006-D9001-20"
    older = ("Garmin/gmapprom7.img", "006-D9001-20", IMAGE[2])
    server = served(MapServer([offer]).holds(older))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapprom7.img").read_bytes() == IMAGE[2]
    assert not (garmin / "gmapsup4.img").exists()


def test_a_file_the_device_has_under_that_name_is_written_over_as_it_stands(served, device_root):
    """A file the answer offers under a name the device has already is the version on the device:
    it is written over as it stands, and never under the name of another file of another map."""
    offer = offered_map(NORTH, [IMAGE, SHARED], state=1,
                        remove=[ON_THE_DEVICE, SHARED, ("Garmin/gmapdem1.gma", "")])
    server = served(MapServer([offer]).holds(IMAGE, SHARED))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapsup4.img").read_bytes() == IMAGE[2]
    assert (garmin / "gmapdem1.img").read_bytes() == SHARED[2]
    assert not (garmin / "gmapprom7.img").exists()


def test_two_files_of_one_map_on_the_device_are_not_guessed(served, device_root):
    """Several files of the map on the device in older versions: the name the server gives,
    rather than one of them guessed."""
    other = ("Garmin/gmapsup5.img", "006-D9001-10")
    offer = offered_map(NORTH, [IMAGE], state=1, remove=[ON_THE_DEVICE, other])
    server = served(MapServer([offer]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapprom7.img").read_bytes() == IMAGE[2]
    assert not (garmin / "gmapsup4.img").exists()
    assert not (garmin / "gmapsup5.img").exists()


def device_lists(device_root: Path, *entries: tuple[str, int, int, str, str]) -> None:
    """The device's own list of files (its GarminDevice.xml): each entry a part number, a
    version, a path and a file name, as the device lists what it holds."""
    xml = (device_root / "GARMIN" / "GarminDevice.xml").read_text()
    held = "".join(f"<UpdateFile><PartNumber>{pn}</PartNumber>"
                   f"<Version><Major>{major}</Major><Minor>{minor:02d}</Minor></Version>"
                   f"<Path>{path}</Path><FileName>{name}</FileName></UpdateFile>"
                   for pn, major, minor, path, name in entries)
    (device_root / "GARMIN" / "GarminDevice.xml").write_text(
        xml.replace("</MassStorageMode>", held + "</MassStorageMode>"))


def test_a_file_the_device_lists_goes_where_the_device_lists_it(served, device_root):
    """The device lists a file of the map under its part number, under a name the server does
    not give: the map is written where the device says, as Garmin Express reads the path from
    the device's own list, and not over an older file the answer lists."""
    device_lists(device_root, ("006-D9001-43", 0, 0, "Garmin", "gmapsup6.img"))
    offer = offered_map(NORTH, [IMAGE], state=1, remove=[ON_THE_DEVICE])
    server = served(MapServer([offer]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapsup6.img").read_bytes() == IMAGE[2]
    assert not (garmin / "gmapprom7.img").exists()
    assert not (garmin / "gmapsup4.img").exists()


def test_the_version_the_device_holds_is_taken_before_the_one_without(served, device_root):
    """The device lists two files under one part number, one of them with no version: the one
    it holds a version of is written over, as Garmin Express takes it."""
    device_lists(device_root, ("006-D9001-43", 0, 0, "Garmin", "gmapprom7.img"),
                 ("006-D9001-43", 26, 20, "Garmin", "gmapsup8.img"))
    offer = offered_map(NORTH, [IMAGE], state=1, remove=[ON_THE_DEVICE])
    server = served(MapServer([offer]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapsup8.img").read_bytes() == IMAGE[2]
    assert not (garmin / "gmapprom7.img").exists()
    assert not (garmin / "gmapsup4.img").exists()


def test_the_unlock_of_a_file_written_where_the_device_lists_it(served, device_root):
    """The unlock file takes the name of the path written to, whichever of them the device
    gave."""
    device_lists(device_root, ("006-D9001-43", 26, 20, "Garmin", "gmapsup6.img"))
    offer = offered_map(NORTH, [IMAGE], state=1)
    answer = '{"unlocks": [{"filename": "Garmin/gmapprom7.gma", "gma": "VU5MT0NL"}]}'
    server = served(MapServer([offer], activations=[answer.encode()]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapsup6.gma").read_bytes() == b"UNLOCK"
    assert not (garmin / "gmapprom7.gma").exists()


def test_a_device_that_lists_nothing_of_the_map_leaves_the_answer_to_decide(served, device_root):
    """The device lists no file under the part numbers of the map: nothing of its own list is
    taken, and the map goes over the older file the answer lists."""
    device_lists(device_root, ("006-B0000-10", 23, 39, "Garmin", "GUPDATE.GCD"))
    offer = offered_map(NORTH, [IMAGE], state=1, remove=[ON_THE_DEVICE])
    server = served(MapServer([offer]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapsup4.img").read_bytes() == IMAGE[2]
    assert not (garmin / "gmapprom7.img").exists()


def test_an_entry_of_the_device_with_no_folder_names_no_place(served, device_root):
    """An entry of the device's list with no folder of its own names a file, not a place: it
    says nothing of where the map goes, and the answer decides."""
    device_lists(device_root, ("006-D9001-43", 26, 20, "", "gmapsup6.img"))
    offer = offered_map(NORTH, [IMAGE], state=1, remove=[ON_THE_DEVICE])
    server = served(MapServer([offer]).holds(IMAGE))
    assert install(server, device_root) == 0
    garmin = device_root / "GARMIN"
    assert (garmin / "gmapsup4.img").read_bytes() == IMAGE[2]
    assert not (garmin / "gmapsup6.img").exists()
    assert not (device_root / "gmapsup6.img").exists()


def test_a_map_written_over_is_said_written(served, device_root, capsys):
    """A map written where the device says it holds one lies under that name, which the answer
    does not name at all: the next command reads the device by the name it writes to, and says
    the map is there to be taken in, not that its file will be removed."""
    device_lists(device_root, ("006-D9001-43", 26, 20, "Garmin", "gmapsup6.img"))
    server = served(MapServer([offered_map(NORTH, [IMAGE], state=1)]).holds(IMAGE))
    assert install(server, device_root) == 0
    assert (device_root / "GARMIN" / "gmapsup6.img").read_bytes() == IMAGE[2]
    from openexpress.cli import main

    capsys.readouterr()  # the install said its own words about the map
    assert main(["--path", str(device_root), "maps"]) == 0
    said = [line for line in capsys.readouterr().out.splitlines() if NORTH in line]
    assert said and said[0].endswith("will be loaded after the device is unplugged"), said
