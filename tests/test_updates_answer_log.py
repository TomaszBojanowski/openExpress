"""What the log says of the update server's answer: how many of its items are offers,
reinstalls and -META entries, how many have no file name, and the version of each the device's
GarminDevice.xml lists beside the one offered. A made-up watch and a made-up answer."""

import logging

import pytest
from fakes import offered_update, xml_with

from openexpress import updates
from openexpress.connect import lower_keys
from openexpress.device.storage import LocalStorage


def _component(part: str, major: int, minor: int, filename: str) -> str:
    return f"""  <UpdateFile><PartNumber>{part}</PartNumber><Version><Major>{major}</Major>
   <Minor>{minor}</Minor></Version><Path>Garmin/RemoteSW</Path><FileName>{filename}</FileName>
  </UpdateFile>
"""


COMPONENTS = (_component("006-D0201-00", 1, 22, "a.bin")
              + _component("006-D0203-00", 2, 0, "c.bin")
              + _component("006-D0204-00", 3, 10, "d.bin")
              + _component("006-D0205-00", 1, 5, "e.bin"))


def _item(part: str, filename: str, version: str, reinstall: bool = False,
          folder: str = "Garmin\\RemoteSW"):
    item = offered_update(part, "Made-up " + filename, folder, filename, b"made up",
                          version=version)
    item["installation"]["isReinstall"] = reinstall
    return item


def server_answer():
    return {"updates": [
        _item("006-D0201-00", "a.bin", "1.24"),  # listed lower
        _item("006-D0202-00", "b.bin", "2.00"),  # not listed
        _item("006-D0203-00", "c.bin", "2.00", reinstall=True),  # listed the same
        _item("006-D0204-00", "d.bin", "3.00", reinstall=True),  # listed higher
        _item("006-D0205-00", "e.bin", "1.10", reinstall=True),  # listed lower
        _item("006-D0206-00", "f.bin", "4.00", reinstall=True),  # not listed
        _item("006-D0201-00-META", "006-D0201-00.json", "1.24", folder="Garmin\\UpdateMetadata"),
        _item("006-D0207-00", "", "1.00"),  # no file name
    ]}


@pytest.fixture
def said(device_root, caplog):
    """The lines about the answer after each check asked for."""
    from openexpress import service

    xml_with(device_root, COMPONENTS)
    storage = LocalStorage(device_root)
    device = service.read_device(storage, found_now=False)

    def check(answer=None):
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="openexpress.updates"):
            updates.offered(storage, lower_keys(answer or server_answer()), device,
                            forget_installed=False)
        return [r.getMessage() for r in caplog.records
                if r.getMessage().startswith(("updates: the answer", "updates: the offers",
                                              "updates: the reinstalls"))]

    return check


def test_the_kinds_of_the_answer_s_items_are_counted(said):
    assert said()[0] == ("updates: the answer has 8 items: 2 offers, 4 reinstalls, 1 -META "
                         "entries, 1 without a file name")


def test_each_offer_is_said_with_the_version_the_device_lists(said):
    assert said()[1] == ("updates: the offers and the version the device lists: 006-D0201-00 "
                         "1.24 (listed 1.22), 006-D0202-00 2.00 (not listed)")


def test_the_reinstalls_are_counted_against_the_versions_the_device_lists(said):
    assert said()[2] == ("updates: the reinstalls against the version the device lists: 1 the "
                         "same, 1 offered higher, 1 offered lower, 1 not listed")


def test_an_answer_without_offers_and_reinstalls_is_one_line(said):
    assert said({"updates": []}) == [
        ("updates: the answer has 0 items: 0 offers, 0 reinstalls, 0 -META entries, 0 without "
         "a file name")]


def test_the_answer_is_said_once_a_connection_while_it_stays_the_same(said):
    assert len(said()) == 3 and said() == []


def test_many_offers_are_named_up_to_a_limit(said):
    many = {"updates": [_item(f"006-D03{n:02d}-00", f"m{n}.bin", "1.00") for n in range(25)]}
    (_answer, offers) = said(many)
    assert offers.endswith("006-D0319-00 1.00 (not listed), … and 5 more")
