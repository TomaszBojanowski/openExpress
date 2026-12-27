"""Forgetting a device: what this installation keeps of it goes, so that the device, connected
again, is a new one to it.

Deleted: the entry in devices.json, the device's own folder in the data folder (what was
uploaded from it, the copies of files not uploaded yet, its last sync, the maps of your own
copied to it, the apps it refused, the copies of its diagnostic files and of its safety camera
files) and the shared last sync when it is of this device. Files not uploaded yet only with
consent; its backups only when asked, and of them only the folders openExpress made. Never the
cache, the window's settings or anything on the Garmin account."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from openexpress import (
    activity_journal,
    history,
    known_devices,
    paths,
    safety_cameras,
    service,
    sync,
)
from openexpress.backup import PARTIAL_PREFIX, is_backup_dir
from openexpress.ciq import APP_LIST_COPY_PREFIX
from openexpress.errors import OrdinaryStop
from openexpress.i18n import _, ngettext


class PendingFiles(OrdinaryStop):
    """Files of the device whose upload failed are kept to be sent at its next sync:
    forgetting it would lose them."""

    log_reason = "waiting for a choice about the files not uploaded yet"

    def __init__(self, count: int):
        super().__init__(ngettext(
            "{count} file of this device has not been uploaded yet and would be lost.",
            "{count} files of this device have not been uploaded yet and would be lost.",
            count).format(count=count))
        self.count = count


@dataclass(frozen=True)
class Kept:
    """What forgetting a device would lose besides what it always deletes."""
    pending: int  # files not uploaded yet
    journal: int  # activities in its activity journal
    backups: int  # backups and copies of the app list in the default backup folder
    cameras: bool  # copies of its safety camera files from before an update


def kept(unit_id: int) -> Kept:
    return Kept(len(_pending(unit_id)), activity_journal.count(activity_journal.path(unit_id)),
                sum(1 for p in _backups(unit_id) if not _partial(p)), _camera_copies(unit_id))


def _camera_copies(unit_id: int) -> bool:
    """Whether an update of its safety cameras left a whole copy; none is read, so that a
    damaged one does not keep the device from being forgotten."""
    folder = paths.device_dir(unit_id) / safety_cameras.FOLDER
    return any(folder.glob(f"*/{safety_cameras.COPY_LIST}"))


def journal_text(kept: Kept) -> str:
    """What is said before the device's activity journal goes with it."""
    # TRANSLATORS: added to the question before a device is forgotten: its activity
    # journal (Preferences: "Activity Journal") goes with it
    return ngettext("Its activity journal, {count} activity, is deleted too.",
                    "Its activity journal, {count} activities, is deleted too.",
                    kept.journal).format(count=kept.journal)


def cameras_text() -> str:
    """What is said before the copies of the device's safety camera files go with it."""
    # TRANSLATORS: added to the question before a device is forgotten: the copies openExpress
    # made of its safety camera files before it updated them go too ("Restore…" and "Finish
    # Update" on the Maps page need them)
    return _("Backups of the safety camera files will also be deleted. Without them, you "
             "cannot restore the previous files or finish an interrupted update.")


def backup_folder() -> Path:
    """The folder of the backups (the one above the device's: that is named after the unit
    ID, never shown)."""
    return paths.default_backup_dir()


def forget_device(unit_id: int, discard_pending: bool = False, backups: bool = False) -> bool:
    """Forget a device remembered in devices.json; False when it is not (nothing deleted).
    Under the sync lock (a sync running: service.SyncBusy, nothing deleted) and the lock of
    devices.json. Raises PendingFiles without `discard_pending` when files of it have not
    been uploaded yet, and OSError when something cannot be deleted: the entry stays then."""
    with service.sync_lock():
        # The entry goes last, so that a failure leaves the device listed, to be forgotten
        # again.
        return known_devices.forget(
            unit_id, before=lambda: _delete(unit_id, discard_pending, backups))


def _delete(unit_id: int, discard_pending: bool, backups: bool) -> str:
    """Everything but the entry; words for the log line (never the unit ID)."""
    pending = len(_pending(unit_id))
    if pending and not discard_pending:
        raise PendingFiles(pending)
    deleted = 0
    if backups:
        folders = _backups(unit_id)
        for p in folders:
            shutil.rmtree(p)
        deleted = sum(1 for p in folders if not _partial(p))
        try:
            (backup_folder() / str(unit_id)).rmdir()  # only when nothing else is left in it
        except OSError:
            pass
    folder = paths.device_dir(unit_id)
    # Under the lock of the device records: a write of the device log waits until it is done.
    with history.records_locked():
        if folder.exists():
            shutil.rmtree(folder)
        history.forgotten(unit_id)
    shared = service.last_sync_path()
    if (paths.read_json_object(shared) or {}).get("unit_id") == unit_id:
        shared.unlink(missing_ok=True)
    return (f" and what this installation kept of it (not uploaded: {pending}, "
            f"backups deleted: {deleted})")


def _pending(unit_id: int) -> list[Path]:
    """The copies of files whose upload failed (sync.SyncState: pending/<data type>/<name>),
    also those of a test drive standing in for the device (its own records, in its folder)."""
    found = []
    for test_drive in (False, True):
        folder = sync.records_dir(unit_id, test_drive) / "sync" / "pending"
        if folder.is_dir():
            found += [p for p in folder.glob("*/*") if p.is_file()]
    return found


def _partial(p: Path) -> bool:
    return p.name.startswith(PARTIAL_PREFIX)


def _backups(unit_id: int) -> list[Path]:
    """The folders openExpress made in the device's backup folder: backups, backups cut short
    and copies of the app list. Anything else there is the user's and stays."""
    folder = backup_folder() / str(unit_id)
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir()
                  if not p.is_symlink() and p.is_dir()
                  and (is_backup_dir(p) or _partial(p)
                       or p.name.startswith(APP_LIST_COPY_PREFIX)))
