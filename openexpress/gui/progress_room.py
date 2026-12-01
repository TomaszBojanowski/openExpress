"""The room of the words of a task's progress on the bar at the bottom of the window
(window_tasks.bottom_bar): as tall as the longest words of the step shown (Step.samples), so that
the bar is as tall whatever the numbers are, in any language and at any width. The words
themselves are drawn as they are without it, from the top.
Has: nothing of the window; the window keeps the room as progress_room."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")

from gi.repository import Gtk, Pango  # noqa: E402 - imports must follow gi.require_version


class _RoomLayout(Gtk.LayoutManager):
    __gtype_name__ = "OpenExpressProgressRoomLayout"

    def do_get_request_mode(self, widget):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, widget, orientation, for_size):
        least, natural, _least_baseline, _baseline = widget.label.measure(orientation, for_size)
        if orientation == Gtk.Orientation.VERTICAL and for_size > 0:
            kept = widget.kept(for_size)
            least, natural = max(least, kept), max(natural, kept)
        return least, natural, -1, -1

    def do_allocate(self, widget, width, height, baseline):
        widget.label.allocate(width, height, -1, None)


class ProgressRoom(Gtk.Box):
    """The label of the progress's words, in the room its step's words may take."""

    __gtype_name__ = "OpenExpressProgressRoom"

    def __init__(self, label: Gtk.Label):
        super().__init__(hexpand=True)
        self.label = label
        self.set_layout_manager(_RoomLayout())
        self.append(label)
        self.texts: tuple[str, ...] = ()
        self.made: tuple | None = None  # what `kept` was worked out for, and how tall it is

    def keep(self, texts) -> None:
        """The room for the widest of these words; none: the words' own."""
        if tuple(texts) != self.texts:
            self.texts = tuple(texts)
            self.queue_resize()

    def kept(self, width: int) -> int:
        """How tall the tallest of the words is at `width`, each with the widest digit in the
        place of every digit of it; 0 without any."""
        if not self.texts:
            return 0
        context = self.label.get_pango_context()
        at = (self.texts, width, context.get_serial())
        if self.made is None or self.made[0] != at:
            digit = max("0123456789", key=lambda d: self._size(d, -1)[0])
            widest = str.maketrans(dict.fromkeys("0123456789", digit))
            self.made = at, max(self._size(t.translate(widest), width)[1] for t in self.texts)
        return self.made[1]

    def _size(self, text: str, width: int) -> tuple[int, int]:
        layout = self.label.create_pango_layout(text)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_width(width * Pango.SCALE if width > 0 else -1)
        return layout.get_pixel_size()
