"""The start page of the window: the Garmin devices as tiles, the root of the window's
navigation (the view of one device comes above it, with the back arrow to this page).

It shows only what it is given (devicelist.Tile and how the device is connected) and tells
which tile was clicked by its place in that list (each tile keeps it): it never holds a
device, an address or a unit ID."""

from __future__ import annotations

from datetime import datetime

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402

from openexpress import devicelist, tile_facts  # noqa: E402
from openexpress.devicelist import CONNECTED, LIST, ON_ACCOUNT, REMEMBERED  # noqa: E402
from openexpress.gui import activities_since, focus, sports  # noqa: E402
from openexpress.gui.window_tasks import chip, new_spinner, wrapping_line  # noqa: E402
from openexpress.gui.words import (  # noqa: E402
    last_seen_tooltip,
    never_synced,
    never_synced_tooltip,
    primary_wearable_tooltip,
)
from openexpress.i18n import _, full_time, ngettext, pgettext  # noqa: E402
from openexpress.known_devices import (  # noqa: E402
    BIKE_ACCESSORY,
    BIKE_SENSOR,
    BLOOD_PRESSURE_MONITOR,
    CYCLING_COMPUTER,
    HANDHELD,
    HEART_RATE_MONITOR,
    SCALE,
    WATCH,
)
from openexpress.paths import APP_ID  # noqa: E402

TILE_ICON_SIZE = 96
# The spinner of a tile being opened, over its picture.
TILE_SPINNER_SIZE = 32
ROW_ICON_SIZE = 48  # in a row of a list (a section of many devices)
REMEMBERED_PICTURE_SIZE = 128  # on the page of a remembered device
# The icon of a device without a picture stands back from the pictures beside it: this much
# of the place of a picture (a picture of a device leaves room around the device, as the
# Venu 2's does), and dimmed (oe-placeholder); the place keeps the size of a picture.
PLACEHOLDER_SCALE = 0.72
# A row of a list as an Adw.ActionRow of the same list (measured with libadwaita 1.9): at
# least 50 px tall, 12 px at its sides and after the picture, 6 px above and below its texts
# and before its arrow, 3 px between the texts.
ROW_MIN_HEIGHT, ROW_SIDE, ROW_TEXTS_AROUND, ROW_TEXTS_SPACING = 50, 12, 6, 3
# The icon of a tile without a picture, by the kind of the device (the files in data/,
# symbolic: in the colours of the light or dark theme); without a kind a neutral one, so
# that a device of an unknown kind never looks like a watch.
KIND_ICONS = {
    WATCH: f"{APP_ID}-watch-symbolic",
    CYCLING_COMPUTER: f"{APP_ID}-cycling-computer-symbolic",
    BIKE_ACCESSORY: f"{APP_ID}-bike-accessory-symbolic",
    HANDHELD: f"{APP_ID}-handheld-symbolic",
    HEART_RATE_MONITOR: f"{APP_ID}-heart-rate-monitor-symbolic",
    SCALE: f"{APP_ID}-scale-symbolic",
    BLOOD_PRESSURE_MONITOR: f"{APP_ID}-blood-pressure-monitor-symbolic",
    BIKE_SENSOR: f"{APP_ID}-bike-sensor-symbolic",
}
DEVICE_ICON = f"{APP_ID}-device-symbolic"
# The same kinds drawn for 16 px (2 px lines), where the tile's icons come out too thin: the
# side panel's Device. The kinds that do not open as a device take the neutral one.
SMALL_KIND_ICONS = {
    WATCH: f"{APP_ID}-watch-small-symbolic",
    CYCLING_COMPUTER: f"{APP_ID}-cycling-computer-small-symbolic",
    HANDHELD: f"{APP_ID}-handheld-small-symbolic",
    BIKE_ACCESSORY: f"{APP_ID}-bike-accessory-small-symbolic",
}
SMALL_DEVICE_ICON = f"{APP_ID}-device-small-symbolic"
# One width for every tile, in every section (never fitted to the longest text of a
# section), from the width of the page: as many tiles on a line as fit at least
# MIN_TILE_WIDTH each, TILE_SPACING between them, sharing the line out; three in a window
# 1000 px wide (where Adw.Clamp gives the page about 760 px), one filling the line in a
# narrow window. A longer name is cut short; the words under it take at most three lines.
MIN_TILE_WIDTH = 220
MAX_TILE_WIDTH = 300  # in a wide window: the tiles do not grow past it, the block is centred
TILE_SPACING = 12
SUBTITLE_LINES = 3

# The program's own style (loaded once per display). The tiles of the start page: a quiet
# 1px edge around the tile of a connected device; the accent only under the pointer or with
# the keyboard focus. The edge is an outline drawn inside the tile: neither its size nor the
# layout changes. A row that wraps with a libadwaita older than 1.7 (window_tasks.wrapping_row): no
# room around each of its widgets, as in a box. Every chip of the window (window_tasks.chip:
# the tiles, the rows of the list view, the title of a page, the update on the device page, the
# origin of a course) has the class oe-chip and its one shape: font, padding, rounding; its
# style (accent, warning, dimmed) gives only its colours. The lap chosen on an activity's page
# is tinted with the accent; the map's hint is a rounded label. A flow box of the class
# oe-plain lays out, nothing more: its children get no background under the pointer
# (libadwaita gives one to a child that can be activated). A note of a question (oe-note: what
# the device does with a file) is a faint rounded box, a warning one in the colours of a
# warning.
CSS = """
/* An item of a menu made of a flat button (Try Again in the popover of the server state):
   its words not bold, as those of a menu. */
button.oe-menu-item,
button.oe-menu-item label {
  font-weight: normal;
}
flowboxchild.oe-tile.connected {
  outline: 1px solid alpha(currentColor, 0.15);
  outline-offset: -1px;
}
flowboxchild.oe-tile:hover,
flowboxchild.oe-tile:focus:focus-visible {
  outline: 2px solid alpha(@accent_color, 0.7);
  outline-offset: -2px;
}
flowbox.oe-wrap > flowboxchild {
  padding: 0;
}
label.oe-chip {
  padding: 1px 11px;
  border-radius: 999px;
  font-size: 0.9em;
  font-weight: 600;
}
label.oe-chip.accent {
  color: @accent_color;
  background-color: alpha(@accent_bg_color, 0.16);
}
label.oe-chip.warning {
  color: @warning_color;
  background-color: alpha(@warning_bg_color, 0.22);
}
label.oe-chip.dimmed {
  /* libadwaita 1.7 dims every widget of the class "dimmed" (opacity 0.55): a grey chip has
     its colours from here only, else it is fainter than the line under it. */
  opacity: 1;
  color: alpha(currentColor, 0.8);
  background-color: alpha(currentColor, 0.12);
}
image.oe-placeholder {
  color: alpha(currentColor, 0.5);
}
row label.subtitle.warning {
  /* libadwaita dims the subtitle of every row: dimmed, the colour of a warning is fainter
     than the words of the rows beside it. */
  opacity: 1;
}
row.oe-lap-chosen {
  background-color: alpha(@accent_bg_color, 0.15);
}
label.oe-map-hint {
  padding: 6px 12px;
  border-radius: 999px;
}
flowbox.oe-plain > flowboxchild,
flowbox.oe-plain > flowboxchild:hover,
flowbox.oe-plain > flowboxchild:selected {
  background: none;
}
label.oe-note {
  padding: 10px 12px;
  border-radius: 12px;
  background-color: alpha(currentColor, 0.07);
}
label.oe-note.warning {
  color: @warning_color;
  background-color: alpha(@warning_bg_color, 0.22);
}
/* The page Device Status: its summary, the round icon in the colour of its state, and the
   card of the storage. */
box.oe-status-summary {
  padding: 18px;
}
box.oe-status-storage {
  padding: 16px;
  /* Its own: under a status page (a device without diagnostic data) libadwaita spaces the
     boxes wide. */
  border-spacing: 12px;
}
image.oe-status-icon {
  padding: 12px;
  border-radius: 999px;
}
image.oe-status-icon.good {
  color: @success_color;
  background-color: alpha(@success_bg_color, 0.18);
}
image.oe-status-icon.warning {
  color: @warning_color;
  background-color: alpha(@warning_bg_color, 0.22);
}
image.oe-status-icon.unknown {
  color: alpha(currentColor, 0.7);
  background-color: alpha(currentColor, 0.1);
}
"""


def load_css(display) -> None:
    """The program's style (CSS), the colours of the sports (gui/sports.py), the look of
    the Activities page (gui/activities_since.py) and the frame of the focus (gui/focus.py)."""
    provider = Gtk.CssProvider()
    style = CSS + sports.css() + activities_since.CSS + focus.CSS
    if hasattr(provider, "load_from_string"):  # GTK 4.12
        provider.load_from_string(style)
    else:
        provider.load_from_data(style, -1)
    Gtk.StyleContext.add_provider_for_display(display, provider,
                                              Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def columns(width: int, most: int | None = None) -> tuple[int, int]:
    """How many tiles share a line of this many pixels, and how wide each one is: as many as
    fit at least MIN_TILE_WIDTH wide, TILE_SPACING between them, never fewer than one, nor
    more than the most tiles a section has (`most`); each at most MAX_TILE_WIDTH wide but
    when only one fits (a narrow window: one column on the whole line)."""
    fit = max(1, (width + TILE_SPACING) // (MIN_TILE_WIDTH + TILE_SPACING))
    count = max(1, min(fit, most)) if most else fit
    tile = max(1, (width - TILE_SPACING * (count - 1)) // count)
    return count, tile if fit == 1 else min(tile, MAX_TILE_WIDTH)


def _tile_grid() -> Gtk.FlowBox:
    # Filling the line, from the left where the heading is: the grid shares the line out
    # into as many equal places as tiles share it (_TileColumns), also when it has fewer
    # tiles than that; a tile asks only for what its content needs, so that the window can
    # always get narrower.
    return Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                       activate_on_single_click=True, min_children_per_line=1,
                       max_children_per_line=4, column_spacing=TILE_SPACING,
                       row_spacing=TILE_SPACING, valign=Gtk.Align.START,
                       halign=Gtk.Align.FILL)


class _ColumnsLayout(Gtk.LayoutManager):
    """The layout of _TileColumns: its one child as wide as the block of tiles and in the
    middle (never a minimum: the window can always get narrower), and then the width it was
    given told to the widget (which GTK hands over: nothing is kept here)."""

    __gtype_name__ = "OpenExpressColumnsLayout"

    def do_get_request_mode(self, widget):
        child = widget.get_first_child()
        return child.get_request_mode() if child is not None else Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_measure(self, widget, orientation, for_size):
        child = widget.get_first_child()
        if child is None or not child.should_layout():
            return 0, 0, -1, -1
        if orientation == Gtk.Orientation.VERTICAL and for_size >= 0:
            for_size = widget.block(for_size)  # its height at the width it will have
        return child.measure(orientation, for_size)

    def do_allocate(self, widget, width, height, baseline):
        widget.allocated(width)
        child = widget.get_first_child()
        if child is not None and child.should_layout():
            inner = widget.block(width)
            place = Gsk.Transform.new().translate(Graphene.Point().init((width - inner) // 2, 0))
            child.allocate(inner, height, baseline, place)


class _TileColumns(Adw.Bin):
    """The headings and tiles of the start page: on a new width or count of tiles, sets how
    many tiles share a line and their width (columns(), in `layout`), the same in every
    section, and keeps their block that wide, in the middle of the page. Set when the window
    is idle, never during its layout, only on a change."""

    __gtype_name__ = "OpenExpressTileColumns"

    def __init__(self, child: Gtk.Widget, grids: list):
        super().__init__(child=child)
        self.set_layout_manager(_ColumnsLayout())
        self._grids = grids
        self._margins = child.get_margin_start() + child.get_margin_end()
        self.layout = (0, MIN_TILE_WIDTH)  # (tiles on a line, their width): none set yet
        self._wanted = None
        self._most = 0  # the most tiles a section has (0: none)
        self._width = None  # the width the page was given last

    def set_most(self, most: int) -> None:
        """The most tiles a section has now: no more columns than that."""
        if most != self._most:
            self._most = most
            if self._width is not None:
                self.allocated(self._width)

    def allocated(self, width: int) -> None:
        """The page got this width (from its layout): the tiles follow, once it is idle."""
        # A scrollbar that comes with the new layout makes the page narrower, so that fewer
        # tiles share a line and the page gets longer: that layout stays, nothing goes back.
        self._width = width
        wanted = columns(width - self._margins, self._most or None)
        if wanted != self.layout and wanted != self._wanted:
            if self._wanted is None:
                GLib.idle_add(self._apply)
            self._wanted = wanted

    def block(self, width: int) -> int:
        """How wide the block of headings and tiles is in a page this wide: as wide as the
        tiles on a line and the room between them, never wider than the page."""
        count, tile = self.layout
        if not count or not self._most:
            return width
        return min(width, count * tile + TILE_SPACING * (count - 1) + self._margins)

    def _apply(self) -> bool:
        wanted, self._wanted = self._wanted, None
        if self.get_root() is None:  # the page left its window meanwhile: nothing to lay out
            return False
        if wanted is not None and wanted != self.layout:
            self.layout = wanted
            # Each grid gets how many share a line and shares its line out itself; the tiles
            # get no width (one that became their minimum kept the window from getting
            # narrower).
            for grid in self._grids:
                grid.set_max_children_per_line(wanted[0])
            self.queue_resize()  # the block's new width, in the middle
        return False


def _device_list() -> Gtk.ListBox:
    rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START)
    rows.add_css_class("boxed-list")
    return rows


def _heading(text: str) -> Gtk.Label:
    label = Gtk.Label(label=text, xalign=0, visible=False)
    label.add_css_class("heading")
    return label


class _Section:
    """One section of the start page: its title, its tiles (a grid) or its rows (a list, for
    many devices) and what its items show now."""

    def __init__(self, title: str, on_open):
        self.title = _heading(title)
        self.grid, self.list = _tile_grid(), _device_list()
        self.grid.set_visible(False)
        self.list.set_visible(False)
        self.shown = None
        if on_open is not None:
            # The key the item was given (its place in the list shown), read from the item
            # the signal hands over: the handlers hold no widget.
            self.grid.connect("child-activated", lambda _grid, child: on_open(child.key))
            self.list.connect("row-activated", lambda _rows, row: on_open(row.key))

    def items(self) -> list:
        """Its tiles or its rows, in order (one of the two is empty)."""
        found = []
        for container in (self.grid, self.list):
            child = container.get_first_child()
            while child is not None:
                found.append(child)
                child = child.get_next_sibling()
        return found


def _one_gone(before, after) -> int | None:
    """The place of the one item that `after` (a section's mode and display keys) no longer
    has of `before`, the rest the same, in the same order and laid out the same way; None
    otherwise (the section is built again)."""
    if before is None or before[0] != after[0] or len(before[1]) != len(after[1]) + 1:
        return None
    old, new = before[1], after[1]
    place = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), len(new))
    return place if old[:place] + old[place + 1:] == new else None


def display_key(tile, how: str) -> tuple:
    """What a tile shows: the same tile is not built again (e.g. when the account's list
    only adds its flags to a connected device), but it is when its chips change."""
    return tile.description, how, tile.connected, tuple(chips(tile))


# The chips of a tile: only what the tile would not say otherwise, at most MAX_CHIPS, in
# this order: an update copied already that the connected device installs once unplugged
# (or ejected, a drive), else an update to install (found by the window's check, at most
# known_devices.UPDATE_FOUND_KEPT_S ago), activities to sync or a device never
# synced here (connected, of the account), a USB drive, the account's primary device, a
# device off the account (only when the account's list is known for it; never a drive, which
# needs no account), and last a device synced here before with nothing to upload now. The
# accent only for what there is to do; colours of the theme only (the style is a class of
# CSS), no icons.
MAX_CHIPS = 2


def update_available() -> str:
    """The words of the chip of an update to install: on the tile and on the device page."""
    # TRANSLATORS: a chip on the tile of a device on the start page (its tooltip says when
    # the check found it), and under the software version on the device page
    return _("Update available")


def component_update() -> str:
    """The words of the chip of updates to install that are of the device's components alone,
    none of its software: on the tile and on the device page."""
    # TRANSLATORS: a chip on the tile of a device on the start page (its tooltip says when
    # the check found it), and under the software version on the device page: Garmin offers
    # an update of a component of the device (a map support file, a sensor's firmware), not
    # of its software
    return pgettext("chip", "Component update")


def update_ready() -> str:
    """The words of the chip of an update copied already, under the software version on the
    device page (the row "Device Software" says what to do)."""
    # TRANSLATORS: a chip under the software version on the device page: an update is copied
    # to the device, which installs it once disconnected
    return _("Update ready")


def chips(tile, now: float | None = None) -> list[tuple[str, str, str | None]]:
    """(words, style: "warning", "dimmed" or "accent", tooltip or None) of each chip: from
    the facts of the tile (tile_facts.TILE_FIELDS, as tile_facts.read gave them) and what
    the device itself shows (tile_facts.DEVICE_FIELDS), nothing else
    (tests/test_tile_facts.py)."""
    said = []
    found = tile_facts.update_still_recent(tile.update_found, now)
    if tile.update_ready is not None:
        # Wins over an update still to install, as on the device page.
        if tile.kind == "ums":
            # TRANSLATORS: a chip on the tile of a USB drive: an update is copied to it, the
            # device installs it once ejected
            words = pgettext("chip", "Eject to install")
        else:
            # TRANSLATORS: a chip on the tile of a connected device: an update is copied to
            # it, the device installs it once unplugged
            words = pgettext("chip", "Unplug to install")
        when = full_time(datetime.fromtimestamp(tile.update_ready))
        # TRANSLATORS: tooltip of an update chip on a device's tile: when the updates were checked;
        # {when}: a date and an hour
        said.append((words, "warning", _("Checked {when}").format(when=when)))
    elif found is not None:
        said.append((component_update() if tile.update_components else update_available(),
                     "warning",
                     _("Checked {when}").format(when=full_time(datetime.fromtimestamp(found)))))
    if tile.to_sync:
        count = tile.to_sync
        if tile.synced_at is not None:
            # TRANSLATORS: the tooltip of the chip "To sync": activities on the device that
            # openExpress has not uploaded yet, since its last sync (a date and an hour)
            tooltip = ngettext("{count} new activity since {when}",
                               "{count} new activities since {when}", count).format(
                count=count, when=full_time(datetime.fromtimestamp(tile.synced_at)))
        else:
            # TRANSLATORS: tooltip of the chip "To sync" when no last sync is known: activities on
            # the device not uploaded yet
            tooltip = ngettext("{count} new activity", "{count} new activities",
                               count).format(count=count)
        # TRANSLATORS: a chip on the tile of a connected device: it has activities that
        # openExpress has not uploaded yet
        said.append((pgettext("chip", "To sync"), "accent", tooltip))
    elif tile.never_synced:
        said.append((never_synced(), "dimmed", never_synced_tooltip()))
    if tile.kind == "ums":
        # TRANSLATORS: a chip on the tile of a device in mass storage mode
        said.append((pgettext("chip", "USB drive"), "dimmed", None))
    if tile.primary:
        # TRANSLATORS: a chip on the tile of the primary wearable of the Garmin account (its
        # tooltip says what it is)
        said.append((_("Primary"), "dimmed", primary_wearable_tooltip()))
    if tile.account_known and not tile.on_account and tile.kind != "ums":
        # TRANSLATORS: a chip on the tile of a device that is not on the Garmin account
        said.append((_("Not on your account"), "dimmed", None))
    if tile.to_sync == 0 and not tile.never_synced and tile.synced_at is not None:
        # Counted (a count of 0 comes only for a device synced here before), nothing to
        # upload, and a sync recorded (files marked as uploaded alone are no sync): last, it
        # gives way to every other chip.
        # TRANSLATORS: a chip on the tile of a connected device that openExpress has synced
        # before and that has no activities to upload now
        said.append((pgettext("chip", "Synced"), "dimmed", None))
    return said[:MAX_CHIPS]


class _ChipsLayout(Gtk.LayoutManager):
    """The layout of the row of chips of a tile: it asks for no more width than its chips need
    at least, and lays them out in the width the tile gives it. Asking for all of them on one
    line would make the tiles wider, so that fewer of them share a line."""

    __gtype_name__ = "OpenExpressChipsLayout"

    def do_get_request_mode(self, widget):
        child = widget.get_first_child()
        return child.get_request_mode() if child is not None else Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_measure(self, widget, orientation, for_size):
        child = widget.get_first_child()
        if child is None or not child.should_layout():
            return 0, 0, -1, -1
        least, natural, low, high = child.measure(orientation, for_size)
        if orientation == Gtk.Orientation.HORIZONTAL:
            return least, least, -1, -1
        return least, natural, low, high

    def do_allocate(self, widget, width, height, baseline):
        child = widget.get_first_child()
        if child is not None and child.should_layout():
            child.allocate(width, height, baseline, None)


def chips_row(said, align: Gtk.Align = Gtk.Align.CENTER) -> Adw.Bin:
    """The chips of a tile on a line in the middle (`align`: from its start in a list),
    wrapped when the tile is too narrow, never making it wider (_ChipsLayout). Without chips
    the line keeps the height of one, so every tile is as tall and the words under the names
    line up. Its chips change alone (StartPage.set_chips: its child)."""
    holder = Adw.Bin(child=_chips_line(said, align))
    holder.set_layout_manager(_ChipsLayout())
    return holder


def _chips_line(said, align: Gtk.Align = Gtk.Align.CENTER) -> Gtk.Widget:
    row = wrapping_line(6, align)
    for words, style, tooltip in said:
        row.append(chip(words, style, ellipsize=Pango.EllipsizeMode.END, tooltip_text=tooltip))
    if not said:
        # A chip without words or colour: the font and padding of one, nothing to see.
        row.append(chip(""))
    return row


class StartPage:
    """The page "Devices": a notice on top (the state on USB, while no device is open), the
    tiles of the devices connected, of those remembered and not connected, and of those only
    on the Garmin account. `on_open(key)` is called with the place the tile clicked had in
    the list given to show(), whatever section it is in."""

    def __init__(self, on_open=None, header_start=(), header_end=(), picture_of=None):
        # How the sections show their devices (devicelist.layout): the view chosen in the
        # page's menu; the next show() lays them out so.
        self.view = devicelist.AUTO
        self.opening = None  # the key of the tile whose device is being opened (set_opening)
        self.header = Adw.HeaderBar()
        for widget in header_start:
            self.header.pack_start(widget)
        for widget in header_end:
            self.header.pack_end(widget)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        # Until the first detection finishes it is not known which devices are connected.
        loading = Adw.StatusPage(title=_("Detecting the Device…"))
        if hasattr(Adw, "SpinnerPaintable"):
            loading.set_paintable(Adw.SpinnerPaintable.new(loading))
        self.stack.add_named(loading, "loading")

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=24,
                       margin_bottom=24, margin_start=12, margin_end=12)
        self.notice_group = Adw.PreferencesGroup(visible=False)
        self.notice = Adw.ActionRow()
        self.notice_icon = Gtk.Image(icon_name=APP_ID, pixel_size=32)
        self.notice_spinner = new_spinner()
        self.notice.add_prefix(self.notice_icon)
        self.notice.add_prefix(self.notice_spinner)
        self.notice_group.add(self.notice)
        self._notice = None
        # Whether the page wants the notice (show); it is shown once it has its words.
        self._notice_wanted = False
        # The picture known of a part number (never by unit ID), read from the window's
        # store when a tile is built; set_picture puts one into the tiles already there.
        self._picture_of = picture_of or (lambda _part: None)
        self.set_empty("", "", False)
        page.append(self.notice_group)  # the whole width, above the block of tiles
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)

        self._sections = {
            # TRANSLATORS: heading above the tiles of the devices connected now
            CONNECTED: _Section(_("Connected"), on_open),
            # TRANSLATORS: heading above the tiles of the devices seen before, not connected now
            REMEMBERED: _Section(_("Remembered"), on_open),
            # TRANSLATORS: heading above the tiles of the devices of the Garmin account that
            # were never connected to this computer
            ON_ACCOUNT: _Section(_("On the Account"), on_open),
        }
        for section in self._sections.values():
            box.append(section.title)
            box.append(section.grid)
            box.append(section.list)
        # One sentence under the tiles while the account's list is not known: why the tiles
        # say nothing of the account (set_account_note).
        self.account_note = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER,
                                      visible=False, css_classes=["dim-label", "caption"])
        box.append(self.account_note)
        # The tiles' width, from the width of the page, the same in every section.
        self.columns = _TileColumns(box, [s.grid for s in self._sections.values()])
        page.append(self.columns)
        clamp = Adw.Clamp(maximum_size=900, child=page)
        self.stack.add_named(Gtk.ScrolledWindow(child=clamp,
                                                hscrollbar_policy=Gtk.PolicyType.NEVER),
                             "content")
        self.stack.set_visible_child_name("loading")

        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(self.header)
        # Devices that stopped responding: what to do, above everything (set_stalled); their
        # names as they are, not markup ("&", "<" in a name).
        self.banner = Adw.Banner(revealed=False, use_markup=False)
        view.add_top_bar(self.banner)
        # TRANSLATORS: title of the start page, which lists the Garmin devices
        self.page = Adw.NavigationPage(title=_("Devices"), tag="start", child=view)

    def set_empty(self, title: str, description: str, busy: bool,
                  icon: str | None = None) -> None:
        """The words of the notice on top (those of the device pages while no device is
        open: no device, one that is starting, one that is not ready); `icon`: its icon when
        not the program's."""
        if self._notice == (title, description, busy, icon):
            return
        self._notice = (title, description, busy, icon)
        self.notice_icon.set_from_icon_name(icon or APP_ID)
        self.notice.set_title(title)
        self.notice.set_subtitle(description)
        self.notice_spinner.set_visible(busy)
        self.notice_icon.set_visible(not busy)
        self._show_notice()

    def _show_notice(self) -> None:
        """The notice shown while the page wants it and it has a title: its words come with the
        window's first look at USB, a moment after the page (and after the open device was
        unplugged), never a card with only its icon."""
        self.notice_group.set_visible(self._notice_wanted and bool(self.notice.get_title()))

    def set_stalled(self, text: str | None) -> None:
        """The banner of the devices that stopped responding (stalled.show); None: none."""
        if text:
            self.banner.set_title(text)
        self.banner.set_revealed(bool(text))

    def set_account_note(self, text: str | None) -> None:
        """The sentence under the tiles about the account (start_window.account_note);
        None: none."""
        if text:
            self.account_note.set_label(text)
        self.account_note.set_visible(bool(text))

    def show(self, entries, notice: bool) -> None:
        """The tiles (devicelist.Tile, how the device is connected), each in its section, in
        this order within it; `notice`: whether the notice on top is shown. Each item keeps
        its place in `entries`, which on_open is given."""
        self._notice_wanted = notice
        self._show_notice()
        parts: dict[str, list] = {name: [] for name in self._sections}
        for key, (tile, how) in enumerate(entries):
            parts[devicelist.section(tile)].append((key, tile, how))
        self.columns.set_most(max(len(part) for part in parts.values()))
        for name, section in self._sections.items():
            part = parts[name]
            mode = devicelist.layout(len(part), self.view)  # automatic: a list for many
            keys = (mode, [display_key(tile, how) for _key, tile, how in part])
            built = False
            if keys != section.shown:  # items that show the same keep their widgets
                gone = _one_gone(section.shown, keys)
                # One device went (forgotten or unplugged): only its item goes.
                if gone is not None:
                    (section.list if mode == LIST else section.grid).remove(
                        section.items()[gone])
                else:
                    built = True
                    section.grid.remove_all()
                    section.list.remove_all()
                    for key, tile, how in part:
                        picture = self._picture_of(tile.image_part_number)
                        item = (DeviceRow(tile, how, picture) if mode == LIST
                                else tile_widget(tile, how, picture))
                        item.key = key
                        (section.list if mode == LIST else section.grid).append(item)
                section.shown = keys
            if not built:  # the same items: their places may have moved; a kind learnt since
                for item, (key, tile, _how) in zip(section.items(), part, strict=True):
                    item.key = key
                    if not item.has_picture:
                        show_placeholder(tile_image(item), kind_icon(devicelist.icon_kind(tile)),
                                         item.place)
            section.title.set_visible(bool(part))
            section.grid.set_visible(mode is not None and mode != LIST)
            section.list.set_visible(mode == LIST)
        self.stack.set_visible_child_name("content")
        self.set_opening(self.opening)  # the items built again show it too

    def set_opening(self, key: int | None) -> None:
        """The tile at `key` (its place in the list given to show()) shows that its device is
        being opened (show_opening), the others not; None: none."""
        self.opening = key
        for section in self._sections.values():
            for item in section.items():
                show_opening(item, key is not None and getattr(item, "key", None) == key)

    def set_chips(self, key: int, tile) -> bool:
        """The chips of the tile at `key` (its place in the list given to show()) as `tile`
        says them now: only its row of chips is changed, the tile (or the row of a list) is not
        built again (a count that came after the page was drawn). False when no item has that
        key."""
        for section in self._sections.values():
            for place, item in enumerate(section.items()):
                if getattr(item, "key", None) != key:
                    continue
                if isinstance(item, DeviceRow):
                    item.set_chips(chips(tile))
                elif getattr(item, "chips", None) is not None:
                    item.chips.set_child(_chips_line(chips(tile)))
                mode, keys = section.shown  # what it shows, for the next show()
                keys = list(keys)
                keys[place] = display_key(tile, keys[place][1])
                section.shown = (mode, keys)
                return True
        return False

    def set_picture(self, part_number: str, texture) -> None:
        """The picture of the devices of this part number, put into their tiles that are
        there (the same widgets: nothing is built again); those built later read it from
        the window's store (picture_of)."""
        for section in self._sections.values():
            for item in section.items():
                if getattr(item, "part_number", None) == part_number:
                    show_picture(tile_image(item), texture, item.place)
                    item.has_picture = True

    def tiles(self) -> list:
        """The items shown (tiles, or rows of a section of many), in the order of the whole
        list: the connected ones, the remembered ones, those only on the account."""
        return [item for section in self._sections.values() for item in section.items()]


class RememberedPage:
    """The read-only view of a device remembered, not connected: what was known when last
    seen, and its last sync. Sync and the rows of updates and maps are disabled; the banner
    says why. Given words only (never a device, an address or a unit ID) and the model's
    image: its kind's icon, then its picture, as on its tile."""

    def __init__(self):
        header = Adw.HeaderBar()
        # TRANSLATORS: button that starts syncing
        self.sync_button = Gtk.Button(label=_("Sync"), sensitive=False)
        header.pack_end(self.sync_button)
        # In a narrow window its icon instead, as the device view has it (the window's
        # breakpoint): the words of Sync would make the header wider than the window.
        self.sync_icon_button = Gtk.Button(icon_name="mail-send-receive-symbolic",
                                           sensitive=False, visible=False)
        header.pack_end(self.sync_icon_button)
        self.banner = Adw.Banner(
            title=_("Device not connected\u00a0– connect it to sync or update"), revealed=True)
        self.sync_button.set_tooltip_text(self.banner.get_title())
        self.sync_icon_button.set_tooltip_text(self.banner.get_title())

        content = Adw.PreferencesPage()
        hero = Adw.PreferencesGroup()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                      halign=Gtk.Align.CENTER, margin_bottom=12)
        self.image = Gtk.Image()
        show_placeholder(self.image, DEVICE_ICON, REMEMBERED_PICTURE_SIZE)
        self._part = ""  # the part number whose picture this view may show now
        box.append(self.image)
        self.name_label = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.name_label.add_css_class("title-1")
        self.version_label = Gtk.Label()
        self.version_label.add_css_class("dim-label")
        self.seen_label = Gtk.Label()
        self.seen_label.add_css_class("dim-label")
        for widget in (self.name_label, self.version_label, self.seen_label):
            box.append(widget)
        hero.add(box)
        content.add(hero)

        group = Adw.PreferencesGroup(title=_("Sync With Garmin Connect"))
        # With its details, as on the page of a connected device.
        self.last_sync_row = Adw.ExpanderRow(title=_("Last Sync"), enable_expansion=False)
        self._last_sync_details = None
        group.add(self.last_sync_row)
        content.add(group)

        # What the account's list in memory says of it, read only (set_account_rows).
        self.account_group = Adw.PreferencesGroup(title=_("Garmin Connect Account"),
                                                  visible=False)
        self.account_rows: list = []
        content.add(self.account_group)

        group = Adw.PreferencesGroup(title=pgettext("tab", "Updates"))
        check = _("Connect the device to check")
        # They lead nowhere, without an arrow; not greyed out, which leaves their words hard
        # to read.
        self.update_row = Adw.ActionRow(title=_("Device Software"), subtitle=check)
        self.map_row = Adw.ActionRow(title=pgettext("tab", "Maps"), subtitle=check)
        group.add(self.update_row)
        group.add(self.map_row)
        content.add(group)

        self.tools_group = Adw.PreferencesGroup(title=_("Tools"))
        # The page Device Status of the device from its records (show_status_row); the window
        # connects it. Hidden without records.
        self.status_row = Adw.ActionRow(title=pgettext("tab", "Device Status"), activatable=True,
                                        visible=False)
        self.status_row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self.tools_group.add(self.status_row)
        self.part_row = Adw.ActionRow(title=_("Part Number"), subtitle_selectable=True)
        self.tools_group.add(self.part_row)
        content.add(self.tools_group)

        # Only for a device remembered here (allow_forget); the window connects it.
        self.forget_group = Adw.PreferencesGroup(visible=False)
        # TRANSLATORS: button at the bottom of the page of a device not connected: this
        # computer forgets what it keeps of the device (it asks first)
        self.forget_button = Gtk.Button(label=_("Forget Device"), halign=Gtk.Align.CENTER,
                                        css_classes=["destructive-action", "pill"])
        self.forget_group.add(self.forget_button)
        content.add(self.forget_group)

        view = Adw.ToolbarView(content=content)
        view.add_top_bar(header)
        view.add_top_bar(self.banner)
        self.page = Adw.NavigationPage(title=_("Devices"), tag="remembered", child=view)

    def show(self, name: str, version: str, part_number: str, last_seen: str,
             last_sync: str, seen_tooltip: str | None = None, update: str | None = None) -> None:
        """What is known; a version or a part number not known is left out, not shown
        empty. `seen_tooltip`: when it was last seen, in full; `update`: what the last check
        of updates found (words.remembered_update_text), None: "Connect the device to
        check"."""
        name = name or _("Garmin device")
        self.page.set_title(name)
        self.name_label.set_label(name)
        self.version_label.set_label(version)
        self.version_label.set_visible(bool(version))
        self.seen_label.set_tooltip_text(seen_tooltip)
        self.part_row.set_subtitle(GLib.markup_escape_text(part_number))
        self.part_row.set_visible(bool(part_number))
        self.show_status_row(None)  # until the records are read (the window)
        self.show_texts(last_seen, last_sync, update)

    def show_status_row(self, subtitle: str | None) -> None:
        """The row Device Status with the summary of the records (`subtitle`), or hidden (None:
        no records, or not read yet); Tools shown while it has a row."""
        if subtitle is not None:
            self.status_row.set_subtitle(GLib.markup_escape_text(subtitle))
        self.status_row.set_visible(subtitle is not None)
        self.tools_group.set_visible(self.part_row.get_visible() or subtitle is not None)

    def show_texts(self, last_seen: str, last_sync: str, update: str | None = None) -> None:
        """The texts told against now (show; once a minute, the window): each set only when
        its words changed."""
        update = update or _("Connect the device to check")
        if self.seen_label.get_label() != last_seen:
            self.seen_label.set_label(last_seen)
        for row, text in ((self.last_sync_row, last_sync), (self.update_row, update)):
            text = GLib.markup_escape_text(text)
            if row.get_subtitle() != text:
                row.set_subtitle(text)

    def set_last_sync_details(self, tooltip: str | None, details) -> None:
        """The tooltip of "Last Sync" (the full date; "Never synced …") and its details
        ((text, warning) of last_sync.describe), drawn once whatever came before."""
        self.last_sync_row.set_tooltip_text(tooltip)
        if self._last_sync_details is not None:
            self.last_sync_row.remove(self._last_sync_details.get_parent()
                                      or self._last_sync_details)
            self._last_sync_details = None
        self.last_sync_row.set_enable_expansion(bool(details))
        if details:
            self._last_sync_details = last_sync_details(details)
            self.last_sync_row.add_row(self._last_sync_details)

    def set_account_rows(self, rows) -> None:
        """The rows of the account ((title, subtitle), read only); none: no group."""
        for row in self.account_rows:
            self.account_group.remove(row)
        self.account_rows = []
        for title, subtitle in rows:
            row = Adw.ActionRow(title=GLib.markup_escape_text(title),
                                subtitle=GLib.markup_escape_text(subtitle))
            self.account_group.add(row)
            self.account_rows.append(row)
        self.account_group.set_visible(bool(rows))

    def allow_forget(self, on: bool) -> None:
        """Whether the button "Forget Device" is there: for a device remembered here, not one
        only on the account."""
        self.forget_group.set_visible(on)

    def show_icon(self, part_number: str, icon: str) -> None:
        """The icon of the device's kind until its picture comes; only a picture of this
        part number is taken after it (not a late one of the device shown before)."""
        self._part = part_number
        show_placeholder(self.image, icon, REMEMBERED_PICTURE_SIZE)

    def set_picture(self, part_number: str, texture) -> bool:
        """The picture of the model, if this view still shows a device of that part
        number. Whether it was taken."""
        if not part_number or part_number != self._part:
            return False
        show_picture(self.image, texture, REMEMBERED_PICTURE_SIZE)
        return True


def last_sync_details(said) -> Gtk.Box:
    """The details of a last sync as one row of a few lines (the page of a connected device
    and of a remembered one): the files, those already in Garmin Connect, then what went
    wrong, with an icon and in the colour of warnings."""
    details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=10,
                      margin_bottom=10, margin_start=12, margin_end=12)
    for text, warning in said:
        # Secondary, as the subtitle of a row: smaller, and dimmed unless a warning.
        label = Gtk.Label(label=text, xalign=0, wrap=True)
        label.add_css_class("caption")
        if warning:  # files rejected, or that could not be uploaded or written
            line = Gtk.Box(spacing=6)
            icon = Gtk.Image(icon_name="dialog-warning-symbolic")
            for widget in (icon, label):
                widget.add_css_class("warning")
                line.append(widget)
            details.append(line)
        else:
            label.add_css_class("dim-label")
            details.append(label)
    return details


def _opening_spinner(size: int):
    """The spinner of a tile or a row being opened (set_opening), hidden until then."""
    spinner = new_spinner()
    spinner.set_size_request(size, size)
    spinner.set_visible(False)
    return spinner


def show_opening(item, on: bool) -> None:
    """A tile or a row shows whether its device is being opened: a spinner over the picture
    of a tile, which goes pale; in a row, in place of its arrow."""
    if item.opening.get_visible() == on:
        return
    item.opening.set_visible(on)
    arrow = getattr(item, "arrow", None)
    if arrow is not None:
        arrow.set_visible(not on)
    else:
        tile_image(item).set_opacity(0.35 if on else 1.0)
    item.update_state([Gtk.AccessibleState.BUSY], [on])


def tile_image(item) -> Gtk.Image:
    """The image of a tile or a row: the icon, or the picture of the device in its place."""
    return item.image


def kind_icon(category) -> str:
    return KIND_ICONS.get(category, DEVICE_ICON)


def small_kind_icon(category) -> str:
    return SMALL_KIND_ICONS.get(category, SMALL_DEVICE_ICON)


def _name(tile) -> str:
    # TRANSLATORS: shown in place of a device's name when its name is not known
    return tile.description or _("Garmin device")


def seen_tooltip(tile) -> str | None:
    """The tooltip of a device not connected that this computer has seen: when, in full
    (under its name it is told against now)."""
    if tile.connected or not tile.last_seen:
        return None
    return last_seen_tooltip(tile.last_seen)


def show_placeholder(image: Gtk.Image, icon: str, size: int) -> None:
    """The icon of a device in an image that is the place of its picture (`size`): smaller
    than the place and dimmed, the place as big as with the picture."""
    image.set_from_icon_name(icon)
    image.set_pixel_size(round(size * PLACEHOLDER_SCALE))
    image.set_size_request(size, size)
    image.add_css_class("oe-placeholder")


def show_picture(image: Gtk.Image, picture, size: int) -> None:
    """The picture of a device in the whole place (`size`), not dimmed."""
    image.set_from_paintable(picture)
    image.set_pixel_size(size)
    image.set_size_request(size, size)
    image.remove_css_class("oe-placeholder")


def _image(tile, picture, size: int) -> Gtk.Image:
    """The image of an item, the same for a tile and a row: the picture of the device if it
    is known, else the icon of its kind (the picture is put in its place later, in the
    same size)."""
    image = Gtk.Image()
    if picture is not None:
        show_picture(image, picture, size)
    else:
        show_placeholder(image, kind_icon(devicelist.icon_kind(tile)), size)
    return image


def _mark(item, tile, image, picture, size: int) -> None:
    """What set_picture and show need to find in an item: its image and the size of its
    place, which picture goes into it and whether it is there."""
    item.image = image
    item.place = size
    item.part_number = tile.image_part_number
    item.has_picture = picture is not None


class DeviceRow(Gtk.ListBoxRow):
    """One row of a section of many devices, laid out as its tile, smaller: the picture or
    the kind's icon, the name, its chips and the words under the name, then the arrow. Opened
    as a row of the list (row-activated: a click, Enter or Space); a screen reader hears its
    name, chips and words. Its chips change alone (set_chips)."""

    def __init__(self, tile, how: str, picture=None):
        super().__init__(activatable=True, focusable=True)
        self._title, self._subtitle = _name(tile), how
        # Spaced as an Adw.ActionRow of the same list, which takes no widget between its title
        # and its subtitle.
        line = Gtk.Box(margin_start=ROW_SIDE, margin_end=ROW_SIDE,
                       height_request=ROW_MIN_HEIGHT)
        image = _image(tile, picture, ROW_ICON_SIZE)
        line.append(image)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=ROW_TEXTS_SPACING,
                        valign=Gtk.Align.CENTER, hexpand=True, margin_start=ROW_SIDE,
                        margin_end=ROW_TEXTS_AROUND, margin_top=ROW_TEXTS_AROUND,
                        margin_bottom=ROW_TEXTS_AROUND)
        texts.append(Gtk.Label(label=self._title, xalign=0, wrap=True,
                               wrap_mode=Pango.WrapMode.WORD_CHAR, css_classes=["title"]))
        self.chips = chips_row([], Gtk.Align.START)
        texts.append(self.chips)
        if how:
            texts.append(Gtk.Label(label=how, xalign=0, wrap=True,
                                   wrap_mode=Pango.WrapMode.WORD_CHAR,
                                   css_classes=["subtitle"]))
        line.append(texts)
        self.arrow = Gtk.Image(icon_name="go-next-symbolic", valign=Gtk.Align.CENTER)
        line.append(self.arrow)
        self.opening = _opening_spinner(16)  # in place of the arrow (show_opening)
        self.opening.set_valign(Gtk.Align.CENTER)
        line.append(self.opening)
        self.set_child(line)
        self.set_tooltip_text(seen_tooltip(tile))
        _mark(self, tile, image, picture, ROW_ICON_SIZE)
        self.set_chips(chips(tile))

    def set_chips(self, said) -> None:
        """Its chips as `said` (start.chips) now; none: no line for them (no empty chip,
        which the tiles keep for their height)."""
        self.chips.set_child(_chips_line(said, Gtk.Align.START))
        self.chips.set_visible(bool(said))
        label = ", ".join([self._title, *(words for words, _style, _tooltip in said)]
                          + ([self._subtitle] if self._subtitle else []))
        self.update_property([Gtk.AccessibleProperty.LABEL], [label])


def tile_widget(tile, how: str, picture=None) -> Gtk.FlowBoxChild:
    """One tile: the picture of the device if it is known, else the icon of its kind (the
    picture is put in its place later, in the same size), the name, its chips, how it is
    connected and its version; framed when connected."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=12,
                  margin_bottom=12, margin_start=12, margin_end=12)
    image = _image(tile, picture, TILE_ICON_SIZE)
    # Over the picture, while the device is opened (show_opening): the tile keeps its size.
    spinner = _opening_spinner(TILE_SPINNER_SIZE)
    spinner.set_halign(Gtk.Align.CENTER)
    spinner.set_valign(Gtk.Align.CENTER)
    overlay = Gtk.Overlay(child=image)
    overlay.add_overlay(spinner)
    box.append(overlay)
    # max_width_chars=1: the texts never ask for more than the tile's width (they take
    # the width the grid gives the tile), so that every tile is as wide as the others.
    name = Gtk.Label(label=_name(tile), ellipsize=Pango.EllipsizeMode.END,
                     max_width_chars=1, tooltip_text=_name(tile))
    name.add_css_class("heading")
    box.append(name)
    row = chips_row(chips(tile))
    box.append(row)
    if how:
        label = Gtk.Label(label=how, wrap=True, justify=Gtk.Justification.CENTER,
                          ellipsize=Pango.EllipsizeMode.END, lines=SUBTITLE_LINES,
                          max_width_chars=1)
        label.add_css_class("dim-label")
        label.add_css_class("caption")
        box.append(label)
    child = Gtk.FlowBoxChild(child=box, tooltip_text=seen_tooltip(tile))
    child.opening = spinner
    _mark(child, tile, image, picture, TILE_ICON_SIZE)
    child.chips = row
    child.add_css_class("card")
    child.add_css_class("oe-tile")
    if tile.connected:
        child.add_css_class("connected")
    return child
