"""The Music page of the window: music, podcasts and audiobooks on the device, copied from
files, folders or a playlist, and removed (music.py decides what is copied and where).
MusicPage is a mixin of MainWindow (gui/app.py), without __init__ of its own; what it uses
of the window (session, run_task, toast, sections, …) is the window's."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402 - imports must follow gi.require_version

from openexpress.gui.tasks import (  # noqa: E402
    lets_the_window_close,
    read_again_after_failure,
    stop_when_closed,
    writes_to_device,
)
from openexpress.gui.window_tasks import (  # noqa: E402
    Answer,
    asking_for_a_file,
    choose_local_file,
    confirm,
    reword,
)
from openexpress.gui.words import space_text  # noqa: E402
from openexpress.i18n import _, caption, human_size, ngettext, pgettext  # noqa: E402


def note_music_count(win, count: int | None, size: int | None) -> None:
    """How many media files the Music page found on the open device, and their size (None:
    not read yet), kept for the session and said by the row "Music" of the device page."""
    win.music_count = (count, size) if count is not None else None
    row = win.music_row
    if row is not None:
        row.set_subtitle(GLib.markup_escape_text(caption(ngettext(
            # TRANSLATORS: subtitle of the row "Music" and of the groups of the music page: the
            # files and their total size
            "{count} file · {size}", "{count} files · {size}", count).format(
            count=count, size=human_size(size or 0)))) if count is not None else "")


def list_files(expander, _expanded, win, files: list) -> None:
    """The rows of the files under "Files", made when it is first opened: a row with its trash
    for each of a thousand files holds the window for half a second as the page comes, and
    slows every layout of the window for as long as the rows exist."""
    for f in files:
        row = Adw.ActionRow(title=GLib.markup_escape_text(f.path.split("/")[-1]),
                            subtitle=GLib.markup_escape_text(f.path))
        row.add_suffix(win._trash(_("Remove {name}").format(name=f.path.split("/")[-1]),
                                  lambda f=f: win.confirm_remove_music(f.path, f.size)))
        expander.add_row(row)
    files.clear()


def not_played_text(tracks) -> str:
    """Which formats of the tracks to convert the device does not play."""
    from openexpress import convert, music

    # TRANSLATORS: {formats}: e.g. "FLAC" or "FLAC, OGG and Opus"
    return _("The device does not play {formats} files.").format(
        formats=convert.joined(music.formats(tracks)))


def convert_row(tracks, chosen) -> Gtk.Widget:
    """The switch of a question before music is copied that converts `tracks` to MP3, off;
    `chosen(row, on)` as it is switched. Without ffmpeg it cannot be, and says why."""
    from openexpress import convert, music

    n = len(tracks)
    title = ngettext("Convert {count} Track to MP3", "Convert {count} Tracks to MP3", n).format(
        count=n)
    why = []
    if music.formats(tracks):
        # TRANSLATORS: after "The device does not play FLAC files.", under the switch that
        # converts them to MP3
        why += [not_played_text(tracks), _("Without converting, they will be skipped.")]
    if music.formats(tracks, plays=True):
        # TRANSLATORS: under the switch that converts music to MP3; ALAC is a file format
        why.append(_("The device may not play ALAC files; without converting they are copied "
                     "as they are."))
    if convert.program() is None:
        why.append(convert.no_program_text())
        row = Adw.ActionRow(title=title)
        row.add_suffix(Gtk.Switch(valign=Gtk.Align.CENTER, sensitive=False))
    else:
        row = Adw.SwitchRow(title=title)
        row.connect("notify::active", lambda switch, _spec: chosen(switch, switch.get_active()))
    row.set_subtitle(" ".join(why))
    below = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
    below.append(row)
    return below


def convert_choice(win, words, plan, converted) -> tuple[Gtk.Widget | None, Callable]:
    """For a question about `plan` whose tracks the device does not play can be `converted` (the
    plan with them; None: there are none): the switch below its text (convert_row), and what
    gives the plan as it is switched. `words(plan)`: the heading and the text of the question."""
    if converted is None:
        return None, lambda: plan
    now = [plan]

    def chosen(row, on: bool) -> None:
        now[0] = converted if on else plan
        reword(win, row.get_ancestor(Adw.AlertDialog), *words(now[0]))

    # What is left out either way; the others are the switch's.
    plan.skipped = converted.skipped
    return convert_row(getattr(converted, "copy", converted).to_convert, chosen), lambda: now[0]


def ask_to_convert(win, plan, more: str, go) -> None:
    """The question when the device plays none of the tracks as they are (`plan`: with them
    converted): convert and copy, or nothing. `more`: said below. Without ffmpeg a message with
    what else is left out."""
    from openexpress import convert, music

    tracks = getattr(plan, "copy", plan).to_convert
    if convert.program() is None:
        win.error(_("No Tracks to Add"), "\n\n".join(filter(None, (
            f"{not_played_text(tracks)} {convert.no_program_text()}",
            "\n".join(music.skipped_lines(plan.skipped))))), private=True)
        return
    n = len(tracks)
    # TRANSLATORS: after "The device does not play FLAC files.": the user's own music files
    body = f"{not_played_text(tracks)} {_('The originals stay as they are.')}"
    confirm(win, "music-convert",
            ngettext("Convert {count} Track to MP3?", "Convert {count} Tracks to MP3?", n).format(
                count=n), "\n\n".join(filter(None, (body, more))),
            # TRANSLATORS: button: converts the tracks to MP3, then copies them to the device
            Answer("ok", _("Convert and Copy"), lambda: go(plan), look="suggested"), private=True)


def tell_removed(win, removed) -> None:
    """After music was removed: how many files, and those the device did not let go."""
    from openexpress import music

    done = win._removed_files(len(removed))
    if not removed.kept:
        win.toast(done)
        return
    lines = music.kept_lines(removed.kept)
    if removed:
        # TRANSLATORS: heading of the message after some of the music files were removed from the
        # device and others could not be (they are listed below, each with why)
        win.error(_("Not All Music Removed"), "\n".join([f"{done}.", "", *lines]), private=True)
    else:
        win.error(_("Music Not Removed"), "\n".join(lines), private=True)


def convert_first(win, storage, copy_plan, then) -> None:
    """The tracks of `copy_plan` that need it converted to MP3 on this computer, then `then()`:
    nothing is written to the device yet, and the window may close."""
    from openexpress import music

    if not copy_plan.to_convert:
        then()
        return
    win.run_task(_("Converting Music…"),
                 lets_the_window_close(lambda: music.convert_tracks(
                     copy_plan, storage, stop_when_closed(win, win.progress))),
                 lambda _none: then(), device=False, failed_title=_("Music Not Copied"))


def tell_lost(win, copy_plan, done: str) -> None:
    """After music was copied: `done`, and the tracks that could not be converted."""
    from openexpress import music

    if not copy_plan.lost:
        win.toast(done)
        return
    # TRANSLATORS: heading of the message after music was copied without the tracks that could
    # not be converted to MP3 (they are listed below, each with why)
    win.error(_("Not All Music Copied"),
              "\n\n".join((f"{done}.", "\n".join(music.skipped_lines(copy_plan.lost)))),
              private=True)


class MusicPage:
    """The Music page and its tasks."""

    def load_music(self) -> None:
        from openexpress import music

        s = self.session
        if not music.supported_kinds(s.device):
            # TRANSLATORS: the Music page of a device without music
            self.sections["music"].show_info(_("This device does not play music, podcasts or "
                                               "audiobooks"))
            return
        def read():
            # One reading: the tracks and the playlists share their folders, and the count of
            # the page Device Status lists them too (history.storage_by_kind). The free space
            # too: asked of the device here, never as the page is drawn.
            with s.storage.one_reading(music.kind_roots(s.device)):
                return (music.list_device(s.device, s.storage),
                        music.list_playlists(s.device, s.storage), s.storage.free_space())

        self._load("music", _("Reading Music on the Device…"), read,
                   lambda r: self.show_music(r[:2], free=r[2]))

    def show_music(self, result, free: int | None = None) -> None:
        """`free`: the free space of the device, read with its music (None: not known);
        nothing is asked of the device here."""
        from openexpress import music

        if self.session is None:
            return
        items, playlists = result
        sec = self.sections["music"]
        # The row "Music" of the device page says it from now on.
        note_music_count(self, len(items), sum(i.size for i in items))
        kinds = music.supported_kinds(self.session.device)
        g = sec.group(_("Add to the Device"), space_text(free))
        for kind in kinds:
            row = Adw.ActionRow(title=_(music.KIND_NAMES[kind]))
            # TRANSLATORS: button beside Music, Podcasts or Audiobooks: chooses folders to copy to
            # the device
            row.add_suffix(self._button(_("Folders…"), lambda k=kind: self.choose_music(k, True)))
            # TRANSLATORS: button beside Music, Podcasts or Audiobooks: chooses files to copy to the
            # device
            row.add_suffix(self._button(_("Files…"), lambda k=kind: self.choose_music(k, False)))
            g.add(row)
        on_watch = {"track": _("Music on the Device"), "podcast": _("Podcasts on the Device"),
                    "audiobook": _("Audiobooks on the Device")}
        for kind in kinds:
            files = [i for i in items if i.kind == kind]
            n = len(files)
            g = sec.group(on_watch[kind], caption(
                ngettext("{count} file · {size}", "{count} files · {size}", n).format(
                    count=n, size=human_size(sum(f.size for f in files)))))
            if not files:
                continue
            # TRANSLATORS: title of an expandable row that lists the music files of this kind on
            # the device (its group says how many and their size)
            exp = Adw.ExpanderRow(title=pgettext("music", "Files"))
            g.add(exp)
            exp.connect("notify::expanded", list_files, self, files)
        if music.supports_playlists(self.session.device):
            g = sec.group(_("Playlists"))
            g.set_header_suffix(self._button(_("Add Playlist…"), self.choose_playlist))
            for p in playlists:
                row = Adw.ActionRow(title=GLib.markup_escape_text(p.split("/")[-1]))
                row.add_suffix(self._trash(_("Remove {name}").format(name=p.split("/")[-1]),
                                           lambda p=p: self.confirm_remove_music(p)))
                g.add(row)

    def choose_music(self, kind: str, folders: bool) -> None:
        dialog = Gtk.FileDialog(title=_("Choose Music to Copy to the Device"))
        opened = asking_for_a_file(self)

        def chosen(dlg, res):
            try:
                try:
                    files = (dlg.select_multiple_folders_finish(res) if folders
                             else dlg.open_multiple_finish(res))
                except GLib.Error:
                    return
                local = [files.get_item(i).get_path() for i in range(files.get_n_items())]
                if not local or None in local:
                    self.toast(_("Choose files stored on this computer"))
                    return
                self.add_music([Path(p) for p in local], kind)
            finally:
                opened()

        if folders:
            dialog.select_multiple_folders(self, None, chosen)
        else:
            dialog.open_multiple(self, None, chosen)

    def add_music(self, files, kind: str) -> None:
        from openexpress import music

        s = self.session

        def plan():
            tracks = music.scan(files, s.device, forced_kind=None if kind == "track" else kind)
            with s.storage.one_reading(music.kind_roots(s.device), anew=True):
                p = music.plan_copy(tracks, s.device, s.storage, tracks.left_out)
                converted = tracks.converted and music.plan_copy(
                    tracks.converted, s.device, s.storage, tracks.converted.left_out)
            return p, converted

        def copy(p):
            if p.lost and not p.to_copy:
                self.error(_("Music Not Copied"), "\n".join(music.skipped_lines(p.lost)),
                           private=True)
                return
            if not p.to_copy:
                self.toast(_("Nothing new to copy"))
                return
            self.run_task(
                _("Copying Music…"),
                writes_to_device(lambda: music.copy(p, s.storage, progress=self.progress)),
                lambda written: (tell_lost(self, p, ngettext(
                    "Copied {count} file", "Copied {count} files", len(written)).format(
                        count=len(written))), self.load_section("music", force=True)),
                read_again_after_failure(self, "music"), failed_title=_("Music Not Copied"))

        def words(p):
            n = len(p.to_copy)
            return (ngettext("Copy {count} File?", "Copy {count} Files?", n).format(count=n),
                    self._copy_summary(p))

        def go(p):
            convert_first(self, s.storage, p, lambda: copy(p))

        def ask_copy(plans):
            p, converted = plans
            if converted is not None and not converted.to_convert:
                p, converted = converted, None  # those that need it are on the device already
            elif converted is not None and not p.to_copy:
                ask_to_convert(self, converted, "\n\n".join(filter(None, (
                    music.replaced_text(converted),
                    "\n".join(music.skipped_lines(converted.skipped))))), go)
                return
            if not p.to_copy and p.skipped:
                self.error(_("No Tracks to Add"), "\n".join(music.skipped_lines(p.skipped)),
                           private=True)
                return
            if not p.to_copy:
                self.toast(_("Nothing new to copy"))
                return
            switch, now = convert_choice(self, words, p, converted)
            confirm(self, "music-copy", *words(p),
                    # TRANSLATORS: button
                    Answer("ok", _("Copy"), lambda: go(now()), look="suggested"), extra=switch,
                    private=True)

        self.run_task(_("Scanning Files…"), lets_the_window_close(plan), ask_copy,
                      # TRANSLATORS: heading of the error when music, podcasts or audiobooks
                      # could not be copied to the device
                      failed_title=_("Music Not Copied"))

    def choose_playlist(self) -> None:
        choose_local_file(self, _("Choose a Playlist to Add to the Device"),
                          _("Playlists (.m3u, .m3u8)"), ("*.m3u", "*.m3u8", "*.M3U", "*.M3U8"),
                          _("Choose a file stored on this computer"), self.add_playlist)

    @staticmethod
    def _copy_summary(plan) -> str:
        """Text of the confirmation before music is copied."""
        from openexpress import music

        if plan.already and plan.about:
            text = ngettext("About {size} will be copied to the device ({count} file already "
                            "there).",
                            "About {size} will be copied to the device ({count} files already "
                            "there).", len(plan.already)).format(size=human_size(plan.size),
                                                                 count=len(plan.already))
        elif plan.about:
            # TRANSLATORS: in the question before music is copied, some of it converted to MP3
            # first; {size}: e.g. 1.2 GB
            text = _("About {size} will be copied to the device.").format(
                size=human_size(plan.size))
        elif plan.already:
            text = ngettext("{size} will be copied to the device ({count} file already there).",
                            "{size} will be copied to the device ({count} files already there).",
                            len(plan.already)).format(size=human_size(plan.size),
                                                      count=len(plan.already))
        else:
            # TRANSLATORS: in the question before music is copied, when none of it is on the
            # device yet; {size}: e.g. 1.2 GB
            text = _("{size} will be copied to the device.").format(size=human_size(plan.size))
        parts = [text, music.replaced_text(plan), "\n".join(music.skipped_lines(plan.skipped))]
        return "\n\n".join(part for part in parts if part)

    @staticmethod
    def _playlist_summary(plan, in_flatpak: bool = False) -> str:
        """Text of the confirmation: what is copied, what is already there, what is left out."""
        from openexpress import music

        tracks = len(plan.device_paths)
        # TRANSLATORS: first line of the confirmation before a playlist is added: how many songs it
        # has (music tracks, not GPS tracks)
        lines = [ngettext("{count} track", "{count} tracks", tracks).format(count=tracks)]
        n = len(plan.copy.to_copy)
        if plan.copy.already:
            lines.append(ngettext("{count} file to copy ({size}), {already} already on the device",
                                  "{count} files to copy ({size}), {already} already on the device",
                                  n).format(count=n, size=music.about_size(plan.copy.size,
                                                                              plan.copy.about),
                                            already=len(plan.copy.already)))
        else:
            # TRANSLATORS: a line of the question before a playlist is added, when none of its
            # files is on the device yet; {size}: their size, e.g. 1.2 GB
            lines.append(ngettext("{count} file to copy ({size})", "{count} files to copy ({size})",
                                  n).format(count=n, size=music.about_size(plan.copy.size,
                                                                              plan.copy.about)))
        if plan.copy.replaced:
            lines.append(music.replaced_text(plan.copy))
        if plan.replaces:
            lines.append(_("A playlist with this name is already on the device and "
                           "will be replaced."))
        if plan.skipped:
            lines += ["", *music.skipped_lines(plan.skipped, in_flatpak)]
        return "\n".join(lines)

    def add_playlist(self, path) -> None:
        from openexpress import music
        from openexpress.device.gio_storage import in_flatpak

        s = self.session

        def add(plan):
            if not plan.can_be_added:
                self.error(_("Playlist Not Added"), "\n".join(music.skipped_lines(plan.copy.lost)),
                           private=True)
                return
            self.run_task(
                _("Copying Music…"),
                writes_to_device(lambda: music.add_playlist(
                    plan, s.device, s.storage, progress=self.progress)),
                # TRANSLATORS: toast after a playlist was added to the device
                lambda _path: (tell_lost(self, plan.copy, _("Added the playlist {name}").format(
                    name=plan.name)),
                               self.load_section("music", force=True)),
                read_again_after_failure(self, "music"), failed_title=_("Playlist Not Added"))

        def words(plan):
            return (_("Add the Playlist “{name}”?").format(name=plan.name),
                    self._playlist_summary(plan, in_flatpak()))

        def go(plan):
            convert_first(self, s.storage, plan.copy, lambda: add(plan))

        def ask_add(plan):
            converted = plan.converted
            if converted is not None and not converted.copy.to_convert:
                # Those that need it are on the device already.
                plan, converted = converted, None
            elif converted is not None and not plan.device_paths:
                ask_to_convert(self, converted, self._playlist_summary(converted, in_flatpak()),
                               go)
                return
            summary = self._playlist_summary(plan, in_flatpak())
            if not plan.device_paths:
                # TRANSLATORS: heading of the message when no track of a playlist can be added
                self.error(_("No Tracks to Add"),
                           _("The playlist has no tracks that can be added.") + "\n\n" + summary,
                           private=True)
                return
            switch, now = convert_choice(self, words, plan, converted)
            confirm(self, "playlist-add", *words(plan),
                    # TRANSLATORS: button that adds the playlist to the device
                    Answer("ok", _("Add"), lambda: go(now()), look="suggested"), extra=switch,
                    private=True)

        self.run_task(_("Reading the Playlist…"),
                      lets_the_window_close(
                          lambda: music.plan_playlist(path, s.device, s.storage)), ask_add,
                      # TRANSLATORS: heading of the error when a playlist could not be added to
                      # the device
                      failed_title=_("Playlist Not Added"))

    def confirm_remove_music(self, path: str, size: int | None = None) -> None:
        """The trash of a file (`size`: its size) or of a playlist (no size): asked first, as
        every trash of the window."""
        if size is None:
            # TRANSLATORS: the confirmation before a playlist is removed: the music files it lists
            # stay on the device
            body = _("{path} will be removed from the device; its music stays.").format(path=path)
        else:
            body = _("{path} ({size}) will be removed from the device.").format(
                path=path, size=human_size(size))
        # TRANSLATORS: heading of the confirmation before a music file or a playlist is removed
        heading = _("Remove {name}?").format(name=path.split("/")[-1])
        confirm(self, "music-remove", heading, body,
                Answer("ok", _("Remove"), lambda: self.remove_music([path]), look="destructive"),
                private=True)

    def remove_music(self, device_paths) -> None:
        from openexpress import music

        s = self.session
        self.run_task(_("Removing…"),
                      writes_to_device(lambda: music.remove(
                          s.storage, device_paths, music.kind_roots(s.device))),
                      lambda removed: (tell_removed(self, removed),
                                       self.load_section("music", force=True)),
                      read_again_after_failure(self, "music"),
                      # TRANSLATORS: heading of the error when music, a podcast, an audiobook
                      # or a playlist could not be removed from the device
                      failed_title=_("Music Not Removed"))
