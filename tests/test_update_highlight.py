"""An update to install stands out on the device page: the tile's chip ("Update available",
of components alone "Component update", warning), and the row "Device Software" in the warning
colour, naming the update as the Updates page does, or how many; copied already, "Update ready"
(test_update_states). With none, or a failed check: as the other rows. All devices and updates
are made up."""

import time
import types

import pytest
from fakes import children as _children
from fakes import (
    colours_of,
    contrast,
    descendants,
    device_session,
    drawn_node,
    in_language,
    page_window,
    program_style,
)
from fakes import edge_tile as _tile
from test_updates_system import beta_answer

from openexpress import updates
from openexpress.connect import lower_keys


def _offered():
    """A plain file and a beta system bundle, both to install."""
    items = updates.parse_updates(lower_keys(beta_answer()))
    assert [u.is_beta for u in items] == [False, True]
    return items


def _installed():
    """The same, copied to the device: the bundle waits for it to be disconnected."""
    items = _offered()
    for u in items:
        u.on_device = True
    return items


def _device_page():
    """The device page of a connected device (MTP) as the window builds it; nothing is
    asked."""
    from gi.repository import Adw

    from openexpress.gui.app import MainWindow

    win, section = page_window("watch")
    device = types.SimpleNamespace(description="fēnix 8 - 47mm, Solar",
                                   software_version_str="23.39", part_number="006-B4532-00",
                                   unit_id=None)
    win.session = device_session(device=device, storage=None, logged_in=False,
                                 ownership_error=None, account_devices=None,
                                 mass_storage=False, space=(None, None))
    win._account, win.update_state, win.update_count, win.map_state = None, None, 0, None
    win._update_check_session = None
    for name in ("_show_device_picture", "_check_updates_quietly", "_check_maps_quietly",
                 "_show_last_sync", "_render_map_state", "select_section", "backup"):
        setattr(win, name, lambda *a, **kw: None)
    win._auto_sync_row = lambda: Adw.ActionRow(title="Syncs each time a device is connected, even when the window is closed")
    for name in ("show_overview", "_set_update_state", "_render_update_state",
                 "_highlight_update"):
        setattr(win, name, types.MethodType(getattr(MainWindow, name), win))
    win.show_overview()
    return win, section


def _visible(widget) -> bool:
    """Shown when its window is (the window of these tests never is)."""
    from gi.repository import Gtk

    while widget is not None and not isinstance(widget, Gtk.Window):
        if not widget.get_visible():
            return False
        widget = widget.get_parent()
    return True


def _chips(widget):
    from gi.repository import Gtk

    # A chip without words keeps the place of one, with nothing to see.
    return [w for w in descendants(widget) if isinstance(w, Gtk.Label)
            and w.has_css_class("oe-chip") and _visible(w) and w.get_label()]


def _subtitle(row):
    from gi.repository import Gtk

    (label,) = [w for w in descendants(row) if isinstance(w, Gtk.Label)
                and w.has_css_class("subtitle")]
    return label


def _suffixes(row):
    """The visible widgets at the end of the row, in their order: (kind, text, classes)."""
    from gi.repository import Gtk

    (box,) = [w for w in descendants(row) if w.has_css_class("suffixes")]
    found = []
    for w in _children(box):
        if not w.get_visible():
            continue
        if isinstance(w, Gtk.Image):
            found.append(("icon", w.get_icon_name(), set(w.get_css_classes())))
        else:
            found.append((type(w).__name__.lower(), getattr(w, "get_label", lambda: None)(),
                          set(w.get_css_classes())))
    return found


def _tile_chip():
    from openexpress.gui import start

    ((words, style, _tooltip),) = start.chips(_tile(update_found=time.time()))
    return words, style


@pytest.mark.needs_display
def test_an_update_to_install_gives_the_device_page_the_chip_of_its_tile():
    """Under "Software 23.39": the tile's chip, the same words and colour; the line of the
    version does not say it. Among the updates a beta, counted as any other."""
    win, section = _device_page()
    assert _chips(section.page) == []  # still checking
    win._set_update_state(updates.pending(_offered()), [])
    assert win.software_label.get_label() == "Software 23.39"
    (chip,) = _chips(section.page)
    assert (chip.get_label(), "warning") == _tile_chip()
    assert {"oe-chip", "warning"} <= set(chip.get_css_classes())
    labels = [w for w in _children(win.software_label.get_parent())]
    assert labels.index(chip) == labels.index(win.software_label) + 1  # just under it


@pytest.mark.needs_display
def test_the_row_device_software_says_which_update_in_the_warning_colour_without_a_dot():
    """One system update: its version; one other: its name and version as the Updates page
    has them; two: how many. Always the warning colour, only the arrow after the
    words."""
    win, _section = _device_page()
    font, bundle = updates.pending(_offered())
    assert (font.is_system, bundle.is_system) == (False, True)
    said = []
    for offered in ([bundle], [font], [font, bundle]):
        win._set_update_state(offered, [])
        row = win.update_row
        said.append(row.get_subtitle())
        assert "warning" in _subtitle(row).get_css_classes()
        ((kind, icon, classes),) = _suffixes(row)  # no dot
        assert (kind, icon) == ("icon", "go-next-symbolic") and "warning" not in classes
    assert said == ["Version 23.40 available", "Component update: Test Font 23.40",
                    "2 updates available"]


@pytest.mark.needs_display
def test_a_copied_update_is_ready_and_none_found_or_a_failed_check_shows_no_chip():
    """The update copied (the device installs it once disconnected): the chip "Update
    ready" and the warning colour; a check that finds none, one that fails: no
    chip, the subtitle as the other rows'."""
    win, section = _device_page()

    def shown():
        return (len(_chips(section.page)), len(_suffixes(win.update_row)),
                "warning" in _subtitle(win.update_row).get_css_classes())

    win._set_update_state(updates.pending(_offered()), [])
    assert shown() == (1, 1, True)
    items = _installed()
    win._set_update_state(updates.pending(items), updates.staged(items))
    assert win.update_state == "ready"
    assert win.software_label.get_label() == "Software 23.39"
    assert shown() == (1, 1, True)
    assert [chip.get_label() for chip in _chips(section.page)] == ["Update ready"]
    win._set_update_state(updates.pending(_offered()), [])
    win._set_update_state([], [])  # up to date
    assert win.update_row.get_subtitle() == "Software is up to date"
    assert shown() == (0, 1, False)
    win._set_update_state(updates.pending(_offered()), [])
    win.update_state = "failed"
    win._render_update_state()
    assert shown() == (0, 1, False)


def _words_against_their_row(pixels, label, toplevel) -> float:
    """The contrast of the words of `label`, at their strongest, with the row under them (what
    most of its place shows)."""
    import collections

    _ok, bounds = label.compute_bounds(toplevel)
    left, top = round(bounds.get_x()), round(bounds.get_y())
    place = ["#" + "".join(f"{c:02x}" for c in pixels[y][x])
             for y in range(top, top + round(bounds.get_height()))
             for x in range(left, left + round(bounds.get_width()))]
    ((ground, _count),) = collections.Counter(place).most_common(1)
    return max(contrast(colour, ground) for colour in place)


@pytest.mark.needs_display
@pytest.mark.parametrize("dark", [False, True])
def test_the_words_of_an_update_to_install_are_no_fainter_than_those_of_another_row(dark):
    """The subtitle of "Device Software" in the warning colour stands out: against its row it
    has at least the contrast the subtitle of any other row of the page has, in the light
    style and the dark one."""
    from gi.repository import Adw, Gtk

    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    try:
        program_style()
        win, section = _device_page()
        win._set_update_state(updates.pending(_offered()), [])
        section.show("content")
        win.toplevel.set_default_size(700, 1100)
        win.toplevel.present()

        def picture():
            snapshot = Gtk.Snapshot()
            Gtk.WidgetPaintable.new(win.toplevel).snapshot(
                snapshot, win.toplevel.get_width(), win.toplevel.get_height())
            return snapshot.to_node()

        drawn_node(win.toplevel, picture, "the device page")
        pixels = colours_of(win.toplevel)
        def in_the_picture(label) -> bool:
            _ok, bounds = label.compute_bounds(win.toplevel)
            return bounds.get_y() + bounds.get_height() <= len(pixels)

        warning = _subtitle(win.update_row)
        others = [w for w in descendants(section.page) if isinstance(w, Gtk.Label)
                  and w.has_css_class("subtitle") and w is not warning and w.get_label()
                  and in_the_picture(w)]
        assert in_the_picture(warning) and len(others) >= 2
        found = _words_against_their_row(pixels, warning, win.toplevel)
        usual = max(_words_against_their_row(pixels, w, win.toplevel) for w in others)
    finally:
        style.set_color_scheme(Adw.ColorScheme.DEFAULT)
        win.toplevel.destroy()
    assert usual > 2.5 and found >= usual, (found, usual)


@pytest.mark.needs_display
def test_in_polish():
    with in_language("pl"):
        win, section = _device_page()
        font, bundle = updates.pending(_offered())
        said = []
        for offered in ([bundle], [font], [font] * 2, [font] * 5, [font, bundle],
                        [font] * 4 + [bundle]):
            win._set_update_state(offered, [])
            said.append(win.update_row.get_subtitle())
            if offered == [font] * 5:
                (chip,) = _chips(section.page)
                components = chip.get_label()
        (chip,) = _chips(section.page)
        words = chip.get_label(), win.software_label.get_label(), _tile_chip()[0]
    assert said == ["Dostępna wersja 23.40", "Aktualizacja komponentu: Test Font 23.40",
                    "Dostępne są 2 aktualizacje komponentów",
                    "Dostępnych jest 5 aktualizacji komponentów", "Dostępne są 2 aktualizacje",
                    "Dostępnych jest 5 aktualizacji"]
    assert components == "Aktualizacja komponentu"
    assert words == ("Dostępna aktualizacja", "Wersja oprogramowania 23.39", "Dostępna aktualizacja")
