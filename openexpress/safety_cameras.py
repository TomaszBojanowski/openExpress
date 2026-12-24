"""Garmin's safety cameras (Cyclops) on a navigator: the subscriptions Garmin's server lists for
the device, each with its regions, and where each region goes on the device. The server knows
the device by its unit ID alone, so no account is used. A region is one file named after its
part number, in the folder the device declares for the data type, with its unlock files (UNLOCKS)
beside it under the same name.

Before anything is written, the device's folder is copied to this computer (Run), so that the
files of a region can be put back as they were (restore): the old file and its old unlock files
together."""

from __future__ import annotations

import hashlib
import json
import logging
import posixpath
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from openexpress import applog, download, paths
from openexpress.connect import ApiError, unexpected_answer_text
from openexpress.device import whole_reads
from openexpress.device.storage import DeviceError, DeviceNotResponding, Storage
from openexpress.device.xmldevice import GarminDevice
from openexpress.errors import UserFacingError
from openexpress.i18n import _
from openexpress.progress import Step, byte_steps, say_to

log = logging.getLogger(__name__)

DATATYPE = "Safety_Cameras_PROM_Provider_1"
# A region's part number names its file on the device and on this computer.
PART_NUMBER = re.compile(r"[0-9]{3}-[0-9A-Z]{5}-[0-9A-Z]{2}")
UNLOCKS = ("unl", "gma")
# In the folder the program keeps of a device, its updates of safety cameras (Run).
FOLDER = "safety-cameras"
COPY_LIST = "copy.json"
STATE = "state.json"


class SafetyCameraError(UserFacingError):
    pass

TO_UPDATE = "to update"
UP_TO_DATE = "up to date"
REINSTALL = "marked to reinstall"
NOT_TAKEN = "not for this device"


@dataclass(frozen=True)
class Region:
    """A region of a subscription as the list of updates gives it."""

    subscription: str  # the part number of its subscription
    number: int
    part_number: str
    size: int
    reinstall: bool
    datatypes: tuple[str, ...]
    url: str = field(repr=False)  # carries a token: never shown or logged


@dataclass(frozen=True)
class Subscription:
    name: str
    part_number: str
    license_url: str
    regions: tuple[Region, ...]


@dataclass(frozen=True)
class Listed:
    """A region on a device: `path` of its file there (None: the device takes no such data)
    and the size that file has now (None: not there)."""

    region: Region
    path: str | None
    there: int | None

    @property
    def state(self) -> str:
        if self.path is None:
            return NOT_TAKEN
        if self.region.reinstall:
            return REINSTALL
        # Garmin gives no version of a region: the file of the same size is taken for the same.
        return UP_TO_DATE if self.there == self.region.size else TO_UPDATE


def taken_by(device: GarminDevice) -> bool:
    """Whether the device declares a folder for Garmin's safety cameras."""
    return bool(device.targets(DATATYPE))


def _whole(value) -> bool:
    return type(value) is int and value >= 0


def _region(subscription: str, raw) -> Region:
    part, nodes = raw["contentpartnumber"], raw["devicenodes"]
    url = raw.get("tokenizeddownloadurl") or ""
    if not (isinstance(part, str) and PART_NUMBER.fullmatch(part) and _whole(raw["regionid"])
            and _whole(raw["sizeinbytes"]) and isinstance(nodes, list)
            and isinstance(url, str) and (not url or url.startswith(("https://", "http://")))):
        raise ValueError(part)
    return Region(subscription, raw["regionid"], part, raw["sizeinbytes"],
                  raw["isreinstall"] is True, tuple(str(node) for node in nodes), url)


def subscriptions(answer: dict) -> list[Subscription]:
    """The subscriptions of the list of updates (GarminClient.safety_camera_updates). An answer
    that does not read as one in every region is refused whole: nothing of it is guessed."""
    try:
        return [Subscription(str(raw["name"]), str(raw["partnumber"]),
                             str(raw.get("eulaurl") or ""),
                             tuple(_region(str(raw["partnumber"]), region)
                                   for region in raw["regionsupdatedetails"]))
                for raw in answer.get("safetycameraupdatedetails") or []]
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise ApiError(unexpected_answer_text(_("Safety camera check"))) from e


def _path(device: GarminDevice, region: Region) -> str | None:
    """Where the region's file goes on the device: the folder and the extension the device
    declares for one of the region's data types."""
    for datatype in region.datatypes:
        for target in device.targets(datatype):
            if target.extension:
                folder = target.path.replace("\\", "/").strip("/")
                return posixpath.join(folder, f"{region.part_number}.{target.extension}")
    return None


def listed(storage: Storage, device: GarminDevice,
           found: list[Subscription]) -> list[Listed]:
    """Every region of the subscriptions on this device, by its number. A region two
    subscriptions list is one file: taken once, of the first."""
    regions = {}
    for subscription in found:
        for region in subscription.regions:
            regions.setdefault(region.part_number, region)
    paths = {part: _path(device, region) for part, region in regions.items()}
    sizes = storage.sizes([path for path in paths.values() if path is not None])
    return sorted((Listed(region, paths[part], sizes.get(paths[part]))
                   for part, region in regions.items()), key=lambda r: r.region.number)


def state_text(state: str) -> str:
    """The state of a region in the list, as the user reads it."""
    return {
        TO_UPDATE: _("update available"),
        UP_TO_DATE: _("up to date"),
        # TRANSLATORS: state of a region of safety cameras in `openexpress safety-cameras`:
        # Garmin's server offers it only for installing again, and openExpress does not update it
        REINSTALL: _("marked to reinstall; left out"),
        # TRANSLATORS: state of a region of safety cameras in `openexpress safety-cameras`: the
        # device has no folder for this kind of file
        NOT_TAKEN: _("not for this device"),
    }[state]


# --- on this computer ---------------------------------------------------------------------------


class Run:
    """One update of a device's safety cameras as this computer keeps it, in a folder of its own
    in the program's data of the device, open to this user only: `copy`, every file of the
    device's folder as it was before the update, with COPY_LIST (name, size, SHA-256; written
    last, so a copy without it is not whole); `new`, the files to write; STATE, the regions the
    update came to and how far each got. Nothing of it goes to the log or to a report."""

    def __init__(self, where: Path):
        self.where = where
        self.copy, self.new = where / "copy", where / "new"

    @classmethod
    def begin(cls, unit_id: int) -> Run:
        """A new one, named after the moment (UTC), so that the names sort by time."""
        folder = paths.device_dir(unit_id) / FOLDER
        paths.make_private_dir(folder)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(time.time()))
        taken = {entry.name for entry in folder.iterdir()}
        name = next(name for name in (stamp, *(f"{stamp}-{n}" for n in range(2, 1000)))
                    if name not in taken)
        run = cls(folder / name)
        for made in (run.where, run.copy, run.new):
            paths.make_private_dir(made)
        return run

    @classmethod
    def latest(cls, unit_id: int) -> Run | None:
        """The newest one of the device with a whole copy; None: there is none."""
        try:
            found = sorted(entry for entry in (paths.device_dir(unit_id) / FOLDER).iterdir())
        except OSError:
            return None
        whole = [run for run in map(cls, found) if run.copied() is not None]
        return whole[-1] if whole else None

    def copied(self) -> dict | None:
        """The list of the copy: `folder` (the device's), `at` (when, in seconds) and `files`
        (by name, each with its `size` and `sha256`); None while the copy is not whole."""
        return paths.read_json_object(self.where / COPY_LIST)

    def regions(self) -> dict[str, dict]:
        """The regions the update came to, by part number: each with its `number`, the `path`
        of its file on the device and its `step`."""
        return (paths.read_json_object(self.where / STATE) or {}).get("regions", {})

    def note(self, region: Listed, step: str) -> None:
        regions = self.regions()
        regions[region.region.part_number] = {"number": region.region.number,
                                              "path": region.path, "step": step}
        paths.write_private(self.where / STATE, json.dumps({"regions": regions}, indent=1))


def fetch(http, regions: list[Listed], run: Run, progress=None) -> None:
    """The file of each region downloaded into `run`, its size checked (Garmin gives no
    checksum). The first that fails stops the rest (download.DownloadError)."""
    # TRANSLATORS: a step of an update of safety cameras ("… · 1.2 MB of 3.4 MB")
    head = _("Downloading safety cameras")
    total, before = sum(r.region.size for r in regions), 0
    for r in regions:
        download.fetch_sized(r.region.url, run.new / posixpath.basename(r.path), r.region.size,
                             http, byte_steps(progress, head, before=before, total=total))
        before += r.region.size


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(storage: Storage, real_path: str) -> bytes:
    entry = storage.info(real_path)
    return whole_reads.whole_file(storage, real_path, entry.size if entry else None)


def copy_folder(storage: Storage, folder: str, run: Run, progress=None) -> tuple[int, int]:
    """Every file of the device's `folder` copied into `run`, each read whole, in the size the
    device lists, then the list of them written: how many files and bytes. The folders in it
    are not copied (nothing here writes to them); a folder that is not there is a copy of no
    file. A file that cannot be copied so stops it, and the copy is not whole."""
    say = say_to(progress)
    # TRANSLATORS: a step of an update of safety cameras: the device's folder ({folder}, e.g.
    # POI) is copied to this computer before anything is written ("… · 3 of 43")
    head = _("Copying the folder {folder} to this computer").format(folder=folder)
    files, total = {}, 0
    try:
        real = storage.resolve(folder, strict=True)
        entries = ([] if real is None
                   else [entry for entry in storage.list_at(real) if not entry.is_dir])
        for n, entry in enumerate(entries, 1):
            say(Step(head, n, len(entries)))
            data = _read(storage, posixpath.join(real, entry.name))
            if len(data) != entry.size or not paths.is_safe_component(entry.name):
                log.warning("safety cameras: a file of the folder read as %s, listed as %s, or "
                            "under a name this computer cannot use; the copy stops",
                            applog.size(len(data)), applog.size(entry.size))
                # TRANSLATORS: why the copy of the device's folder failed; fills {error} of "The
                # folder {folder} could not be copied to this computer ({error})…"
                raise DeviceError(_("one of its files could not be read whole"))
            paths.write_private(run.copy / entry.name, data)
            files[entry.name] = {"size": len(data), "sha256": _sha256(data)}
            total += len(data)
    except DeviceNotResponding:
        raise
    except DeviceError as e:
        raise SafetyCameraError(
            _("The folder {folder} could not be copied to this computer ({error}). Nothing was "
              "activated or written.").format(folder=folder, error=e)) from e
    paths.write_private(run.where / COPY_LIST, json.dumps(
        {"folder": folder, "at": int(time.time()), "files": files}, indent=1))
    log.info("safety cameras: the device's folder copied to this computer: %d file(s), %s",
             len(files), applog.size(total))
    return len(files), total


# --- putting back -------------------------------------------------------------------------------


def _files(path: str) -> list[str]:
    """The file of a region at `path` and its unlock files, in the order they are written."""
    stem = path.rpartition(".")[0]
    return [path, *(f"{stem}.{extension}" for extension in UNLOCKS)]


def to_restore(storage: Storage, run: Run) -> list[tuple[str, str | None]]:
    """What `restore` would do: of the files of the regions `run` came to, those that differ on
    the device from its copy, each with the name of its copy; None for a file the copy does not
    have (the update wrote it: it is removed). No other file of the folder is looked at."""
    files = run.copied()["files"]
    names = {name.casefold(): name for name in files}
    differ = []
    for region in run.regions().values():
        for path in _files(region["path"]):
            name = names.get(posixpath.basename(path).casefold())
            real = storage.resolve(path)
            if name is None:
                if real is not None:
                    differ.append((path, None))
            elif real is None or _sha256(_read(storage, real)) != files[name]["sha256"]:
                differ.append((path, name))
    return differ


def restore(storage: Storage, run: Run, progress=None) -> list[tuple[str, str | None]]:
    """The files of the regions `run` came to made as its copy has them (to_restore), a region's
    old file and its old unlock files together, each read back; what was done. Done again after
    a failure it goes on where it stopped; Garmin's server is not asked."""
    say = say_to(progress)
    plan = to_restore(storage, run)
    files = run.copied()["files"]
    try:
        for n, (path, name) in enumerate(plan, 1):
            # TRANSLATORS: a step of `openexpress safety-cameras restore` ("… · 2 of 3")
            say(Step(_("Restoring the previous safety camera files"), n, len(plan)))
            if name is None:
                storage.delete(path)
                continue
            real = storage.write_file_checked(path, run.copy / name)
            if _sha256(_read(storage, real)) != files[name]["sha256"]:
                raise DeviceError(_("Write verification of {path} failed").format(path=real))
    except DeviceNotResponding:
        raise
    except DeviceError as e:
        raise SafetyCameraError(
            _("Not every file could be put back ({error}). Run the command again: it goes on "
              "where it stopped.").format(error=e)) from e
    log.info("safety cameras: %d file(s) of %d region(s) put back from the copy", len(plan),
             len(run.regions()))
    return plan
