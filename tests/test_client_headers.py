"""Each Garmin service gets the headers Garmin Express sends: OMT (updates, maps, upload
configuration) the Garmin-Client-* headers and the language as "de-DE" in
Garmin-Client-LocaleCode and Accept-Language, no X-garmin-client-id; the Connect API
Garmin-Client-* with X-garmin-client-id, no language; the Connect IQ Store X-garmin-client-id
only; all a User-Agent naming openExpress. Requests are caught before they leave; key, token
and device are made up."""

import pytest
from conftest import DEVICE_XML
from fakes import caught_requests

import openexpress
from openexpress import ciq
from openexpress.auth.store import ConnectAuth
from openexpress.connect import GarminClient
from openexpress.device.xmldevice import parse
from openexpress.settings import Consumer, Settings, language_tag

UNIT = 1234567890  # the Id of DEVICE_XML
OURS = f"openexpress/{openexpress.__version__} (Linux)"


@pytest.fixture
def sent(monkeypatch):
    """Every request the HTTP library would send."""
    return caught_requests(monkeypatch)


def _client() -> GarminClient:
    settings = Settings.load()
    settings.chosen_locale = "de_DE"
    client = GarminClient(settings, Consumer("made-up-key", "made-up-secret"),
                          ConnectAuth("made-up-token", "made-up-token-secret",
                                      settings.environment))
    client.verified_unit_id = UNIT
    return client


def test_the_language_tag_has_a_hyphen():
    assert language_tag("de_DE") == "de-DE" and language_tag("pl-PL") == "pl-PL"


def test_requests_to_the_update_and_map_service_carry_no_client_id(sent):
    client = _client()
    xml = DEVICE_XML.encode()
    client.upload_settings(UNIT)
    client.unit_info(UNIT, "006-B0000-00")
    client.software_updates(xml)
    client.universal_maps(xml)
    client.activate_maps(xml, [])
    assert len(sent) == 5
    for request in sent:
        url, h = request.url, request.headers
        assert url.startswith("https://omt.garmin.com/"), url
        assert "x-garmin-client-id" not in h, url
        assert h["garmin-client-localecode"] == h["accept-language"] == "de-DE", url
        assert h["garmin-client-name"] == "express" and h["user-agent"] == OURS


def test_requests_to_garmin_connect_and_the_store_carry_the_client_id(sent):
    client = _client()
    client.user_profile()
    ciq.StoreApi(client).account_apps(parse(DEVICE_XML.encode()), language_tag("de_DE"))
    to_connect, to_store = sent
    connect_url, connect = to_connect.url, to_connect.headers
    store_url, store = to_store.url, to_store.headers
    assert connect_url.startswith("https://connectapi.garmin.com/")
    assert connect["x-garmin-client-id"] == "EXPRESS" and connect["garmin-client-name"] == "express"
    assert "garmin-client-localecode" not in connect and "accept-language" not in connect
    assert store_url.startswith("https://services.garmin.com/")
    assert store["x-garmin-client-id"] == "EXPRESS" and store["user-agent"] == OURS
    assert store["authorization"].startswith("OAuth ")
    # The store gets none of the Garmin-Client-* headers (as Garmin Express).
    assert not [k for k in store if k.startswith("garmin-client-")]
