"""One reading of the device (Storage.one_reading): what changes on the device while it runs is
seen in the rest of it, and nothing is kept from one reading to the next. Made-up files in a
folder that stands for a device."""
import threading

import pytest

from openexpress.device.storage import DeviceError, LocalStorage


@pytest.fixture
def storage(tmp_path):
    (tmp_path / "Garmin" / "Text").mkdir(parents=True)
    (tmp_path / "Garmin" / "Text" / "old.ln4").write_bytes(b"made-up text")
    return LocalStorage(tmp_path)


def names(storage, folder) -> list[str]:
    return sorted(e.name for e in storage.listdir(folder))


def test_a_file_written_in_a_reading_is_seen_in_the_rest_of_it(storage):
    with storage.one_reading():
        names(storage, "Garmin/Text")
        storage.write("Garmin/Text/new.ln4", b"made-up text")
        assert names(storage, "Garmin/Text") == ["new.ln4", "old.ln4"]


def test_a_file_another_thread_removes_during_a_reading_is_gone_in_the_rest_of_it(storage):
    with storage.one_reading():
        names(storage, "Garmin/Text")
        worker = threading.Thread(target=storage.delete, args=("Garmin/Text/old.ln4",))
        worker.start()
        worker.join()
        assert names(storage, "Garmin/Text") == []


def test_a_folder_another_thread_makes_during_a_reading_is_seen_in_the_rest_of_it(storage):
    with storage.one_reading():
        names(storage, "Garmin")
        worker = threading.Thread(target=storage.make_dir, args=("Garmin/Prompts",))
        worker.start()
        worker.join()
        assert names(storage, "Garmin") == ["Prompts", "Text"]


def test_the_next_reading_sees_a_file_the_device_got_after_the_one_before(storage):
    with storage.one_reading():
        names(storage, "Garmin/Text")
    (storage.root / "Garmin" / "Text" / "new.ln4").write_bytes(b"written by another program")
    with storage.one_reading():
        assert names(storage, "Garmin/Text") == ["new.ln4", "old.ln4"]


def test_a_folder_that_could_not_be_listed_in_a_reading_is_asked_again(tmp_path):
    (tmp_path / "Garmin").mkdir()

    class OnceRefused(LocalStorage):
        refused = False

        def _list(self, real_path):
            if real_path == "Garmin" and not self.refused:
                self.refused = True
                raise DeviceError("made-up refusal")
            return super()._list(real_path)

    storage = OnceRefused(tmp_path)
    with storage.one_reading():
        with pytest.raises(DeviceError):
            storage.list_at("Garmin")
        assert storage.list_at("Garmin") == []


def test_what_a_session_of_our_own_wrote_during_a_reading_is_seen_in_the_rest_of_it(
        storage, monkeypatch):
    from gio_fake import mounted_by_gvfs
    from ptp_fake import FakeDevice

    # What the check after the mount looks for.
    (storage.root / "Garmin" / "GarminDevice.xml").write_text("<Device/>")
    mounted_by_gvfs(monkeypatch, storage, FakeDevice())
    with storage.one_reading():
        names(storage, "Garmin/Text")
        with storage.exclusive_ptp():
            (storage.root / "Garmin" / "Text" / "hidden.ln4").write_bytes(b"made-up text")
        assert names(storage, "Garmin/Text") == ["hidden.ln4", "old.ln4"]
