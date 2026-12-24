"""Garmin's safety cameras as the user comes to them: `openexpress safety-cameras` on a made-up
navigator in a folder, with a made-up server of Garmin's (CameraServer). Every name, part number,
size and address is made up."""

import pytest
from fakes import DEVICE_UNIT, RecordingSession, on_the_device, response, xml_with

from openexpress.cli import main

CAMERAS = """  <DataType><Name>Safety_Cameras_PROM_Provider_1</Name>
   <File><Location><Path>POI</Path><FileExtension>gpi</FileExtension></Location>
    <TransferDirection>InputToUnit</TransferDirection></File>
  </DataType>
"""
SUBSCRIPTION = "010-D9000-00"
ADDRESS = "https://example.org/cameras/{part}?token=made-up-token"
LICENSE = "https://example.org/license"


def region(number: int, data: bytes, reinstall: bool = False,
           datatype: str = "Safety_Cameras_PROM_Provider_1") -> dict:
    """A region as Garmin's list of updates gives it; its file holds `data`."""
    part = f"006-D9{number:03}-00"
    return {"$id": str(number + 2), "ContentPartNumber": part, "DeviceNodes": [datatype],
            "SizeInBytes": len(data), "TokenizedDownloadUrl": ADDRESS.format(part=part),
            "IsReinstall": reinstall, "RegionId": number}


class CameraServer(RecordingSession):
    """Garmin's server of safety cameras, made up, as the HTTP session of GarminClient: one
    subscription with `regions` (as region makes them); `asked`: what was asked, in order."""

    def __init__(self, *regions):
        super().__init__()
        self.subscriptions = [{"$id": "2", "RegionsUpdateDetails": list(regions),
                               "PartNumber": SUBSCRIPTION, "EulaUrl": LICENSE,
                               "Name": "Made-up Cameras"}] if regions else []
        self.asked = []

        self.handlers["/products/updates/"] = self._list

    def _list(self, method, kw):
        self.asked.append("list")
        return response(body={"$id": "1", "SafetyCameraUpdateDetails": self.subscriptions,
                              "DownloadableContents": [], "PremiumUnlockDetails": []})


@pytest.fixture
def navigator(monkeypatch, xdg, device_root):
    """navigator(server): the command line opens a made-up device that takes safety cameras in
    its folder POI, and asks `server`. Gives the folder POI."""
    from openexpress import connect

    xml_with(device_root, CAMERAS)
    on_the_device(monkeypatch, device_root)

    def serve(server):
        monkeypatch.setattr(connect, "user_agent_session", lambda: server)
        return device_root / "POI"

    return serve


# --- the list -----------------------------------------------------------------------------------


def test_the_list_names_each_region_with_its_state(navigator, capsys):
    folder = navigator(CameraServer(
        region(1, b"new north " * 120), region(2, b"same south"),
        region(3, b"flagged", reinstall=True), region(4, b"other", datatype="Made_Up_Type")))
    folder.mkdir()
    (folder / "006-D9001-00.gpi").write_bytes(b"old north")
    (folder / "006-D9002-00.gpi").write_bytes(b"same south")
    assert main(["safety-cameras"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Safety cameras for Test watch:",
        "Made-up Cameras (010-D9000-00)",
        "  region   1  006-D9001-00     1.2 kB  update available",
        "  region   2  006-D9002-00       10 B  up to date",
        "  region   3  006-D9003-00        7 B  marked to reinstall; left out",
        "  region   4  006-D9004-00        5 B  not for this device",
        "Folder on the device: POI",
        "1 region to update, 1.2 kB.",
        f"License (EULA): {LICENSE}",
    ]


def test_the_list_in_polish(navigator, capsys):
    navigator(CameraServer(region(1, b"north"), region(2, b"south"),
                           region(3, b"flagged", reinstall=True)))
    assert main(["--lang", "pl", "safety-cameras"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "Fotoradary dla Test watch:"
    assert out[2].endswith("dostępna aktualizacja")
    assert out[4].endswith("oznaczony do ponownej instalacji; pomijany")
    assert out[-2] == "2 regiony do aktualizacji, 10 B."


def test_the_list_is_one_request_by_the_unit_id_without_an_account(navigator, capsys):
    server = CameraServer(region(1, b"north"))
    navigator(server)
    assert main(["safety-cameras"]) == 0
    (sent,) = server.sent
    assert (sent["method"], sent["url"]) == (
        "GET", f"https://omt.garmin.com/Rce/ProtobufApi/Units/{DEVICE_UNIT}/products/updates/en-US")
    assert "Authorization" not in sent["headers"]


def test_a_device_that_takes_no_safety_cameras_is_not_asked_about(monkeypatch, xdg, device_root,
                                                                   capsys):
    from openexpress import connect

    server = CameraServer(region(1, b"north"))
    on_the_device(monkeypatch, device_root)
    monkeypatch.setattr(connect, "user_agent_session", lambda: server)
    assert main(["safety-cameras"]) == 0
    assert capsys.readouterr().out == "This device takes no safety cameras from Garmin.\n"
    assert server.sent == []


def test_a_device_without_a_subscription_is_told_so(navigator, capsys):
    navigator(CameraServer())
    assert main(["safety-cameras"]) == 0
    assert capsys.readouterr().out == (
        "Garmin's server lists no safety camera subscription for this device.\n")


def test_neither_the_output_nor_the_log_names_the_device_or_a_download_address(
        navigator, capsys, log_file):
    navigator(CameraServer(region(1, b"north")))
    assert main(["safety-cameras"]) == 0
    said = capsys.readouterr()
    for text in (said.out, said.err, log_file.read_text()):
        assert str(DEVICE_UNIT) not in text
        assert "made-up-token" not in text and "example.org/cameras" not in text


def test_a_region_that_does_not_read_as_one_refuses_the_whole_answer(navigator, capsys):
    odd = region(1, b"north") | {"ContentPartNumber": "../006-D9001-00"}
    navigator(CameraServer(odd))
    assert main(["safety-cameras"]) == 1
    assert capsys.readouterr().err.strip() == (
        "Server error: Safety camera check: Garmin's server gave an answer openExpress does not "
        "understand; try again later")
