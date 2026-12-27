"""The Activities page while the activity journal is kept (after the yes, for a device on the
account the window knows of): what is new since the device's connection before this one
(since_last.py). On top how many and since when, with the last upload to Garmin Connect; the
numbers of the new ones in a card (distance, time, ascent, how many); the trivia; a tile for
each of the newest six, with the shape of its track in the colour of its sport (gui/sports.py)
or, without a track, its sport's symbol; or, none new, the newest three under "Latest". Under
them the year (gui/activities_year.py), from the same reading of the journal. At the bottom the
earlier ones still on the device and Show All, which pushes the page as it was
(gui/activities_page.py) above it. A tile opens the page of its activity
(gui/activity_page.py), from its file, or from its line of the journal when the file is gone.
While the journal reads the device, its progress instead (activities_journal.read_journal).
The words are in gui/words.py; units are the device's.
Has: the bar of the journal's progress on the page (activities_progress)."""
from __future__ import annotations

import logging
import re

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402 - imports must follow gi.require_version

from openexpress import activity_journal, last_sync, service, since_last  # noqa: E402
from openexpress.activities import Source, kind_name  # noqa: E402
from openexpress.gui import sports, words  # noqa: E402
from openexpress.gui.palette import rgba  # noqa: E402
from openexpress.gui.tasks import lets_the_window_close  # noqa: E402
from openexpress.i18n import _, caption, pgettext  # noqa: E402
from openexpress.paths import APP_ID  # noqa: E402

log = logging.getLogger(__name__)

ALL_TAG = "activities-all"  # the page Show All pushes
SHAPE_HEIGHT = 96  # pixels of a tile's shape
SHAPE_PADDING = 14
SHAPE_LINE = 3.0
SYMBOL_SIZE = 48  # pixels of the sport's symbol on a tile without a track
# Pixels of the grid of tiles below which it has one tile a line, the small words of each (its
# numbers, state and day) at the size of the page's: the narrowest window, whatever the words.
ONE_A_LINE_BELOW = 400
TRIVIA_ICONS = {"climbed": f"{APP_ID}-activity-elevation-symbolic",
                "distance": f"{APP_ID}-activity-distance-symbolic"}
# The symbol of each group of sports on a tile without a track (the program's own, in data/).
SYMBOLS = {group: f"{APP_ID}-activity-sport-{group}-symbolic" for group in sports.COLOURS}
SYMBOLS["foot"] = f"{APP_ID}-activities-symbolic"  # the page's runner

CSS = """
.oe-since-number {
  font-size: 2.2em;
  font-weight: 800;
}
.oe-trivia {
  border-radius: 12px;
  padding: 12px 16px;
  background-color: alpha(@accent_bg_color, 0.12);
}
.oe-trivia image {
  color: @accent_color;
}
/* The cell of the grid around a tile: nothing of its own (the tile, a button, shows the pointer
   and the focus). */
flowbox.oe-tiles > flowboxchild,
flowbox.oe-tiles > flowboxchild:hover,
flowbox.oe-tiles > flowboxchild:active,
flowbox.oe-tiles > flowboxchild:selected,
flowbox.oe-tiles > flowboxchild:focus-visible {
  padding: 0;
  background: none;
  border-radius: 0;
  box-shadow: none;
  outline: none;
}
/* One tile a line: its numbers, state and day as large as the page's words. */
flowbox.oe-tiles.oe-one-a-line label.caption {
  font-size: 1em;
}
.oe-tile-shape {
  background-color: alpha(currentColor, 0.05);
  border-top-left-radius: 12px;
  border-top-right-radius: 12px;
}
"""


def shown(win) -> bool:
    """Whether the Activities page of the open device is this one: the journal kept (the yes),
    not a device on another Garmin Connect account."""
    s = win.session
    return (s is not None and activity_journal.answered() is True
            and not activity_journal.on_another_account(getattr(s, "ownership_error", None)))


def journal_read(win) -> bool:
    """Whether the journal's reading of this connection is done (also when it failed): until
    then the page shows its progress."""
    return bool(getattr(win.session, "journal_done", False))


def on_device(found) -> set[str] | None:
    """The names (casefold) of the activity files on the device, as the page listed them."""
    if found is None or found.listing is None:
        return None
    return {a.name.casefold() for a in found.listing if a.source is Source.DEVICE}


def show(win, sec, found, error: str | None = None) -> None:
    """The page in the section `sec` (cleared): the journal's progress while it reads, else
    what is new since the connection before this one. `found`: the listing of the device
    (activities.DeviceActivities; with `error`, its reading failed: the page says so on top,
    with Try Again, and counts nothing on the device)."""
    from openexpress.gui import activities_year  # it imports this module

    s = win.session
    win.activities_progress = None
    if not journal_read(win):
        _reading(win, sec)
        return
    journal = since_last.journal_of(s.device, s.storage)  # once, for the year too
    view = since_last.of_device(s.device, s.storage, journal,
                                None if error else on_device(found))
    listed = error is None and found is not None and bool(found.listing)
    on_it = listed and any(a.source is Source.DEVICE for a in found.listing)
    if error is not None:
        _error(win, sec, error)
        if view.count == 0:
            return  # nothing to show beneath why
    if view.count == 0 and not listed:
        from openexpress.gui.activities_page import no_activities  # it imports this module

        no_activities(sec)
        return
    _heading(win, sec, view, s)
    known = found if error is None and found is not None and found.listing is not None else None
    if view.new:
        _numbers(sec, view)
        _trivia(sec, view)
        _tiles(win, sec, view, known, view.new[:since_last.NEW_TILES], None)
    elif view.latest:
        _tiles(win, sec, view, known, view.latest, words.latest_text())
    activities_year.show(win, sec, journal, view, known)
    if on_it:
        _footer(win, sec, view)
    log.info("activities page: %d new, %d with a tile, %d earlier on the device",
             len(view.new), min(len(view.new), since_last.NEW_TILES) or len(view.latest),
             view.earlier)


def _reading(win, sec) -> None:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=24,
                  margin_bottom=24)
    words_ = Gtk.Label(label=words.reading_journal_text(), wrap=True, xalign=0)
    words_.add_css_class("title-3")
    box.append(words_)
    bar = Gtk.ProgressBar()
    done, of = getattr(win.session, "journal_progress", None) or (0, 0)
    bar.set_fraction(done / of if of else 0.0)
    box.append(bar)
    win.activities_progress = bar
    sec.group().add(box)


def progress(win, done: int, of: int) -> None:
    """The journal's progress on the page, when it shows it."""
    bar = win.activities_progress
    if bar is not None:
        bar.set_fraction(done / of if of else 0.0)


def _error(win, sec, text: str) -> None:
    """The listing of the device failed: why, and Try Again (the page read again)."""
    box = Gtk.Box(spacing=12)
    said = Gtk.Label(label=text, wrap=True, xalign=0, hexpand=True)
    said.add_css_class("warning")
    box.append(said)
    again = Gtk.Button(label=_("Try Again"), valign=Gtk.Align.CENTER)
    again.add_css_class("pill")
    again.connect("clicked", lambda _button: win.load_section("activities", force=True))
    box.append(again)
    sec.group().add(box)


def _upload_text(view, s) -> str | None:
    """When the device's last sync uploaded, if it did after the connection before this one
    and went without an error."""
    record = service.load_last_sync(s.device.unit_id, getattr(s.storage, "test_drive", False))
    if record is None:
        return None
    told = last_sync.describe(record)
    if view.since is not None and told.when < view.since:
        return None
    said = told.uploaded_text()
    # A number kept with the word after it when the line wraps ("6 min ago").
    return re.sub(r"(\d) ", "\\1\u00a0", said) if said else None


def _heading(win, sec, view, s) -> None:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    if getattr(s, "journal_failed", False) and not view.new:
        # TRANSLATORS: heading of the Activities page when the activities of the device could
        # not be read into the activity journal, or the journal not written
        title = _("Could Not Check for New Activities")
        under = _("The activity journal could not be updated; the log says why")
    elif view.started:
        title, under = words.journal_started_text(), (
            words.journal_read_text(view.count, view.oldest) if view.oldest is not None
            else "")
    else:
        title = words.new_activities_text(len(view.new))
        under = caption(words.since_text(view.since), _upload_text(view, s) or "")
    heading = Gtk.Label(label=title, wrap=True, xalign=0)
    heading.add_css_class("title-1")
    box.append(heading)
    if under:
        said = Gtk.Label(label=under, wrap=True, xalign=0)
        said.add_css_class("dim-label")
        box.append(said)
    if view.gap:
        gap = Gtk.Label(label=words.gap_text(), wrap=True, xalign=0)
        gap.add_css_class("dim-label")
        box.append(gap)
        win.activities_gap = gap  # the year hides it when it says the same with its days
    sec.group().add(box)


def number_markup(template: str, values: dict[str, str]) -> str:
    """A template of a number and its unit as markup: the numbers large, the rest as it is."""
    out = []
    for part in re.split(r"(\{\w+\})", template):
        name = re.fullmatch(r"\{(\w+)\}", part)
        if name:
            value = GLib.markup_escape_text(values[name[1]])
            out.append(f'<span font_features="tnum" size="180%" weight="heavy">{value}</span>')
        elif part:
            out.append(GLib.markup_escape_text(part))
    return "".join(out)


def number_cell(markup: str, name: str) -> Gtk.Widget:
    """A number of a card: its value (number_markup) large over its name."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=12,
                  margin_bottom=12, margin_start=12, margin_end=12)
    value = Gtk.Label(use_markup=True, label=markup, xalign=0, wrap=True)
    box.append(value)
    named = Gtk.Label(label=name, xalign=0, wrap=True)
    named.add_css_class("dim-label")
    box.append(named)
    return box


class NumbersLayout(Gtk.LayoutManager):
    """The four numbers of the card: all four on one line when they fit side by side at their
    natural width, else two lines of two in two columns (never three and one). Each column
    gets its natural width when the line has room for it, the rest in equal parts; else what
    it needs at least (its words wrap), the rest in equal parts."""

    __gtype_name__ = "OpenExpressNumbersLayout"

    @staticmethod
    def _cells(widget) -> list:
        return [c for c in _children(widget) if c.should_layout()]

    @staticmethod
    def _columns(cells, width: int) -> list[list]:
        """The cells of each column: four columns of one, or two of two."""
        one_line = width < 0 or sum(c.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
                                    for c in cells) <= width
        return [[c] for c in cells] if one_line else [cells[0::2], cells[1::2]]

    @staticmethod
    def _widths(columns, width: int) -> list[int]:
        def need(column, natural: bool) -> int:
            return max(c.measure(Gtk.Orientation.HORIZONTAL, -1)[1 if natural else 0]
                       for c in column)

        base = [need(c, True) for c in columns]
        if sum(base) > width:
            base = [need(c, False) for c in columns]
        spare = max(0, width - sum(base)) // len(columns)
        return [b + spare for b in base]

    def do_get_request_mode(self, widget):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, widget, orientation, for_size):
        cells = self._cells(widget)
        if not cells:
            return 0, 0, -1, -1
        if orientation == Gtk.Orientation.HORIZONTAL:
            least = sum(max(c.measure(orientation, -1)[0] for c in column)
                        for column in (cells[0::2], cells[1::2]) if column)
            return least, sum(c.measure(orientation, -1)[1] for c in cells), -1, -1
        tall = self._heights(cells, for_size)
        return sum(tall), sum(tall), -1, -1

    def _heights(self, cells, width: int) -> list[int]:
        """The height of each line of cells at `width`."""
        columns = self._columns(cells, width)
        widths = self._widths(columns, width) if width >= 0 else [-1] * len(columns)
        lines = max(len(c) for c in columns)
        return [max(column[n].measure(Gtk.Orientation.VERTICAL, w)[1]
                    for column, w in zip(columns, widths, strict=True) if n < len(column))
                for n in range(lines)]

    def do_allocate(self, widget, width, height, baseline):
        cells = self._cells(widget)
        if not cells:
            return
        columns = self._columns(cells, width)
        widths = self._widths(columns, width)
        tall = self._heights(cells, width)
        x = 0
        for column, w in zip(columns, widths, strict=True):
            y = 0
            for n, cell in enumerate(column):
                cell.size_allocate(rectangle(x, y, w, tall[n]), -1)
                y += tall[n]
            x += w


class FootLayout(Gtk.LayoutManager):
    """The bottom of a tile: its upload state and its day, side by side when the state fits on
    one line beside the day, the day at the end; else the day on a line of its own under the
    state, at the start, and the state has all the width. It asks for no more than the longest
    word of the state, or the day, so that three tiles share a line in every language."""

    __gtype_name__ = "OpenExpressTileFootLayout"

    GAP = 4  # pixels between the state and the day beside it
    LINE = 2  # between the state and the day under it

    @staticmethod
    def _cells(widget) -> list:
        return [c for c in _children(widget) if c.should_layout()]

    def _under(self, cells, width: int) -> bool:
        if len(cells) < 2 or width < 0:
            return False
        natural = sum(c.measure(Gtk.Orientation.HORIZONTAL, -1)[1] for c in cells)
        return natural + self.GAP > width

    def _widths(self, cells, width: int) -> list[int]:
        """The width of each cell, side by side: the day's own, the rest the state's."""
        day = cells[-1].measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        return [max(0, width - self.GAP - day), day] if len(cells) > 1 else [width]

    def do_get_request_mode(self, widget):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, widget, orientation, for_size):
        cells = self._cells(widget)
        if not cells:
            return 0, 0, -1, -1
        if orientation == Gtk.Orientation.HORIZONTAL:
            least = max(c.measure(orientation, -1)[0] for c in cells)
            return least, least, -1, -1
        if self._under(cells, for_size):
            tall = sum(c.measure(orientation, for_size)[1] for c in cells) + self.LINE
        elif for_size < 0:
            tall = max(c.measure(orientation, -1)[1] for c in cells)
        else:
            tall = max(c.measure(orientation, w)[1]
                       for c, w in zip(cells, self._widths(cells, for_size), strict=True))
        return tall, tall, -1, -1

    def do_allocate(self, widget, width, height, baseline):
        cells = self._cells(widget)
        if self._under(cells, width):
            y = 0
            for cell in cells:
                tall = cell.measure(Gtk.Orientation.VERTICAL, width)[1]
                cell.size_allocate(rectangle(0, y, width, tall), -1)
                y += tall + self.LINE
            return
        x = 0
        for cell, w in zip(cells, self._widths(cells, width), strict=True):
            if cell is cells[-1]:  # the day, or it alone, at the end
                w = min(w, cell.measure(Gtk.Orientation.HORIZONTAL, -1)[1])
                x = width - w
            cell.size_allocate(rectangle(x, 0, w, height), -1)
            x += w + self.GAP


def rectangle(x: int, y: int, width: int, height: int):
    from gi.repository import Gdk

    found = Gdk.Rectangle()
    found.x, found.y, found.width, found.height = x, y, width, height
    return found


def numbers_card(*cells: Gtk.Widget) -> Gtk.Widget:
    """A card of numbers (number_cell): four on a line, or two by two when they do not fit
    (NumbersLayout)."""
    grid = Gtk.Box(hexpand=True)
    grid.set_layout_manager(NumbersLayout())
    for cell in cells:
        grid.append(cell)
    card = Gtk.Box()
    card.add_css_class("card")
    card.append(grid)
    return card


def _numbers(sec, view) -> None:
    """The card of the new activities' numbers: distance, time, ascent and how many."""
    t = since_last.totals(view.new)
    template, number = words.since_distance(t.distance, view.units.miles)
    distance = number_markup(template, {"distance": number, "value": number})
    time = number_markup("{time}", {"time": words.hours_and_minutes(t.time)})
    template, number = words.since_height(t.ascent, view.units.feet)
    ascent = number_markup(template, {"metres": number, "value": number})
    count = number_markup("{count}", {"count": str(t.count)})
    sec.group().add(numbers_card(
        number_cell(distance, pgettext("activity tile", "Distance")),
        number_cell(time, pgettext("activity tile", "Time")),
        number_cell(ascent, pgettext("activity tile", "Total Ascent")),
        number_cell(count, pgettext("tab", "Activities"))))


def _children(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        child = child.get_next_sibling()


def _trivia(sec, view) -> None:
    found = since_last.trivia(view.new)
    if found is None:
        return
    box = Gtk.Box(spacing=12)
    box.add_css_class("oe-trivia")
    box.append(Gtk.Image(icon_name=TRIVIA_ICONS[found.kind], pixel_size=24,
                         valign=Gtk.Align.CENTER,
                         accessible_role=Gtk.AccessibleRole.PRESENTATION))
    lead = GLib.markup_escape_text(words.trivia_lead(found.kind, found.metres, view.units))
    thing = GLib.markup_escape_text(words.trivia_object(found.thing, found.times))
    said = Gtk.Label(use_markup=True, label=f"<b>{lead}</b> {thing}", wrap=True, xalign=0,
                     hexpand=True)
    box.append(said)
    sec.group().add(box)


def _draw_shape(_area, cr, width: int, height: int, points, colour) -> None:
    """The track's shape (0-1000 along its longer side, north up) in the middle of the area,
    as large as it fits, in the colour of its sport."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    spread_x, spread_y = max(xs) - min(xs), max(ys) - min(ys)
    room_x, room_y = width - 2 * SHAPE_PADDING, height - 2 * SHAPE_PADDING
    if room_x <= 0 or room_y <= 0:
        return
    scale = min(room_x / max(spread_x, 1), room_y / max(spread_y, 1))
    left = (width - spread_x * scale) / 2 - min(xs) * scale
    top = (height - spread_y * scale) / 2 - min(ys) * scale
    cr.set_source_rgba(colour.red, colour.green, colour.blue, colour.alpha)
    cr.set_line_width(SHAPE_LINE)
    cr.set_line_cap(1)  # round
    cr.set_line_join(1)  # round
    cr.move_to(left + points[0][0] * scale, top + points[0][1] * scale)
    for x, y in points[1:]:
        cr.line_to(left + x * scale, top + y * scale)
    cr.stroke()


def _shape(activity: dict) -> Gtk.Widget:
    """The top of a tile: the shape of the track, or the sport's symbol without one; in the
    colour of the sport's group, for the eye only."""
    group = sports.sport_group(activity.get("sport"))
    shape = activity.get("shape") if activity.get("has_track") else None
    points = shape.get("points") if isinstance(shape, dict) else None
    if points and len(points) >= 2:
        area = Gtk.DrawingArea(content_height=SHAPE_HEIGHT, hexpand=True,
                               accessible_role=Gtk.AccessibleRole.PRESENTATION)
        area.set_draw_func(_draw_shape, points, rgba(sports.COLOURS[group]))
        area.add_css_class("oe-tile-shape")
        return area
    box = Gtk.Box(height_request=SHAPE_HEIGHT, hexpand=True)
    box.add_css_class("oe-tile-shape")
    symbol = Gtk.Image(icon_name=SYMBOLS[group], pixel_size=SYMBOL_SIZE, hexpand=True,
                       halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                       accessible_role=Gtk.AccessibleRole.PRESENTATION)
    symbol.add_css_class(f"oe-sport-{group}")
    box.append(symbol)
    return box


def read_of(found, activity: dict):
    """The activity's file among those the page listed (the device's first, else a backup's),
    as a row of the list has it, with what the journal says of it (activities.Read); None when
    neither holds it any more."""
    from openexpress import fit
    from openexpress.activities import Read

    if found is None or found.listing is None:
        return None
    name, size = activity["file"]["name"].casefold(), activity["file"]["size"]
    files = [a for a in found.listing if a.name.casefold() == name and a.size == size]
    if not files:
        return None
    file = min(files, key=lambda a: a.source is not Source.DEVICE)
    return Read(file, fit.ActivitySummary(
        fit.FileState.WHOLE, start=activity["start"], sport=activity.get("sport"),
        timer_time=activity.get("timer_time"), distance=activity.get("distance"),
        ascent=activity.get("ascent"), has_positions=bool(activity.get("has_track"))))


def open_page(win, read, activity: dict) -> None:
    """The page of an activity of the journal: from its file (`read`, read_of it), else from its
    line of the journal."""
    from openexpress.gui import activity_page  # it imports this module

    if read is None:
        activity_page.open_from_journal(win, activity)
    else:
        activity_page.open_activity(win, read)


def _tile(win, view, found, activity: dict) -> Gtk.Widget:
    """A tile: a button that opens the page of its activity (a click, or Enter), named by its
    kind, its day and its upload state: from its file, or from its line of the journal when the
    file is gone from the device and its backups. `found`: the page's listing of them; None, not
    listed (its reading failed): a card that opens nothing, whether the file is there not being
    known."""
    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    content.append(_shape(activity))
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=10,
                   margin_bottom=12, margin_start=12, margin_end=12)
    # The title alone on its line, wrapping in the width of the tile (a short natural width,
    # max_width_chars, so that three tiles share a wide line).
    kind = kind_name(activity.get("sport"), activity.get("sub_sport"))
    name = Gtk.Label(label=kind, wrap=True, xalign=0, max_width_chars=6)
    name.add_css_class("heading")
    body.append(name)
    numbers = words.tile_caption(activity, view.units)
    if numbers:
        # One line, never broken: a tile too narrow for it shares its line with fewer tiles.
        said = Gtk.Label(label=numbers, xalign=0)
        said.add_css_class("dim-label")
        said.add_css_class("caption")
        body.append(said)
    # At the bottom the upload state at the start and the day at the end, or under it without
    # room (FootLayout).
    bottom = Gtk.Box()
    bottom.set_layout_manager(FootLayout())
    state = view.upload_state(activity)
    if state is not None:
        style = "success" if state == "uploaded" else "warning"
        icon = "object-select-symbolic" if state == "uploaded" else "dialog-warning-symbolic"
        image = Gtk.Image(icon_name=icon, accessible_role=Gtk.AccessibleRole.PRESENTATION)
        image.add_css_class(style)
        words_ = Gtk.Label(label=words.upload_state_text(state), wrap=True, xalign=0)
        words_.add_css_class(style)
        words_.add_css_class("caption")
        told = Gtk.Box(spacing=4)
        told.append(image)
        told.append(words_)
        bottom.append(told)
    when = words.tile_day(since_last.local_day(activity))
    day = Gtk.Label(label=when, xalign=0)
    day.add_css_class("dim-label")
    day.add_css_class("caption")
    bottom.append(day)
    body.append(bottom)
    content.append(body)
    if found is None:
        content.add_css_class("card")
        return content
    read = read_of(found, activity)
    tile = Gtk.Button(child=content)
    tile.add_css_class("card")
    uploaded = words.upload_state_text(state) if state is not None else ""
    tile.update_property([Gtk.AccessibleProperty.LABEL], [caption(kind, when, uploaded)])
    tile.connect("clicked", lambda _button: open_page(win, read, activity))
    return tile


class Tiles(Gtk.FlowBox):
    """The grid of tiles: up to three a line; narrower than ONE_A_LINE_BELOW, one a line, with
    the small words of each at the size of the page's (class oe-one-a-line). Its width alone
    decides it, so that the page drawn again is the same."""

    __gtype_name__ = "OpenExpressTiles"

    def __init__(self):
        super().__init__(homogeneous=True, selection_mode=Gtk.SelectionMode.NONE,
                         min_children_per_line=1, max_children_per_line=3, column_spacing=10,
                         row_spacing=12, activate_on_single_click=False)
        self.add_css_class("oe-tiles")

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        one = width < ONE_A_LINE_BELOW
        if one is not self.has_css_class("oe-one-a-line"):
            (self.add_css_class if one else self.remove_css_class)("oe-one-a-line")
            self.set_max_children_per_line(1 if one else 3)
        Gtk.FlowBox.do_size_allocate(self, width, height, baseline)


def _tiles(win, sec, view, found, activities: list[dict], title: str | None) -> None:
    """A tile for each of `activities`, newest first: three in a row in a wide window, one in
    a narrow one."""
    flow = Tiles()
    for a in activities:
        flow.append(_tile(win, view, found, a))
    for child in _children(flow):
        child.set_focusable(False)
    g = sec.group(title=GLib.markup_escape_text(title) if title else "")
    g.add(flow)


def _footer(win, sec, view) -> None:
    """How many earlier activities the device holds (none: not said), and Show All."""
    box = Gtk.Box(spacing=12)
    said = Gtk.Label(label=words.earlier_text(view.earlier) if view.earlier else "",
                     wrap=True, xalign=0, hexpand=True)
    said.add_css_class("dim-label")
    box.append(said)
    button = Gtk.Button(label=_("Show All"), valign=Gtk.Align.CENTER)
    button.add_css_class("flat")
    button.connect("clicked", lambda _button: show_all(win))
    box.append(button)
    sec.group().add(box)


# --- Show All ------------------------------------------------------------------------------------

class Sheet:
    """A page of groups like a section's content, for the page Show All pushes."""

    def __init__(self) -> None:
        self.page = Adw.PreferencesPage(vexpand=True)
        self.groups: list[Adw.PreferencesGroup] = []

    def group(self, title: str = "", description: str = "") -> Adw.PreferencesGroup:
        g = Adw.PreferencesGroup(title=title, description=description)
        self.page.add(g)
        self.groups.append(g)
        return g


def show_all(win) -> None:
    """The page as it was, with every activity of the device and its backups, pushed above the
    page (its back arrow returns), its first activities read in a task: until then it says so,
    and it goes again when they cannot be read (the bar and the error are of the page beneath)."""
    from openexpress import activities
    from openexpress.gui.activities_page import list_read, show_list

    found = win.activities
    if found is None or win.session is None:
        return
    if win.busy:
        win.toast(_("Another operation is in progress"))
        return
    sheet = Sheet()
    loading = Adw.StatusPage(title=_("Reading Activities…"))
    if hasattr(Adw, "SpinnerPaintable"):
        loading.set_paintable(Adw.SpinnerPaintable.new(loading))
    toolbar = Adw.ToolbarView(content=loading)
    toolbar.add_top_bar(Adw.HeaderBar())
    page = Adw.NavigationPage(title=pgettext("tab", "Activities"), tag=ALL_TAG, child=toolbar)
    win.navigation.push(page)
    count = max(activities.PAGE, len(found.read))

    def done(read) -> None:
        if win.activities is not read or win.navigation.get_visible_page() is not page:
            return  # another device opened, or the page left meanwhile
        toolbar.set_content(sheet.page)
        show_list(win, sheet, read)

    def failed(_error) -> None:
        if win.navigation.get_visible_page() is page:
            win.navigation.pop()

    win.run_task(_("Reading Activities…"),
                 lets_the_window_close(lambda: list_read(found, count, win.progress)), done,
                 failed, device=True, in_page=True,
                 # TRANSLATORS: heading of the error when more activities could not be read
                 failed_title=_("Activities Not Read"))
