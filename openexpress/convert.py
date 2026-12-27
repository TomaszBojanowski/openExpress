"""Tracks converted to MP3 with ffmpeg: which formats, how large they will be, and the conversion
into a temporary folder of the cache, before anything is copied to the device. The files of the
user are only read. The temporary files carry no name of theirs."""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from openexpress import applog, maps, paths
from openexpress.errors import UserFacingError
from openexpress.i18n import _
from openexpress.progress import Step, say_to

log = logging.getLogger(__name__)

FORMATS = {"flac": "FLAC", "ogg": "OGG", "oga": "OGG", "opus": "Opus"}  # by the extension
FOLDER = "converted-music"  # in the cache
LEFT_AFTER_S = 24 * 3600.0  # a folder made this long ago is one a killed run left
AT_ONCE = 4
ROOM = 100_000_000  # bytes this computer keeps free beyond the files
BYTES_A_SECOND = 24_000  # of an MP3 of QUALITY, about: for the size told before
QUALITY = ["-c:a", "libmp3lame", "-q:a", "2"]
# The sizes of the files made (paths.cache_dir()), so that one on the device is known without
# converting again.
SIZES = "converted-music.json"
SIZES_AT_MOST = 20_000


class ConvertError(UserFacingError):
    """No track can be converted; the message says why."""


def program() -> str | None:
    """The ffmpeg of this computer; None without one."""
    return shutil.which("ffmpeg")


def no_program_text() -> str:
    # TRANSLATORS: after "The device does not play FLAC files."; ffmpeg: the name of a program
    return _("Converting them to MP3 needs the program ffmpeg, which is not on this computer.")


def format_of(extension: str, info) -> str:
    """The format of a file that can be converted, as people write it; "" for any other.
    `info`: what mutagen read of its sound (None: not read)."""
    if extension == "m4a" and getattr(info, "codec", None) == "alac":
        return "ALAC"
    return FORMATS.get(extension, "")


def joined(formats: list[str]) -> str:
    """The formats as words: "FLAC, OGG and Opus"."""
    if len(formats) < 2:
        return "".join(formats)
    # TRANSLATORS: joins names of file formats: {formats} is "FLAC" or "FLAC, OGG", {last} is
    # "Opus"
    return _("{formats} and {last}").format(formats=", ".join(formats[:-1]), last=formats[-1])


def folder() -> Path:
    return paths.cache_dir() / FOLDER


def new_folder() -> Path:
    """A folder of its own for the files of one conversion; those a killed run left are
    removed."""
    paths.make_private_dir(folder())
    for left in folder().iterdir():
        if time.time() - left.stat().st_mtime > LEFT_AFTER_S:
            shutil.rmtree(left, ignore_errors=True)
    return Path(tempfile.mkdtemp(dir=folder()))


def _key(source: Path) -> str:
    st = source.stat()
    return hashlib.sha256(
        f"{source.absolute()}|{st.st_size}|{st.st_mtime_ns}".encode(errors="surrogateescape")
    ).hexdigest()[:32]


def known_sizes() -> dict[str, int]:
    return paths.read_json_object(paths.cache_dir() / SIZES) or {}


def size_of(source: Path, info, known: dict[str, int]) -> tuple[int, bool]:
    """(the size of `source` as MP3, whether that is only about): the size it had when it was
    converted before (`known`: known_sizes), else by its length."""
    size = known.get(_key(source))
    if size is not None:
        return size, False
    length = getattr(info, "length", None)
    return (round(length * BYTES_A_SECOND) if length else source.stat().st_size), True


def _remember(made: dict[str, int]) -> None:
    known = known_sizes()
    known.update(made)
    try:
        paths.write_private(paths.cache_dir() / SIZES,
                            json.dumps(dict(list(known.items())[-SIZES_AT_MOST:])))
    except OSError as e:
        log.info("convert: the sizes of the files not kept (%s)", type(e).__name__)


def _command(source: Path, target: Path, cover: bool) -> list[str]:
    return [program() or "ffmpeg", "-nostdin", "-v", "error", "-y",
            # Without these a file cut short ends as a short track and no error.
            "-xerror", "-err_detect", "explode",
            "-i", f"file:{source}", "-map", "0:a:0",
            *(["-map", "0:v?", "-c:v", "copy"] if cover else []),
            # OGG and Opus have their tags with the sound, not with the file.
            "-map_metadata", "0", "-map_metadata", "0:s:a:0",
            *QUALITY, "-id3v2_version", "3", str(target)]


def _whole(source: Path, target: Path) -> bool:
    """Whether the MP3 has all the sound of its source: ffmpeg also fails at what some programs
    write after the sound (an old tag, zeros)."""
    try:
        import mutagen

        return mutagen.File(target).info.length >= mutagen.File(source).info.length > 0
    except Exception:  # noqa: BLE001 - no mutagen, or a file it cannot read: not known to be whole
        return False


class _Job:
    """One file on its way: ffmpeg with the cover, and once more without it when that fails (a
    picture an MP3 cannot hold is no reason to leave the track out)."""

    def __init__(self, source: Path, target: Path):
        self.source, self.target, self.cover = source, target, True
        self.why: str | None = None
        self._start()

    def _start(self) -> None:
        self.said = tempfile.TemporaryFile()  # noqa: SIM115 - closed in over() and stop()
        self.proc = subprocess.Popen(_command(self.source, self.target, self.cover),
                                     stdout=subprocess.DEVNULL, stderr=self.said,
                                     env={**os.environ, "LC_ALL": "C"})

    def over(self) -> bool:
        """Whether it ended; then `why` says what went wrong, or None."""
        if self.proc.poll() is None:
            return False
        self.said.seek(0)
        said = self.said.read().decode(errors="replace")
        self.said.close()
        if self.proc.returncode == 0:
            return True
        if "No space left on device" in said or "Disk quota exceeded" in said:
            raise ConvertError(no_room_text())
        if "Unknown encoder" in said:
            raise ConvertError(_("The ffmpeg on this computer cannot make MP3 files."))
        if self.proc.returncode < 0:
            # TRANSLATORS: in brackets after a track that could not be converted to MP3: the
            # program ffmpeg was ended by the system, e.g. for lack of memory
            self.why = _("ffmpeg stopped unexpectedly")
            return True
        if _whole(self.source, self.target):
            return True
        if self.cover:
            self.cover = False
            self._start()
            return False
        self.why = _("damaged file")
        return True

    def stop(self) -> None:
        self.proc.kill()
        self.proc.wait()
        self.said.close()


def no_room_text() -> str:
    return _("There is not enough space on this computer to convert the music.")


def free_space() -> int:
    return maps.free_on_computer()


def to_mp3(files: list[tuple[Path, Path]], about: int,
           progress: Callable[[str], None] | None = None) -> list[str | None]:
    """Converts each (source, target) of `files`, AT_ONCE at a time; for each why it could not be,
    or None. `about`: the bytes they will take. ConvertError when none can be; however it ends,
    no ffmpeg stays behind."""
    if about + ROOM > free_space():
        raise ConvertError(no_room_text())
    say = say_to(progress)
    # TRANSLATORS: a step before music is copied: tracks converted to MP3 ("… · 3 of 5")
    head = _("Converting music")
    why: dict[Path, str | None] = {}
    keys: dict[Path, str] = {}  # of the sources as they were when they were read
    waiting = iter(files)
    running: list[_Job] = []
    try:
        while len(why) < len(files):
            for source, target in itertools.islice(waiting, AT_ONCE - len(running)):
                try:
                    source.open("rb").close()
                    keys[target] = _key(source)
                except OSError as e:
                    why[target] = applog.system_words(e) or type(e).__name__
                else:
                    running.append(_Job(source, target))
            say(Step(head, len(why), len(files)))
            time.sleep(0.05)
            for job in [j for j in running if j.over()]:
                running.remove(job)
                why[job.target] = job.why
    finally:
        for job in running:
            job.stop()
    say(Step(head, len(files), len(files)))
    _remember({keys[target]: target.stat().st_size for _source, target in files
               if not why[target]})
    log.info("convert: %d of %d tracks converted to MP3",
             sum(not w for w in why.values()), len(files))
    return [why[target] for _source, target in files]
