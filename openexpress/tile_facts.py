"""The facts the tile of a device says (its chips), kept with the device as the object
"tile_facts" of its entry in devices.json (known_devices), and the one way they are written
and read.

Each fact holds for so long, and only while what it was told against stays the same; past
that it is not known: no chip, never the contrary of the fact.
- what the last check of updates found (an update to install, one copied already, when it
  was checked): known_devices.UPDATE_FOUND_KEPT_S (30 days), and the same software of the device;
- the last count of its activities to upload: known_devices.SYNC_COUNT_KEPT_S (7 days), and
  the same sync state (service.sync_stamp);
- whether this installation synced it, when it last did and whether that sync could not
  upload: the same sync state;
- what the account's list said of it (on the account, its primary wearable): ACCOUNT_KEPT_S
  (7 days), and the same login saved (store.stamp).

Written by this module only, after each source: the window's check of updates
(note_update_check), the count in the background (note_count), the account's list
(note_account), a sync (note_synced, from service.save_last_sync) and a detection
(known_devices.seen, with synced_fact); forgetting the device removes them with its entry.

Read by read() only: the tile is drawn from what it gives and from what the device itself
shows (connected or not, its name, its software, its USB kind); no session, no account's list,
no count held in memory. A device only on the account (never seen here) has no entry: its
tile says only whether it is the primary wearable (of_account_entry)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from openexpress import known_devices, service, sync
from openexpress.auth import store
from openexpress.known_devices import AccountFact, KnownDevice, SyncCount, SyncedFact

log = logging.getLogger(__name__)

ACCOUNT_KEPT_S = 7 * 86400

# The fields of a tile (devicelist.Tile) that come from read(), and what the chips of a tile
# may read of the device itself besides: nothing else (tests/test_tile_facts.py).
TILE_FIELDS = ("update_found", "update_components", "update_ready", "to_sync", "never_synced",
               "synced_at", "primary", "on_account", "account_known")
DEVICE_FIELDS = ("connected", "kind")


@dataclass(frozen=True)
class TileFacts:
    """The facts of one tile that hold now. on_account None: not known (nor whether it is
    the primary wearable)."""

    update_found: float | None = None  # when the check found an update to install
    # With update_found: the check kept that none of the updates it found is of the device's
    # software, only of its components.
    update_components: bool = False
    update_ready: float | None = None  # when it found one copied already (connected only)
    to_sync: int | None = None  # activities to upload (connected, not a drive)
    never_synced: bool = False
    synced_at: float | None = None  # its last sync, with to_sync
    primary: bool = False
    on_account: bool | None = None

    def tile_fields(self) -> dict:
        """As the fields of devicelist.Tile (TILE_FIELDS)."""
        return {"update_found": self.update_found,
                "update_components": self.update_components,
                "update_ready": self.update_ready,
                "to_sync": self.to_sync, "never_synced": self.never_synced,
                "synced_at": self.synced_at, "primary": self.primary,
                "on_account": self.on_account is True,
                "account_known": self.on_account is not None}


# --- reading ------------------------------------------------------------------------------


def read(entry: KnownDevice | None, *, connected: bool, kind: str | None,
         software_version: str, now: float | None = None) -> TileFacts:
    """The facts of the device of `entry` that hold now, for its tile: `connected` (an
    update copied already and the sync are said of a connected device only), its USB `kind`
    ("ums": of the sync only its activities to upload, _drive_sync), and the software it has
    now (`software_version`: the device's own when connected, else as remembered). No entry:
    nothing known."""
    if entry is None:
        return TileFacts()
    now = time.time() if now is None else now
    login = store.stamp()
    account = _account(entry, login, now)
    found = _update_found(entry, software_version, now)
    facts = TileFacts(
        update_found=found,
        update_components=(found is not None and entry.update_summary is not None
                           and entry.update_summary.system is False),
        update_ready=_update_ready(entry, software_version, now) if connected else None,
        primary=bool(account is not None and account.on_account and account.primary),
        on_account=account.on_account if account is not None else None,
        **(_drive_sync(entry, account, login, now) if connected and kind == "ums"
           else _sync(entry, account, login, now) if connected else {}))
    if log.isEnabledFor(logging.DEBUG):
        log.debug("start page: facts of %s: %s", entry.part_number, ", ".join(
            f"{k} {v}" for k, v in vars(facts).items() if v not in (None, False)) or "none")
    return facts


def of_account_entry(primary: bool) -> TileFacts:
    """The facts of a device only on the account (no entry here): what the account's entry
    says now, whether it is its primary wearable."""
    return TileFacts(primary=primary, on_account=True)


# When an update was found, if that was less than UPDATE_FOUND_KEPT_S ago; else None: for the chips,
# which are drawn again later than read, the reader's own rule.
update_still_recent = known_devices.update_found_recently


def _update_found(entry: KnownDevice, software_version: str, now: float) -> float | None:
    found = update_still_recent(entry.update_found, now)
    if found is None:
        return None
    told = (entry.update_summary.software_version if entry.update_summary is not None
            else entry.update_check.software_version if entry.update_check is not None
            else None)
    return found if told is not None and told == software_version else None


def _update_ready(entry: KnownDevice, software_version: str, now: float) -> float | None:
    check = (known_devices.recorded_check(entry, software_version, now)
             if software_version else None)
    return check.at if check is not None and check.ready else None


def _account(entry: KnownDevice, login: str | None, now: float) -> AccountFact | None:
    fact = entry.account
    if fact is None or login is None or fact.login != login:
        return None
    return fact if now - fact.at < ACCOUNT_KEPT_S else None


def _sync(entry: KnownDevice, account: AccountFact | None, login: str | None,
          now: float) -> dict:
    """What a connected device's tile says of its sync, as fields of TileFacts: for a device
    of the account, or one not known to be off it while a login is saved; {} otherwise."""
    on = account.on_account if account is not None else None
    if on is False or (on is None and login is None):
        return {}
    state = service.sync_stamp(entry.unit_id)
    synced = entry.synced
    if synced is None or synced.state != state:
        return {}
    if not synced.once:
        return {"never_synced": True} if on else {}  # said only when the account has it
    if synced.not_uploaded:
        # No consent, or device sync off in Garmin Connect: a sync would not help, and the
        # device page says why.
        return {}
    count = known_devices.recorded_sync_count(entry, state, now)
    if count is None:
        return {}
    return {"to_sync": count, "synced_at": synced.last}


def _drive_sync(entry: KnownDevice, account: AccountFact | None, login: str | None,
                now: float) -> dict:
    """What a connected drive's tile says of its sync: its activities to upload, as of a
    device over MTP (counted once it was open and could be synced); never "never synced", as a
    drive that is not synced (a Varia) is never synced either."""
    facts = _sync(entry, account, login, now)
    facts.pop("never_synced", None)
    return facts


# --- writing ------------------------------------------------------------------------------


def note_update_check(device, new_updates: list, staged: list = (),
                      not_installed: list = ()) -> None:
    """The window's check of updates answered for the open device: whether it found any to
    install, and what (update_summary; none clears both); the check itself (its time, the
    device's software, whether an update was copied already: `staged`, or copied and not
    installed by the device: `not_installed`, which gives its tile no chip). Optional: a
    failure is only written to the log."""
    unit_id = getattr(device, "unit_id", None)
    if not unit_id:
        return
    software = getattr(device, "software_version_str", None)
    with known_devices.optional_change(
            "devices: what the check of updates found not kept (%s)", log):
        known_devices.set_update_found(unit_id, bool(new_updates),
                                       summary=update_summary(device, new_updates),
                                       software_version=software if isinstance(software, str)
                                       else None, ready=bool(staged),
                                       not_installed=bool(not_installed))


def update_summary(device, new_updates: list) -> known_devices.UpdateSummary | None:
    """What is kept of the updates found: how many; of one, its name, version and whether
    it is of the system; whether any of them is of the device's software; and the device's
    software now. Nothing else (no path, no sum, no address). None without updates, or when
    the device's software is not known."""
    software = getattr(device, "software_version_str", None)
    if not new_updates or not isinstance(software, str):
        return None
    system = update_system(new_updates)
    if len(new_updates) == 1:
        u = new_updates[0]
        title, version = getattr(u, "title", None), getattr(u, "version", None)
        if (isinstance(title, str) and isinstance(version, str)
                and isinstance(system, bool)):
            return known_devices.UpdateSummary(1, software, title, version, system, system)
    return known_devices.UpdateSummary(len(new_updates), software, system=system)


def update_system(new_updates: list) -> bool | None:
    """Whether any of the updates found is of the device's software; None when that is not
    known of each."""
    of_system = [getattr(u, "is_system", None) for u in new_updates]
    return any(of_system) if all(isinstance(s, bool) for s in of_system) else None


def note_count(counted) -> None:
    """What a count of the activities to upload found (sync.ActivitiesToSync), with the
    version of the device's sync state now. A count not known (None, never synced), or one
    of a test drive (against its own record, not the device's), keeps what was there.
    Optional: a failure is only written to the log."""
    if counted is None or counted.count is None or counted.test_drive:
        return
    stamp = service.sync_stamp(counted.unit_id)
    if stamp is None:
        return
    with known_devices.optional_change("devices: the count of activities not kept (%s)", log):
        known_devices.set_sync_count(counted.unit_id, SyncCount(counted.count, time.time(),
                                                                stamp))


def account_facts(devices, units, at: float, login: str) -> dict[int, AccountFact]:
    """What the account's list (keys in lower case) says of each of the devices `units`
    (unit IDs): on it or not, and whether it is its primary wearable
    (primaryActivityTrackerIndicator)."""
    listed: dict[int, dict] = {}
    for item in devices or []:
        if isinstance(item, dict):
            unit_id = service.unit_id_of(item.get("unitid"))
            if unit_id is not None:
                listed.setdefault(unit_id, item)
    return {unit_id: AccountFact(unit_id in listed,
                                 listed.get(unit_id, {}).get(
                                     "primaryactivitytrackerindicator") is True, at, login)
            for unit_id in units}


def note_account(devices) -> None:
    """The account's list was read (`devices`): what it says of each device remembered here,
    with the login saved now. Nothing without a login saved. Optional: a failure is only
    written to the log."""
    login = store.stamp()
    if devices is None or login is None:
        return
    with known_devices.optional_change(
            "devices: what the account says of them not kept (%s)", log):
        facts = account_facts(devices, known_devices.load(), time.time(), login)
        changed = known_devices.set_account_facts(facts)
        log.info("devices: the account's list kept for %d of %d remembered", changed, len(facts))


def synced_fact(unit_id: int) -> SyncedFact:
    """What this installation knows of the sync of a device now: its state.json, its last
    sync recorded (when; whether it could not upload) and the version of its sync state."""
    record = service.load_last_sync(unit_id)
    when = record.get("time") if record is not None else None
    return SyncedFact(sync.synced_here(unit_id), when,
                      record is not None and service.not_uploaded(record) is not None,
                      time.time(), service.sync_stamp(unit_id))


def note_synced(unit_id: int | None) -> None:
    """A device was synced (or its files marked as uploaded): what is known of its sync
    now. Optional: a failure is only written to the log."""
    if not unit_id:
        return
    with known_devices.optional_change("devices: what is known of its sync not kept (%s)", log):
        known_devices.set_synced(unit_id, synced_fact(unit_id))
