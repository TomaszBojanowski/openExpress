"""The keyboard's focus of a drawing that takes keys and clicks: the calendar of the year
(gui/activities_calendar.py), the chart of an activity (gui/activity_chart.py) and its elevation
profile (gui/activity_profile.py); and of a map (gui/activity_map.py), which draws itself.
Has: nothing of the window."""
from __future__ import annotations

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, Gtk  # noqa: E402 - imports must follow gi.require_version

# With one of these held a key is the window's (Alt and an arrow the way back of its pages).
THE_WINDOW_S = (Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.CONTROL_MASK
                | Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.HYPER_MASK
                | Gdk.ModifierType.META_MASK)

# The strength of the accent colour of the frame a drawing has around it while it has the focus
# from the keyboard: 3 : 1 at least to a card and to the page in every accent colour of the
# desktop, in the light style and the dark one.
FRAME_SHADE = 0.8

# The same frame around a widget that draws itself (the class oe-focus-frame): its outline,
# inside its edge as the drawings have theirs.
CSS = f"""
.oe-focus-frame:focus:focus-visible {{
  outline: 2px solid alpha(@accent_color, {FRAME_SHADE});
  outline-offset: -2px;
}}
"""


def take_focus(drawing) -> None:
    """The focus of a click, the page not scrolled to show the whole drawing as it is for the
    focus from the keyboard: the pointer would stand over another place of it."""
    page = drawing.get_ancestor(Gtk.Viewport)
    if page is None:
        drawing.grab_focus()
        return
    scrolls = page.get_scroll_to_focus()
    page.set_scroll_to_focus(False)
    drawing.grab_focus()
    page.set_scroll_to_focus(scrolls)
