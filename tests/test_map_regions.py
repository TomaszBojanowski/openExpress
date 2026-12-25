"""`openexpress maps regions`: every map of Garmin's answer with all the variants the server
lists for it, read from the answer alone. A made-up device in a folder and a made-up map server
(fakes.MapServer); every name, size, part number and address is made up."""

import pytest
from fakes import DEVICE_UNIT, MapServer

from openexpress import maps
from openexpress.cli import main
from openexpress.connect import lower_keys
from openexpress.device.storage import LocalStorage

GIB = 1024 ** 3
HOST = "https://example.org/maps/"


def variant(name, *sizes, preferred=False, folder=".System/Map"):
    """An install option as the map server lists it: a file of each of `sizes`, in `folder` of
    the device."""
    return {"displayName": name, "isPreferred": preferred,
            "previewUrl": f"{HOST}preview-of-{len(sizes)}.png",
            "identifier": {"regionPartNumber": "010-MADEUP-REGION", "unitId": DEVICE_UNIT},
            "files": [{"fileName": f"{folder}/D{n:07}A.img", "dataType": "MapPrimary",
                       "partNumber": f"006-D{n:04}-00",
                       "deliverableOptions": [{"type": 1, "url": f"made-up-{n}.img?token=secret",
                                               "md5": "0123456789ABCDEF0123456789ABCDEF",
                                               "sizeInBytes": size}]}
                      for n, size in enumerate(sizes, 1)]}


def offered(name, *variants, state=1, can_uninstall=True, version=(2027, 30)):
    """A map as the map server lists it, with its install options."""
    return {"displayName": name, "mapType": "CityNavigator", "installationState": state,
            "isReinstall": False, "canUninstall": can_uninstall,
            "release": {"majorVersion": version[0], "minorVersion": version[1]},
            "downloadHosts": {"foregroundPrimaryHost": HOST, "failoverHosts": []},
            "filesToRemove": [], "installOptions": list(variants)}


CITY = offered(
    "Made-up City Navigator",
    variant("Made-up Full Continent", 3 * GIB, 5 * GIB, 400_000_000),
    variant("Made-up Islands", 1_200_000_000, 80_000_000, preferred=True),
    variant("Made-up Peninsula", 2_500_000_000))
TOPO = offered("Made-up Topo", variant("Made-up Topo", 900_000_000, preferred=True,
                                       folder="Garmin"),
               state=0, can_uninstall=False, version=(2026, 11))
LISTED = [
    "Map regions for Test watch, as Garmin's server lists them:",
    "Made-up City Navigator 2027.30: installed; the server allows removing it",
    f"  {'Made-up Full Continent':48} {'9.0 GB':>9}  largest file 5.4 GB · a file over 4 GiB",
    f"  {'Made-up Islands':48} {'1.3 GB':>9}  largest file 1.2 GB · preferred",
    f"  {'Made-up Peninsula':48} {'2.5 GB':>9}  largest file 2.5 GB",
    "Made-up Topo 2026.11: not installed",  # removing it is no matter yet
    f"  {'Made-up Topo':48} {'900.0 MB':>9}  largest file 900.0 MB",  # the one variant
]


@pytest.fixture
def served(monkeypatch, xdg, device_root):
    """served(*maps): the command line opens the made-up device (never a folder the file
    manager does not show: it has none) and asks a map server that offers `maps`. Gives the
    server."""
    from openexpress import cli, connect

    found = cli.open_storage
    monkeypatch.setattr(cli, "open_storage",
                        lambda args: found(args) if args.path else LocalStorage(device_root))
    monkeypatch.setattr(cli, "_read_hidden", lambda *a, **kw: pytest.fail(
        "the folders the device hides were asked for"))

    def serve(*offers):
        server = MapServer(list(offers))
        monkeypatch.setattr(connect, "user_agent_session", lambda: server)
        return server

    return serve


def _device_files(root) -> list:
    return sorted((str(p.relative_to(root)), p.stat().st_size) for p in root.rglob("*")
                  if p.is_file())


def test_every_variant_of_each_map_is_listed_with_its_size_and_its_largest_file(served, capsys):
    served(CITY, TOPO)
    assert main(["maps", "regions"]) == 0
    assert capsys.readouterr().out.splitlines() == LISTED


def test_a_map_in_a_folder_the_device_hides_is_listed_without_reading_that_folder(
        served, device_root, capsys):
    """The files of the map go to .System, which the made-up device does not show: `maps` cannot
    read the map, `maps regions` lists its variants all the same."""
    server = served(CITY)
    before = _device_files(device_root)
    assert not (device_root / ".System").exists()
    assert main(["maps", "regions"]) == 0
    assert capsys.readouterr().out.splitlines() == LISTED[:5]
    assert _device_files(device_root) == before
    assert server.asked == ["maps"]


def test_the_list_is_one_question_kept_and_nothing_is_downloaded_or_activated(served, capsys):
    server = served(CITY, TOPO)
    assert main(["maps", "regions"]) == 0
    assert main(["maps", "regions"]) == 0
    assert server.asked == ["maps"]  # once: the answer is kept, as for `maps`
    assert [url.rsplit("/api/", 1)[-1].split("/")[0] for url in server.sent_to] == [
        "unit-info", "maps"]


def test_the_list_names_no_address_no_identifier_and_no_device(served, capsys, log_file):
    served(CITY, TOPO)
    assert main(["maps", "regions"]) == 0
    said = capsys.readouterr()
    for text in (said.out, said.err, log_file.read_text()):
        for private in ("example.org", "token", "MADEUP-REGION", str(DEVICE_UNIT), "006-D",
                        ".img"):
            assert private not in text


def test_the_list_in_polish(served, capsys):
    served(CITY, TOPO)
    assert main(["--lang", "pl", "maps", "regions"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:3] == [
        "Regiony map dla Test watch według serwera Garmina:",
        "Made-up City Navigator 2027.30: zainstalowana; serwer pozwala ją usunąć",
        f"  {'Made-up Full Continent':48} {'9,0 GB':>9}  największy plik 5,4 GB · plik ponad 4 GiB",
    ]
    assert out[3].endswith("największy plik 1,2 GB · preferowany")
    assert out[5] == "Made-up Topo 2026.11: niezainstalowana"


@pytest.mark.parametrize("state, words", [
    (0, "not installed"), (1, "installed; the server allows removing it"),
    (2, "partly installed; the server allows removing it"),
    (3, "installed, newer than the version Garmin's server has; the server allows removing it")])
def test_the_state_of_a_map_is_the_one_the_server_gives(served, capsys, state, words):
    """Whether the server allows removing it is said of a map the device has."""
    served(offered("Made-up Topo", variant("Made-up Topo", 900), state=state))
    assert main(["maps", "regions"]) == 0
    assert capsys.readouterr().out.splitlines()[1] == f"Made-up Topo 2027.30: {words}"


def test_a_map_the_device_has_that_may_not_be_removed_says_so(served, capsys):
    served(offered("Made-up Topo", variant("Made-up Topo", 900), can_uninstall=False))
    assert main(["maps", "regions"]) == 0
    assert capsys.readouterr().out.splitlines()[1] == (
        "Made-up Topo 2027.30: installed; the server does not allow removing it")
    assert main(["--lang", "pl", "maps", "regions"]) == 0
    assert capsys.readouterr().out.splitlines()[1] == (
        "Made-up Topo 2027.30: zainstalowana; serwer nie pozwala jej usunąć")


def test_a_device_without_maps_is_told_so(served, capsys):
    served()
    assert main(["maps", "regions"]) == 0
    assert capsys.readouterr().out.strip() == "No maps are available for this device."


def test_a_folder_given_with_path_is_listed_too(served, device_root, capsys):
    served(CITY, TOPO)
    assert main(["--path", str(device_root), "maps", "regions"]) == 0
    assert capsys.readouterr().out.splitlines() == LISTED


def test_a_variant_without_a_name_goes_by_its_map_s_and_a_map_without_variants_has_none():
    nameless = variant("", 500)
    found = maps.offers(lower_keys({"maps": [offered("Made-up Topo", nameless),
                                             offered("Made-up Base Map")]}))
    assert [(m.name, [(v.name, v.size, v.largest, v.preferred) for v in m.variants])
            for m in found] == [("Made-up Topo", [("Made-up Topo", 500, 500, False)]),
                                ("Made-up Base Map", [])]
