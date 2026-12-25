"""`openexpress maps regions`: every map of Garmin's answer with all the variants the server
lists for it, read from the answer alone; with --files also the files of each variant, the
variant the device's GarminDevice.xml says it has, and the cleanup rules of the answer. A made-up
device in a folder and a made-up map server (fakes.MapServer); every name, size, part number and
address is made up."""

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


def offered(name, *variants, state=1, can_uninstall=True, version=(2027, 30), old=()):
    """A map as the map server lists it, with its install options and the old files it lists to
    remove, each (path on the device, size or None, part number or None)."""
    return {"displayName": name, "mapType": "CityNavigator", "installationState": state,
            "isReinstall": False, "canUninstall": can_uninstall,
            "release": {"majorVersion": version[0], "minorVersion": version[1]},
            "downloadHosts": {"foregroundPrimaryHost": HOST, "failoverHosts": []},
            "filesToRemove": [{"fileName": path, **({} if size is None else {"sizeInBytes": size}),
                               **({} if part is None else {"partNumber": part})}
                              for path, size, part in old],
            "installOptions": list(variants)}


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


# --- `maps regions --files`: the files of each variant, the variant on the device ---


def region(name, image, *files, preferred=False):
    """An install option with its map image's part number and its files, each (path on the
    device, size, part number, what tells its contents apart)."""
    return {"displayName": name, "isPreferred": preferred,
            "previewUrl": f"{HOST}preview.png",
            "identifier": {"regionPartNumber": "010-MADEUP-REGION", "unitId": DEVICE_UNIT,
                           "mapImagePartNumber": image,
                           "activationRequestCode": "MADE-UP-REQUEST-CODE"},
            "files": [{"fileName": path, "dataType": "MapPrimary", "partNumber": part,
                       "deliverableOptions": [{"type": 1, "url": f"{part}.img?token=secret",
                                               "md5": f"{contents:032X}", "sizeInBytes": size}]}
                      for path, size, part, contents in files]}


FOLDER = ".System/Map"
SEARCH = (f"{FOLDER}/D0099010A.img", 80_000_000, "006-D0099-01", 0x99)  # the same in two
ISLANDS = region("Made-up Islands", "006-D0010-28",
                 (f"{FOLDER}/D0010280A.img", 1_100_000_000, "006-D0010-28", 0x10), SEARCH,
                 (f"{FOLDER}/Buildings.img", 20_000_000, "006-D0098-03", 0x983), preferred=True)
CONTINENT = region("Made-up Full Continent", "006-D0020-28",
                   (f"{FOLDER}/D0020280A.img", 3_800_000_000, "006-D0020-28", 0x20), SEARCH,
                   (f"{FOLDER}/Buildings.img", 600_000_000, "006-D0098-04", 0x984))
PENINSULA = region("Made-up Peninsula", "006-D0030-28",
                   (f"{FOLDER}/D0030280A.img", 2_500_000_000, "006-D0030-28", 0x30))
# What the server lists to remove of a map the device has: the files of the variant there.
OLD = tuple((path, size, part) for path, size, part, _contents in
            ((f"{FOLDER}/D0010280A.img", 1_100_000_000, "006-D0010-28", 0x10), SEARCH,
             (f"{FOLDER}/Buildings.img", 20_000_000, "006-D0098-03", 0x983)))
ROADS = offered("Made-up City Navigator", ISLANDS, CONTINENT, PENINSULA, old=OLD)
ON_DEVICE = "  On the device, by GarminDevice.xml: "
SAME_NAMES = "  Files with the same name in several variants:"
DEVICE_LISTS = "  GarminDevice.xml lists, under the part numbers of these files:"
OLD_FILES = "  Old files Garmin's server lists to remove when the map is installed:"
ELSE_LISTED = ("GarminDevice.xml also lists, in the folders of these maps, under part numbers "
               "Garmin's server does not name:")
NOTHING_ELSE = "GarminDevice.xml lists nothing else in the folders of these maps"
NO_RULES = "Cleanup rules of Garmin's server: none"


def row(path, size, part):
    """The line of a file of a variant."""
    return f"    {path:46} {size:>9}  {part}"


def said_by_device(part, version, path):
    """The line of a file GarminDevice.xml lists."""
    return f"    {part:14} {version:>7}  {path}"


WITH_FILES = [
    "Map regions for Test watch, as Garmin's server lists them:",
    "Made-up City Navigator 2027.30: installed; the server allows removing it",
    f"  {'Made-up Islands':48} {'1.2 GB':>9}  largest file 1.1 GB · preferred",
    "    map part number 006-D0010-28",
    row(f"{FOLDER}/D0010280A.img", "1.1 GB", "006-D0010-28"),
    row(f"{FOLDER}/D0099010A.img", "80.0 MB", "006-D0099-01"),
    row(f"{FOLDER}/Buildings.img", "20.0 MB", "006-D0098-03"),
    f"  {'Made-up Full Continent':48} {'4.5 GB':>9}  largest file 3.8 GB",
    "    map part number 006-D0020-28",
    row(f"{FOLDER}/D0020280A.img", "3.8 GB", "006-D0020-28"),
    row(f"{FOLDER}/D0099010A.img", "80.0 MB", "006-D0099-01"),
    row(f"{FOLDER}/Buildings.img", "600.0 MB", "006-D0098-04"),
    f"  {'Made-up Peninsula':48} {'2.5 GB':>9}  largest file 2.5 GB",
    "    map part number 006-D0030-28",
    row(f"{FOLDER}/D0030280A.img", "2.5 GB", "006-D0030-28"),
    ON_DEVICE + "Made-up Islands",
    OLD_FILES,
    row(f"{FOLDER}/D0010280A.img", "1.1 GB", "006-D0010-28"),
    row(f"{FOLDER}/D0099010A.img", "80.0 MB", "006-D0099-01"),
    row(f"{FOLDER}/Buildings.img", "20.0 MB", "006-D0098-03"),
    SAME_NAMES,
    f"    {FOLDER}/D0099010A.img: Made-up Islands, Made-up Full Continent · the same file",
    f"    {FOLDER}/Buildings.img: Made-up Islands, Made-up Full Continent · different files",
    DEVICE_LISTS,
    said_by_device("006-D0010-28", "28.00", f"{FOLDER}/D0010280A.img"),
    said_by_device("006-D0099-01", "1.00", f"{FOLDER}/D0099010A.img"),
    ELSE_LISTED,
    "  " + said_by_device("006-D0077-05", "5.00", f"{FOLDER}/D0077050A.img").strip(),
    NO_RULES,
]


@pytest.fixture
def lists(device_root):
    """lists(*entries): the GarminDevice.xml of the made-up device lists `entries` too, each
    (part number, version, folder, file name)."""
    def add(*entries):
        xml = device_root / "GARMIN" / "GarminDevice.xml"
        added = "".join(
            f"<UpdateFile><PartNumber>{part}</PartNumber><Version><Major>{version.split('.')[0]}"
            f"</Major><Minor>{version.split('.')[1]}</Minor></Version><Path>{folder}</Path>"
            f"<FileName>{name}</FileName></UpdateFile>"
            for part, version, folder, name in entries)
        xml.write_text(xml.read_text().replace("</MassStorageMode>", added + "</MassStorageMode>"))

    return add


ISLANDS_LISTED = ("006-D0010-28", "28.00", FOLDER, "D0010280A.img")
SEARCH_LISTED = ("006-D0099-01", "1.00", FOLDER, "D0099010A.img")
TERRAIN_LISTED = ("006-D0077-05", "5.00", FOLDER, "D0077050A.img")  # no file of the answer


def test_files_lists_the_files_of_each_variant_and_what_the_device_says_of_them(
        served, lists, capsys):
    lists(ISLANDS_LISTED, SEARCH_LISTED, TERRAIN_LISTED)
    served(ROADS)
    assert main(["maps", "regions", "--files"]) == 0
    assert capsys.readouterr().out.splitlines() == WITH_FILES


def test_without_files_the_list_is_as_it_was(served, lists, capsys):
    lists(ISLANDS_LISTED, SEARCH_LISTED)
    served(ROADS)
    assert main(["maps", "regions"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        *WITH_FILES[:3], WITH_FILES[7], WITH_FILES[12]]


def test_a_map_without_old_files_to_remove_says_so(served, capsys):
    served(offered("Made-up City Navigator", ISLANDS, PENINSULA))
    assert main(["maps", "regions", "--files"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert OLD_FILES + " none" in out
    assert OLD_FILES not in out


def test_an_old_file_without_a_size_or_a_part_number_is_listed_by_its_path(served, capsys):
    served(offered("Made-up City Navigator", ISLANDS,
                   old=[(f"{FOLDER}/D0010270A.gma", None, None),
                        ("Map\\OLD.img", 5_000_000, None)]))
    assert main(["maps", "regions", "--files"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[out.index(OLD_FILES) + 1:][:2] == [
        f"    {FOLDER}/D0010270A.gma", row("Map/OLD.img", "5.0 MB", "").rstrip()]


def else_listed(capsys):
    """The lines of what the device lists besides, after the last `maps regions --files`."""
    out = capsys.readouterr().out.splitlines()
    if NOTHING_ELSE in out:
        assert ELSE_LISTED not in out
        return []
    return out[out.index(ELSE_LISTED) + 1:-1]


def test_what_the_device_lists_besides_is_only_in_the_folders_of_the_maps(
        served, lists, capsys):
    """Not a file of the answer (the search file), not an old file it lists to remove (its
    older version), not a file of another folder; one whose part number has no version at its
    end is listed as it is."""
    lists(SEARCH_LISTED, ("006-D0010-27", "27.50", FOLDER, "D0010270A.img"),
          ("006-D0077-05", "5.00", "Garmin", "D0077050A.img"),
          ("ODD", "1.00", FOLDER.upper(), "odd.img"))
    served(ROADS)
    assert main(["maps", "regions", "--files"]) == 0
    assert else_listed(capsys) == ["  " + said_by_device(
        "ODD", "1.00", f"{FOLDER.upper()}/odd.img").strip()]


def test_the_folder_of_an_old_file_is_a_folder_of_the_maps_too(served, lists, capsys):
    lists(("006-D0077-05", "5.00", "Map", "D0077050A.img"))
    served(offered("Made-up City Navigator", ISLANDS, old=[("Map/OLD.img", 5_000_000, None)]))
    assert main(["maps", "regions", "--files"]) == 0
    assert else_listed(capsys) == ["  " + said_by_device(
        "006-D0077-05", "5.00", "Map/D0077050A.img").strip()]


def test_a_device_that_lists_nothing_else_in_the_folders_of_the_maps_says_so(
        served, lists, capsys):
    lists(ISLANDS_LISTED, SEARCH_LISTED)
    served(ROADS)
    assert main(["maps", "regions", "--files"]) == 0
    assert else_listed(capsys) == []


def on_device(capsys):
    """What the last `maps regions --files` said is on the device; None: it said nothing."""
    found = [line for line in capsys.readouterr().out.splitlines() if line.startswith(ON_DEVICE)]
    assert len(found) <= 1
    return found[0][len(ON_DEVICE):] if found else None


def test_the_variant_on_the_device_is_the_one_whose_map_part_number_the_device_lists(
        served, lists, capsys):
    """In any version of the map image: an older one has another end of its part number."""
    lists(("006-D0020-27", "27.50", FOLDER, "D0020270A.img"), SEARCH_LISTED)
    served(ROADS)
    assert main(["maps", "regions", "--files"]) == 0
    assert on_device(capsys) == "Made-up Full Continent"


NO_VARIANT = "not known (it lists the map part number of no variant)"
SEVERAL = "not known (it lists the map part numbers of more than one variant)"


@pytest.mark.parametrize("listed, said", [
    ((), NO_VARIANT),
    ((SEARCH_LISTED,), NO_VARIANT),  # a file of two variants, the map image of none
    ((("006-D0010-28", "0.00", FOLDER, "D0010280A.img"),), NO_VARIANT),  # listed, not there
    ((ISLANDS_LISTED, ("006-D0030-28", "28.00", FOLDER, "D0030280A.img")), SEVERAL),
])
def test_without_one_clear_answer_the_variant_on_the_device_is_not_known(
        served, lists, capsys, listed, said):
    lists(*listed)
    served(ROADS)
    assert main(["maps", "regions", "--files"]) == 0
    assert on_device(capsys) == said


def test_two_variants_with_one_map_part_number_are_not_told_apart(served, lists, capsys):
    lists(ISLANDS_LISTED)
    twin = region("Made-up Twin", "006-D0010-28",
                  (f"{FOLDER}/D0010280A.img", 1_100_000_000, "006-D0010-28", 0x10))
    served(offered("Made-up City Navigator", ISLANDS, twin))
    assert main(["maps", "regions", "--files"]) == 0
    assert on_device(capsys) == SEVERAL


def test_a_variant_without_a_map_part_number_says_so_and_is_never_the_one_on_the_device(
        served, lists, capsys):
    lists(ISLANDS_LISTED)
    nameless = region("Made-up Islands", None,
                      (f"{FOLDER}/D0010280A.img", 1_100_000_000, "006-D0010-28", 0x10))
    served(offered("Made-up City Navigator", nameless))
    assert main(["maps", "regions", "--files"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[3] == "    no map part number given"
    assert ON_DEVICE + NO_VARIANT in out


def test_of_a_map_the_server_calls_not_installed_nothing_is_said_to_be_on_the_device(
        served, capsys):
    served(offered("Made-up City Navigator", ISLANDS, CONTINENT, state=0))
    assert main(["maps", "regions", "--files"]) == 0
    assert on_device(capsys) is None


def test_variants_without_a_file_name_in_common_say_so(served, capsys):
    served(offered("Made-up City Navigator", ISLANDS, PENINSULA))
    assert main(["maps", "regions", "--files"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "  Files with the same name in several variants: none" in out
    assert SAME_NAMES not in out


def test_of_a_map_with_one_variant_nothing_is_said_of_file_names_in_common(served, capsys):
    served(offered("Made-up City Navigator", ISLANDS))
    assert main(["maps", "regions", "--files"]) == 0
    assert not [line for line in capsys.readouterr().out.splitlines()
                if line.startswith(SAME_NAMES)]


def test_a_file_name_is_the_same_whatever_its_case(served, capsys):
    shouting = region("Made-up Peninsula", "006-D0030-28",
                      (f"{FOLDER}/BUILDINGS.IMG", 20_000_000, "006-D0098-03", 0x983))
    served(offered("Made-up City Navigator", ISLANDS, shouting))
    assert main(["maps", "regions", "--files"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[out.index(SAME_NAMES) + 1] == (
        f"    {FOLDER}/Buildings.img: Made-up Islands, Made-up Peninsula · the same file")


def test_a_device_that_lists_none_of_the_files_says_so(served, capsys):
    served(ROADS)
    assert main(["maps", "regions", "--files"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "  GarminDevice.xml lists none of the part numbers of these files" in out
    assert DEVICE_LISTS not in out


def test_the_cleanup_rules_of_the_server_are_listed(served, capsys):
    served(ROADS).rules[:] = [
        {"description": "old unlocks", "path": "Garmin", "externalPath": None,
         "fileMatch": "OLD*.gma"},
        {"description": "old maps", "path": ".System/Map", "externalPath": "Map",
         "fileMatch": None}]
    assert main(["maps", "regions", "--files"]) == 0
    assert capsys.readouterr().out.splitlines()[-3:] == [
        "Cleanup rules of Garmin's server (folder, folder on a memory card, files):",
        "  Garmin  -  OLD*.gma",
        "  .System/Map  Map  -"]


def test_files_reads_one_answer_and_changes_nothing(served, lists, device_root, capsys):
    """Nothing downloaded or activated, no folder the device hides asked for (served), the
    device as it was."""
    lists(ISLANDS_LISTED)
    server = served(ROADS)
    before = _device_files(device_root)
    assert main(["maps", "regions", "--files"]) == 0
    assert main(["maps", "regions", "--files"]) == 0
    assert server.asked == ["maps"]
    assert [url.rsplit("/api/", 1)[-1].split("/")[0] for url in server.sent_to] == [
        "unit-info", "maps"]
    assert _device_files(device_root) == before


def test_files_names_no_address_no_key_and_no_device(served, lists, capsys, log_file):
    """Fit to paste in a public place: no download address, nothing an activation sends, no
    check sum, no Unit ID."""
    lists(ISLANDS_LISTED, SEARCH_LISTED, TERRAIN_LISTED)
    served(ROADS).rules[:] = [{"description": "old unlocks", "path": "Garmin",
                               "externalPath": None, "fileMatch": "OLD*.gma"}]
    assert main(["maps", "regions", "--files"]) == 0
    said = capsys.readouterr()
    assert said.out.splitlines()[:-2] == WITH_FILES[:-1]
    for text in (said.out, said.err, log_file.read_text()):
        for private in ("example.org", "token", "secret", "MADEUP-REGION", "REQUEST-CODE",
                        str(DEVICE_UNIT), f"{0x10:032X}", f"{0x10:032x}", "preview"):
            assert private not in text


def test_files_of_a_folder_given_with_path(served, lists, device_root, capsys):
    lists(ISLANDS_LISTED, SEARCH_LISTED, TERRAIN_LISTED)
    served(ROADS)
    assert main(["--path", str(device_root), "maps", "regions", "--files"]) == 0
    assert capsys.readouterr().out.splitlines() == WITH_FILES


def test_files_in_polish(served, lists, capsys):
    lists(ISLANDS_LISTED, SEARCH_LISTED, TERRAIN_LISTED)
    served(ROADS).rules[:] = [{"description": "old unlocks", "path": "Garmin",
                               "externalPath": None, "fileMatch": "OLD*.gma"}]
    assert main(["--lang", "pl", "maps", "regions", "--files"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[3] == "    numer części mapy 006-D0010-28"
    assert out[4] == row(f"{FOLDER}/D0010280A.img", "1,1 GB", "006-D0010-28")
    assert out[15:17] == [
        "  Na urządzeniu według GarminDevice.xml: Made-up Islands",
        "  Stare pliki, które serwer Garmina każe usunąć przy instalacji mapy:"]
    assert out[20:25] == [
        "  Pliki o tej samej nazwie w kilku wariantach:",
        f"    {FOLDER}/D0099010A.img: Made-up Islands, Made-up Full Continent · ten sam plik",
        f"    {FOLDER}/Buildings.img: Made-up Islands, Made-up Full Continent · różne pliki",
        "  GarminDevice.xml wymienia pod numerami części tych plików:",
        said_by_device("006-D0010-28", "28.00", f"{FOLDER}/D0010280A.img"),
    ]
    besides = ("W folderach tych map GarminDevice.xml wymienia też, pod numerami części, których "
               "serwer Garmina nie podaje:")
    assert out[-4:] == [
        besides,
        "  " + said_by_device("006-D0077-05", "5.00", f"{FOLDER}/D0077050A.img").strip(),
        "Reguły porządkowe serwera Garmina (folder, folder na karcie pamięci, pliki):",
        "  Garmin  -  OLD*.gma"]


def test_in_polish_what_is_not_known_or_not_there_is_said_too(served, capsys):
    served(offered("Made-up City Navigator", ISLANDS, PENINSULA))
    assert main(["--lang", "pl", "maps", "regions", "--files"]) == 0
    not_known = ("  Na urządzeniu według GarminDevice.xml: nie wiadomo (plik nie wymienia numeru "
                 "części mapy żadnego wariantu)")
    assert capsys.readouterr().out.splitlines()[-6:] == [
        not_known,
        "  Stare pliki, które serwer Garmina każe usunąć przy instalacji mapy: brak",
        "  Pliki o tej samej nazwie w kilku wariantach: brak",
        "  GarminDevice.xml nie wymienia żadnego numeru części tych plików",
        "W folderach tych map GarminDevice.xml nie wymienia niczego więcej",
        "Reguły porządkowe serwera Garmina: brak"]


def test_the_offers_carry_the_files_and_the_map_part_number_of_each_variant():
    found = maps.offers(lower_keys({"maps": [ROADS], "directoriesToRemove": []}))
    islands = found[0].variants[0]
    assert islands.image == "006-D0010-28"
    assert [(f.path, f.size, f.part_number) for f in islands.files] == [
        (f"{FOLDER}/D0010280A.img", 1_100_000_000, "006-D0010-28"),
        (f"{FOLDER}/D0099010A.img", 80_000_000, "006-D0099-01"),
        (f"{FOLDER}/Buildings.img", 20_000_000, "006-D0098-03")]
    assert [(f.path, f.size, f.part_number) for f in found[0].old_files] == list(OLD)
    assert found[0].cleanup_rules == ()
