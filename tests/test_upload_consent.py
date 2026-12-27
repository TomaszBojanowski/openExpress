"""Nothing is uploaded unless the Garmin account allows it. All answers here are made up."""


import pytest
import requests
from fakes import FakeClient, in_language, step_words

from openexpress import last_sync, service, sync
from openexpress.cli import main
from openexpress.connect import ApiError, ClockSkew, Unauthorized

UNIT = 1234567890
OPT_IN = {"useroption": "opt-in", "sourcetype": "CUSTOMER", "consentenforcementstate": "HARD"}
QUEUED = [{"messageid": 5, "devicexmldatatype": "FIT_TYPE_6",
           "metadata": {"messageurl": "course", "messagename": "A course"}}]


class Account(FakeClient):
    """A fake account whose consent, device sync setting and country can be set."""

    def __init__(self, consent=OPT_IN, preference="true", country="PL", **kw):
        super().__init__(**kw)
        self.consent_answer, self.preference, self.country = consent, preference, country
        self.asked = []

    def _answer(self, value):
        if isinstance(value, Exception):
            raise value
        return value

    def consent(self, consent_type):
        self.asked.append(("consent", consent_type))
        answer = self.consent_answer
        if isinstance(answer, dict) and consent_type in answer:
            answer = answer[consent_type]  # one answer per consent type
        return self._answer(answer)

    def device_sync_preference(self):
        self.asked.append(("preference", None))
        value = self._answer(self.preference)
        return value if value is None or isinstance(value, dict) else {
            "key": "account.deviceSync", "value": value}

    def profile_country(self, fresh=False):
        self.asked.append(("country", None))
        return self._answer(self.country)

    def download_message(self, url, absolute):
        return b"FILE"


def gate(**kw):
    return service.check_upload_allowed(Account(**kw))


# --- what the consent service's answer means ------------------------------------------------

@pytest.mark.parametrize("body, expected", [
    (OPT_IN, True),
    ({**OPT_IN, "consentenforcementstate": "SOFT"}, True),
    ({**OPT_IN, "sourcetype": "SYSTEM"}, True),
    # The server does not enforce this consent at all.
    ({"useroption": None, "sourcetype": "DEFAULT", "consentenforcementstate": "NONE"}, True),
    ({**OPT_IN, "useroption": "opt-out"}, False),
    ({"useroption": "opt-out", "sourcetype": "DEFAULT", "consentenforcementstate": "NONE"}, False),
    ({**OPT_IN, "sourcetype": "EXPIRED"}, False),
    ({**OPT_IN, "useroption": None}, False),
    ({**OPT_IN, "consentenforcementstate": None}, False),
    ({**OPT_IN, "consentenforcementstate": "SOMETHING NEW"}, False),
    ({**OPT_IN, "sourcetype": "SOMETHING NEW"}, False),
    ({}, False), (None, False), ([], False), ("true", False),
])
def test_consent_answers(body, expected):
    assert service.consent_granted(body, service.UPLOAD_CONSENT, lambda: "PL") is expected


@pytest.mark.parametrize("country, expected", [("PL", True), ("CN", False), (None, False), ("", False)])
def test_default_consent_needs_a_known_country_other_than_china(country, expected):
    body = {**OPT_IN, "sourcetype": "DEFAULT"}
    assert service.consent_granted(body, service.UPLOAD_CONSENT, lambda: country) is expected
    # The country is only asked about for a default consent.
    asked = []
    assert service.consent_granted(OPT_IN, service.UPLOAD_CONSENT, lambda: asked.append(1)) is True
    assert asked == []


# --- the gate -------------------------------------------------------------------------------

def test_uploads_are_allowed_with_consent_and_device_sync():
    client = Account()
    result = service.check_upload_allowed(client)
    assert result.allowed and result.why() == ""
    assert client.asked == [("consent", "DI_CONNECT_UPLOAD"), ("preference", None)]


@pytest.mark.parametrize("kw, reason", [
    ({"consent": {**OPT_IN, "useroption": "opt-out"}}, service.NO_CONSENT),
    ({"consent": {**OPT_IN, "sourcetype": "EXPIRED"}}, service.NO_CONSENT),
    ({"consent": None}, service.NO_CONSENT),                      # empty answer
    ({"consent": {"unexpected": "fields"}}, service.NO_CONSENT),  # an answer we do not understand
    ({"consent": {**OPT_IN, "sourcetype": "DEFAULT"}, "country": "CN"}, service.NO_CONSENT),
    ({"consent": {**OPT_IN, "sourcetype": "DEFAULT"}, "country": None}, service.NO_CONSENT),
    ({"preference": "false"}, service.SYNC_OFF),
    ({"preference": "no"}, service.SYNC_OFF),
    ({"preference": None}, service.NOT_CHECKED),
    ({"preference": {"key": "account.deviceSync"}}, service.NOT_CHECKED),
    ({"consent": ApiError("HTTP 500", 500)}, service.NOT_CHECKED),
    ({"consent": requests.ConnectionError("no network")}, service.NOT_CHECKED),
    ({"consent": ValueError("not JSON")}, service.NOT_CHECKED),
    ({"preference": ApiError("HTTP 503", 503)}, service.NOT_CHECKED),
    ({"consent": {**OPT_IN, "sourcetype": "DEFAULT"}, "country": ApiError("HTTP 500", 500)},
     service.NOT_CHECKED),
])
def test_uploads_are_blocked(kw, reason):
    result = gate(**kw)
    assert not result.allowed and result.reason == reason and result.why()
    assert result.granted("ANYTHING") is False


def test_enforcement_none_allows_uploads_without_an_opt_in():
    assert gate(consent={"useroption": None, "sourcetype": "DEFAULT",
                         "consentenforcementstate": "NONE"}).allowed


@pytest.mark.parametrize("error", [Unauthorized("expired", 401), ClockSkew("clock", 401)])
def test_expired_login_and_wrong_clock_are_raised_as_such(error):
    with pytest.raises(type(error)):
        gate(consent=error)
    with pytest.raises(type(error)):
        gate(preference=error)


def test_messages():
    assert gate(consent=None).message() == (
        "Nothing was uploaded: the Garmin account has no consent to upload data from devices; "
        "turn it on in Garmin Connect")
    assert gate(preference="false").message() == (
        "Nothing was uploaded: device sync is turned off in the Garmin account; turn it on in "
        "Garmin Connect")
    assert gate(consent=ApiError("x")).message() == (
        "Nothing was uploaded: the upload consent could not be checked; try again later")
    assert gate(preference="false").message(done=False).startswith("Nothing would be uploaded: ")


# --- consents that single upload locations require --------------------------------------------

CONFIG = {"datatypes": [
    {"datatypename": "FIT_TYPE_4", "uploadlocations": [
        {"url": "https://up.example/activity", "requiresauthentication": True}]},
    {"datatypename": "FIT_TYPE_32", "uploadlocations": [
        {"url": "https://up.example/wellness", "requiresauthentication": True,
         "requiresuserconsent": True, "requiredconsenttypes": [{"name": "SPECIAL_CONSENT"}]}]},
]}


def plan(device_root, client):
    from openexpress.device.storage import LocalStorage
    from openexpress.device.xmldevice import parse

    st = LocalStorage(device_root)
    dev = parse(st.read("GARMIN/GarminDevice.xml"))
    allowed = service.check_upload_allowed(client)
    return sync.plan_uploads(dev, st, CONFIG, sync.SyncState(UNIT),
                             consent_granted=allowed.granted), client


def test_type_with_a_required_consent_is_uploaded_only_with_it(device_root, xdg):
    with_it, client = plan(device_root, Account())
    assert {c.datatype for c in with_it.candidates} == {"FIT_TYPE_4", "FIT_TYPE_32"}
    assert ("consent", "SPECIAL_CONSENT") in client.asked

    without, client = plan(device_root, Account(consent={
        "DI_CONNECT_UPLOAD": OPT_IN, "SPECIAL_CONSENT": {**OPT_IN, "useroption": "opt-out"}}))
    assert {c.datatype for c in without.candidates} == {"FIT_TYPE_4"}
    assert without.skipped_types == {"FIT_TYPE_32": "consent not given (SPECIAL_CONSENT)"}
    assert client.asked.count(("consent", "SPECIAL_CONSENT")) == 1  # asked once

    failing, _client = plan(device_root, Account(consent={
        "DI_CONNECT_UPLOAD": OPT_IN, "SPECIAL_CONSENT": ApiError("HTTP 500", 500)}))
    assert {c.datatype for c in failing.candidates} == {"FIT_TYPE_4"}


def test_without_a_consent_check_such_types_are_skipped(device_root, xdg):
    from openexpress.device.storage import LocalStorage
    from openexpress.device.xmldevice import parse

    st = LocalStorage(device_root)
    dev = parse(st.read("GARMIN/GarminDevice.xml"))
    result = sync.plan_uploads(dev, st, CONFIG, sync.SyncState(UNIT))  # e.g. not logged in
    assert {c.datatype for c in result.candidates} == {"FIT_TYPE_4"}


# A type with two locations: one without a consent and one that names a consent (made up).
MIXED = {"datatypes": [
    CONFIG["datatypes"][0],
    {"datatypename": "FIT_TYPE_32", "uploadlocations": [
        {"url": "https://up.example/wellness", "requiresauthentication": True},
        {"url": "https://up.example/extra", "requiresauthentication": True,
         "requiresuserconsent": True, "requiredconsenttypes": [{"name": "SPECIAL_CONSENT"}]}]},
]}


def test_a_type_is_not_uploaded_when_one_of_its_locations_lacks_its_consent(device_root, xdg):
    """As Garmin Express: a consent missing for any location of a data type keeps the whole
    type back, also from the locations that need no consent."""
    from openexpress.device.storage import LocalStorage
    from openexpress.device.xmldevice import parse

    st = LocalStorage(device_root)
    dev = parse(st.read("GARMIN/GarminDevice.xml"))
    client = Account(consent={"DI_CONNECT_UPLOAD": OPT_IN,
                              "SPECIAL_CONSENT": {**OPT_IN, "useroption": "opt-out"}})
    without = sync.plan_uploads(dev, st, MIXED, sync.SyncState(UNIT),
                                consent_granted=service.check_upload_allowed(client).granted)
    assert {c.datatype for c in without.candidates} == {"FIT_TYPE_4"}
    assert without.skipped_types == {"FIT_TYPE_32": "consent not given (SPECIAL_CONSENT)"}
    unchecked = sync.plan_uploads(dev, st, MIXED, sync.SyncState(UNIT))  # not logged in
    assert {c.datatype for c in unchecked.candidates} == {"FIT_TYPE_4"}

    with_it = sync.plan_uploads(dev, st, MIXED, sync.SyncState(UNIT),
                                consent_granted=service.check_upload_allowed(Account()).granted)
    (monitoring,) = [c for c in with_it.candidates if c.datatype == "FIT_TYPE_32"]
    assert [loc.url for loc in monitoring.locations] == [
        "https://up.example/wellness", "https://up.example/extra"]


# --- a whole sync -----------------------------------------------------------------------------

@pytest.mark.parametrize("kw, text, reason, row", [
    ({"consent": {**OPT_IN, "useroption": "opt-out"}}, "no consent to upload data",
     "no-consent", "no consent in the account"),
    ({"preference": "false"}, "device sync is turned off", "sync-off",
     "device sync is off in the account"),
    ({"consent": ApiError("HTTP 500", 500)}, "could not be checked", "not-checked",
     "the consent could not be checked"),
    ({"consent": None}, "no consent to upload data", "no-consent", "no consent in the account"),
])
def test_blocked_sync_uploads_nothing_but_still_downloads(device_root, xdg, fake_client, capsys,
                                                         kw, text, reason, row):
    client = fake_client["client"] = Account(messages=QUEUED, **kw)
    acks = []
    client.ack_message = acks.append
    # A setting of the account is no error of the sync; an answer that did not come is one.
    failed = reason == "not-checked"
    assert main(["--path", str(device_root), "sync", "--apply", "--all"]) == int(failed)
    out = capsys.readouterr().out
    assert client.uploads == []
    assert out.count("Nothing was uploaded: ") == 1 and text in out
    # Why, in the numbers at the end too; the queue is still served.
    assert f"Nothing uploaded: {row} · 1 received." in out and acks == [5]
    assert list((device_root / "GARMIN/NewFiles").iterdir())
    data = service.load_last_sync(UNIT)
    # The reason is kept, the words are made when it is shown (the window, in its language).
    assert data["uploaded"] == 0 and service.not_uploaded(data)["reason"] == reason
    assert service.describe_counts(data) == f"nothing uploaded: {row} · 1 received"
    # Asked before anything could be uploaded, and once.
    assert client.asked.count(("consent", "DI_CONNECT_UPLOAD")) == 1


def test_a_sync_allowed_by_the_account_asks_consent_first_and_uploads(device_root, xdg, fake_client, capsys):
    client = fake_client["client"] = Account()
    assert main(["--path", str(device_root), "sync", "--apply", "--all"]) == 0
    assert len(client.uploads) == 2 and "Nothing was uploaded" not in capsys.readouterr().out
    assert client.asked[0] == ("consent", "DI_CONNECT_UPLOAD")


def test_dry_run_shows_that_nothing_would_be_uploaded(device_root, xdg, fake_client, capsys):
    client = fake_client["client"] = Account(preference="false")
    assert main(["--path", str(device_root), "sync"]) == 0
    out = capsys.readouterr().out
    assert "Nothing would be uploaded: device sync is turned off in the Garmin account" in out
    assert "Dry run" in out and client.uploads == []


def test_dry_run_shows_that_uploads_are_allowed(device_root, xdg, fake_client, capsys):
    client = fake_client["client"] = Account()
    assert main(["--path", str(device_root), "sync"]) == 0
    out = capsys.readouterr().out
    assert ("Uploads are allowed: the Garmin account has the upload consent and device sync "
            "is on.") in out
    assert client.uploads == []


def test_download_only_does_not_ask_about_consent(device_root, xdg, fake_client, capsys):
    client = fake_client["client"] = Account(consent=ApiError("HTTP 500", 500), messages=QUEUED)
    assert main(["--path", str(device_root), "sync", "--download-only"]) == 0
    assert client.asked == []


def test_include_consent_flag_is_gone(device_root, xdg, fake_client, capsys):
    with pytest.raises(SystemExit):
        main(["--path", str(device_root), "sync", "--include-consent"])
    assert "unrecognized arguments" in capsys.readouterr().err


def test_window_and_background_sync_use_the_same_gate(device_root, xdg):
    """service.run_sync is what the window and the watcher call."""
    from openexpress.device.storage import LocalStorage
    from openexpress.device.xmldevice import parse
    from openexpress.settings import Settings

    st = LocalStorage(device_root)
    dev = parse(st.read("GARMIN/GarminDevice.xml"))
    for kw, uploads in (({"preference": "false"}, 0), ({}, 2)):
        client = Account(messages=QUEUED, **kw)
        s = service.DeviceSession(st, dev, Settings(), client)
        state = sync.SyncState(UNIT)
        if state.file.exists():
            state.file.unlink()
        summary = service.run_sync(s, options=service.SyncOptions(first_run="all"))
        assert len(client.uploads) == uploads and summary.uploaded == uploads
        assert summary.downloaded == 1
        blocked = [line for line in step_words(summary.lines)
                   if line.startswith("Nothing was uploaded")]
        assert len(blocked) == (0 if uploads else 1) and summary.errors == []
        if not uploads:  # the window and the background sync keep the reason as well
            told = last_sync.describe(summary.record())
            assert told.counts == "nothing uploaded: device sync is off in the account · 1 received"


# --- the last sync: numbers kept, words made when shown -----------------------------------------


def test_a_sync_keeps_the_numbers_of_its_uploads(device_root, xdg):
    from openexpress.device.storage import LocalStorage
    from openexpress.device.xmldevice import parse
    from openexpress.settings import Settings

    st = LocalStorage(device_root)
    dev = parse(st.read("GARMIN/GarminDevice.xml"))
    s = service.DeviceSession(st, dev, Settings(), Account(messages=QUEUED))
    summary = service.run_sync(s, options=service.SyncOptions(first_run="all"))
    steps = [line for line in summary.lines if isinstance(line, dict)]
    assert steps == [
        {"kind": "new_files", "types": {"FIT_TYPE_4": 2}},
        {"kind": "uploads", "uploaded": 2, "known": 0, "known_checked": 0, "known_server": 0,
         "rejected": 0, "errors": 0},
        {"kind": "received_files", "types": {"FIT_TYPE_6": 1}}]
    # The same words in the summary and from what is stored.
    text = last_sync.describe(summary.record()).text
    assert "Files from the device: activities ×2" in text.splitlines()
    assert "2 new files, 2 uploaded · 1 received" in text.splitlines()
    stored = service.load_last_sync(UNIT)
    assert [service.describe_counts(stored),
            *step_words(stored["lines"])] == text.splitlines()


def test_the_files_from_connect_are_counted_and_named(device_root, xdg):
    """A file from Garmin Connect written to the device: counted in the numbers
    (" · 1 received"), and a line of its own with its type; no line ends with a full stop."""
    from openexpress.device.storage import LocalStorage
    from openexpress.device.xmldevice import parse
    from openexpress.settings import Settings

    st = LocalStorage(device_root)
    dev = parse(st.read("GARMIN/GarminDevice.xml"))
    s = service.DeviceSession(st, dev, Settings(), Account(messages=QUEUED))
    summary = service.run_sync(s, options=service.SyncOptions(first_run="all"))
    assert summary.downloaded == 1
    text = last_sync.describe(summary.record()).text
    assert text.splitlines() == ["2 new files, 2 uploaded · 1 received",
                                 "Files from the device: activities ×2",
                                 "1 file from Garmin Connect: courses"]
    assert not any(line.endswith(".") for line in text.splitlines())


def test_the_last_sync_is_put_into_words_when_shown(xdg):
    summary = service.SyncSummary(uploaded=3, skipped_known=2, lines=[
        "Written before, in words.",
        {"kind": "new_files", "types": {"FIT_TYPE_49": 1, "FIT_TYPE_4": 4}},
        {"kind": "uploads", "uploaded": 3, "known": 2, "known_checked": 1, "known_server": 1,
         "rejected": 0, "errors": 0},
        {"kind": "a step of a newer version"}])
    service.save_last_sync(42, summary)
    lines = service.load_last_sync(42)["lines"]
    assert step_words(lines) == [
        "Written before, in words.",
        "Files from the device: activities ×4, sleep",
        "2 files were already in Garmin Connect"]  # the unknown step left out
    with in_language("pl"):  # the language of the moment it is shown, not of the sync
        assert step_words(lines)[1] == "Pliki z\u00a0urządzenia: aktywności ×4, sen"


def test_a_last_sync_of_an_older_version_is_shown_as_it_was(xdg):
    import json

    service.last_sync_path().parent.mkdir(parents=True, exist_ok=True)
    service.last_sync_path().write_text(json.dumps({
        "time": 1, "unit_id": 42, "uploaded": 1, "downloaded": 0, "skipped_known": 0,
        "errors": [], "lines": ["New files: FIT_TYPE_4×1",
                                ("Uploaded 1, already in Connect 0, rejected 0, errors 0.")]}))
    data = service.load_last_sync(42)
    assert step_words(data["lines"]) == data["lines"]
    assert step_words(None) == []


@pytest.mark.parametrize("answer", [ApiError("HTTP 500", 500), {**OPT_IN, "useroption": "opt-out"}],
                         ids=["not-checked", "no-consent"])
def test_a_consent_is_told_only_while_a_file_waits_for_it(device_root, xdg, answer):
    from openexpress.device.storage import LocalStorage
    from openexpress.device.xmldevice import parse

    st = LocalStorage(device_root)
    dev = parse(st.read("GARMIN/GarminDevice.xml"))
    state = sync.SyncState(UNIT)

    def told():
        gate = service.check_upload_allowed(Account(consent={
            "DI_CONNECT_UPLOAD": OPT_IN, "SPECIAL_CONSENT": answer}))
        plan = sync.plan_uploads(dev, st, CONFIG, state, consent_granted=gate.granted)
        return plan.unchecked + plan.no_consent

    assert told() == ["FIT_TYPE_32"]
    for _source, path, _entry in sync.files_of(st, dev.sources("FIT_TYPE_32")):
        state.mark_completed("FIT_TYPE_32", path.rsplit("/", 1)[-1])
    assert told() == []
