"""The group Safety Cameras of the Maps page: Garmin's safety cameras on a car navigator, by
subscription and region, as safety_cameras.py reads them (it decides what is activated and
written where; the command `openexpress safety-cameras` uses the same). Experimental. The list
is read with the maps (read, in the thread of the page) and drawn under the maps of the user's
own (show). A device that takes no safety cameras is not asked about, and one Garmin's server
lists no subscription for has no group.

Update asks first (ask_update): what is updated, the license, and that an activation cannot be
undone; the first update of a device takes one region. An update that was cut after an
activation is finished without a question and without another activation (finish). An
activation whose outcome nobody knows is never sent again from here: its region shows the
command that does. Restore… puts back the copy of the device's files made before an update,
the newest or an earlier one the user chooses (ask_restore); Garmin's server is not asked.

Has: what the Maps page read of them for the open device (safety_cameras), None without a
group."""
from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402 - imports must follow gi.require_version

from openexpress import i18n, paths  # noqa: E402
from openexpress import safety_cameras as sc  # noqa: E402
from openexpress.connect import ApiError  # noqa: E402
from openexpress.device.storage import FolderNotRead  # noqa: E402
from openexpress.gui.tasks import read_again_after_failure, writes_to_device  # noqa: E402
from openexpress.gui.window_tasks import Answer, chip, confirm, icon_button, inform  # noqa: E402
from openexpress.i18n import _, caption, human_size, ngettext, pgettext  # noqa: E402

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Copy:
    """A copy of the device's safety camera files on this computer: the update it was made
    before (`run`), when, and how many regions that update came to."""

    run: sc.Run
    at: float
    regions: int

    def when(self) -> str:
        return i18n.full_time(datetime.fromtimestamp(self.at))


@dataclass(frozen=True)
class Cameras:
    """What the group shows: the subscriptions Garmin's server lists for the device (`found`)
    with their regions as they are on it (`regions`), whether openExpress has updated no
    region on it yet (`first`), and the copies of its files this computer has, the newest
    first (`copies`); or why the list could not be read or is not shown (`error`)."""

    found: list[sc.Subscription]
    regions: list[sc.Listed]
    first: bool = True
    copies: list[Copy] = field(default_factory=list)
    error: str | None = None


def read(session) -> Cameras | None:
    """What the group shows for the device of `session`, read in the thread of the Maps page:
    one request to Garmin's server, then the sizes of the regions' files on the device. None:
    no group (a device that takes no safety cameras or is a USB drive, neither asked about, or
    one without a subscription). A list that could not be read is said in the group and leaves
    the page its maps; so are a folder of the device that could not be read and a damaged
    record of an earlier update, with which nothing of the device is updated or restored."""
    device = session.device
    if session.mass_storage or not sc.taken_by(device):
        return None
    try:
        found = sc.subscriptions(session.client.safety_camera_updates(device.unit_id))
    except ApiError as e:
        log.warning("safety cameras: the list could not be read: %s", e)
        return Cameras([], [], error=str(e))
    if not found:
        return None
    try:
        copies = [Copy(run, run.copied()["at"], len(run.regions()))
                  for run in reversed(sc.Run.all(device.unit_id))]
        return Cameras(found, sc.listed(session.storage, device, found),
                       not sc.updated_before(device.unit_id), copies)
    except (FolderNotRead, sc.RecordDamaged) as e:
        return Cameras([], [], error=str(e))


def _summary(regions: list[sc.Listed]) -> str:
    """The regions of a subscription in one line, for its row."""
    states = Counter(r.state for r in regions)
    waits, unanswered, left_out = states[sc.WAITS], states[sc.UNANSWERED], states[sc.REINSTALL]
    if waits:
        # Nothing else is updated until these are written (safety_cameras.planned).
        return caption(
            # TRANSLATORS: subtitle of a safety camera subscription on the Maps page: an update
            # stopped after Garmin's server activated a region, before its files were written
            _("Update interrupted"),
            # TRANSLATORS: subtitle of a safety camera subscription on the Maps page, after
            # "Update interrupted": the regions activated whose files wait on this computer
            ngettext("{count} region waits to be written", "{count} regions wait to be written",
                     waits).format(count=waits))
    said = []
    if states[sc.TO_UPDATE]:
        # TRANSLATORS: subtitle of a safety camera subscription on the Maps page; the size of
        # their files follows ("4 regions to update · 1.9 MB")
        said += [ngettext("{count} region to update", "{count} regions to update",
                          states[sc.TO_UPDATE]).format(count=states[sc.TO_UPDATE]),
                 human_size(sum(r.region.size for r in regions if r.state == sc.TO_UPDATE))]
    elif not unanswered and (states[sc.UP_TO_DATE] or not regions):
        # TRANSLATORS: subtitle of a safety camera subscription on the Maps page: no region of
        # it has an update
        said.append(_("Up to date"))
    if unanswered:
        # TRANSLATORS: subtitle of a safety camera subscription on the Maps page: regions whose
        # activation was sent to Garmin's server with an outcome nobody knows; the row of each
        # says what the user can do
        said.append(ngettext("{count} region needs attention", "{count} regions need attention",
                             unanswered).format(count=unanswered))
    if left_out:
        # TRANSLATORS: subtitle of a safety camera subscription on the Maps page: regions
        # Garmin's server marks for installing again, which openExpress does not update
        said.append(ngettext("{count} region left out", "{count} regions left out",
                             left_out).format(count=left_out))
    if not_taken := states[sc.NOT_TAKEN]:
        # TRANSLATORS: subtitle of a safety camera subscription on the Maps page: regions whose
        # kind of file the device has no folder for
        said.append(ngettext("{count} region not for this device",
                             "{count} regions not for this device",
                             not_taken).format(count=not_taken))
    return caption(*said)


def activate_again_command(number: int) -> str:
    """The command that sends the activation of region `number` again, as this install is
    run; without --apply, so run as it is it only says what it would do."""
    program = f"flatpak run {paths.APP_ID}" if paths.in_flatpak() else "openexpress"
    return f"{program} safety-cameras update --activate-again {number}"


def _command_row(win, number: int) -> Adw.ActionRow:
    """Under a region whose activation has an outcome nobody knows: the command that sends it
    again, to copy. The window never sends an activation a second time itself."""
    command = activate_again_command(number)

    def copy(_button) -> None:
        win.get_clipboard().set(command)
        # TRANSLATORS: toast after a command was copied to the clipboard
        win.toast(_("Command copied"))

    row = Adw.ActionRow(title=f"<tt>{GLib.markup_escape_text(command)}</tt>",
                        title_selectable=True)
    # TRANSLATORS: tooltip of the button beside a command shown in the window
    row.add_suffix(icon_button("edit-copy-symbolic", _("Copy Command"), copy))
    return row


_OPTION = re.compile(r"(?<![\w-])--\w[\w-]*")


def _whole_options(text: str) -> str:
    """`text` with each option of the command line it names ("--accept-license") kept on one
    line: a line may break after a hyphen, so a word joiner (U+2060, not drawn) follows each."""
    return _OPTION.sub(lambda found: found.group().replace("-", "-\u2060"), text)


def _region_rows(win, region: sc.Listed) -> list[Adw.ActionRow]:
    said = caption(human_size(region.region.size), sc.state_text(region.state))
    if region.state == sc.UNANSWERED:
        # TRANSLATORS: on the Maps page, under a region of safety cameras whose activation was
        # sent to Garmin's server and got no answer openExpress could use; the command follows
        # in the row below; keep the two options
        again = _("Garmin's server may have counted this activation. To send it again, "
                  "run the command below in a terminal. On its own it only shows what "
                  "it would do: add --apply and --accept-license to send the activation.")
        said += "\n" + _whole_options(again)
    # TRANSLATORS: title of the row of a region of safety cameras on the Maps page; Garmin gives
    # a region a number, no name
    row = Adw.ActionRow(title=_("Region {number}").format(number=region.region.number),
                        subtitle=GLib.markup_escape_text(said))
    if region.state == sc.UNANSWERED:
        return [row, _command_row(win, region.region.number)]
    return [row]


def tell_updated(win) -> None:
    """After an update that went well: what the user does next, and the page read anew."""
    # TRANSLATORS: heading of the message after safety cameras were updated on the device
    inform(win, "safety-cameras-updated", _("Safety Cameras Updated"),
           _("Unplug the device and check that its safety cameras work."))
    win.load_section("maps", force=True)


def _not_written(win, e) -> bool:
    """The failure of an update said in the window's words when a region was not written: what
    its buttons do, where the engine's words name commands. True when it was said."""
    if not isinstance(e, sc.RegionNotWritten):
        return False
    # TRANSLATORS: an error of the window; {error}: why; "Finish the update" is what the button
    # Finish Update of the Maps page does, "restore" what its button Restore… does
    body = _("Region {number} could not be written ({error}). Its files on the device may be "
             "incomplete. Finish the update to write them without another activation, or "
             "restore the previous files.")
    win.error(_("Safety Cameras Not Updated"), body.format(number=e.number, error=e.error))
    return True


def finish(win, button: Gtk.Button) -> None:
    """Finish Update: the regions an earlier update activated written from the files that wait
    on this computer. Nothing is activated, so nothing is asked."""
    s = win.session
    waiting = [r for r in win.safety_cameras.regions if r.state == sc.WAITS]
    win.run_task(
        # TRANSLATORS: progress while safety cameras are updated on the device
        _("Updating Safety Cameras…"),
        writes_to_device(lambda: sc.finish(s.storage, waiting, progress=win.progress)),
        lambda _nothing: tell_updated(win),
        read_again_after_failure(win, "maps", lambda e: _not_written(win, e)),
        # TRANSLATORS: heading of an error: the update of safety cameras failed
        button=button, failed_title=_("Safety Cameras Not Updated"))


def _busy(win) -> bool:
    """Whether a task runs, said as run_task says it. A button still takes a click in the first
    moment of a task, and a question asked then would be answered once the task has ended, with
    the regions and the copies the page read before it: none is asked."""
    if win.busy:
        win.toast(_("Another operation is in progress"))
    return win.busy


def _below_the_question(licenses: list[str]) -> Gtk.Box:
    """Under the words of the question before an update, right above its buttons: the licenses
    of the subscription, then what cannot be undone."""
    below = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    for url in licenses:
        if url.casefold().startswith("https://"):
            # GTK opens it (in the Flatpak through the portal); only a web address is a link.
            below.append(Gtk.LinkButton(uri=url, label=_("License Agreement (EULA)"),
                                        halign=Gtk.Align.CENTER))
        else:
            below.append(Gtk.Label(label=_("License: {url}").format(url=url), wrap=True,
                                   justify=Gtk.Justification.CENTER))
    # TRANSLATORS: in the question before safety cameras are updated, above its buttons
    warning = Gtk.Label(label=_("An activation on Garmin's server cannot be undone. Do not "
                                "unplug the device until the update has finished."),
                        wrap=True, justify=Gtk.Justification.CENTER)
    # In the warning colour of the theme and in bold.
    warning.add_css_class("warning")
    warning.add_css_class("heading")
    below.append(warning)
    return below


def ask_update(win, subscription: sc.Subscription, button: Gtk.Button | None = None) -> None:
    """Update of a subscription: the question, then the update of the regions it names, from
    `button`, which spins meanwhile. The first update of a device takes one region, the
    smallest of the subscription; later ones every region of it that has an update."""
    if _busy(win):
        return
    s, cameras = win.session, win.safety_cameras
    mine = [r for r in cameras.regions if r.region.subscription == subscription.part_number]
    plan = sc.planned([subscription], mine, s.device.unit_id, everything=not cameras.first)
    chosen = plan.regions
    size = human_size(sum(r.region.size for r in chosen))
    if cameras.first:
        # TRANSLATORS: in the question before the first update of safety cameras on a device;
        # {size}: of the region's file
        which = _("The first update takes one region, the smallest: region {number}, {size}. "
                  "Check on the device that it works, then update the rest.").format(
                      number=chosen[0].region.number, size=size)
    else:
        # TRANSLATORS: in the question before safety cameras are updated; {size}: of the
        # regions' files together
        which = ngettext("{count} region will be updated, {size}.",
                         "{count} regions will be updated, {size}.",
                         len(chosen)).format(count=len(chosen), size=size)

    def update():
        win.run_task(
            _("Updating Safety Cameras…"),
            writes_to_device(lambda: sc.update(
                s.storage, s.device, chosen, http=s.client.http, progress=win.progress,
                activate=lambda region: s.client.activate_safety_cameras(
                    s.device.unit_id, region.subscription, region.number))),
            lambda _nothing: tell_updated(win),
            read_again_after_failure(win, "maps", lambda e: _not_written(win, e)),
            button=button, failed_title=_("Safety Cameras Not Updated"))

    body = "\n\n".join((
        _("This is an experimental feature.") + " " + sc.tried_text(), which,
        # TRANSLATORS: in the question before safety cameras are updated: the files the device
        # has now in its folder of safety cameras
        _("openExpress first copies the current files to this computer.")))
    # TRANSLATORS: heading of the question before safety cameras are updated on the device
    confirm(win, "safety-cameras-update", _("Update Safety Cameras?"), body,
            # TRANSLATORS: button that accepts the license agreement and updates the safety
            # cameras
            Answer("ok", _("Accept and Update") if plan.licenses else _("Update"), update,
                   look="suggested"),
            extra=_below_the_question(plan.licenses), wide=True)


def _not_restored(win, e) -> bool:
    """The failure of a restore said in the window's words when files were not put back (the
    engine's name the command). True when it was said."""
    if not isinstance(e, sc.NotRestored):
        return False
    # TRANSLATORS: an error of the window; {error}: why; "Restore again" is to choose Restore…
    # on the Maps page once more
    body = _("Not every file could be put back ({error}). Restore again: it goes on where it "
             "stopped.")
    win.error(_("Safety Camera Files Not Restored"), body.format(error=e.error))
    return True


def tell_nothing_to_restore(win, copy: Copy) -> None:
    """After Restore… found the device's files already as the chosen copy has them."""
    # TRANSLATORS: heading of the message when the device's safety camera files are already
    # as the chosen copy has them
    inform(win, "safety-cameras-nothing-to-restore", _("Nothing to Restore"),
           _("The safety camera files on the device are as in the copy of {date}: nothing to "
             "restore.").format(date=copy.when()))


def _before_text(copy: Copy) -> str:
    """A copy to choose, by when it was made and the update it was made before."""
    return caption(copy.when(),
                   # TRANSLATORS: a copy of the device's safety camera files in the question
                   # of Restore…, after its date ("2026-10-21 13:00 · before the update of 3
                   # regions"): {count}: how many regions the update it was made before came to
                   ngettext("before the update of {count} region",
                            "before the update of {count} regions",
                            copy.regions).format(count=copy.regions))


def ask_restore(win, button: Gtk.Button | None = None) -> None:
    """Restore…: the question with the copies to choose from, the newest chosen; then the
    files of the regions updated since the chosen copy made as it has them, from `button`,
    which spins meanwhile."""
    if _busy(win):
        return
    s, copies = win.session, win.safety_cameras.copies
    # The copy chosen (data, no widget) stays with the answer: the question is closed before
    # its answer comes.
    chosen = [0]

    def restore():
        copy, later = copies[chosen[0]], [newer.run for newer in copies[:chosen[0]]]

        def work() -> bool:
            plan = sc.to_restore(s.storage, copy.run, later)
            if not (plan.back or plan.remove):
                return False
            sc.restore(s.storage, copy.run, plan, progress=win.progress)
            return True

        def done(restored: bool) -> None:
            if not restored:
                tell_nothing_to_restore(win, copy)
                return
            # TRANSLATORS: toast after the safety camera files of a copy were written back to
            # the device
            win.toast(_("Previous safety camera files restored"))
            win.load_section("maps", force=True)

        win.run_task(
            # TRANSLATORS: progress while the safety camera files of a copy are written back
            _("Restoring Safety Camera Files…"),
            writes_to_device(work), done,
            read_again_after_failure(win, "maps", lambda e: _not_restored(win, e)),
            # TRANSLATORS: heading of an error: writing back the safety camera files failed
            button=button, failed_title=_("Safety Camera Files Not Restored"))

    choice = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
    choice.add_css_class("boxed-list")
    first = None
    for number, copy in enumerate(copies):
        check = Gtk.CheckButton(valign=Gtk.Align.CENTER, active=first is None, group=first)
        first = first or check
        # The handler gets the button toggled and holds only the number of its copy.
        check.connect("toggled", lambda toggled, number=number:
                      toggled.get_active() and chosen.__setitem__(0, number))
        row = Adw.ActionRow(title=GLib.markup_escape_text(_before_text(copy)),
                            activatable_widget=check)
        row.add_prefix(check)
        choice.append(row)
    # TRANSLATORS: heading of the question of Restore… in the group Safety Cameras
    confirm(win, "safety-cameras-restore", _("Restore Safety Camera Files?"),
            # TRANSLATORS: the question of Restore… in the group Safety Cameras; the copies to
            # choose from follow
            _("The files of the regions updated since the chosen copy are written back as they "
              "were then. Activations on Garmin's server stay, and updating a restored region "
              "again takes another activation. It is not known yet whether the old files "
              "still work after an activation."),
            # TRANSLATORS: button that writes the safety camera files of the chosen copy back
            # to the device
            Answer("ok", _("Restore"), restore, look="suggested"), extra=choice, wide=True)


def _copies_row(win, copies: list[Copy]) -> Adw.ActionRow:
    """The copies of the device's files this computer has, with Restore…."""
    count = len(copies)
    # TRANSLATORS: title of a row of the group Safety Cameras: the copies of the device's
    # safety camera files that openExpress made on this computer before its updates
    row = Adw.ActionRow(title=_("Copies of the Previous Files"), subtitle=caption(
        # TRANSLATORS: subtitle of the row "Copies of the Previous Files"
        ngettext("{count} copy on this computer", "{count} copies on this computer",
                 count).format(count=count),
        # TRANSLATORS: subtitle of the row "Copies of the Previous Files", after how many there
        # are: when the newest was made ("2 copies on this computer · newest: 2026-10-21 13:00")
        _("newest: {date}").format(date=copies[0].when())))
    row.add_suffix(win._button(_("Restore…"), lambda button: ask_restore(win, button),
                               with_button=True))
    return row


def _subscription_row(win, cameras: Cameras, subscription: sc.Subscription) -> Adw.ExpanderRow:
    """A subscription under the name Garmin's server gives it: what is to do in one line and
    its button, its regions inside; open when a region needs the user. While a region of any
    subscription waits to be written, only that can be done (safety_cameras.planned)."""
    regions = [r for r in cameras.regions if r.region.subscription == subscription.part_number]
    row = Adw.ExpanderRow(
        title=GLib.markup_escape_text(subscription.name),
        subtitle=GLib.markup_escape_text(_summary(regions)),
        expanded=any(r.state in (sc.WAITS, sc.UNANSWERED) for r in regions))
    if any(r.state == sc.WAITS for r in regions):
        # TRANSLATORS: button of a safety camera subscription whose update was interrupted: it
        # writes the regions already activated to the device
        row.add_suffix(win._button(_("Finish Update"), lambda button: finish(win, button),
                                   "suggested-action", with_button=True))
    elif (any(r.state == sc.TO_UPDATE for r in regions)
          and not any(r.state == sc.WAITS for r in cameras.regions)):
        row.add_suffix(win._button(
            _("Update"), lambda button: ask_update(win, subscription, button),
            "suggested-action", with_button=True))
    for region in regions:
        for line in _region_rows(win, region):
            row.add_row(line)
    return row


def show(win) -> None:
    """The group drawn at the end of the Maps page as it is now, from what the page read
    (win.safety_cameras); nothing when there is no group."""
    cameras = win.safety_cameras
    if cameras is None:
        return
    # TRANSLATORS: heading of the group of Garmin's safety cameras (speed cameras, Cyclops) on
    # the Maps page of a car navigator
    group = win.sections["maps"].group(_("Safety Cameras"))
    # TRANSLATORS: beside the heading of the group Safety Cameras of the Maps page: not yet
    # tried on every device
    group.set_header_suffix(chip(pgettext("chip", "Experimental"), "dimmed",
                                 valign=Gtk.Align.CENTER))
    if cameras.error is not None:
        # TRANSLATORS: title of the one row of the group Safety Cameras when Garmin's server
        # could not be asked for the subscriptions of the device
        group.add(Adw.ActionRow(title=_("Safety Camera Subscriptions"),
                                subtitle=GLib.markup_escape_text(
                                    _("Could not check") + "\n" + cameras.error)))
        return
    for subscription in cameras.found:
        group.add(_subscription_row(win, cameras, subscription))
    if cameras.copies:
        group.add(_copies_row(win, cameras.copies))
