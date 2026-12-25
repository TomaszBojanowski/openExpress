"""The group Safety Cameras of the Maps page: Garmin's safety cameras on a car navigator, by
subscription and region, as safety_cameras.py reads them (it decides what is activated and
written where; the command `openexpress safety-cameras` uses the same). Experimental. The list
is read with the maps (read, in the thread of the page) and drawn under the maps of the user's
own (show). A device that takes no safety cameras is not asked about, and one Garmin's server
lists no subscription for has no group.

Has: what the Maps page read of them for the open device (safety_cameras), None without a
group."""
from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402 - imports must follow gi.require_version

from openexpress import paths  # noqa: E402
from openexpress import safety_cameras as sc  # noqa: E402
from openexpress.connect import ApiError  # noqa: E402
from openexpress.gui.window_tasks import chip, icon_button  # noqa: E402
from openexpress.i18n import _, caption, human_size, ngettext, pgettext  # noqa: E402

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Cameras:
    """What the group shows: the subscriptions Garmin's server lists for the device (`found`)
    with their regions as they are on it (`regions`), or why the list could not be read
    (`error`)."""

    found: list[sc.Subscription]
    regions: list[sc.Listed]
    error: str | None = None


def read(session) -> Cameras | None:
    """What the group shows for the device of `session`, read in the thread of the Maps page:
    one request to Garmin's server, then the sizes of the regions' files on the device. None:
    no group (a device that takes no safety cameras or is a USB drive, neither asked about, or
    one without a subscription). A list that could not be read is said in the group and leaves
    the page its maps."""
    device = session.device
    if session.mass_storage or not sc.taken_by(device):
        return None
    try:
        found = sc.subscriptions(session.client.safety_camera_updates(device.unit_id))
    except ApiError as e:
        log.warning("safety cameras: the list could not be read: %s", e)
        return Cameras([], [], str(e))
    if not found:
        return None
    return Cameras(found, sc.listed(session.storage, device, found))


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
    elif not unanswered:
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
    return caption(*said)


def activate_again_command(number: int) -> str:
    """The command that sends the activation of region `number` again, as this install is
    run."""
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


def _region_rows(win, region: sc.Listed) -> list[Adw.ActionRow]:
    said = caption(human_size(region.region.size), sc.state_text(region.state))
    if region.state == sc.UNANSWERED:
        # TRANSLATORS: on the Maps page, under a region of safety cameras whose activation was
        # sent to Garmin's server and got no answer openExpress could use; the command follows
        # in the row below
        said += "\n" + _("Garmin's server may have counted this activation. To send it again, "
                         "run this command in a terminal:")
    # TRANSLATORS: title of the row of a region of safety cameras on the Maps page; Garmin gives
    # a region a number, no name
    row = Adw.ActionRow(title=_("Region {number}").format(number=region.region.number),
                        subtitle=GLib.markup_escape_text(said))
    if region.state == sc.UNANSWERED:
        return [row, _command_row(win, region.region.number)]
    return [row]


def _subscription_row(win, subscription: sc.Subscription,
                      regions: list[sc.Listed]) -> Adw.ExpanderRow:
    """A subscription under the name Garmin's server gives it: what is to do in one line, its
    regions inside; open when a region needs the user."""
    row = Adw.ExpanderRow(
        title=GLib.markup_escape_text(subscription.name),
        subtitle=GLib.markup_escape_text(_summary(regions)),
        expanded=any(r.state in (sc.WAITS, sc.UNANSWERED) for r in regions))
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
        group.add(_subscription_row(win, subscription, [
            r for r in cameras.regions if r.region.subscription == subscription.part_number]))
