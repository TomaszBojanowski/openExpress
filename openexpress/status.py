"""The facts of the page Device Status (gui/status_page.py), read off the window's thread.

What the window read of the device at its opening (diagnostics.AtOpen, in the session), the
device log of this computer (history: the storage by kind of file as counted last, and the
software versions over time), the crashes from every source
(crashes.history), what can be freed (freeing.plan: the memory dumps with their times, to tell
the newest, and the updates the device took in but did not install, from the update server's
answer) and the copies of the diagnostic files kept here. What could not be read is None, never
none or 0.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import pairwise

from openexpress import crashes, diagnostics, history
from openexpress.device.storage import is_test_drive
from openexpress.i18n import _, caption, relative_time

# Little free space: under 10 % of the capacity or 500 MB, whichever is smaller (devices hold
# from some megabytes to tens of gigabytes).
LITTLE_SHARE = 0.10
LITTLE_BYTES = 500_000_000
SHOWN_EVENTS = 5
# A device log whose first line came this soon after the device was first seen began with that
# connection: its version is the one of then.
FIRST_LINE_WITHIN = timedelta(hours=1)


def has_diagnostics(errors_known: bool, error_logs: int | None, crashes_found: list,
                    dumps: int | None, copies: int, hidden: bool) -> bool:
    """Whether the page shows the device's diagnostics, else that it keeps none: its error
    logs not read (the page says so), an error log, also one without entries (`error_logs`;
    None: not known), a crash from any source, a memory dump (`dumps`; None: not known, so not
    "none"), a copy kept here, or crash logs to copy. One rule for the device connected and
    for its records."""
    return (not errors_known or error_logs is None or error_logs > 0 or bool(crashes_found)
            or dumps is None or dumps > 0 or copies > 0 or hidden)


def little_space(free: int | None, capacity: int | None) -> bool | None:
    """Whether the device has little free space left; None: not known."""
    if free is None or not capacity:
        return None
    return free < min(capacity * LITTLE_SHARE, LITTLE_BYTES)


def recent(found: list[crashes.Crash], now: datetime) -> list[crashes.Crash]:
    """The crashes of the last 30 days by the device's clock, newest first."""
    return [c for c in found if diagnostics.is_recent(c.at, now)]


@dataclass
class Event:
    """One line of "Crashes and Updates"."""

    kind: str  # "crash", "update" (a new software version), "first" (the first connection)
    at: datetime  # local time: the device's for a crash, this computer's for the others
    crash: crashes.Crash | None = None
    same_before: int = 0  # crashes before it with the same error (crashes.same_error)
    software: str | None = None  # crash: the version then; update: the new one; first: then
    previous: str | None = None  # update: the version before


def events(found: list[crashes.Crash], lines: list[dict],
           first_seen: float | None) -> list[Event]:
    """The crashes (newest first, as crashes.history gives them), each new software version of
    the device log and the first connection: newest first. The first connection is when this
    computer first saw the device (`first_seen`, devices.json), not the log's first line, which
    may come long after; its version only when the log began with it; none without that time."""
    out = [Event("crash", c.at, crash=c, software=c.software,
                 same_before=_same_in_a_row(c, found[n + 1:]))
           for n, c in enumerate(found)]
    for before, line in pairwise(lines):
        if line["software"] != before["software"]:
            out.append(Event("update", history.local_time(line), software=line["software"],
                             previous=before["software"]))
    if first_seen is not None:
        first = datetime.fromtimestamp(first_seen)
        second = first.replace(microsecond=0)  # the log's lines have whole seconds
        began = bool(lines) and timedelta(0) <= history.local_time(lines[0]) - second <= \
            FIRST_LINE_WITHIN
        out.append(Event("first", first, software=lines[0]["software"] if began else None))
    return sorted(out, key=lambda e: e.at, reverse=True)


def _same_in_a_row(crash: crashes.Crash, older: list[crashes.Crash]) -> int:
    """How many crashes just before this one, one after another, had its error: "the same error
    as the one before" is the crash just before."""
    count = 0
    for before in older:
        if not crashes.same_error(crash, before):
            break
        count += 1
    return count


@dataclass
class Facts:
    free: int | None
    capacity: int | None
    categories: dict[str, int]  # history.CATEGORIES; {}: not counted
    counted_at: datetime | None  # when they were counted (local)
    crashes: list[crashes.Crash]
    errors_known: bool  # the error logs on the device were read
    dumps: list[tuple[str, int, float]] | None  # (path, size, time); None: not known
    events: list[Event]
    hidden_logs: bool  # Copy Crash Logs applies
    copies: tuple[int, int, datetime | None]  # copies kept here: how many, bytes, the last
    not_installed: list = field(default_factory=list)  # updates.SoftwareUpdate, file on it
    has_diagnostics: bool = True  # error logs, dumps, crashes or copies: else the empty page
    changed: bool = False  # the program wrote to the device after they were counted
    updates_why: str | None = None  # why the update files were not checked (freeing.Plan.why)
    connected: bool = True  # False: a device not connected, from its records (read_kept)
    as_of: datetime | None = None  # not connected: when its records are from (its last connection)
    # The removal of its older dumps as the question names it (freeing.Plan.dumps_plan); None:
    # not known, none, or they may not be removed (freeing.dumps_removable).
    dumps_plan: object | None = None
    dumps_at_last: tuple[int, int] | None = None  # not connected: (count, bytes) at the last
    # connection; None: not known
    task_running: bool = False  # read while another task ran: what needs the device left out
    # The hidden crash logs may hold crashes not counted (diagnostics.crash_logs_behind): the
    # summary says so while Copy Crash Logs is offered.
    crash_logs_behind: bool = False


@dataclass
class Recount:
    """The kinds of file, the space and the memory dumps of the device counted on the page Device
    Status: what the page, the device page and the report show from then on."""

    categories: dict[str, int]
    free: int | None
    capacity: int | None
    at: datetime
    dumps: list[tuple[str, int]] | None = None  # None: not listed


@dataclass
class Change:
    """The space and the memory dumps of the device read after the window wrote to it."""

    free: int | None
    capacity: int | None
    at: datetime
    dumps: list[tuple[str, int]] | None = None  # None: not listed


def recount(device, storage, stop=None) -> Recount:
    """Count the kinds of file, the space and the dumps and put them in the device log's line of
    this connection (history.note_counted; `stop` as there). `at`: when the count began."""
    now = datetime.now()
    categories, capacity, free, dumps = history.note_counted(device, storage, now, stop=stop)
    return Recount(categories, free, capacity, now, dumps)


def read_after_change(device, storage, removed: dict | None = None) -> Change:
    """The space and the dumps read again after a write to the device, into its line of the
    device log too (history.note_changed; `removed` as there), without the kinds of file, whose
    count takes a slow device most of a minute."""
    now = datetime.now()
    capacity, free, dumps = history.note_changed(device, storage, removed, now)
    return Change(free, capacity, now, dumps)


def known_capacity(session) -> int | None:
    """The capacity of the open device as read before (it does not change); None: not yet."""
    space = getattr(session, "space", None)
    return space[1] if space is not None else None


def counted_again(session, counted: Recount) -> bool:
    """What was counted kept in the session, for the page, the row of the device page and the
    report alike. A count begun before the one kept already, or before a write, is not kept (it
    ended later, but tells an older state): False."""
    kept = getattr(session, "recount", None)
    if (kept is not None and kept.at > counted.at) or (
            session.changed_at is not None and session.changed_at > counted.at):
        return False
    session.recount = counted
    _keep_space(session, counted)
    return True


def write_ended(session) -> None:
    """The window wrote to the device: the kinds of file counted until now are from before it."""
    session.changed_at, session.count_wanted = datetime.now(), True


def changed(session, change: Change) -> None:
    """What was read after a write kept in the session: the kinds of file counted before it are
    from before it."""
    session.changed_at = change.at
    _keep_space(session, change)


def _keep_space(session, counted: Recount | Change) -> None:
    """The space, and the memory dumps the window read at the opening, which Refresh keeps
    (diagnostics.at_open)."""
    # A free space not told by this count is not known now; a capacity not told is still the
    # one known: it does not change.
    session.space = (counted.free, counted.capacity if counted.capacity is not None
                     else known_capacity(session))
    found = getattr(session, "diagnostics", None)
    if found is not None:
        # Not listed by this count: not known now (not those of the opening).
        found.dumps = counted.dumps
        found.dumps_known = counted.dumps is not None


def crashes_known(device, storage, found) -> list[crashes.Crash]:
    """The crashes of the open device from every source (crashes.history): those of its error
    logs as the window read them at the opening (`found`, diagnostics.AtOpen; none when they
    could not all be read), the copies on this computer and its device log. Counted anew each
    time (after Copy Crash Logs the copies hold its boot log): the page, its row and the report
    alike."""
    errors_known = found is not None and found.errors_known
    return crashes.history(getattr(device, "unit_id", None),
                           found.entries if errors_known else None,
                           test_drive=is_test_drive(storage))


def dumps_now(device, storage, found) -> tuple[int, int] | None:
    """The memory dumps of the open device now, (count, bytes): those of this connection's line
    in the device log (every count puts it right, the command line's too), else as the window
    listed them at the opening (`found`); None: not known. Nothing is asked of the device: the
    summary of the page, its row and the report alike."""
    return _dumps_in(_connection_line(device, storage), found)


def _connection_line(device, storage) -> dict | None:
    """This connection's line in the device log (history.connection_line); None without one."""
    return (history.connection_line(device, storage)
            if getattr(device, "unit_id", None) and storage is not None else None)


def _dumps_in(line: dict | None, found) -> tuple[int, int] | None:
    if line is not None and "dumps" in line:
        return line["dumps"]["count"], line["dumps"]["bytes"]
    if found is not None and found.dumps_known:
        return len(found.dumps), sum(size for _p, size in found.dumps)
    return None


@dataclass
class Told:
    """What the summary of the page Device Status and the row of the device page that leads to
    it are told from: one answer for both (told)."""

    crashes: list[crashes.Crash]
    errors_known: bool
    free: int | None
    capacity: int | None
    categories: dict[str, int]
    counted_at: datetime | None
    changed: bool
    hidden: bool
    copies: tuple[int, int, datetime | None]
    has_diagnostics: bool
    crash_logs_behind: bool = False


def told(session) -> Told:
    """The crashes of every source (crashes_known), whether the error logs were read, the
    space the window read last (session.space: the one source of it), the kinds of file
    counted last (last_kinds), and whether the device has diagnostic data (has_diagnostics,
    by its error logs, its memory dumps now, the copies and the crash logs to copy), and whether
    the crash logs to copy may hold crashes not counted. Nothing is asked of the device: the
    page, the row of the device page and the report alike."""
    found = getattr(session, "diagnostics", None)
    device, storage = getattr(session, "device", None), getattr(session, "storage", None)
    unit = getattr(device, "unit_id", None)
    test_drive = is_test_drive(storage)
    free, capacity = getattr(session, "space", None) or (None, None)
    line = _connection_line(device, storage)
    kinds = last_kinds(session)
    errors_known = found is not None and found.errors_known
    found_crashes = crashes_known(device, storage, found)
    dumps = _dumps_in(line, found)
    copies = diagnostics.copies_facts(unit, test_drive) if unit else (0, 0, None)
    hidden = diagnostics.hidden_logs_to_copy(found is not None and found.hidden_logs, unit,
                                             test_drive)
    has = has_diagnostics(errors_known, found.error_logs if errors_known else None,
                          found_crashes, dumps[0] if dumps is not None else None,
                          copies[0], hidden)
    behind = hidden and diagnostics.crash_logs_behind(
        found.entries if found is not None else None, unit, test_drive)
    return Told(found_crashes, errors_known, free, capacity, kinds.sizes, kinds.at,
                kinds.changed, hidden, copies, has, behind)


@dataclass
class Kinds:
    """The kinds of file as counted last."""

    sizes: dict[str, int]  # history.CATEGORIES; {}: not counted yet
    at: datetime | None
    changed: bool  # the program wrote to the device after that count


def last_kinds(session) -> Kinds:
    """The kinds of file of the open device as counted last: from the device log
    (history.last_count: this connection's count, the command line's too, else an earlier one's),
    or from the window's own count (session.recount: a device the log does not keep). Nothing is
    asked of the device."""
    device, storage = getattr(session, "device", None), getattr(session, "storage", None)
    unit = getattr(device, "unit_id", None)
    lines = history.read(unit, is_test_drive(storage)).lines if unit and storage is not None else []
    line, since = history.last_count(lines)
    kinds = (Kinds(dict(line["categories"]), history.counted_time(line), since)
             if line is not None else Kinds({}, None, False))
    counted, changed_at = session.recount, session.changed_at
    if counted is not None and counted.categories and (kinds.at is None or counted.at > kinds.at):
        kinds = Kinds(dict(counted.categories), counted.at, since)
    if kinds.at is not None and changed_at is not None and changed_at > kinds.at:
        kinds.changed = True
    return kinds


def when_counted(at: datetime, changed_since: bool, now: datetime) -> str:
    """When the kinds of file were counted, for the page and the command line alike."""
    when = relative_time(at, now)
    if changed_since:
        # TRANSLATORS: when the space of each category of file was counted; the program has
        # written files to the device or removed some since, so the sizes may differ now; e.g.
        # "Counted yesterday, 18:05, before the latest changes"
        return _("Counted {when}, before the latest changes").format(when=when)
    # TRANSLATORS: when the space of each category of file was counted, e.g. "Counted 10 min ago"
    return _("Counted {when}").format(when=when)


def counted_text(facts: Facts, now: datetime, counting: bool = False) -> str:
    """The subtitle of "Category Details": when its sizes were counted, and that they are being
    counted (`counting`)."""
    if facts.counted_at is not None:
        text = when_counted(facts.counted_at, facts.changed, now)
    elif counting:
        text = ""
    elif facts.connected:
        # TRANSLATORS: on the page Device Status and in `openexpress diagnostics`: the space of
        # each category of file on the device
        text = _("Not counted yet")
    else:
        # TRANSLATORS: on the page Device Status of a device not connected: the space of each
        # category of file; "Device Status" is the name of that page
        text = _("Not counted yet; connect the device and open Device Status")
    return caption(text, _("Counting…") if counting else "")


def read(session, ask_device: bool = True) -> Facts:
    """The facts of the open device, once the window's reading of its error logs is done (the
    window reads the page only then: its results are in the session before it says it is
    done). In the background: what can be freed (freeing.plan: the memory dumps listed again
    for their times, the update server asked for the updates the device did not install),
    nothing else asked of the device: the space is the session's (the window reads it with
    the page). `ask_device` False while another task runs: nothing asked, what can be freed
    left out (task_running)."""
    from openexpress import freeing, known_devices

    device, storage = session.device, session.storage
    unit = device.unit_id
    test_drive = is_test_drive(storage)
    lines = history.read(unit, test_drive).lines if unit else []
    # A test drive carries a real device's unit ID: when that device was first seen is not its.
    known = known_devices.load().get(unit) if unit and not test_drive else None
    t = told(session)
    plan = (freeing.plan(storage, device, session.client)
            if storage is not None and ask_device else None)
    return Facts(
        free=t.free, capacity=t.capacity,
        categories=t.categories, counted_at=t.counted_at,
        crashes=t.crashes, errors_known=t.errors_known,
        dumps=plan.dumps if plan is not None else None,
        events=events(t.crashes, lines, known.first_seen if known else None),
        hidden_logs=t.hidden, copies=t.copies,
        not_installed=[*plan.updates, *plan.waiting] if plan is not None else [],
        has_diagnostics=t.has_diagnostics, changed=t.changed,
        updates_why=plan.why if plan is not None else None,
        dumps_plan=plan.dumps_plan if plan is not None else None, task_running=not ask_device,
        crash_logs_behind=t.crash_logs_behind)


def read_kept(unit_id: int) -> Facts | None:
    """The facts of a remembered device that is not connected, from the records of this
    computer only: the last line of its device log (its space, its memory dumps, whether its
    error logs were read: "errors" left out of the line when not), its kinds of file as counted
    last (history.last_count), its crashes (the copies and
    the device log), its software updates and first connection, its copies. None when there is
    no record of it. What the records do not tell is None, never none or 0."""
    from openexpress import known_devices

    lines = history.read(unit_id).lines
    copies = diagnostics.copies_facts(unit_id)
    if not lines and not copies[0]:
        return None
    newest = lines[-1] if lines else None
    counted, changed_since = history.last_count(lines)
    found_crashes = crashes.history(unit_id)
    known = known_devices.load().get(unit_id)
    errors_known = newest is not None and "errors" in newest
    dumps = newest.get("dumps") if newest is not None else None
    dumps_at_last = (dumps["count"], dumps["bytes"]) if dumps is not None else None
    # A line written before it told its error logs: the device had one if it had entries.
    error_logs = (newest.get("error_logs", newest.get("errors")) if newest is not None
                  else None)
    has = has_diagnostics(errors_known, error_logs,
                          found_crashes, dumps_at_last[0] if dumps_at_last else None,
                          copies[0], diagnostics.hidden_logs_to_copy(
                              newest.get("hidden") if newest is not None else None, unit_id))
    return Facts(
        free=newest.get("free") if newest is not None else None,
        capacity=newest.get("capacity") if newest is not None else None,
        categories=dict(counted["categories"]) if counted is not None else {},
        counted_at=history.counted_time(counted) if counted is not None else None,
        crashes=found_crashes, errors_known=errors_known, dumps=None,
        events=events(found_crashes, lines, known.first_seen if known else None),
        hidden_logs=False, copies=copies, not_installed=[],
        has_diagnostics=has,
        connected=False, dumps_at_last=dumps_at_last, changed=changed_since,
        as_of=history.as_of(newest) if newest is not None else None)
