#!/usr/bin/env python3
"""What a device and Garmin's server say about Garmin's safety cameras on that device, as one
text to read through and pass on. It ONLY READS. Not part of a release.

    python3 tools/safety_cameras_check.py --live          the connected device, Garmin's server
    python3 tools/safety_cameras_check.py --path FOLDER   a copy of a device's files, no server

With the Flatpak, whose Python has the program's modules, the script goes in on standard input:

    flatpak run --command=python3 io.github.tomaszbojanowski.OpenExpress - --live \\
        < safety_cameras_check.py > safety-cameras.txt

What it reads:
  1. GarminDevice.xml: where the device takes safety cameras (folder, extension, direction; any
     other element of that entry by its name only) and where it keeps maps;
  2. the listing of the safety camera folder, the ordinary one and the one of a USB session of
     the program's own, which also shows what the device hides: names, sizes and dates of the
     camera files and of their unlock files (.unl, .gma). No file is opened;
  3. whether a map folder holds the mark Garmin Express leaves after an install (.express);
  4. two answers of Garmin's update server, each asked once: the list of updates and the content
     assigned to the device.

It writes nothing to the device, activates nothing, downloads no file and uses no account. The
text names no unit ID, serial number, e-mail address or download address; of an answer it shows
part numbers, sizes, dates, states, names and counts, and of any other field only its name.
Exit code: 0 the text is written, 1 no device could be read, 2 wrong use."""

from __future__ import annotations

import argparse
import datetime
import logging
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urljoin

if "__file__" in globals():  # piped into the Flatpak's Python it is no file
    _root = Path(__file__).resolve().parents[1]
    if (_root / "openexpress" / "__init__.py").exists() and str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from openexpress import __version__, hidden_folders, paths, service
from openexpress.connect import ApiError, GarminClient
from openexpress.device.storage import (
    DeviceError,
    DeviceNotResponding,
    LocalStorage,
)
from openexpress.device.xmldevice import NS, parse
from openexpress.errors import UserFacingError
from openexpress.settings import Settings, language_tag

TYPE = "Safety_Cameras_PROM_Provider_1"
UNLOCKS = ("unl", "gma")
EXPRESS_MARK = ".express"
XML = "GARMIN/GarminDevice.xml"
# The elements of a <File> entry this check reads or knows to say nothing of the place.
READ_ELEMENTS = frozenset({"File", "Location", "Path", "BaseName", "FileExtension",
                           "TransferDirection", "Specification", "Identifier", "Documentation"})
QUERIES = (
    ("the list of updates", "Rce/ProtobufApi/Units/{unit}/products/updates/{locale}"),
    ("the content assigned to the device",
     "Rce/ProtobufApi/Units/{unit}/Products/Associated/{locale}"),
)
NOT_SHOWN = "(not shown)"
NOTHING_DONE = ("Nothing was written to the device, nothing was activated or downloaded, and no "
                "account was used.")

EMAIL = re.compile(r"[\w.%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
ADDRESS = re.compile(r"\b(?:https?|mtp)://\S+")
LONG_NUMBER = re.compile(r"[0-9]{7,}")
HEX_RUN = re.compile(r"(?<![0-9A-Za-z])[0-9A-Fa-f]{8,16}(?![0-9A-Za-z])")
# A size ("6553600 B") is not private and stays whole.
SIZE = re.compile(r"((?<![0-9A-Za-z])[0-9]+ B(?![0-9A-Za-z]))")


def mask(text: str) -> str:
    """`text` without what tells one device or person from another: e-mail addresses, web and
    device addresses, numbers of 7 digits or more and runs of 8 to 16 hexadecimal characters
    (a unit ID or a serial number, in either form)."""
    text = ADDRESS.sub("<address>", EMAIL.sub("<email>", text))
    parts = SIZE.split(text)  # sizes at the odd places
    return "".join(part if i % 2 else LONG_NUMBER.sub("<masked>", HEX_RUN.sub("<masked>", part))
                   for i, part in enumerate(parts))


# --- GarminDevice.xml --------------------------------------------------------------------------


def _folder(path: str) -> str:
    return path.replace("\\", "/").strip("/")


def other_elements(raw: bytes, datatype: str) -> list[list[str]]:
    """For each <File> entry of the data type, in the order of the file, the names of the
    elements in it that this check does not read."""
    found = []
    for entry in ET.fromstring(raw).iterfind(f"{NS}MassStorageMode/{NS}DataType"):
        if (entry.findtext(NS + "Name") or "").strip() == datatype:
            found += [sorted({el.tag.split("}")[-1] for el in file.iter()} - READ_ELEMENTS)
                      for file in entry.findall(NS + "File")]
    return found


def _place(file) -> str:
    said = [f"folder {_folder(file.path) or '(the top level)'}",
            f"extension {file.extension or '(none)'}", f"direction {file.direction or '(none)'}"]
    if file.basename:
        said.append(f"base name {file.basename}")
    return ", ".join(said)


def declared_lines(device) -> list[str]:
    cameras = [f for f in device.files if f.datatype == TYPE]
    lines = [f"{TYPE}: " + (f"declared, {len(cameras)} place(s)" if cameras else "not declared")]
    for file, others in zip(cameras, other_elements(device.raw, TYPE), strict=True):
        lines.append(f"  {_place(file)}")
        if others:
            lines.append(f"    other elements, names only: {', '.join(others)}")
    maps = [f for f in device.files if "map" in f.datatype.casefold()]
    lines.append("Map data types:" if maps else "Map data types: none declared")
    lines += [f"  {f.datatype}: {_place(f)}" for f in maps]
    return lines


# --- the folders -------------------------------------------------------------------------------


def _ordinary(storage, folder: str):
    """What the ordinary listing shows in the folder; None when it does not show the folder."""
    try:
        real = storage.resolve(folder)
        return None if real is None else storage.list_at(real)
    except DeviceNotResponding:
        raise
    except DeviceError:
        return None


def _session_said(listing, folder: str) -> str:
    if listing.state == hidden_folders.NO_USB:
        return "not read: this Flatpak has no access to USB devices (it needs Flatpak 1.16)"
    if listing.state != hidden_folders.READ:
        return f"not read: {listing.state}"
    return "read" if listing.entries(folder) is not None else "does not show it"


def _when(mtime: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)) if mtime else "no date"


def _rows(ordinary, session) -> list[tuple]:
    """The files of a folder by both listings: (name, size, date, whether only the session
    shows it), by name. The session tells no dates."""
    seen = {e.name.casefold(): e for e in ordinary or [] if not e.is_dir}
    rows = [(e.name, e.size, _when(e.mtime), False) for e in seen.values()]
    rows += [(e.name, e.size, "no date", True) for e in session or []
             if not e.is_dir and e.name.casefold() not in seen]
    return sorted(rows, key=lambda row: row[0].casefold())


def _row_text(row: tuple) -> str:
    name, size, when, hidden = row
    return f"  {name}  {size} B  {when}" + ("  (only the USB session shows it)" if hidden else "")


def folder_lines(ordinary, listing, folder: str, extensions: set[str]) -> list[str]:
    session = listing.entries(folder)
    lines = [f"Folder {folder or '(the top level)'}",
             "  ordinary listing: " + ("read" if ordinary is not None else "does not show it"),
             "  USB session: " + _session_said(listing, folder)]
    rows = _rows(ordinary, session)
    shown = [row for row in rows if row[0].rpartition(".")[2].casefold() in extensions]
    lines += [_row_text(row) for row in shown]
    folders = {e.name.casefold() for e in [*(ordinary or []), *(session or [])] if e.is_dir}
    lines.append(f"  {len(shown)} file(s) listed; {len(rows) - len(shown)} other file(s) and "
                 f"{len(folders)} folder(s) not listed")
    return lines


def mark_line(ordinary, listing, folder: str) -> str:
    session = listing.entries(folder)
    if ordinary is None and session is None:
        return f"  {folder or '(the top level)'}: not read"
    found = [row for row in _rows(ordinary, session) if row[0].casefold() == EXPRESS_MARK]
    return f"  {folder or '(the top level)'}: " + (_row_text(found[0]).strip() if found
                                                    else f"no {EXPRESS_MARK}")


# --- Garmin's server ---------------------------------------------------------------------------

NEVER = re.compile(r"unlock|token|key|password|secret|signature|gma|serial|unitid|email|customer"
                   r"|account|owner|user", re.IGNORECASE)
PART_NUMBER = re.compile(r"[0-9]{3}-[0-9A-Z]{5}-[0-9A-Z]{2}")
DOTNET_DATE = re.compile(r"/Date\((-?[0-9]+)(?:[+-][0-9]{4})?\)/")
ISO_DATE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})(?:[T ]([0-9]{2}:[0-9]{2}(?::[0-9]{2})?))?")


def _part(value):
    return value if isinstance(value, str) and PART_NUMBER.fullmatch(value) else None


def _size(value):
    return f"{value} B" if isinstance(value, int) and value >= 0 else None


def _date(value):
    if not isinstance(value, str):
        return None
    if found := DOTNET_DATE.fullmatch(value):
        when = datetime.datetime.fromtimestamp(int(found.group(1)) / 1000, datetime.UTC)
        return when.strftime("%Y-%m-%d %H:%M UTC")
    if found := ISO_DATE.match(value):
        return " ".join(part for part in found.groups() if part)
    return None


def _state(value):
    if isinstance(value, int):
        return str(value) if 0 <= value < 1000 else None
    return value if isinstance(value, str) and re.fullmatch(r"[\w -]{1,40}", value) else None


def _count(value):
    return str(value) if isinstance(value, int) and 0 <= value < 1_000_000 else None


def _words(value):
    return value if isinstance(value, str) and len(value) <= 200 else None


# Which fields of an answer are shown, by a word of the field's name, and how; the first that
# takes the value shows it.
SHOWN = (
    (re.compile(r"partnumber", re.IGNORECASE), _part),
    (re.compile(r"size|bytes|length", re.IGNORECASE), _size),
    (re.compile(r"date|time|expir|activat", re.IGNORECASE), _date),
    (re.compile(r"state|status", re.IGNORECASE), _state),
    (re.compile(r"id$|days|duration|count|order", re.IGNORECASE), _count),
    (re.compile(r"name|title|description|type|kind|category|locale|language|version",
                re.IGNORECASE), _words),
)
ADDRESS_FIELD = re.compile(r"url|uri|link|href|host", re.IGNORECASE)


def shown(field: str, value) -> str:
    """One value of an answer as the text shows it; NOT_SHOWN for a field it does not know."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if value is None or value == "":
        return "(empty)"
    if ADDRESS_FIELD.search(field):
        return "(an address, not shown)"
    if not NEVER.search(field):
        for words, how in SHOWN:
            if words.search(field) and (said := how(value)) is not None:
                return said
    return NOT_SHOWN


def outline(value, field: str = "", depth: int = 1) -> list[str]:
    """An answer of the server by its fields: each list with its count, each object by its
    fields, each value as `shown` gives it."""
    pad = "  " * depth
    label = f"{field}: " if field else ""
    if isinstance(value, dict):
        if not field:
            return [line for name, inner in value.items()
                    for line in outline(inner, str(name), depth)]
        return [f"{pad}{field}:", *(line for name, inner in value.items()
                                    for line in outline(inner, str(name), depth + 1))]
    if isinstance(value, list):
        lines = [f"{pad}{label}{len(value)} item(s)"]
        for number, item in enumerate(value, 1):
            if isinstance(item, dict):
                lines.append(f"{pad}  {number}.")
                lines += [line for name, inner in item.items()
                          for line in outline(inner, str(name), depth + 2)]
            else:
                lines.append(f"{pad}  {number}. {shown(field, item)}")
        return lines
    return [f"{pad}{label}{shown(field, value)}"]


def server_lines(client, unit_id: int) -> list[str]:
    lines = []
    for what, path in QUERIES:
        locale = language_tag(client.settings.locale)
        lines += ["", f"Garmin's server, {what}",
                  "  GET " + path.format(unit="<unit ID>", locale=locale)]
        url = urljoin(client.settings.hosts["omt"], path.format(unit=unit_id, locale=locale))
        try:
            answer = client._request("GET", url, what, quiet=True, headers=client._omt_headers())
        except ApiError as e:
            lines.append(f"  no answer: {e}")
            continue
        lines.append(f"  HTTP {answer.status_code}, {len(answer.content)} B")
        if not answer.ok or not answer.content.strip():
            continue
        try:
            lines += outline(answer.json())
        except ValueError:
            lines.append("  the answer is not JSON; not shown")
    return lines


# --- the whole text ----------------------------------------------------------------------------


def report(storage, client) -> list[str]:
    """The lines of the text, masked. `client`: None when Garmin's server is not asked."""
    device = parse(storage.read(XML))
    cameras = [f for f in device.files if f.datatype == TYPE]
    camera_folders = sorted({_folder(f.path) for f in cameras})
    map_folders = sorted({_folder(f.path) for f in device.files if "map" in f.datatype.casefold()})
    model = f"{device.description} ({device.part_number}), software {device.software_version_str}"
    lines = ["openExpress safety camera check (it only reads)",
             f"openExpress {__version__}" + (", Flatpak" if paths.in_flatpak() else ""),
             "", f"Device: {model}", "", "GarminDevice.xml", *declared_lines(device)]
    # The ordinary listing first: the session takes the device from the file manager for a while.
    ordinary = {folder: _ordinary(storage, folder) for folder in {*camera_folders, *map_folders}}
    listing = hidden_folders.read(storage, [folder for folder in ordinary if folder],
                                  "the safety camera check")
    extensions = {f.extension.casefold() for f in cameras if f.extension} | set(UNLOCKS)
    for folder in camera_folders:
        lines += ["", *folder_lines(ordinary[folder], listing, folder, extensions)]
    lines += ["", f"The mark of Garmin Express ({EXPRESS_MARK}) in the map folders"]
    lines += ([mark_line(ordinary[folder], listing, folder) for folder in map_folders]
              or ["  no map folder"])
    if client is None:
        lines += ["", "Garmin's server: not asked"]
    else:
        lines += server_lines(client, device.unit_id)
    lines += ["", NOTHING_DONE]
    return [mask(line) for line in lines]


class _Masked(logging.Filter):
    """What the program's modules warn of on the terminal names no device either."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = mask(record.getMessage()), ()
        return True


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="What a device and Garmin's server say about "
                                     "Garmin's safety cameras on it. It only reads.")
    parser.add_argument("--live", action="store_true",
                        help="read the connected device and ask Garmin's server")
    parser.add_argument("--path", metavar="FOLDER",
                        help="read a copy of a device's files; the server is not asked")
    args = parser.parse_args(argv)
    if args.live == bool(args.path):
        parser.error("give --live or --path FOLDER")
    handler = logging.StreamHandler()
    handler.addFilter(_Masked())
    logging.basicConfig(level=logging.WARNING, handlers=[handler])
    try:
        if args.path:
            storage, client = LocalStorage(Path(args.path)), None
        else:
            storage = service.open_device_or_drive(
                wait=True, notify=lambda line: print(line, file=sys.stderr, flush=True))
            client = GarminClient(Settings.load())
        lines = report(storage, client)
    except UserFacingError as e:
        print(mask(str(e)), file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
