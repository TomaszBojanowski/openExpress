"""Garmin's safety cameras (Cyclops) on a navigator: the subscriptions Garmin's server lists for
the device, each with its regions, and where each region goes on the device. The server knows
the device by its unit ID alone, so no account is used. A region is one file named after its
part number, in the folder the device declares for the data type."""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field

from openexpress.connect import ApiError, unexpected_answer_text
from openexpress.device.storage import Storage
from openexpress.device.xmldevice import GarminDevice
from openexpress.i18n import _

DATATYPE = "Safety_Cameras_PROM_Provider_1"
# A region's part number names its file on the device and on this computer.
PART_NUMBER = re.compile(r"[0-9]{3}-[0-9A-Z]{5}-[0-9A-Z]{2}")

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
    if not (isinstance(part, str) and PART_NUMBER.fullmatch(part) and _whole(raw["regionid"])
            and _whole(raw["sizeinbytes"]) and isinstance(nodes, list)):
        raise ValueError(part)
    return Region(subscription, raw["regionid"], part, raw["sizeinbytes"],
                  raw["isreinstall"] is True, tuple(str(node) for node in nodes),
                  str(raw.get("tokenizeddownloadurl") or ""))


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
