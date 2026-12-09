"""The window's reading of the folders of the device's top level that ordinary MTP does not show
(a car navigator's .System) through openExpress's own USB session (hidden_folders): once a
connection, right after the device was opened, when what its first checks found (its updates,
its maps) goes to such a folder or the device is known to hide one; again only when the user
asks (Check Again, Refresh), or after a reading refused as busy, at the next first check (at
most hidden_folders.BUSY_TRIES times a connection). It reads what the command line reads
(still_to_read), so that both count the same. The device leaves the file manager for a
moment, so the reading is a task: never during another one, and after the diagnostics of the
opening are read. The opening's satellite data go in the same session (satellite.TIMES,
LOOK), once a connection: the reading waits until the opening has decided whether they need it,
and opens a session for them alone only when no folder is to be read.
A first check of the updates whose offers go where the reading is still to come does not show
its result (wait_for_reading): the page Updates keeps saying it checks and the row "Device
Software" what it said, until the reading ends; then that result, completed with what was read
(updates.completed: nothing asked of the device or of the server), is shown once. A reading that
fails or is refused, or one that has not begun within WAIT_S, shows the result as the check
found it.

Has: nothing; the device's session keeps the folders wanted, whether they are being read and the
result waiting for them (DeviceSession.hidden_wanted, hidden_reading, updates_waiting)."""

import logging
import time
from dataclasses import dataclass

from gi.repository import GLib

from openexpress import applog, hidden_folders, satellite
from openexpress.device.storage import DeviceError, DeviceNotResponding, connection
from openexpress.gui.window_tasks import asking, count_again, wait_for_the_question

log = logging.getLogger(__name__)

# How long the reading waits before it is tried again while another task runs.
RETRY_MS = 700
# The longest a first result waits for a reading that does not begin (another long task), and
# how often that is looked at.
WAIT_S = 30
WAIT_TICK_MS = 1000


@dataclass
class Waiting:
    """A first check's result held back until the reading of the folders it found ends: its
    updates (`items`), since when it waits (time.time()), whether Garmin offers the device beta
    versions (`beta`), and who waits for it: the page Updates, the row "Device Software"."""

    items: list
    since: float
    beta: bool = False
    page: bool = False
    row: bool = False


def reading_ahead(s, folders=(), inside=()) -> bool:
    """Whether a reading of the folders `s` needs, `folders` and `inside` with them (a check's
    updates.session_folders), is still to come in this connection: what _start reads before it
    opens a session, but what only puts it off (another task, the other first check, the
    satellite data being decided)."""
    if not hasattr(s, "hidden_wanted") or _held_back(s):
        return False
    if s.hidden_reading:
        return True
    return bool(hidden_folders.still_to_read(
        s.storage, s.device, [*s.hidden_wanted.values(), *folders],
        inside=[*s.inside_wanted.values(), *inside]))


def _held_back(s) -> bool:
    """A reading of this connection that failed, or that was refused as busy BUSY_TRIES times:
    not tried again by itself."""
    kept = hidden_folders.kept(s.storage)
    return ((kept is not None and kept.state != hidden_folders.READ)
            or hidden_folders.busy_failures(s.storage) >= hidden_folders.BUSY_TRIES)


def wait_for_reading(win, s, items, beta, who: str, folders=(), inside=()) -> bool:
    """A first check of the updates of the open device `s` (`items`; `who`: "page" or "row")
    found what goes to `folders` and `inside`, where ordinary MTP does not see: while a reading
    of them is still to come (reading_ahead), its result waits for it - True - and the reading
    is asked (note_needed). It is shown once, completed with what was read, when the reading
    ends; as the check found it when the reading fails or has not begun within WAIT_S. Once a
    connection: a later check shows its result at once."""
    if win.session is not s or not hasattr(s, "updates_waiting"):
        return False
    waiting = s.updates_waiting
    if waiting is None:
        if s.updates_waited or not reading_ahead(s, folders, inside):
            return False
        waiting = s.updates_waiting = Waiting(items, time.time())
        s.updates_waited = True
        GLib.timeout_add(WAIT_TICK_MS, _waited_long, win, s, waiting)
    waiting.items = items
    if beta is not None:
        waiting.beta = beta
    setattr(waiting, who, True)
    note_needed(win, s, list(folders), list(inside))
    return True


def drop_waiting(s) -> None:
    """Check Again: Garmin is asked anew, so a result held back for the reading is not shown;
    the reading then reads the page and the row again as any later reading."""
    if s is not None and getattr(s, "updates_waiting", None) is not None:
        s.updates_waiting = None


def _waited_long(win, s, waiting) -> bool:
    """Each WAIT_TICK_MS while a result waits: after WAIT_S without the reading's end, it is
    shown as its check found it; the reading, when it comes, reads the pages again as any later
    reading."""
    if win.session is not s or s.updates_waiting is not waiting:
        return False
    if time.time() - waiting.since < WAIT_S:
        return True
    _release(win, s, complete=False, why=f"the reading did not begin within {WAIT_S} s")
    return False


def _release(win, s, complete: bool, why: str | None = None) -> None:
    """The result held back for the reading shown, once: completed with what was read
    (updates.completed: nothing asked of the device or of the server), or as the check found
    it."""
    waiting = getattr(s, "updates_waiting", None)
    if waiting is None or win.session is not s:
        return
    s.updates_waiting = None
    if why is None:
        kept = hidden_folders.kept(s.storage)
        why = "read" if kept is not None and kept.state == hidden_folders.READ else "not read"
    log.info("updates: shown after waiting %.1f s for the reading of the folders it found "
             "(%s; %s)", time.time() - waiting.since, why,
             " and ".join(who for who in ("page", "row") if getattr(waiting, who)))
    from openexpress import updates as upd

    def work():
        return upd.completed(s.storage, waiting.items, s.device) if complete else waiting.items

    def done(items) -> None:
        if win.session is not s:
            return
        if waiting.row:
            win._set_update_state(upd.pending(items), upd.staged(items),
                                  upd.not_installed(items))
        if waiting.page:
            from openexpress.gui.device_page import show_loaded

            show_loaded(win, "updates", lambda shown: win.show_updates(*shown),
                        (items, waiting.beta))

    win.in_background(work, done, lambda _e: done(waiting.items))


def note_needed(win, s, folders: list[str], inside: list[str] = ()) -> None:
    """A first check of the open device `s` (updates, maps) found what goes to `folders`, which
    ordinary MTP does not show, and the files in folders `inside` folders that are seen that the
    file manager does not show (updates.session_folders): they are read once neither first check
    runs any more, each only once a connection."""
    if win.session is not s or not hasattr(s, "hidden_wanted"):
        return  # no device, or a session made up for a page alone
    for folder in folders:
        s.hidden_wanted.setdefault(folder.casefold(), folder)
    for folder in inside:
        s.inside_wanted.setdefault(folder.casefold(), folder)
    _start(win, s)


def read_again(win) -> bool:
    """Check Again: the folders this connection needs read anew, then the pages read before
    read again (_shown_again). False when it needs none: the caller reads its page itself."""
    s = win.session
    if s is None or not _folders(s):
        return False
    hidden_folders.forget(s.storage)
    _start(win, s)
    return True


def _folders(s) -> list[str]:
    """What a reading of `s` reads: what its checks wanted, and the folders it is known to
    hide, with what its GarminDevice.xml names under them (hidden_folders.folders_to_read), as
    the command line reads them; none for a session without the field (one made up for a page
    alone)."""
    if not hasattr(s, "hidden_wanted"):
        return []
    return hidden_folders.folders_to_read(s.device, s.hidden_wanted.values(),
                                          inside=s.inside_wanted.values())


def _start(win, s) -> None:
    if win.session is not s or s.hidden_reading:
        return
    kept = hidden_folders.kept(s.storage)
    if kept is not None and kept.state != hidden_folders.READ:
        _release(win, s, complete=True)  # no reading comes: a result waiting is shown
        return  # a reading that failed, or no session to be had, is said once a connection
    if hidden_folders.busy_failures(s.storage) >= hidden_folders.BUSY_TRIES:
        if not applog.unchanged("hidden folders busy", connection(s.storage), True):
            log.info("hidden folders: refused as busy %d times this connection; read again "
                     "only when asked (Check Again, Refresh)", hidden_folders.BUSY_TRIES)
        _release(win, s, complete=True)
        return
    if win._update_check_session is s or win._map_check_session is s:
        return  # the other first check may need a folder too: it ends with note_needed
    if getattr(s, "satellite_deciding", False):
        return  # the opening decides whether its satellite data go in the session too
    folders = hidden_folders.still_to_read(s.storage, s.device, s.hidden_wanted.values(),
                                           inside=s.inside_wanted.values())
    wanted = getattr(s, "satellite_wanted", None)
    if not folders and not wanted:
        _release(win, s, complete=True)
        return
    if asking(win):
        # Its answer goes first; then the reading, after the task of the answer if any.
        wait_for_the_question(win, ("hidden folders", id(s)), lambda: _start(win, s),
                              "hidden folders: the reading")
        return
    if win.busy:
        def retry() -> bool:
            _start(win, s)
            return False

        GLib.timeout_add(RETRY_MS, retry)
        return
    s.hidden_reading = True
    s.satellite_wanted = None  # once a connection, whatever the session does
    also = _satellite_reading(s, wanted) if wanted else None
    why = ("updates, maps or Device Status need them" if folders
           else "the satellite data of the opening")

    def work():
        return hidden_folders.read(s.storage, folders, why, progress=win.progress,
                                   unit_id=getattr(s.device, "unit_id", None), also=also)

    work.leaves_the_file_manager = True

    def done(_listing) -> None:
        s.hidden_reading = False
        if win.session is not s:
            log.info("hidden folders: read after the device was closed, not shown")
            return
        if also is not None:
            from openexpress.gui.device_page import show_satellite

            show_satellite(win)
        if folders:
            _shown_again(win, s)
        else:
            _release(win, s, complete=True)

    def failed(_e) -> bool:
        s.hidden_reading = False
        _release(win, s, complete=True)
        return win.session is not s  # the error of a device unplugged meanwhile is not shown

    win.run_task(hidden_folders.reading_text(folders or [satellite.RX_FOLDER]), work, done, failed,
                 device=False)


def _satellite_reading(s, wanted: str):
    """What the session does of the opening's satellite data (`wanted`: satellite.TIMES, LOOK),
    into the session `s`: it only lists and reads the device. A reading that fails is a line of
    the log; the row then says what openExpress wrote last."""
    def read(session) -> None:
        try:
            if wanted == satellite.LOOK:
                found = satellite.look_in(session, s.device)
                if found is not None:
                    s.satellite = found
            else:
                s.satellite_times = satellite.times_in(session)
        except DeviceNotResponding:
            raise
        except (DeviceError, OSError) as e:
            log.info("satellite data: not read at the opening (%s)", type(e).__name__)

    return read


def _shown_again(win, s) -> None:
    """After the reading: a first result that waited for it shown, completed with what was read
    (_release); the rows of the device page checked again and the pages read before read again
    (not the page Updates that waited), with what was read (Garmin's answers are kept: nothing
    is asked anew), and the device counted again for Device Status. Those pages are read again
    quietly: no spinner, drawn anew only when what was read changed them."""
    waiting = getattr(s, "updates_waiting", None)
    _release(win, s, complete=True)
    win._check_updates_quietly()
    if win.map_row is not None:
        win._check_maps_quietly()
    for key in ("updates", "maps"):
        if key == "updates" and waiting is not None and waiting.page:
            continue  # its one result is _release's
        section = win.sections.get(key)
        if section is not None and getattr(section, "loaded", False):
            section.read_quietly = True
            try:
                win.load_section(key, force=True)
            finally:
                section.read_quietly = False
    count_again(win, s)
