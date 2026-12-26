"""Garmin's safety cameras (Cyclops) on a navigator: the subscriptions Garmin's server lists for
the device, each with its regions, and where each region goes on the device. The server knows
the device by its unit ID alone, so no account is used. A region is one file named after its
part number, in the folder the device declares for the data type, with its unlock files (UNLOCKS)
beside it under the same name.

An update (update) activates each region on Garmin's server, which gives the unlock of its file
for this device. An activation stays on the server and nobody knows whether their number is
limited, so each is sent once and never again on the program's own: not after an error, and
not after an answer that did not come. Before anything is activated or written, the device's
folder is copied to this computer (Run), so that the files of a region can be put back as they
were (restore): the old file and its old unlock files together."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import posixpath
import re
import shutil
import time
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from openexpress import applog, awake, download, hidden_folders, paths
from openexpress.connect import ApiError, NetworkError, unexpected_answer_text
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
# Room kept free on the device besides the files of an update.
SPACE_MARGIN = 2 * 1024 * 1024

TO_UPDATE = "to update"
UP_TO_DATE = "up to date"
REINSTALL = "marked to reinstall"
NOT_TAKEN = "not for this device"
WAITS = "activated, waits to be written"
UNANSWERED = "activation sent, outcome not known"

# How far an update came with a region (Run.note). SENT is noted before the request leaves, so
# that an activation whose answer never came, or that the end of the program cut, still shows.
SENT = "sent"
ACTIVATED = "activated"
CHECKED = "checked"


class SafetyCameraError(UserFacingError):
    pass


class RecordDamaged(SafetyCameraError):
    """A file a Run keeps on this computer (COPY_LIST, STATE) is not as the program writes it:
    changed by hand, or cut. What its update did is then not known (an activation of it may
    wait to be written, or have an outcome nobody knows), so nothing is updated or restored
    for the device. The file is the user's to fix or to move away: nothing here removes it."""


class RegionNotWritten(SafetyCameraError):
    """The files of an activated region did not all get to the device, or did not read back as
    written. Its words are those of the command; `number` of the region and why (`error`) are
    for a caller that says it in words of its own."""

    def __init__(self, message: str, number: int, error: str):
        super().__init__(message)
        self.number, self.error = number, error


class NotRestored(SafetyCameraError):
    """Not every file of a copy was put back; why (`error`), as for RegionNotWritten."""

    def __init__(self, message: str, error: str):
        super().__init__(message)
        self.error = error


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
    """A region on a device: `path` of its file there (None: the device takes no such data),
    the size that file has now (None: not there), whether both its unlock files are there, and
    the update that came to it last, with how far it got (`run`, `step`; None: none did)."""

    region: Region
    path: str | None
    there: int | None
    unlocked: bool
    run: Run | None = None
    step: str | None = None

    @property
    def state(self) -> str:
        if self.path is None:
            return NOT_TAKEN
        if self.step == ACTIVATED:
            return WAITS
        if self.step == SENT:
            return UNANSWERED
        if self.region.reinstall:
            return REINSTALL
        # Garmin gives no version of a region: the file of its size, with both unlock files
        # beside it, is taken for its file.
        return UP_TO_DATE if self.there == self.region.size and self.unlocked else TO_UPDATE


def _place(device: GarminDevice) -> tuple[str, str] | None:
    """The folder and the extension the device declares for safety cameras; None: none."""
    return next(((target.path.replace("\\", "/").strip("/"), target.extension)
                 for target in device.targets(DATATYPE) if target.extension), None)


def taken_by(device: GarminDevice) -> bool:
    """Whether the device declares a folder for Garmin's safety cameras."""
    return _place(device) is not None


def folder_of(device: GarminDevice) -> str:
    """The folder of a device that takes safety cameras (taken_by) for them."""
    return _place(device)[0]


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


def _subscription(raw) -> Subscription:
    part = raw["partnumber"]  # the address of an activation names it
    if not (isinstance(part, str) and PART_NUMBER.fullmatch(part)):
        raise ValueError(part)
    return Subscription(str(raw["name"]), part, str(raw.get("eulaurl") or ""),
                        tuple(_region(part, region) for region in raw["regionsupdatedetails"]))


def subscriptions(answer: dict) -> list[Subscription]:
    """The subscriptions of the list of updates (GarminClient.safety_camera_updates). An answer
    that does not read as one in every region is refused whole: nothing of it is guessed."""
    try:
        return [_subscription(raw) for raw in answer.get("safetycameraupdatedetails") or []]
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise ApiError(unexpected_answer_text(_("Safety camera check"))) from e


def _path(device: GarminDevice, region: Region) -> str | None:
    """Where the region's file goes on the device: its part number with the extension the
    device declares, in the device's folder for safety cameras; None for a region of another
    data type."""
    if DATATYPE not in region.datatypes:
        return None
    folder, extension = _place(device)
    return posixpath.join(folder, f"{region.part_number}.{extension}")


def _files(path: str) -> list[str]:
    """The file of a region at `path` and its unlock files, in the order they are written."""
    stem = path.rpartition(".")[0]
    return [path, *(f"{stem}.{extension}" for extension in UNLOCKS)]


def listed(storage: Storage, device: GarminDevice,
           found: list[Subscription]) -> list[Listed]:
    """Every region of the subscriptions on this device, by its number. A region two
    subscriptions list is one file: taken once, of the first."""
    regions = {}
    for subscription in found:
        for region in subscription.regions:
            regions.setdefault(region.part_number, region)
    paths = {part: _path(device, region) for part, region in regions.items()}
    sizes = storage.sizes([file for path in paths.values() if path is not None
                           for file in _files(path)])
    last = _last_updates(device.unit_id)

    def on_device(part: str, region: Region) -> Listed:
        path = paths[part]
        unlocks = [] if path is None else _files(path)[1:]
        return Listed(region, path, sizes.get(path),
                      all(sizes[file] is not None for file in unlocks),
                      *last.get(part, (None, None)))

    return sorted((on_device(part, region) for part, region in regions.items()),
                  key=lambda r: r.region.number)


def _last_updates(unit_id: int) -> dict:
    """The update that came last to each region of the device, by the region's part number:
    (its run, how far it got)."""
    return {part: (run, noted["step"]) for run in Run.all(unit_id)
            for part, noted in run.regions().items()}


def _as_now(storage: Storage, device: GarminDevice, region: Listed) -> Listed:
    """`region` as the device and this computer have it at this moment: its files as its folder
    lists them now, and the update that came to it last. A folder that cannot be listed raises
    its DeviceError: what is not known is not "not there"."""
    real = storage.resolve(posixpath.dirname(region.path), strict=True)
    sizes = {} if real is None else {entry.name.casefold(): entry.size
                                     for entry in storage.list_at(real) if not entry.is_dir}
    file, *unlocks = (posixpath.basename(path).casefold() for path in _files(region.path))
    run, step = _last_updates(device.unit_id).get(region.region.part_number, (None, None))
    return replace(region, there=sizes.get(file), unlocked=all(name in sizes for name in unlocks),
                   run=run, step=step)


def tried_text() -> str:
    """How far the update of safety cameras is tried: said before one, by the command and by
    the window, after "This is an experimental feature."."""
    # TRANSLATORS: before an update of safety cameras, after "This is an experimental
    # feature."; "it" is that feature
    return _("It has been tried on one car navigator model so far.")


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
        # TRANSLATORS: state of a region of safety cameras in `openexpress safety-cameras`:
        # Garmin's server activated it, but its files were not written to the device, or not
        # read back from it, yet; they wait on this computer
        WAITS: _("activated, waits to be written"),
        # TRANSLATORS: state of a region of safety cameras in `openexpress safety-cameras`: its
        # activation was sent to Garmin's server and no answer came that the program could
        # use; openExpress does not update the region unless the user asks for just that
        UNANSWERED: _("activation sent before, outcome not known; left out"),
    }[state]


# --- on this computer ---------------------------------------------------------------------------


def _whole_copy(data: dict) -> bool:
    return (isinstance(data["folder"], str) and isinstance(data["at"], int | float)
            and all(isinstance(name, str) and isinstance(file["size"], int)
                    and isinstance(file["sha256"], str)
                    for name, file in data["files"].items()))


def _whole_state(data: dict) -> bool:
    return all(isinstance(noted["path"], str) and noted["step"] in (SENT, ACTIVATED, CHECKED)
               and isinstance(noted["written"], list)
               and all(isinstance(path, str) for path in noted["written"])
               for noted in data["regions"].values())


def _record(path: Path, whole) -> dict | None:
    """What a file of a Run holds; None when the file is not there. RecordDamaged when it does
    not read or is not what `whole` takes for the program's own."""
    if not path.exists():
        return None
    data = paths.read_json_object(path)
    try:
        intact = data is not None and whole(data)
    except (AttributeError, KeyError, TypeError):
        intact = False
    if not intact:
        log.warning("safety cameras: %s of an earlier update is damaged", path.name)
        # The folder of the device is named after its Unit ID, which the message leaves out:
        # people paste what they are told into public places.
        device = path.parents[2]
        # TRANSLATORS: stands in a path for the name of a folder, which is the Unit ID of the
        # device (a number); keep the angle brackets
        where = Path(paths.shown_path(device.parent), _("<this device's Unit ID>"),
                     path.relative_to(device))
        # TRANSLATORS: {path}: a file openExpress keeps on this computer about an update of
        # the device's safety cameras
        raise RecordDamaged(_("{path}, the record of an earlier safety camera update, is "
                              "damaged. Fix it or move it away; until then openExpress updates "
                              "and restores no safety cameras on this device.")
                            .format(path=where))
    return data


class Run:
    """One update of a device's safety cameras as this computer keeps it, in a folder of its own
    in the program's data of the device, open to this user only: `copy`, every file of the
    device's folder as it was before the update, with COPY_LIST (name, size, SHA-256; written
    last, so a copy without it is not whole); `new`, the files to write; STATE, the regions the
    update came to, how far each got and which files it wrote. Nothing of it goes to the log or
    to a report."""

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
    def all(cls, unit_id: int) -> list[Run]:
        """Those of the device with a whole copy, the oldest first. RecordDamaged when a file
        of one of them is damaged (so are `copied` and `regions`)."""
        try:
            found = sorted(entry for entry in (paths.device_dir(unit_id) / FOLDER).iterdir())
        except OSError:
            return []
        return [run for run in map(cls, found) if run.copied() is not None]

    def copied(self) -> dict | None:
        """The list of the copy: `folder` (the device's), `at` (when, in seconds) and `files`
        (by name, each with its `size` and `sha256`); None while the copy is not whole."""
        return _record(self.where / COPY_LIST, _whole_copy)

    def regions(self) -> dict[str, dict]:
        """The regions the update came to, by part number: each with the `path` of its file
        on the device, its `step` and the paths the update has `written` there."""
        return (_record(self.where / STATE, _whole_state) or {}).get("regions", {})

    def _keep(self, regions: dict) -> None:
        paths.write_private(self.where / STATE, json.dumps({"regions": regions}, indent=1))

    def note(self, region: Listed, step: str | None) -> None:
        """How far the update came with the region; None: it did not come to it after all."""
        regions, part = self.regions(), region.region.part_number
        if step is None:
            del regions[part]
        else:
            regions[part] = {"path": region.path, "written": [], **regions.get(part, {}),
                             "step": step}
        self._keep(regions)

    def writing(self, region: Listed, path: str) -> None:
        """Noted before a file of the region goes to the device, so that a write that is cut
        counts too: only what the update wrote there may `restore` remove."""
        regions = self.regions()
        written = regions[region.region.part_number]["written"]
        if path not in written:
            written.append(path)
            self._keep(regions)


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


def copy_folder(storage: Storage, folder: str, run: Run, progress=None) -> None:
    """Every file of the device's `folder` copied into `run`, each read whole, in the size the
    device lists, then the list of them written. The folders in it are not copied (nothing here
    writes to them); a folder that is not there is a copy of no file. A file that cannot be
    copied so stops it, and the copy is not whole."""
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


# --- putting back -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Restoring:
    """What `restore` does with the copy of an update (to_restore), by paths on the device:
    `back`, the files of the regions that differ from the copy, each with the name of its copy;
    `remove`, the files the updates wrote that the copy does not have; `others`, the files now
    in the folder that are neither in the copy nor written by an update: only named."""

    back: list[tuple[str, str]]
    remove: list[str]
    others: list[str]


def to_restore(storage: Storage, run: Run, later: Sequence[Run] = ()) -> Restoring:
    """What is to put back so that the files of the regions `run` came to are as its copy has
    them, and those of the regions the updates after it came to (`later`) with them: the copy
    is the device's whole folder as it was before `run`. Of the rest of the folder nothing is
    read, only its names."""
    copied = run.copied()
    files, folder = copied["files"], copied["folder"]
    names = {name.casefold(): name for name in files}
    wrote = {}  # by the path of a region's file: the paths these updates wrote for it
    for update in (run, *later):
        for region in update.regions().values():
            wrote.setdefault(region["path"], set()).update(region["written"])
    back, remove = [], []
    for region, written in wrote.items():
        for path in _files(region):
            name = names.get(posixpath.basename(path).casefold())
            real = storage.resolve(path)
            if name is None:
                if real is not None and path in written:
                    remove.append(path)
            elif real is None or _sha256(_read(storage, real)) != files[name]["sha256"]:
                back.append((path, name))
    others = [path for entry in storage.listdir(folder) if not entry.is_dir
              and entry.name.casefold() not in names
              and (path := posixpath.join(folder, entry.name)) not in remove]
    return Restoring(back, remove, sorted(others))


def restore(storage: Storage, run: Run, plan: Restoring, progress=None) -> None:
    """The files of `plan` (to_restore) made as the copy of `run` has them, a region's old file
    and its old unlock files together, each read back; then what the update added removed.
    After a failure a new plan goes on where this one stopped; Garmin's server is not asked."""
    say = say_to(progress)
    files = run.copied()["files"]
    count = len(plan.back) + len(plan.remove)
    try:
        for n, (path, name) in enumerate(plan.back, 1):
            # TRANSLATORS: a step of `openexpress safety-cameras restore` ("… · 2 of 3")
            say(Step(_("Restoring the previous safety camera files"), n, count)
                .in_task(n - 1, count))
            real = storage.write_file_checked(path, run.copy / name)
            if _sha256(_read(storage, real)) != files[name]["sha256"]:
                raise DeviceError(_("Write verification of {path} failed").format(path=real))
        for path in plan.remove:
            storage.delete(path)
    except DeviceNotResponding:
        raise
    except DeviceError as e:
        raise NotRestored(
            _("Not every file could be put back ({error}). Run the command again: it goes on "
              "where it stopped.").format(error=e), str(e)) from e
    log.info("safety cameras: %d file(s) put back from the copy, %d removed", len(plan.back),
             len(plan.remove))


# --- an update ----------------------------------------------------------------------------------


def updated_before(unit_id: int) -> bool:
    """Whether openExpress updated a region on the device before: until then an update takes
    one region, so that the user sees it work before the rest is activated."""
    return any(noted["step"] == CHECKED for run in Run.all(unit_id)
               for noted in run.regions().values())


def choose(regions: list[Listed], unit_id: int, *, number: int | None = None,
           everything: bool = False, again: int | None = None) -> list[Listed]:
    """The regions an update takes, the smallest first: by default the smallest that has an
    update, alone; `number`: that region; `everything`: all that have an update, once
    openExpress updated a region on this device before (updated_before); `again`: that region,
    whose activation was sent before with an outcome nobody knows."""
    waiting = sorted((r for r in regions if r.state == TO_UPDATE),
                     key=lambda r: (r.region.size, r.region.number))
    if everything:
        if not updated_before(unit_id):
            raise SafetyCameraError(_(
                "openExpress has not updated safety cameras on this device yet, and the first "
                "time it updates one region only: leave out --all."))
        return waiting
    wanted = number if again is None else again
    if wanted is None:
        return waiting[:1]
    region = next((r for r in regions if r.region.number == wanted), None)
    if region is None:
        raise SafetyCameraError(_("The subscriptions of this device have no region {number}.")
                                .format(number=wanted))
    if region.state == UNANSWERED and again is None:
        raise SafetyCameraError(_(
            "The activation of region {number} was sent before and its outcome is not known: "
            "Garmin's server may have counted it. To send it again: openexpress safety-cameras "
            "update --activate-again {number}").format(number=wanted))
    if region.state not in (TO_UPDATE, UNANSWERED):
        raise _not_updated(region)
    return [region]


def _not_updated(region: Listed) -> SafetyCameraError:
    """The refusal to update a region that is in a state no update takes."""
    # TRANSLATORS: `openexpress safety-cameras update --region N`, and an update of a region
    # that changed since it was listed; {state}: the state of the region as the list gives it,
    # e.g. "up to date"
    return SafetyCameraError(_("Region {number} is not updated: {state}.").format(
        number=region.region.number, state=state_text(region.state)))


@dataclass(frozen=True)
class Plan:
    """What an update of a device does (planned). `finish`: the regions an earlier update
    activated whose files wait on this computer; they are written alone, without another
    activation (finish). Without such: `regions`, those it activates and writes (update),
    `left`, how many more have an update, and `licenses`, the addresses of the licenses of
    the subscriptions of `regions`."""

    finish: list[Listed]
    regions: list[Listed]
    left: int
    licenses: list[str]


def planned(found: list[Subscription], regions: list[Listed], unit_id: int, **which) -> Plan:
    """What an update does with the `regions` of the subscriptions `found`; `which`: the regions
    it is asked for (choose), looked at only when no region waits to be written."""
    waiting = [r for r in regions if r.state == WAITS]
    if waiting:
        return Plan(waiting, [], 0, [])
    chosen = choose(regions, unit_id, **which)
    licenses = [s.license_url for s in found
                if s.license_url and any(r.region.subscription == s.part_number for r in chosen)]
    return Plan([], chosen, sum(1 for r in regions if r.state == TO_UPDATE and r not in chosen),
                licenses)


def _unlocks(answer: dict) -> dict[str, bytes]:
    """The unlock files of an activation's answer, by extension: its code as UTF-8 text, when
    it has one, and its unlock file, when it gives one that reads."""
    found = {}
    code, gma = answer.get("unlock"), answer.get("gma")
    if isinstance(code, str) and code.strip():
        found["unl"] = code.encode()
    if isinstance(gma, str) and gma:
        try:
            found["gma"] = base64.b64decode(gma, validate=True)
        except binascii.Error:
            return {}  # an answer that does not read is not used in part
    return found


def _activate(run: Run, region: Listed, activate) -> None:
    """The region activated by one request (`activate`), its unlock files kept in `run` until
    the region is read back from the device. Whatever comes of it, the request is not sent
    again here."""
    number, why = region.region.number, None
    run.note(region, SENT)
    try:
        unlocks = _unlocks(activate(region.region))
    except NetworkError as e:
        unlocks, why = {}, applog.network_error_text(e.__cause__)
    except ApiError as e:
        if e.status is not None and 400 <= e.status < 500:
            run.note(region, None)  # refused: not activated
            raise SafetyCameraError(_(
                "Garmin's server refused to activate region {number} (HTTP {status}). Nothing "
                "of it was written to the device.").format(number=number, status=e.status)) from e
        unlocks = {}  # an error of the server, or an answer that does not read as one
        if e.status is not None and applog.is_server_error(e.status):
            # The server failed, and may have counted the activation before it did.
            why = applog.server_error_text(e.status)
    if not unlocks:
        log.warning("safety cameras: the activation of region %d got no answer to use; left as "
                    "sent, not sent again", number)
        raise SafetyCameraError(_(
            "The activation of region {number} got no answer openExpress can use ({error}), so "
            "it is not known whether Garmin's server counted it. Nothing of it was written to "
            "the device, and openExpress does not send it again on its own.").format(
                number=number,
                # TRANSLATORS: why an activation's answer cannot be used; fills {error} of "The
                # activation of region {number} got no answer openExpress can use ({error})…"
                error=why or _("the answer holds no unlock")))
    stem = posixpath.basename(region.path).rpartition(".")[0]
    for extension, data in unlocks.items():
        paths.write_private(run.new / f"{stem}.{extension}", data)
    run.note(region, ACTIVATED)
    log.info("safety cameras: region %d activated, unlock: %s", number, ", ".join(unlocks))


def write(storage: Storage, run: Run, region: Listed, progress, n: int, count: int,
          before: int, steps: int) -> None:
    """The files of an activated region that wait in `run` written to the device, its file
    first, then its unlock files, each in the size it has here; then all of them read back and
    compared. Only then is the region updated, and its files here are removed. A failure
    leaves them here, to be written again without another activation. Two of the `steps` of
    its task, `before` of them done (Step.in_task)."""
    say, number = say_to(progress), region.region.number
    here = [(path, file) for path in _files(region.path)
            if (file := run.new / posixpath.basename(path)).exists() or path == region.path]
    try:
        # TRANSLATORS: a step of an update of safety cameras ("… · 2 of 10")
        say(Step(_("Writing region {number} to the device").format(number=number), n, count)
            .in_task(before, steps))
        there = []
        for path, file in here:
            run.writing(region, path)
            there.append((storage.write_file_checked(path, file), file))
        # TRANSLATORS: a step of an update of safety cameras: the files written are read back
        # from the device and compared ("… · 2 of 10")
        say(Step(_("Checking region {number} on the device").format(number=number), n, count)
            .in_task(before + 1, steps))
        for real, file in there:
            if _sha256(_read(storage, real)) != _sha256(file.read_bytes()):
                raise DeviceError(_("Write verification of {path} failed").format(path=real))
    except DeviceNotResponding:
        raise
    except DeviceError as e:
        raise RegionNotWritten(_(
            "Region {number} could not be written ({error}). Its files on the device may be "
            "incomplete. Run the command again to write them without another activation, or "
            "put the previous files back: openexpress safety-cameras restore --apply").format(
                number=number, error=e), number, str(e)) from e
    run.note(region, CHECKED)
    for _real, file in there:
        file.unlink()
    log.info("safety cameras: region %d written and read back, %d file(s)", number, len(here))


def finish(storage: Storage, regions: list[Listed], progress=None, done=None) -> None:
    """The regions an earlier update activated (Plan.finish) written from the files that wait
    on this computer and read back, without another activation. `done(region)`: told after
    each. The first failure stops the rest."""
    for n, region in enumerate(regions, 1):
        write(storage, region.run, region, progress, n, len(regions), 2 * (n - 1),
              2 * len(regions))
        if done is not None:
            done(region)


def _step_of(progress, before: int, steps: int, begun: bool = False):
    """What one of the `steps` of an update tells its Steps to, `before` of them done: each
    goes on to `progress` with how far the whole update is (Step.in_task), by how far it says
    its own step is. `begun`: it counts the file it begins ("2 of 3"), not what is done."""
    if progress is None:
        return None

    def told(step: Step) -> None:
        done, total = step.measure
        part = (done - 1 if begun else done) / total if total else 0
        progress(step.in_task(before + part, steps))

    return told


def update(storage: Storage, device: GarminDevice, regions: list[Listed], *, http, activate,
           progress=None, done=None) -> None:
    """The regions updated on the device, in this order: the file of each downloaded; the
    device's folder copied to this computer; then region by region, one activation
    (`activate(region)`: the answer of Garmin's server) and its files written and read back.
    Just before its activation a region is looked at again (_as_now): one that is no longer in
    the state it was listed in (updated, activated or sent meanwhile, by a window or a command
    that listed later) is refused, and one whose folder cannot be listed then is not activated.
    `done(region)`: told after each region. The first failure stops the rest; the regions done
    before it stay. The license of a subscription is the caller's to have accepted."""
    folder = folder_of(device)
    if hidden_folders.top_not_seen(folder, hidden_folders.top_folders(storage)) is not None:
        raise SafetyCameraError(_(
            "The device's {folder} folder is hidden from the file manager or not there yet: "
            "openExpress does not write safety cameras there.").format(folder=folder))
    storage.require_space(sum(r.region.size for r in regions), SPACE_MARGIN,
                          error=SafetyCameraError)
    say = say_to(progress)
    # The download, the copy, then for each region its activation, its write and its read back.
    steps = 2 + 3 * len(regions)
    run = Run.begin(device.unit_id)
    log.info("safety cameras: updating %d region(s), %s to download", len(regions),
             applog.size(sum(r.region.size for r in regions)))
    try:
        fetch(http, regions, run, _step_of(progress, 0, steps))
        copy_folder(storage, folder, run, _step_of(progress, 1, steps, begun=True))
        with awake.kept_awake("safety cameras are written", say=say):
            for n, region in enumerate(regions, 1):
                before = 2 + 3 * (n - 1)
                # TRANSLATORS: a step of an update of safety cameras: Garmin's server is asked
                # for the unlock of a region ("… · 2 of 10")
                say(Step(_("Activating region {number}").format(number=region.region.number),
                         n, len(regions)).in_task(before, steps))
                now = _as_now(storage, device, region)
                if now.state != region.state:
                    raise _not_updated(now)
                _activate(run, region, activate)
                write(storage, run, region, progress, n, len(regions), before + 1, steps)
                if done is not None:
                    done(region)
    finally:
        # What stays: the files of a region that was activated and is not on the device yet.
        waiting = {part for part, noted in run.regions().items() if noted["step"] == ACTIVATED}
        for file in run.new.iterdir():
            if file.name.partition(".")[0] not in waiting:
                file.unlink()
        if not run.regions():
            shutil.rmtree(run.where)  # nothing was activated: its copy is of no use
