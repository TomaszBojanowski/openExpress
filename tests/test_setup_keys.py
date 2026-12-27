"""openexpress setup with a key and a secret."""

import pytest

from openexpress.cli import main


@pytest.mark.parametrize("argv", [["setup", "--key", "abc"], ["setup", "--secret", "xyz"]])
def test_setup_key_requires_secret(xdg, capsys, argv):
    with pytest.raises(SystemExit) as e:
        main(argv)
    assert e.value.code == 2
    assert "--key and --secret" in capsys.readouterr().err


def test_setup_does_not_show_any_of_the_key(xdg, capsys):
    """The consumer key comes from the user's own installer: not even its start is printed."""
    assert main(["setup", "--key", "deadbeef-made-up-key", "--secret", "made-up-secret"]) == 0
    said = capsys.readouterr()
    assert "Saved the application key in " in said.out
    assert "deadbeef" not in said.out + said.err and "secret" not in said.out + said.err


def dll(folder, *texts):
    path = folder / "Utilities.dll"
    path.write_bytes(b"\x01" + b"".join(t.encode("utf-16-le") + b"\x00\x00" for t in texts))
    return path


KEY = ["--key", "made-up-key", "--secret", "made-up-secret"]


def test_a_library_without_the_signing_data_is_never_said_to_have_given_them(xdg, tmp_path,
                                                                             capsys):
    path = dll(tmp_path, "nothing of the kind")
    assert main(["setup", *KEY, "--utilities-dll", str(path)]) == 1
    said = capsys.readouterr()
    assert "Saved download URL signing data" not in said.out and "Utilities.dll" in said.err


def test_a_library_asked_for_and_not_there_is_an_error(xdg, tmp_path, capsys):
    assert main(["setup", *KEY, "--utilities-dll", str(tmp_path / "Utilities.dll")]) == 1
    assert "map downloads will not work" in capsys.readouterr().err


def test_the_signing_data_without_an_application_key_say_what_comes_first(xdg, tmp_path, capsys):
    path = dll(tmp_path, "AbC123xyz", "{0}_{1}", "garmindlm")
    assert main(["setup", "--utilities-dll", str(path)]) == 1
    assert "openExpress is not set up yet" in capsys.readouterr().err


def test_a_file_that_gave_the_key_alone_is_not_said_to_have_given_the_signing_data(
        xdg, tmp_path, monkeypatch, capsys):
    from openexpress import installer
    from openexpress.settings import Consumer

    monkeypatch.setattr(installer, "consumer_from_installer",
                        lambda path: Consumer("made-up", "made-up"))
    assert main(["setup", "--from-installer", str(tmp_path / "Networking.dll")]) == 0
    out = capsys.readouterr().out
    assert "without the download signing data: map downloads will not work" in out
    assert "download signing data from" not in out
