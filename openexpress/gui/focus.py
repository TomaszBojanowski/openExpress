"""The keyboard's focus of a drawing that takes keys and clicks: the calendar of the year
(gui/activities_calendar.py) and the chart of an activity (gui/activity_chart.py).
Has: nothing of the window."""
from __future__ import annotations

import gi

gi.require_version("Gdk", "4.0")

from gi.repository import Gdk  # noqa: E402 - imports must follow gi.require_version

# With one of these held a key is the window's (Alt and an arrow the way back of its pages).
THE_WINDOW_S = (Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.CONTROL_MASK
                | Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.HYPER_MASK
                | Gdk.ModifierType.META_MASK)
