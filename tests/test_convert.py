"""Music the device does not play, converted to MP3 before it is copied: what is converted and
what is not, the tags and the cover, damaged files, what is already on the device, and
`openexpress music add|playlist --convert`. Made-up sounds, made and converted by the real ffmpeg
of this computer: without one those tests are skipped. No device, account or network."""
import base64
import errno
import os
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from test_ciq_music import iq_device  # noqa: F401 - a fixture

from openexpress import convert, music, paths
from openexpress.cli import main
from openexpress.device.xmldevice import parse

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg on this computer")
CODECS = {"flac": ["flac"], "ogg": ["libvorbis"], "opus": ["libopus"], "m4a": ["aac"],
          "alac": ["alac"], "mp3": ["libmp3lame"]}


def ffmpeg(*args) -> None:
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *map(str, args)], check=True,
                   timeout=60)


@pytest.fixture(scope="session")
def sounds(tmp_path_factory):
    """A made-up sound of two seconds in each format, with tags."""
    if FFMPEG is None:
        pytest.skip("no ffmpeg on this computer")
    folder = tmp_path_factory.mktemp("sounds")
    for n, (kind, codec) in enumerate(CODECS.items(), 1):
        name = "lossless.m4a" if kind == "alac" else f"sound.{kind}"
        ffmpeg("-f", "lavfi", "-i", "anoisesrc=d=2:a=0.2:seed=7", "-c:a", *codec,
               "-metadata", f"title=Trial {n}", "-metadata", "artist=Someone",
               "-metadata", "album_artist=Somebody", "-metadata", "album=Tones",
               "-metadata", "genre=Test", "-metadata", f"track={n}", folder / name)
    return folder


@pytest.fixture
def lib(sounds, tmp_path):
    """A folder of music: a copy of each sound asked for, by its name in it."""
    folder = tmp_path / "music"

    def put(**names):
        for name, source in names.items():
            stem, _, extension = name.rpartition("_")
            target = folder / f"{stem}.{extension}"
            target.parent.mkdir(exist_ok=True)
            shutil.copy(sounds / source, target)
        return folder

    return put


def cut(path: Path, part: float = 0.3) -> None:
    path.write_bytes(path.read_bytes()[: int(path.stat().st_size * part)])


def files_on(st) -> dict[str, int]:
    return {str(p.relative_to(st.root)): p.stat().st_size
            for p in sorted((st.root / "Music").rglob("*")) if p.is_file()}


def converted(folder, dev, st):
    """The plan of copying `folder` with its tracks converted, and done."""
    found = music.scan([folder], dev)
    plan = music.plan_copy(found.converted, dev, st, found.converted.left_out)
    music.convert_tracks(plan, st)
    music.copy(plan, st)
    return plan


# --- what is converted -----------------------------------------------------------------------

@needs_ffmpeg
def test_each_format_the_device_does_not_play_is_converted_with_its_tags(iq_device, lib):
    import mutagen

    st, dev = iq_device
    folder = lib(a_flac="sound.flac", b_ogg="sound.ogg", c_opus="sound.opus",
                 d_m4a="lossless.m4a", e_mp3="sound.mp3")
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    plan = converted(folder, dev, st)
    assert plan.lost == [] and plan.skipped == []
    assert list(files_on(st)) == [f"Music/Somebody/Tones/{n}.mp3" for n in "abcde"]
    for name, title in zip("abcd", ("Trial 1", "Trial 2", "Trial 3", "Trial 5"), strict=True):
        made = mutagen.File(st.root / f"Music/Somebody/Tones/{name}.mp3")
        assert type(made).__name__ == "MP3" and 1.9 < made.info.length < 2.2, name
        assert {k: str(made.tags[k]) for k in ("TIT2", "TPE1", "TPE2", "TALB", "TCON")} == {
            "TIT2": title, "TPE1": "Someone", "TPE2": "Somebody", "TALB": "Tones",
            "TCON": "Test"}, name
    # The originals stay as they are, and nothing is left in the cache.
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    assert list(convert.folder().iterdir()) == []


@needs_ffmpeg
def test_without_the_conversion_the_track_is_left_out(iq_device, lib):
    st, dev = iq_device
    found = music.scan([lib(a_flac="sound.flac", e_mp3="sound.mp3")], dev)
    assert [t.local.name for t in found] == ["e.mp3"]
    assert found.left_out == [("a.flac", "format not supported by the device")]
    assert found.converted.left_out == []


@needs_ffmpeg
def test_a_format_the_device_plays_is_not_converted(iq_device, lib):
    st, _dev = iq_device
    xml = st.read("GARMIN/GarminDevice.xml").replace(
        b"<Path>Music/</Path><FileExtension>MP3</FileExtension></Location>\n"
        b"   <TransferDirection>InputToUnit</TransferDirection></File>",
        b"<Path>Music/</Path><FileExtension>MP3</FileExtension></Location>\n"
        b"   <TransferDirection>InputToUnit</TransferDirection></File>"
        b"<File><Location><Path>Music/</Path><FileExtension>FLAC</FileExtension></Location>"
        b"<TransferDirection>InputToUnit</TransferDirection></File>"
        b"<File><Location><Path>Music/</Path><FileExtension>M4A</FileExtension></Location>"
        b"<TransferDirection>InputToUnit</TransferDirection></File>")
    dev = parse(xml)
    assert music.supported_extensions(dev, "track") == {"mp3", "flac", "m4a"}
    found = music.scan([lib(a_flac="sound.flac", b_m4a="sound.m4a")], dev)
    assert len(found) == 2 and found.converted is None
    # ALAC in an .m4a: copied as it is, or converted when asked.
    found = music.scan([lib(c_m4a="lossless.m4a")], dev)
    assert [t.local.name for t in found] == ["a.flac", "b.m4a", "c.m4a"]
    assert [(t.local.name, t.format, t.plays) for t in found.converted] == [
        ("a.flac", "", True), ("b.m4a", "", True), ("c.m4a", "ALAC", True)]


def test_a_device_that_lists_no_mp3_gets_nothing_converted(iq_device, tmp_path, capsys):
    st, _dev = iq_device
    path = st.root / "GARMIN/GarminDevice.xml"
    path.write_text(path.read_text().replace("<FileExtension>MP3<", "<FileExtension>WAV<"))
    (tmp_path / "a.flac").write_bytes(b"fLaC")
    found = music.scan([tmp_path / "a.flac"], parse(st.read("GARMIN/GarminDevice.xml")))
    assert found.converted is None
    assert main(["--path", str(st.root), "music", "add", str(tmp_path / "a.flac"),
                 "--convert"]) == 1
    assert "This device does not play MP3 files." in capsys.readouterr().err


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["flac", "ogg", "m4a"])
def test_the_cover_goes_with_the_track(iq_device, lib, tmp_path, kind):
    import mutagen
    from mutagen.flac import Picture

    st, dev = iq_device
    cover = tmp_path / "cover.jpg"
    ffmpeg("-f", "lavfi", "-i", "color=red:s=64x64", "-frames:v", 1, cover)
    folder = lib(**{f"a_{kind}": "lossless.m4a" if kind == "m4a" else f"sound.{kind}"})
    f = mutagen.File(folder / f"a.{kind}")
    if kind == "m4a":
        from mutagen.mp4 import MP4Cover

        f["covr"] = [MP4Cover(cover.read_bytes(), MP4Cover.FORMAT_JPEG)]
    else:
        picture = Picture()
        picture.type, picture.mime, picture.data = 3, "image/jpeg", cover.read_bytes()
        if kind == "flac":
            f.add_picture(picture)
        else:
            f["metadata_block_picture"] = [base64.b64encode(picture.write()).decode()]
    f.save()
    converted(folder, dev, st)
    made = mutagen.File(st.root / "Music/Somebody/Tones/a.mp3")
    assert [t.data for t in made.tags.getall("APIC")] == [cover.read_bytes()]


@needs_ffmpeg
def test_a_cover_mp3_cannot_hold_is_left_out_not_the_track(iq_device, lib):
    import mutagen
    from mutagen.flac import Picture

    st, dev = iq_device
    folder = lib(a_flac="sound.flac")
    f = mutagen.File(folder / "a.flac")
    picture = Picture()
    picture.type, picture.mime, picture.data = 3, "image/jpeg", b"not a picture"
    f.add_picture(picture)
    f.save()
    assert converted(folder, dev, st).lost == []
    assert list(files_on(st)) == ["Music/Somebody/Tones/a.mp3"]


# --- damaged files, a full disk, an interruption ------------------------------------------------

@needs_ffmpeg
@pytest.mark.parametrize("damage", ["cut", "hole", "empty"])
def test_a_damaged_file_is_left_out_and_the_others_copied(iq_device, lib, damage):
    st, dev = iq_device
    folder = lib(a_flac="sound.flac", b_flac="sound.flac", c_mp3="sound.mp3")
    bad = folder / "b.flac"
    if damage == "cut":
        cut(bad)
    elif damage == "hole":
        data = bytearray(bad.read_bytes())
        middle = len(data) // 2
        data[middle:middle + 3000] = bytes(3000)
        bad.write_bytes(data)
    else:
        bad.write_bytes(b"")
    plan = converted(folder, dev, st)
    assert plan.lost == [("b.flac", "damaged file")]
    assert [Path(p).name for p in files_on(st)] == ["a.mp3", "c.mp3"]


@needs_ffmpeg
def test_a_file_gone_or_unreadable_is_named_with_the_reason(iq_device, lib):
    st, dev = iq_device
    folder = lib(a_flac="sound.flac", b_flac="sound.flac")
    found = music.scan([folder], dev)
    plan = music.plan_copy(found.converted, dev, st)
    (folder / "b.flac").unlink()
    music.convert_tracks(plan, st)
    assert plan.lost == [("b.flac", os.strerror(errno.ENOENT))]
    music.copy(plan, st)
    assert [Path(p).name for p in files_on(st)] == ["a.mp3"]


def fake_ffmpeg(monkeypatch, tmp_path, script: str) -> None:
    where = tmp_path / "bin"
    where.mkdir()
    program = where / "ffmpeg"
    program.write_text("#!/bin/sh\n" + script)
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{where}:{os.environ['PATH']}")


@pytest.fixture
def two(iq_device, tmp_path):
    """The plan of two files named as FLAC, for an ffmpeg that is not real."""
    st, dev = iq_device
    folder = tmp_path / "two"
    folder.mkdir()
    for name in ("a.flac", "b.flac"):
        (folder / name).write_bytes(b"fLaC" + bytes(50))
    found = music.scan([folder], dev)
    return st, music.plan_copy(found.converted, dev, st)


@pytest.mark.parametrize(("said", "told"), [
    ("[out#0/mp3] Error writing trailer: No space left on device",
     "There is not enough space on this computer to convert the music."),
    ("Unknown encoder 'libmp3lame'", "ffmpeg on this computer cannot create MP3 files."),
])
def test_what_stops_every_file_is_an_error_not_a_damaged_file(two, monkeypatch, tmp_path, said,
                                                              told):
    st, plan = two
    fake_ffmpeg(monkeypatch, tmp_path, f"echo \"{said}\" >&2\nexit 1\n")
    with pytest.raises(music.MusicError) as e:
        music.convert_tracks(plan, st)
    assert str(e.value) == told
    assert not (st.root / "Music").exists() and list(convert.folder().iterdir()) == []


def test_no_room_for_the_converted_files_is_said_before_the_first(two, monkeypatch, tmp_path):
    st, plan = two
    fake_ffmpeg(monkeypatch, tmp_path, f"touch {tmp_path}/started\n")
    monkeypatch.setattr(convert, "free_space", lambda: 1000)
    with pytest.raises(music.MusicError, match="not enough space on this computer"):
        music.convert_tracks(plan, st)
    assert not (tmp_path / "started").exists()


@pytest.mark.parametrize("free, refused", [(70_000, True), (80_000, False)])
def test_what_clearly_does_not_fit_on_the_device_is_refused_before_the_conversion(
        two, monkeypatch, tmp_path, free, refused):
    """The two tracks take about 96 kB as MP3; speech in mono takes a third of what is expected.
    50 kB stay free."""
    st, plan = two
    fake_ffmpeg(monkeypatch, tmp_path, f"touch {tmp_path}/started\nexit 1\n")
    monkeypatch.setattr(music, "SPACE_MARGIN", 50_000)
    monkeypatch.setattr(st, "free_space", lambda: free)
    plan.to_copy = [(replace(t, size=48_000), dest) for t, dest in plan.to_copy]
    assert plan.size == 96_000 and plan.about
    if refused:
        with pytest.raises(music.MusicError) as e:
            music.convert_tracks(plan, st)
        assert str(e.value).replace("\u00a0", " ") == (
            "Not enough space on the device: 96.0 kB needed, 70.0 kB free")
    else:
        music.convert_tracks(plan, st)
    assert (tmp_path / "started").exists() is not refused
    assert not refused or not convert.folder().exists()


def test_a_device_already_gone_is_said_before_the_conversion(two, monkeypatch, tmp_path):
    """Its free space is only "not known" then."""
    from openexpress.device.storage import DeviceDisconnected

    st, plan = two
    fake_ffmpeg(monkeypatch, tmp_path, f"touch {tmp_path}/started\nexit 1\n")

    def gone(_path):
        raise DeviceDisconnected

    monkeypatch.setattr(st, "free_space", lambda: None)
    monkeypatch.setattr(st, "listdir", gone)
    with pytest.raises(DeviceDisconnected):
        music.convert_tracks(plan, st)
    assert not (tmp_path / "started").exists() and not convert.folder().exists()


def test_an_interruption_stops_ffmpeg_and_leaves_nothing(two, monkeypatch, tmp_path):
    st, plan = two
    pids = tmp_path / "pids"
    fake_ffmpeg(monkeypatch, tmp_path, f"echo $$ >> {pids}\nexec sleep 60\n")

    def stop(_message):
        if pids.exists() and len(pids.read_text().split()) == 2:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        music.convert_tracks(plan, st, progress=stop)
    for pid in pids.read_text().split():
        assert not Path("/proc", pid).exists()
    assert not (st.root / "Music").exists() and list(convert.folder().iterdir()) == []


def test_files_left_by_a_run_that_was_killed_are_removed_by_a_later_one(two, monkeypatch,
                                                                       tmp_path):
    st, plan = two
    old, new = convert.folder() / "old", convert.folder() / "new"
    for folder in (old, new):
        folder.mkdir(parents=True)
        (folder / "1.mp3").write_bytes(b"left")
    os.utime(old, (1, 1))
    fake_ffmpeg(monkeypatch, tmp_path, "exit 1\n")
    music.convert_tracks(plan, st)
    assert not old.exists() and new.exists()  # one of another process under way stays


def test_the_progress_counts_the_tracks_never_names_them(two, monkeypatch, tmp_path):
    st, plan = two
    fake_ffmpeg(monkeypatch, tmp_path, "exit 1\n")
    seen = []
    music.convert_tracks(plan, st, progress=seen.append)
    assert {m.head for m in seen} == {"Converting music"}
    assert (seen[0].done, seen[0].total) == (0, 2) and seen[-1].last
    assert [m.done for m in seen] == sorted(m.done for m in seen)


# --- already on the device ----------------------------------------------------------------------

@needs_ffmpeg
def test_a_second_time_nothing_is_converted_nor_copied(iq_device, lib, monkeypatch):
    st, dev = iq_device
    folder = lib(a_flac="sound.flac", b_mp3="sound.mp3")
    converted(folder, dev, st)
    monkeypatch.setattr(convert, "to_mp3", None)  # nothing calls it
    found = music.scan([folder], dev)
    plan = music.plan_copy(found.converted, dev, st)
    assert plan.to_copy == [] and len(plan.already) == 2 and not plan.about
    music.convert_tracks(plan, st)
    # The source changed: converted again.
    os.utime(folder / "a.flac", (5, 5))
    plan = music.plan_copy(music.scan([folder], dev).converted, dev, st)
    assert [t.local.name for t, _d in plan.to_copy] == ["a.flac"] and plan.about


@needs_ffmpeg
def test_without_the_record_a_track_converted_to_the_same_size_is_not_copied(iq_device, lib,
                                                                            monkeypatch):
    st, dev = iq_device
    folder = lib(a_flac="sound.flac")
    converted(folder, dev, st)
    (paths.cache_dir() / convert.SIZES).unlink()
    plan = music.plan_copy(music.scan([folder], dev).converted, dev, st)
    assert len(plan.to_copy) == 1 and len(plan.replaced) == 1
    music.convert_tracks(plan, st)
    assert plan.to_copy == [] and plan.replaced == {} and len(plan.already) == 1
    assert music.copy(plan, st) == []


@needs_ffmpeg
def test_the_record_has_no_name_of_a_file(iq_device, lib):
    st, dev = iq_device
    converted(lib(secret_flac="sound.flac"), dev, st)
    kept = (paths.cache_dir() / convert.SIZES).read_text()
    assert "secret" not in kept and str(files_on(st)["Music/Somebody/Tones/secret.mp3"]) in kept


# --- the command line ---------------------------------------------------------------------------

@needs_ffmpeg
def test_music_add_convert(iq_device, lib, capsys):
    st, _dev = iq_device
    folder = lib(a_flac="sound.flac", b_mp3="sound.mp3", c_ogg="sound.ogg")
    base = ["--path", str(st.root), "music", "add", str(folder), "--playlist", "Mix"]
    assert main(base) == 0
    out = capsys.readouterr().out
    assert "2 tracks cannot be added:" in out
    assert "Add --convert to convert FLAC and OGG files to MP3." in out
    assert main([*base, "--convert"]) == 0
    out = capsys.readouterr().out
    assert "3 to copy (about " in out and "Tracks to convert to MP3: 2" in out
    assert "cannot be added" not in out and "Dry run" in out
    assert not (st.root / "Music").exists()  # nor anything converted
    assert not convert.folder().exists()
    assert main([*base, "--convert", "--apply"]) == 0
    out = capsys.readouterr().out
    assert "Converting music" in out and "Done." in out
    order = [f"Music/Somebody/Tones/{n}.mp3" for n in "abc"]
    assert (st.root / "Music/Mix.m3u8").read_text().split() == order
    # Again: nothing to convert, the playlist the same; with a new file, in the same order.
    (folder / "aa.mp3").write_bytes((folder / "b.mp3").read_bytes() + b"\0")
    assert main([*base, "--convert", "--apply"]) == 0
    out = capsys.readouterr().out
    assert "1 to copy" in out and "3 already on the device" in out and "to convert" not in out
    assert (st.root / "Music/Mix.m3u8").read_text().split() == [
        order[0], "Music/Somebody/Tones/aa.mp3", *order[1:]]


@needs_ffmpeg
def test_music_add_convert_with_a_damaged_file_copies_the_rest_and_ends_with_1(iq_device, lib,
                                                                              capsys):
    st, _dev = iq_device
    folder = lib(a_flac="sound.flac", b_flac="sound.flac")
    cut(folder / "a.flac")
    argv = ["--path", str(st.root), "music", "add", str(folder), "--convert", "--apply",
            "--playlist", "Mix"]
    assert main(argv) == 1
    out = capsys.readouterr().out
    assert "• a.flac (damaged file)" in out and "Done." not in out
    assert (st.root / "Music/Mix.m3u8").read_text() == "Music/Somebody/Tones/b.mp3\n"
    (folder / "b.flac").unlink()
    (st.root / "Music/Mix.m3u8").unlink()
    assert main(argv) == 1  # nothing left: no playlist of nothing
    assert not (st.root / "Music/Mix.m3u8").exists()


@needs_ffmpeg
def test_music_playlist_convert_keeps_the_order_and_the_repeats(iq_device, lib, capsys):
    st, _dev = iq_device
    folder = lib(a_flac="sound.flac", b_mp3="sound.mp3", c_opus="sound.opus", d_flac="sound.flac")
    cut(folder / "d.flac")
    m3u = folder / "Run.m3u"
    m3u.write_text("c.opus\nb.mp3\nd.flac\na.flac\nc.opus\n")
    argv = ["--path", str(st.root), "music", "playlist", str(m3u)]
    assert main(argv) == 0
    assert "Add --convert to convert Opus and FLAC files to MP3." in capsys.readouterr().out
    assert main([*argv, "--convert", "--apply"]) == 1
    assert "• d.flac (damaged file)" in capsys.readouterr().out
    assert (st.root / "Music/Run.m3u8").read_text().split() == [
        f"Music/Somebody/Tones/{n}.mp3" for n in "cbac"]
    assert m3u.read_text() == "c.opus\nb.mp3\nd.flac\na.flac\nc.opus\n"


def test_convert_without_ffmpeg_is_an_error_before_anything_is_copied(iq_device, tmp_path,
                                                                     monkeypatch, capsys):
    st, _dev = iq_device
    monkeypatch.setattr(convert, "program", lambda: None)
    (tmp_path / "a.flac").write_bytes(b"fLaC")
    (tmp_path / "b.mp3").write_bytes(b"ID3" + bytes(50))
    argv = ["--path", str(st.root), "music", "add", str(tmp_path / "a.flac"),
            str(tmp_path / "b.mp3"), "--convert", "--apply"]
    assert main(argv) == 1
    assert ("Converting to MP3 needs ffmpeg, which is not installed on this computer."
            in capsys.readouterr().err)
    assert not (st.root / "Music").exists()
    # Nothing to convert: no need of it.
    assert main(["--path", str(st.root), "music", "add", str(tmp_path / "b.mp3"), "--convert",
                 "--apply"]) == 0


@pytest.mark.parametrize(("formats", "text"), [
    (["FLAC"], "FLAC"), (["FLAC", "OGG"], "FLAC and OGG"),
    (["FLAC", "OGG", "Opus"], "FLAC, OGG and Opus")])
def test_the_formats_are_joined_as_words(formats, text):
    assert convert.joined(formats) == text


# --- the window ---------------------------------------------------------------------------------

@pytest.fixture
def window(iq_device, monkeypatch):
    """The Music page's tasks in a stand-in for the window: the questions as real dialogs
    (`win.asked`), the messages (`win.told`), the toasts and the tasks run at once."""
    from fakes import RunNow, device_session, turn_until, window_methods
    from fakes import window as stand_in
    from gi.repository import Adw, Gtk

    st, dev = iq_device
    asked = []
    host = Gtk.Window()
    host.present()
    present = Adw.AlertDialog.present

    def shown(dialog, _parent):
        asked.append(dialog)
        present(dialog, host)
        assert turn_until(dialog.get_mapped)

    monkeypatch.setattr(Adw.AlertDialog, "present", shown)
    win = stand_in(session=device_session(storage=st, device=dev), run_task=RunNow(), asked=asked,
                   told=[], toasts=[], load_section=lambda key, force=False: None,
                   progress=lambda message: None, _closed=False)
    win.error = lambda title, text, private=False: win.told.append((title, text, private))
    win.toast = win.toasts.append
    window_methods(win, ["add_music", "add_playlist", "_copy_summary", "_playlist_summary"])
    yield win
    for dialog in asked:
        dialog.force_close()
    host.destroy()


def words(dialog) -> tuple[str, str]:
    return dialog.get_heading(), dialog.get_body().replace("\u00a0", " ")


def switch_of(dialog):
    from fakes import descendants
    from gi.repository import Adw

    (row,) = [w for w in descendants(dialog.get_extra_child()) if isinstance(w, Adw.ActionRow)]
    return row


@needs_ffmpeg
@pytest.mark.needs_display
@pytest.mark.parametrize("on", [False, True])
def test_the_question_has_a_switch_off_until_it_is_turned_on(window, lib, on):
    st = window.session.storage
    folder = lib(a_flac="sound.flac", b_mp3="sound.mp3", c_ogg="sound.ogg")
    (folder / "d.wma").write_bytes(b"made up")
    window.add_music([folder], "track")
    (dialog,) = window.asked
    row = switch_of(dialog)
    left = "1 track cannot be added:\n• d.wma (format not supported by the device)"
    size = f"{(folder / 'b.mp3').stat().st_size / 1000:.1f} kB"
    off = ("Copy 1 File?", f"{size} will be copied to the device.\n\n{left}")
    assert words(dialog) == off and not row.get_active()
    assert row.get_title() == "Convert 2 Tracks to MP3"
    assert row.get_subtitle() == ("The device does not play FLAC and OGG files. Without "
                                  "converting, they will be skipped.")
    row.set_active(True)
    heading, body = words(dialog)
    assert heading == "Copy 3 Files?"
    assert body.startswith("About ") and body.endswith(f" will be copied to the device.\n\n{left}")
    row.set_active(on)
    if not on:
        assert words(dialog) == off
    dialog.emit("response", "ok")
    names = ["a.mp3", "b.mp3", "c.mp3"] if on else ["b.mp3"]
    assert [Path(p).name for p in files_on(st)] == names
    assert window.toasts == [f"Copied {len(names)} file{'s' if on else ''}"] and window.told == []
    assert ("Converting Music…" in window.run_task.titles) is on


@needs_ffmpeg
@pytest.mark.needs_display
def test_when_the_device_plays_none_the_question_is_whether_to_convert(window, lib):
    st = window.session.storage
    folder = lib(a_flac="sound.flac", b_flac="sound.flac")
    window.add_music([folder], "track")
    (dialog,) = window.asked
    body = "The device does not play FLAC files. The originals stay as they are."
    assert words(dialog) == ("Convert 2 Tracks to MP3?", body)
    assert dialog.get_extra_child() is None
    assert [dialog.get_response_label(r) for r in ("cancel", "ok")] == ["Cancel",
                                                                        "Convert and Copy"]
    dialog.emit("response", "cancel")
    assert not (st.root / "Music").exists()
    dialog.emit("response", "ok")
    assert [Path(p).name for p in files_on(st)] == ["a.mp3", "b.mp3"]
    # Again: all of it is on the device.
    window.toasts.clear()
    window.add_music([folder], "track")
    assert len(window.asked) == 1 and window.toasts == ["Nothing new to copy"]


@pytest.mark.needs_display
def test_without_ffmpeg_the_window_says_why(window, tmp_path, monkeypatch):
    from gi.repository import Gtk

    from openexpress.gui.window_tasks import descendants

    monkeypatch.setattr(convert, "program", lambda: None)
    (tmp_path / "a.flac").write_bytes(b"fLaC")
    window.add_music([tmp_path / "a.flac"], "track")
    needs = "Converting to MP3 needs ffmpeg, which is not installed on this computer."
    assert window.asked == [] and window.told == [
        ("No Tracks to Add", f"The device does not play FLAC files. {needs}", True)]
    (tmp_path / "b.mp3").write_bytes(b"ID3" + bytes(50))
    window.add_music([tmp_path / "a.flac", tmp_path / "b.mp3"], "track")
    row = switch_of(window.asked[0])
    assert row.get_subtitle().endswith(f"Without converting, they will be skipped. {needs}")
    (switch,) = [w for w in descendants(row) if isinstance(w, Gtk.Switch)]
    assert not switch.get_active() and not switch.get_sensitive() and row.get_sensitive()


@needs_ffmpeg
@pytest.mark.needs_display
def test_a_damaged_track_is_told_after_the_others_are_copied(window, lib):
    st = window.session.storage
    folder = lib(a_flac="sound.flac", b_flac="sound.flac")
    cut(folder / "b.flac")
    window.add_music([folder], "track")
    window.asked[0].emit("response", "ok")
    lines = "1 track cannot be added:\n• b.flac (damaged file)"
    assert window.told == [("Not All Music Copied", f"Copied 1 file.\n\n{lines}", True)]
    assert window.toasts == [] and [Path(p).name for p in files_on(st)] == ["a.mp3"]
    window.told.clear()
    window.add_music([folder / "b.flac"], "track")
    window.asked[1].emit("response", "ok")
    assert window.told == [("Music Not Copied", lines, True)]


@needs_ffmpeg
@pytest.mark.needs_display
def test_a_playlist_is_added_with_its_tracks_converted(window, lib):
    st = window.session.storage
    folder = lib(a_flac="sound.flac", b_mp3="sound.mp3")
    m3u = folder / "Run.m3u"
    m3u.write_text("a.flac\nb.mp3\n")
    window.add_playlist(m3u)
    dialog = window.asked[0]
    assert dialog.get_heading() == "Add the Playlist “Run”?"
    assert dialog.get_body().startswith("1 track\n1 file to copy (")
    assert "cannot be added" not in dialog.get_body()  # the switch says it
    switch_of(dialog).set_active(True)
    assert dialog.get_body().startswith("2 tracks\n2 files to copy (about ")
    dialog.emit("response", "ok")
    assert (st.root / "Music/Run.m3u8").read_text().split() == [
        "Music/Somebody/Tones/a.mp3", "Music/Somebody/Tones/b.mp3"]
    assert window.toasts == ["Added the playlist Run"]
    # Of tracks none of which the device plays: the question is about converting, and says that
    # the playlist on the device is replaced.
    m3u.write_text("c.flac\n")
    shutil.copy(folder / "a.flac", folder / "c.flac")
    window.add_playlist(m3u)
    heading, body = words(window.asked[1])
    assert heading == "Convert 1 Track to MP3?"
    assert body.startswith("The device does not play FLAC files. The originals stay as they are.")
    assert "A playlist with this name is already on the device and will be replaced." in body
    cut(folder / "c.flac")
    window.asked[1].emit("response", "ok")
    assert window.told == [("Playlist Not Added",
                            "1 track cannot be added:\n• c.flac (damaged file)", True)]
    assert len((st.root / "Music/Run.m3u8").read_text().split()) == 2  # as it was


@pytest.mark.needs_display
def test_alac_the_device_may_play_is_copied_unless_the_switch_is_on(monkeypatch):
    from openexpress.gui.music_page import convert_row

    monkeypatch.setattr(convert, "program", lambda: "/made/up/ffmpeg")
    alac = music.Track(Path("/x.m4a"), "", "", False, "track", 10, format="ALAC", about=True)
    maybe = "The device may not play ALAC files; without converting they are copied as they are."
    assert convert_row([alac], None).get_row_at_index(0).get_subtitle() == maybe


@pytest.mark.needs_display
def test_a_window_closed_while_it_converts_stops_it(window, two, monkeypatch, tmp_path):
    from openexpress.errors import WindowClosed
    from openexpress.gui.music_page import convert_first

    st, plan = two
    fake_ffmpeg(monkeypatch, tmp_path, "exec sleep 60\n")
    window._closed = True
    called = []
    window.run_task = lambda title, work, *a, **kw: called.append((work, kw))
    convert_first(window, st, plan, None)
    ((work, options),) = called
    assert work.lets_the_window_close and options["device"] is False
    with pytest.raises(WindowClosed):
        work()
    assert list(convert.folder().iterdir()) == []


# --- what is said and what is left, at the edges -------------------------------------------------

@pytest.fixture
def plays_m4a(iq_device):
    """The made-up device lists M4A beside MP3."""
    st, _dev = iq_device
    path = st.root / "GARMIN/GarminDevice.xml"
    m4a = ("<File><Location><Path>Music/</Path><FileExtension>M4A</FileExtension></Location>"
           "<TransferDirection>InputToUnit</TransferDirection></File>")
    path.write_text(path.read_text().replace("<Name>MEDIA_TRACK</Name>",
                                             f"<Name>MEDIA_TRACK</Name>{m4a}"))
    dev = parse(st.read("GARMIN/GarminDevice.xml"))
    assert music.supported_extensions(dev, "track") == {"mp3", "m4a"}
    return dev


@needs_ffmpeg
@pytest.mark.needs_display
def test_alac_on_the_device_as_it_is_is_not_asked_about_again(window, plays_m4a, lib):
    window.session.device = plays_m4a
    folder = lib(a_m4a="lossless.m4a")
    window.add_music([folder], "track")
    assert switch_of(window.asked[0]).get_title() == "Convert 1 Track to MP3"
    window.asked[0].emit("response", "ok")
    window.toasts.clear()
    window.add_music([folder], "track")
    assert len(window.asked) == 1 and window.toasts == ["Nothing new to copy"]
    lib(b_flac="sound.flac")  # beside it one the device does not play
    window.add_music([folder], "track")
    assert words(window.asked[1]) == (
        "Convert 1 Track to MP3?",
        "The device does not play FLAC files. The originals stay as they are.")


@needs_ffmpeg
@pytest.mark.needs_display
def test_without_ffmpeg_nothing_is_said_to_be_copied_or_replaced(window, lib, monkeypatch):
    st = window.session.storage
    folder = lib(a_flac="sound.flac")
    (folder / "Run.m3u").write_text("a.flac\ngone.mp3\n")
    for name in ("Run.m3u8", "Somebody/Tones/a.mp3"):
        (st.root / "Music" / name).parent.mkdir(parents=True, exist_ok=True)
        (st.root / "Music" / name).write_text("before")
    monkeypatch.setattr(convert, "program", lambda: None)
    why = ("The device does not play FLAC files. Converting to MP3 needs ffmpeg, which is "
           "not installed on this computer.")
    window.add_music([folder / "a.flac"], "track")
    window.add_playlist(folder / "Run.m3u")
    assert [text for _title, text, _private in window.told] == [
        why, f"{why}\n\n1 track cannot be added:\n• gone.mp3 (file not found)"]


@needs_ffmpeg
def test_a_file_that_goes_while_the_others_are_converted_stops_none(iq_device, lib):
    st, dev = iq_device
    folder = lib(a_flac="sound.flac", b_flac="sound.flac")
    plan = music.plan_copy(music.scan([folder], dev).converted, dev, st)

    def gone(step):
        if step.last:
            (folder / "a.flac").unlink()

    music.convert_tracks(plan, st, progress=gone)
    assert plan.lost == [] and len(music.copy(plan, st)) == 2


@needs_ffmpeg
def test_nothing_stays_in_the_cache_when_nothing_is_copied(iq_device, lib):
    st, dev = iq_device
    folder = lib(a_flac="sound.flac", b_flac="sound.flac")
    converted(folder, dev, st)
    (paths.cache_dir() / convert.SIZES).unlink()
    plan = music.plan_copy(music.scan([folder], dev).converted, dev, st)
    music.convert_tracks(plan, st)  # the same as on the device
    assert plan.to_copy == [] and list(convert.folder().iterdir()) == []
    for name in ("a.flac", "b.flac"):
        cut(folder / name)
    plan = music.plan_copy(music.scan([folder], dev).converted, dev, st)
    music.convert_tracks(plan, st)  # each damaged
    assert len(plan.lost) == 2 and list(convert.folder().iterdir()) == []


@needs_ffmpeg
@pytest.mark.parametrize("tail", [b"TAG" + b"Old tag".ljust(125, b"\0"), bytes(4096)],
                         ids=["ID3v1", "zeros"])
def test_a_flac_with_something_after_its_sound_is_not_damaged(iq_device, lib, tail):
    st, dev = iq_device
    folder = lib(a_flac="sound.flac")
    with open(folder / "a.flac", "ab") as f:
        f.write(tail)
    assert converted(folder, dev, st).lost == []
    assert [Path(p).name for p in files_on(st)] == ["a.mp3"]


def test_an_ffmpeg_that_is_killed_is_not_a_damaged_file(two, monkeypatch, tmp_path):
    st, plan = two
    fake_ffmpeg(monkeypatch, tmp_path, "kill -9 $$\n")
    music.convert_tracks(plan, st)
    assert plan.lost == [(n, "ffmpeg stopped unexpectedly") for n in ("a.flac", "b.flac")]


def test_a_quota_is_no_room(two, monkeypatch, tmp_path):
    st, plan = two
    fake_ffmpeg(monkeypatch, tmp_path, "echo 'Error writing: Disk quota exceeded' >&2\nexit 1\n")
    with pytest.raises(music.MusicError, match="not enough space on this computer"):
        music.convert_tracks(plan, st)


@needs_ffmpeg
def test_a_converted_track_never_takes_the_place_of_one_named_the_same(iq_device, lib):
    st, dev = iq_device
    folder = lib(x_flac="sound.flac", x_mp3="sound.mp3")
    music.copy(music.plan_copy(music.scan([folder], dev), dev, st), st)
    before = files_on(st)
    plan = converted(folder, dev, st)
    base = "Music/Somebody/Tones"
    assert before == {f"{base}/x.mp3": (folder / "x.mp3").stat().st_size}
    assert set(files_on(st)) == {f"{base}/x.mp3", f"{base}/x (2).mp3"}
    assert files_on(st)[f"{base}/x.mp3"] == before[f"{base}/x.mp3"]
    assert plan.dests == [f"{base}/x (2).mp3", f"{base}/x.mp3"]  # in the order of the files


@needs_ffmpeg
def test_the_cache_is_not_cleared_while_converted_music_is_copied(iq_device, lib):
    from openexpress import cache

    st, dev = iq_device
    plan = music.plan_copy(music.scan([lib(a_flac="sound.flac")], dev).converted, dev, st)
    music.convert_tracks(plan, st)
    refused = []

    def clear(_step):
        try:
            cache.clear()
        except cache.CacheBusy as e:
            refused.append(e)

    music.copy(plan, st, progress=clear)
    assert refused and [Path(p).name for p in files_on(st)] == ["a.mp3"]


@needs_ffmpeg
def test_a_playlist_with_a_track_to_convert_lists_each_folder_once(iq_device, lib, monkeypatch):
    st, dev = iq_device
    folder = lib(a_flac="sound.flac", b_mp3="sound.mp3", c_mp3="sound.mp3")
    (folder / "Run.m3u").write_text("a.flac\nb.mp3\nc.mp3\n")
    music.copy(music.plan_copy(music.scan([folder / "b.mp3"], dev), dev, st), st)
    listed, real = [], st._list

    def counted(path):
        listed.append(path)
        return real(path)

    monkeypatch.setattr(st, "_list", counted)
    assert music.plan_playlist(folder / "Run.m3u", dev, st).converted is not None
    assert listed.count("Music/Somebody/Tones") == 1


@needs_ffmpeg
@pytest.mark.needs_display
def test_a_device_unplugged_while_the_question_waits_is_no_bug(window, lib):
    st = window.session.storage
    window.add_music([lib(a_flac="sound.flac")], "track")
    window.session = None
    window.asked[0].emit("response", "ok")
    assert window.told == [] and window.toasts == ["Copied 1 file"]
    assert [Path(p).name for p in files_on(st)] == ["a.mp3"]


@needs_ffmpeg
@pytest.mark.needs_display
def test_a_device_unplugged_while_the_question_of_a_playlist_waits_is_no_bug(window, lib):
    st = window.session.storage
    folder = lib(a_flac="sound.flac")
    (folder / "Run.m3u").write_text("a.flac\n")
    window.add_playlist(folder / "Run.m3u")
    window.session = None
    window.asked[0].emit("response", "ok")
    assert window.told == [] and window.toasts == ["Added the playlist Run"]
    assert sorted(Path(p).name for p in files_on(st)) == ["Run.m3u8", "a.mp3"]


@needs_ffmpeg
def test_tracks_that_may_be_on_the_device_already_are_not_refused_for_want_of_space(
        iq_device, lib, monkeypatch):
    st, dev = iq_device
    folder = lib(a_flac="sound.flac")
    converted(folder, dev, st)
    (paths.cache_dir() / convert.SIZES).unlink()
    plan = music.plan_copy(music.scan([folder], dev).converted, dev, st)
    monkeypatch.setattr(st, "free_space", lambda: 1000)
    music.convert_tracks(plan, st)
    assert plan.to_copy == [] and len(plan.already) == 1


@needs_ffmpeg
@pytest.mark.parametrize("second_sound", ["lossless.m4a", "sound.m4a"])
def test_alac_on_the_device_under_another_name_stays_too(plays_m4a, iq_device, lib, sounds,
                                                         second_sound):
    """Two discs with a track of the same name: the second (ALAC, or AAC, which is never
    converted) was copied as "x (2).m4a"."""
    import mutagen

    st, _dev = iq_device
    folder = lib(x_m4a="lossless.m4a")
    (folder / "y disc 2").mkdir()  # after x.m4a
    second = mutagen.File(shutil.copy(sounds / second_sound, folder / "y disc 2/x.m4a"), easy=True)
    second["comment"] = "the second disc " * 500  # of another size
    second.save()
    music.copy(music.plan_copy(music.scan([folder], plays_m4a), plays_m4a, st), st)
    assert sorted(Path(p).name for p in files_on(st)) == ["x (2).m4a", "x.m4a"]
    plan = music.plan_copy(music.scan([folder], plays_m4a).converted, plays_m4a, st)
    assert plan.to_copy == [] and len(plan.already) == 2
    # The first one removed, to have it converted: the second still stays as it is.
    first = next(p for p in files_on(st) if p.endswith("/x.m4a"))
    st.delete(first)
    plan = music.plan_copy(music.scan([folder], plays_m4a).converted, plays_m4a, st)
    assert [dest for _t, dest in plan.to_copy] == [first.replace(".m4a", ".mp3")]
    assert [dest for _t, dest in plan.already] == [first.replace("x.m4a", "x (2).m4a")]
