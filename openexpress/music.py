"""Music, podcasts and audiobooks on the watch (MTP).

Layout follows Garmin Express:
  track:     <MEDIA_TRACK path>/<Artist | "Various Artists" | "Unknown">/<Album | "Unknown">/<file>
  podcast:   <MEDIA_PODCAST path>/<Album>/<file>
  audiobook: <MEDIA_AUDIOBOOK path>/<Album>/<file>
  playlist:  <MEDIA_PLAYLIST path>/<name>.m3u8 (UTF-8, one device path per line, no header)
"""

from __future__ import annotations

import logging
import os
import posixpath
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from openexpress import applog, cache, convert
from openexpress.device.storage import DeviceError, DeviceLost, Storage
from openexpress.device.xmldevice import GarminDevice
from openexpress.errors import UserFacingError
from openexpress.i18n import N_, _, human_size, ngettext
from openexpress.progress import Step, byte_steps, say_to

log = logging.getLogger(__name__)

KINDS = {"track": "MEDIA_TRACK", "podcast": "MEDIA_PODCAST", "audiobook": "MEDIA_AUDIOBOOK"}
KIND_NAMES = {
    # TRANSLATORS: a kind of audio to add, beside Podcasts and Audiobooks: a row with Folders…
    # and Files… on the Music page
    "track": N_("Music"),
    # TRANSLATORS: a kind of audio to add, beside Music and Audiobooks (a row of the Music page)
    "podcast": N_("Podcasts"),
    # TRANSLATORS: a kind of audio to add, beside Music and Podcasts (a row of the Music page)
    "audiobook": N_("Audiobooks"),
}
PLAYLIST = "MEDIA_PLAYLIST"
PODCAST_WORDS = ("podcast", "подкаст")
AUDIOBOOK_WORDS = ("audiobook", "audio book", "hörbuch", "hoerbuch", "spoken word", "speech",
                   "audiobooki", "książka", "livre audio", "audiolibro")
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# The files of a folder that are audio: one of them the device does not play is said, a cover
# or a text beside them is not.
AUDIO = frozenset(("aac", "adts", "aif", "aiff", "alac", "ape", "flac", "m4a", "m4b", "m4p", "mp3",
                   "mpc", "oga", "ogg", "opus", "wav", "wma", "wv"))
SPACE_MARGIN = 20 * 1024 * 1024


class MusicError(UserFacingError):
    pass


@dataclass
class Track:
    local: Path
    artist: str
    album: str
    compilation: bool
    kind: str
    size: int
    disc: int | None = None
    # Of a track to convert to MP3: its format (convert.format_of), whether the device lists that
    # format too, whether `size` is only about that of the MP3, and the MP3 once it is made.
    format: str = ""
    plays: bool = True
    about: bool = False
    made: Path | None = None

    @property
    def name(self) -> str:
        """The name of its file on the device."""
        return self.local.stem + ".mp3" if self.format else self.local.name

    def device_path(self, device: GarminDevice) -> str:
        base = media_dir(device, self.kind)
        if self.kind == "track":
            artist = "Various Artists" if self.compilation else (self.artist or "Unknown")
            parts = [base, safe(artist), safe(self.album or "Unknown"), safe(self.name)]
        else:
            parts = [base, safe(self.album or self.artist or "Unknown"), safe(self.name)]
        return posixpath.join(*[p for p in parts if p])


def safe(name: str) -> str:
    return _BAD.sub("_", name).strip().rstrip(".") or "_"


def media_dir(device: GarminDevice, kind: str) -> str:
    files = device.targets(KINDS[kind])
    if not files:
        raise MusicError({
            "track": _("This device does not accept music"),
            "podcast": _("This device does not accept podcasts"),
            "audiobook": _("This device does not accept audiobooks"),
        }[kind])
    return files[0].path.strip("/")


def supported_kinds(device: GarminDevice) -> list[str]:
    """Kinds of media the device declares (e.g. a bike computer declares none)."""
    return [kind for kind, datatype in KINDS.items() if device.targets(datatype)]


def supports_playlists(device: GarminDevice) -> bool:
    return bool(device.targets(PLAYLIST))


def no_media_message() -> str:
    return _("This device does not play music, podcasts or audiobooks.")


def supported_extensions(device: GarminDevice, kind: str) -> set[str]:
    return {f.extension.lower() for f in device.targets(KINDS[kind]) if f.extension}


def classify(genre: str, forced: str | None) -> str:
    if forced:
        return forced
    g = genre.lower()
    if any(w in g for w in PODCAST_WORDS):
        return "podcast"
    if any(w in g for w in AUDIOBOOK_WORDS):
        return "audiobook"
    return "track"


def _opened(path: Path):
    """The file as mutagen reads it; None when it does not."""
    try:
        import mutagen
    except ImportError:
        return None
    try:
        return mutagen.File(path, easy=True)
    except Exception:  # noqa: BLE001
        return None


def read_tags(f) -> dict:
    """The tags of a file (_opened)."""
    if not f or not f.tags:
        return {}

    def tag(*names):
        for n in names:
            v = f.tags.get(n)
            if v:
                return str(v[0])
        return ""

    return {
        "title": tag("title"),
        "artist": tag("albumartist", "artist"),
        "album": tag("album"),
        "genre": tag("genre"),
        "compilation": tag("compilation") in ("1", "true", "True"),
        "disc": _disc_number(tag("discnumber")),
    }


def _disc_number(value: str) -> int | None:
    try:
        n = int(value.split("/")[0].strip())
    except ValueError:
        return None
    return n if n > 0 else None


class Scanned(list):
    """The tracks found (a list of Track), and `left_out`: the audio files and the folders that
    cannot be added, each a name and why. `converted`: the same with the tracks that can be
    converted to MP3 among them (Track.format), None when there are none."""

    def __init__(self):
        super().__init__()
        self.left_out: list[tuple[str, str]] = []
        self.converted: Scanned | None = None


def _files_under(folder: Path, left_out: list[tuple[str, str]]) -> list[Path]:
    """Every file under `folder`, linked folders too (each folder once); one that cannot be
    read goes to `left_out`."""
    seen: set[str] = set()
    found = []

    def not_read(e: OSError) -> None:
        left_out.append((Path(e.filename).name, applog.system_words(e) or type(e).__name__))

    for where, folders, names in os.walk(folder, followlinks=True, onerror=not_read):
        real = os.path.realpath(where)
        if real in seen:
            folders.clear()
            continue
        seen.add(real)
        found += [Path(where, name) for name in names]
    return sorted(p for p in found if p.is_file())


def scan(paths: list[Path], device: GarminDevice, forced_kind: str | None = None,
         known: dict[str, int] | None = None) -> Scanned:
    """Finds audio files under `paths` that the watch can play, and names those it cannot.
    `known`: convert.known_sizes, when the caller has read them."""
    if forced_kind:
        media_dir(device, forced_kind)  # raises when the device takes none
    tracks, converted = Scanned(), Scanned()
    if known is None:
        known = convert.known_sizes()
    # (file, folders between the scanned directory and the file); None for files given directly
    files: list[tuple[Path, tuple[str, ...] | None]] = []
    for p in paths:
        p = Path(p).expanduser()
        if p.is_file():
            files.append((p, None))
        elif p.is_dir():
            files += [(x, x.relative_to(p).parent.parts)
                      for x in _files_under(p, tracks.left_out)]
        else:
            raise MusicError(_("Not found: {path}").format(path=p))
    converted.left_out += tracks.left_out
    for f, folders in files:
        opened = _opened(f)
        tags, info = read_tags(opened), getattr(opened, "info", None)
        kind = classify(tags.get("genre", ""), forced_kind)
        if not device.targets(KINDS[kind]):
            kind = "track"  # e.g. a podcast on a device with a folder for music only
        extension = f.suffix.lower().lstrip(".")
        played = supported_extensions(device, kind)
        plays = extension in played
        # ALAC is in a file of a kind the device lists, which may mean AAC only.
        format_ = convert.format_of(extension, info) if "mp3" in played else ""
        if format_ and plays and format_ != "ALAC":
            format_ = ""
        if not plays:
            if folders is None or extension in AUDIO:
                # TRANSLATORS: in brackets after a track that cannot be added
                left = (f.name, _("format not supported by the device"))
                tracks.left_out.append(left)
                if not format_:
                    converted.left_out.append(left)
            if not format_:
                continue
        # Folder names are a fallback only inside a scanned library (…/Artist/Album/file).
        folders = folders or ()
        folder_album = folders[-1] if len(folders) >= 1 else ""
        folder_artist = folders[-2] if len(folders) >= 2 and forced_kind is None else ""
        track = Track(
            local=f,
            artist=tags.get("artist") or folder_artist,
            album=tags.get("album") or folder_album,
            compilation=bool(tags.get("compilation")),
            kind=kind,
            size=f.stat().st_size,
            disc=tags.get("disc"),
        )
        if plays:
            tracks.append(track)
        if format_:
            size, about = convert.size_of(f, info, known)
            track = replace(track, format=format_, plays=plays, size=size, about=about)
        converted.append(track)
    if any(t.format for t in converted):
        tracks.converted = converted
    return tracks


def formats(tracks: list[Track], plays: bool = False) -> list[str]:
    """The formats of the tracks to convert among `tracks`: those the device does not list, or
    (`plays`) lists."""
    return list(dict.fromkeys(t.format for t in tracks if t.format and t.plays == plays))


def refuse_mp3(device: GarminDevice) -> None:
    """MusicError for a device that plays no MP3: nothing is converted for it."""
    if not any("mp3" in supported_extensions(device, kind) for kind in supported_kinds(device)):
        raise MusicError(_("This device does not play MP3 files."))


@dataclass
class DeviceMedia:
    path: str
    size: int
    kind: str


def list_device(device: GarminDevice, storage: Storage) -> list[DeviceMedia]:
    out = []
    for kind, dt in KINDS.items():
        files = device.targets(dt)
        if not files:
            continue
        exts = supported_extensions(device, kind)
        for path, e in storage.walk_files(files[0].path):
            if path.rsplit(".", 1)[-1].lower() in exts:
                out.append(DeviceMedia(path, e.size, kind))
    return out


def list_playlists(device: GarminDevice, storage: Storage) -> list[str]:
    files = device.targets(PLAYLIST)
    if not files:
        return []
    return [p for p, _ in storage.walk_files(files[0].path)
            if p.lower().endswith((".m3u8", ".m3u"))
            and "/" not in p[len(files[0].path.strip("/")) + 1:]]


@dataclass
class CopyPlan:
    to_copy: list[tuple[Track, str]] = field(default_factory=list)
    already: list[tuple[Track, str]] = field(default_factory=list)
    # Of `to_copy`: the files that are on the device with another size, and that size.
    replaced: dict[str, int] = field(default_factory=dict)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (name, reason)
    dests: list[str] = field(default_factory=list)  # of every track, in their order
    # Of the tracks to convert: those that could not be, and why; the folder of the others.
    lost: list[tuple[str, str]] = field(default_factory=list)
    folder: Path | None = None

    @property
    def size(self) -> int:
        return sum(t.size for t, _ in self.to_copy)

    @property
    def about(self) -> bool:
        """Whether the size is only about right."""
        return any(t.about for t, _ in self.to_copy)

    @property
    def tracks(self) -> list[Track]:
        return [t for t, _ in self.to_copy + self.already]

    @property
    def to_convert(self) -> list[Track]:
        return [t for t, _ in self.to_copy if t.format and t.made is None]


def about_size(size: int, about: bool) -> str:
    """The size as people read it; of tracks not converted yet, "about" it."""
    # TRANSLATORS: a size in brackets that is not exact: "5 files to copy (about 34 MB)"
    return _("about {size}").format(size=human_size(size)) if about else human_size(size)


def replaced_note(plan: CopyPlan, track: Track, dest: str) -> str:
    """For a file of the plan that takes the place of one on the device; "" for a new one."""
    if dest not in plan.replaced:
        return ""
    return _("(replaces the file on the device: {old} → {new})").format(
        old=human_size(plan.replaced[dest]), new=about_size(track.size, track.about))


def replaced_text(plan: CopyPlan) -> str:
    """How many files on the device the plan replaces; "" when none."""
    n = len(plan.replaced)
    if not n:
        return ""
    return ngettext("{count} file on the device will be replaced.",
                    "{count} files on the device will be replaced.", n).format(count=n)


def _with_name(dest: str, name: str) -> str:
    parent = posixpath.dirname(dest)
    return posixpath.join(parent, name) if parent else name


def _names(tracks: list[Track], device: GarminDevice, there: dict[int, str]) -> list[str]:
    """Where each track goes on the device, no two to one name; `there`: where those that stay as
    they are on it are, by their number."""
    used = {dest.casefold() for dest in there.values()}
    dests = [there.get(i, "") for i in range(len(tracks))]
    # The converted ones last, so that none takes the name of a file copied as it is.
    for i, t in sorted(enumerate(tracks), key=lambda numbered: bool(numbered[1].format)):
        if i in there:
            continue
        dest = t.device_path(device)
        if dest.casefold() in used:
            # e.g. "01 Intro.mp3" on both discs of an album
            name = posixpath.basename(dest)
            stem, ext = posixpath.splitext(name)
            if t.disc:
                dest = _with_name(dest, f"{t.disc}-{name}")
            n = 2
            while dest.casefold() in used:
                dest = _with_name(dest, f"{stem} ({n}){ext}")
                n += 1
        used.add(dest.casefold())
        dests[i] = dest
    return dests


def _as_on_the_device(tracks: list[Track], device: GarminDevice,
                      storage: Storage) -> tuple[list[Track], dict[int, str]]:
    """`tracks`, where one to convert that was copied as it is before (ALAC) stays as it is, and
    where those are on the device, by their number."""
    if not any(t.format and t.plays for t in tracks):
        return tracks, {}
    originals = {i: replace(t, format="", size=t.local.stat().st_size, about=False)
                 if t.format else t for i, t in enumerate(tracks) if t.plays}
    names = _names(list(originals.values()), device, {})
    there = {i: dest for (i, t), dest in zip(originals.items(), names, strict=True)
             if storage.size(dest) == t.size}
    return [originals[i] if i in there else t for i, t in enumerate(tracks)], there


def plan_copy(tracks: list[Track], device: GarminDevice, storage: Storage,
              skipped: list[tuple[str, str]] = ()) -> CopyPlan:
    """What copying `tracks` does; `skipped`: what was left out of them (Scanned.left_out)."""
    plan = CopyPlan(skipped=list(skipped))
    tracks, there = _as_on_the_device(tracks, device, storage)
    plan.dests = _names(tracks, device, there)
    for t, dest in zip(tracks, plan.dests, strict=True):
        on_device = storage.size(dest)
        if on_device == t.size:
            plan.already.append((t, dest))
            continue
        plan.to_copy.append((t, dest))
        if on_device is not None:
            plan.replaced[dest] = on_device  # copying writes over it
    return plan


def _refuse_what_cannot_fit(plan: CopyPlan, storage: Storage) -> None:
    """MusicError when the tracks do not fit on the device even at a quarter of the size expected
    of those not converted yet: speech in mono may be a third of it. One that would replace a
    file may be that file, known only once it is converted: not counted."""
    free = storage.free_space()
    least = sum(t.size // 4 if t.about else t.size for t, dest in plan.to_copy
                if not (t.about and dest in plan.replaced))
    if free is not None and least and least + SPACE_MARGIN > free:
        storage.require_space(plan.size, SPACE_MARGIN, error=MusicError, free=free)


def convert_tracks(plan: CopyPlan, storage: Storage,
                   progress: Callable[[str], None] | None = None) -> None:
    """Makes the MP3 of every track of the plan that needs one, before anything is copied: the
    plan then has their exact sizes; one that could not be made goes to `lost`, one the device
    has already to `already`. The files stay until the plan is copied."""
    tracks = plan.to_convert
    if not tracks:
        return
    storage.listdir("")  # DeviceLost when the device is gone: nothing is converted for it
    _refuse_what_cannot_fit(plan, storage)
    with cache.using():
        folder = plan.folder = convert.new_folder()
        files = [(t.local, folder / f"{n}.mp3") for n, t in enumerate(tracks, 1)]
        try:
            reasons = convert.to_mp3(files, sum(t.size for t in tracks), progress)
        except BaseException as e:
            shutil.rmtree(folder, ignore_errors=True)
            if isinstance(e, convert.ConvertError):
                raise MusicError(str(e)) from e
            raise
    made = iter(zip(files, reasons, strict=True))
    to_copy, plan.to_copy = plan.to_copy, []
    for t, dest in to_copy:
        if t.format:
            (_source, mp3), why = next(made)
            if why:
                plan.lost.append((t.local.name, why))
                plan.dests.remove(dest)
                plan.replaced.pop(dest, None)
                continue
            t = replace(t, made=mp3, size=mp3.stat().st_size, about=False)
            if plan.replaced.get(dest) == t.size:
                del plan.replaced[dest]
                plan.already.append((t, dest))
                continue
        plan.to_copy.append((t, dest))
    if not any(t.made for t, _dest in plan.to_copy):
        shutil.rmtree(folder, ignore_errors=True)


def copied_before_text(count: int) -> str:
    """After a file of the wrong size: how many files were copied before it."""
    return ngettext("{count} file was copied before it.", "{count} files were copied before it.",
                    count).format(count=count)


def copy(plan: CopyPlan, storage: Storage,
         progress: Callable[[str], None] | None = None) -> list[str]:
    """`progress`: how many files and bytes, never a file nor a track - the names are the
    user's own ("Copying music · 3 of 25 · 120 MB of 1.2 GB"). Of the tracks converted
    (convert_tracks) the MP3s are copied, then removed from this computer, also when it
    fails."""
    if plan.folder is None:
        with storage.one_writing():
            return _copy(plan, storage, progress)
    with cache.using():
        try:
            with storage.one_writing():
                return _copy(plan, storage, progress)
        finally:
            shutil.rmtree(plan.folder, ignore_errors=True)


def _copy(plan: CopyPlan, storage: Storage,
          progress: Callable[[str], None] | None) -> list[str]:
    storage.require_space(plan.size, SPACE_MARGIN, error=MusicError)
    written = []
    say = say_to(progress)
    # TRANSLATORS: a step of copying music ("… · 3 of 25 · 120 MB of 1.2 GB")
    head = _("Copying music")
    # TRANSLATORS: a step of copying music to a USB drive: each file read back after its copy
    # and compared with what was written ("… · 3 of 25 · 120 MB of 1.2 GB")
    checking = _("Checking music")
    count, size = len(plan.to_copy), plan.size
    before = 0  # the bytes of the files copied before the current one
    for n, (t, dest) in enumerate(plan.to_copy, 1):
        told = byte_steps(progress, head, before=before, total=size, n=n, count=count)
        say(Step(head, n, count, bytes_done=before, bytes_total=size))
        try:
            real = storage.write_file_checked(
                dest, t.made or t.local, told, error=MusicError,
                checking=byte_steps(progress, checking, before=before, total=size, n=n,
                                    count=count))
        except MusicError as e:
            # Of the wrong size: deleted, and the rest is not copied, as with maps.
            log.info("music: stopped after %d files: one of the wrong size", len(written))
            raise MusicError(f"{e}. {copied_before_text(len(written))}") from e
        written.append(real)
        before += t.size
    if count:
        say(Step(head, count, count, bytes_done=size, bytes_total=size))
    # Counts and sizes only: file names are the user's own.
    log.info("music: %d files copied (%s)", len(written), applog.size(plan.size))
    return written


def _playlist_path(device: GarminDevice, name: str) -> str:
    """Where the playlist `name` goes on the device; MusicError for a device without
    playlists."""
    files = device.targets(PLAYLIST)
    if not files:
        raise MusicError(_("This device does not support playlists"))
    return posixpath.join(files[0].path.strip("/"), safe(name) + ".m3u8")


def replaces_playlist(device: GarminDevice, storage: Storage, name: str) -> bool:
    """Whether a playlist of this name is on the device; MusicError for a device without
    playlists."""
    return storage.resolve(_playlist_path(device, name)) is not None


def write_playlist(device: GarminDevice, storage: Storage, name: str,
                   device_paths: list[str]) -> str:
    path = _playlist_path(device, name)
    body = "".join(p + "\n" for p in device_paths).encode("utf-8")
    return storage.write_checked(path, body)


def read_m3u(path: Path) -> list[Path]:
    """Reads a local .m3u/.m3u8 playlist; relative entries are relative to the playlist."""
    out = []
    # Programs of Windows begin the file with a mark of UTF-8, which is no part of its line.
    for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        p = Path(line) if os.path.isabs(line) else path.parent / line
        out.append(p)
    return out


@dataclass
class PlaylistPlan:
    """What adding a local playlist would do."""

    name: str
    replaces: bool  # a playlist with this name is already on the device
    copy: CopyPlan
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (entry, reason)
    # Device paths in the order of the playlist (a track listed twice appears twice).
    device_paths: list[str] = field(default_factory=list)
    # The same with the tracks that can be converted to MP3; None when there are none.
    converted: PlaylistPlan | None = None

    @property
    def can_be_added(self) -> list[str]:
        """device_paths without the tracks that could not be converted."""
        there = set(self.copy.dests)
        return [p for p in self.device_paths if p in there]


def plan_playlist(m3u: Path, device: GarminDevice, storage: Storage,
                  name: str | None = None) -> PlaylistPlan:
    """Plan adding a local .m3u/.m3u8 playlist: which tracks to copy, which cannot be added.
    `name`: the playlist's on the device; none: the file's, without its extension.

    Entries that are missing or in a format the device does not play are skipped with a
    reason instead of stopping the whole playlist; `converted` of the plan has those that can
    be converted to MP3. Nothing is written.
    """
    m3u = Path(m3u)
    name = name or m3u.stem
    roots = kind_roots(device)
    with storage.one_reading(roots, anew=True):
        replaces = replaces_playlist(device, storage, name)  # before the playlist is read
    known = convert.known_sizes()
    scanned: dict[Path, Scanned] = {}  # one copy per local file, however often it is listed
    entries: list[Path | tuple[str, str]] = []  # a file, or one that is missing and why
    for entry in read_m3u(m3u):
        if not entry.is_file():
            # TRANSLATORS: in brackets after a track of a playlist that cannot be added: its file is
            # missing
            entries.append((entry.name, _("file not found")))
            continue
        key = entry.resolve()
        if key not in scanned:
            scanned[key] = scan([entry], device, known=known)
        entries.append(key)

    def planned(found: dict[Path, Scanned]) -> PlaylistPlan:
        tracks = {key: one[0] for key, one in found.items() if one}
        copy_plan = plan_copy(list(tracks.values()), device, storage)
        dest = dict(zip(tracks, copy_plan.dests, strict=True))
        skipped = []
        for entry in entries:
            if isinstance(entry, tuple):
                skipped.append(entry)
            elif entry not in dest:
                skipped += found[entry].left_out
        return PlaylistPlan(name, replaces, copy_plan, skipped,
                            [dest[e] for e in entries if not isinstance(e, tuple) and e in dest])

    with storage.one_reading(roots):
        plan = planned(scanned)
        if any(found.converted for found in scanned.values()):
            plan.converted = planned({key: found.converted or found
                                      for key, found in scanned.items()})
    return plan


def skipped_lines(skipped: list[tuple[str, str]], in_flatpak: bool = False) -> list[str]:
    """The tracks that are left out, each with its reason; [] when none. `in_flatpak`: of a
    playlist, whose files the Flatpak may not see."""
    if not skipped:
        return []
    lines = [ngettext("{count} track cannot be added:", "{count} tracks cannot be added:",
                      len(skipped)).format(count=len(skipped))]
    lines += [f"• {name} ({reason})" for name, reason in skipped[:10]]
    if len(skipped) > 10:
        more = len(skipped) - 10
        lines.append(ngettext("… and {count} more", "… and {count} more",
                              more).format(count=more))
    if in_flatpak:
        lines.append(_("openExpress installed as a Flatpak can read music only from "
                       "the Music and Downloads folders."))
    return lines


def add_playlist(plan: PlaylistPlan, device: GarminDevice, storage: Storage,
                 progress: Callable[[str], None] | None = None) -> str:
    """Copy the missing tracks, then write the playlist. Returns its device path."""
    if not plan.can_be_added:
        raise MusicError(_("The playlist has no tracks that can be added."))
    with storage.one_writing():
        copy(plan.copy, storage, progress)
        return write_playlist(device, storage, plan.name, plan.can_be_added)


def kind_roots(device: GarminDevice) -> list[str]:
    """The folder of each kind of media and of playlists, as GarminDevice.xml names it (the first
    of each): what removing music never removes, nor anything above it."""
    return [f.path.strip("/") for kind in (*KINDS.values(), PLAYLIST)
            for f in device.targets(kind)[:1]]


class Removed(list):
    """The files removed (a list of their paths), `folders`, the empty folders removed after
    them (_remove_emptied), and `kept`, why each file the device did not let go stays."""

    def __init__(self, files=(), folders=(), kept=()):
        super().__init__(files)
        self.folders = list(folders)
        self.kept = list(kept)


def remove(storage: Storage, device_paths: list[str], roots: list[str] = ()) -> Removed:
    """Remove the files at `device_paths`; then the folders this removal left empty below the
    folders of the kinds (`roots`: kind_roots). A file the device does not let go (a watch that
    played it last) does not stop the others."""
    with storage.one_writing(anew=True):
        return _remove(storage, device_paths, roots)


def _remove(storage: Storage, device_paths: list[str], roots: list[str]) -> Removed:
    removed, kept = [], []
    for p in device_paths:
        if storage.exists(p):
            try:
                storage.delete(p)
            except DeviceLost:
                raise
            except DeviceError as e:
                storage.listdir("")  # DeviceLost when the device is gone: no file it keeps
                log.info("music: a file left on the device (%s)", type(e).__name__)
                kept.append(str(e))
            else:
                removed.append(p)
    log.info("music: %d of %d files removed", len(removed), len(device_paths))
    return Removed(removed, _remove_emptied(storage, removed, roots), kept)


def kept_lines(kept: list[str]) -> list[str]:
    """The files that could not be removed (Removed.kept), each with why, and what to do."""
    n = len(kept)
    return [ngettext("{count} file could not be removed:", "{count} files could not be removed:",
                     n).format(count=n),
            *(f"• {why}" for why in kept),
            # TRANSLATORS: after the music files that could not be removed from the device, each
            # with the reason
            ngettext("The device may still be using it; restart the device and try again.",
                     "The device may still be using them; restart the device and try again.", n)]


def _remove_emptied(storage: Storage, removed: list[str], roots: list[str]) -> list[str]:
    """The folders the removal of the files `removed` left empty, removed: only the folders of
    those files and the folders above them, strictly below a folder of `roots` (never one of
    those, nor anything above), the deepest first, each only once a listing of it now finds it
    empty; never a folder no removed file was in (one empty before stays). Over MTP and on a USB
    drive alike (Storage.remove_empty_folder: never recursive; over MTP the folder is listed again
    first). Never in a hidden folder: none whose path has a name beginning with a dot (.System of
    a car navigator, which MTP does not show), the folder of the kind included. A folder that
    cannot be removed stays, with a line in the log: the files are removed all the same."""
    if not removed:
        return []
    tops = [r.strip("/").casefold() for r in roots if r.strip("/")]
    below: dict[str, str] = {}
    for path in removed:
        folder = posixpath.dirname(path.strip("/"))
        while folder and any(folder.casefold().startswith(top + "/") for top in tops):
            below.setdefault(folder.casefold(), folder)
            folder = posixpath.dirname(folder)
    hidden = [f for f in below.values() if _in_hidden_folder(f)]
    if hidden:
        log.info("music: %d folders left as they are: in a hidden folder", len(hidden))
    gone = []
    for folder in sorted((f for f in below.values() if not _in_hidden_folder(f)),
                         key=lambda f: (-f.count("/"), f.casefold())):
        try:
            if storage.listdir(folder):
                continue
            if storage.remove_empty_folder(folder):
                gone.append(folder)
        except DeviceLost as e:  # nor any other folder: the files are removed
            log.info("music: empty folders left on the device (%s)", type(e).__name__)
            break
        except DeviceError as e:
            log.info("music: an empty folder left on the device (%s)", type(e).__name__)
    log.info("music: %d empty folders removed", len(gone))
    return gone


def _in_hidden_folder(folder: str) -> bool:
    """Whether a name on the path `folder` begins with a dot: a folder hidden from the file
    manager and, on a device, from MTP (.System)."""
    return any(part.startswith(".") for part in folder.split("/"))
