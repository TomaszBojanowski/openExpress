"""The progress of a long task, one way for the whole program: a step says what is done and to
what (a name a person knows, never a file's) and how far ("3 of 8", "412 MB of 1.5 GB"); its
words change at most once a second, the bar at most ten times a second; the command line writes
one line over itself on a terminal, a line a step elsewhere."""
import io
import sys

import pytest
from fakes import in_language

from openexpress.progress import Reporter, Step, Waiting

NB = " "


def test_a_step_says_what_and_how_far():
    assert Step("Uploading activities", 3, 8) == f"Uploading activities{NB}· 3 of 8"
    assert Step("Uploading activities", 3, 8).fraction == 3 / 8
    assert Step("Looking", None, None) == "Looking" and Step("Looking").fraction is None


def test_a_step_in_bytes_says_both_sizes():
    step = Step("Downloading TopoActive Japan", 412 * 10**6, 15 * 10**8, in_bytes=True)
    assert step == f"Downloading TopoActive Japan{NB}· 412.0{NB}MB of 1.5{NB}GB"
    assert step.fraction == pytest.approx(412 / 1500)


def test_a_step_with_a_count_and_bytes_says_both_and_fills_by_the_bytes():
    """Music: how many files and how many bytes ("3 of 25 · 120 MB of 1.2 GB")."""
    step = Step("Copying music", 3, 25, bytes_done=120 * 10**6, bytes_total=12 * 10**8)
    assert step == f"Copying music{NB}· 3 of 25{NB}· 120.0{NB}MB of 1.2{NB}GB"
    assert step.fraction == pytest.approx(0.1) and not step.last
    assert Step("Copying music", 25, 25, bytes_done=10, bytes_total=10).last


def test_a_step_of_a_task_of_several_fills_the_bar_by_the_task(told):
    """Its words are its own ("1 of 1": the one region); the bar says how far the whole task
    is, and is full only once the last step is done."""
    step = Step("Activating region 2", 1, 1).in_task(2, 5)
    assert step == f"Activating region 2{NB}· 1 of 1" and step.head == "Activating region 2"
    assert step.fraction == pytest.approx(0.4) and not step.last
    assert step.samples() == [f"Activating region 2{NB}· 1 of 1"]
    half = Step("Downloading", 50, 100, in_bytes=True).in_task(0.5, 5)
    assert half == f"Downloading{NB}· 50{NB}B of 100{NB}B" and half.fraction == pytest.approx(0.1)
    assert Step("Checking", 1, 1).in_task(5, 5).last
    reporter, clock, _shown, bar, _later = told
    reporter(step)
    clock.now += 0.2
    reporter(Step("Activating region 2", 1, 1).in_task(2.5, 5))
    assert bar == [(2.5, 5)]


def test_the_bar_of_a_step_with_bytes_follows_the_bytes(told):
    reporter, clock, _shown, bar, _later = told
    reporter(Step("Copying music", 1, 2, bytes_done=0, bytes_total=300))
    clock.now += 0.2
    reporter(Step("Copying music", 1, 2, bytes_done=100, bytes_total=300))
    assert bar == [(100, 300)]


def test_the_samples_of_a_step_go_through_every_unit():
    """The words whose room the bar keeps: at the longest amount of each unit the step goes
    through, and at the end, where its numbers are the whole of it; a step with a count alone, at
    all of it; none for a step without an amount."""
    samples = Step("Copying", 5 * 10**6, 15 * 10**8, in_bytes=True).samples()
    assert [s.split("· ")[1].split(" of")[0] for s in samples] == [
        f"{n}{NB}{unit}" for unit in ("kB", "MB") for n in ("9.9", "99.9", "999.9")
        ] + [f"{n}{NB}GB" for n in ("1.5",)]
    assert Step("Copying", 5 * 10**6, 15 * 10**8, in_bytes=True).samples()[-1].endswith(
        f"1.5{NB}GB of 1.5{NB}GB")
    assert Step("Uploading", 3, 250).samples() == [f"Uploading{NB}· 250 of 250"]
    counted = Step("Copying", 3, 25, bytes_done=10, bytes_total=10**9).samples()
    assert all(f"{NB}· 25 of 25{NB}· " in s for s in counted) and len(counted) == 7
    assert Step("Looking").samples() == ["Looking"]


def test_a_step_in_polish():
    with in_language("pl"):
        assert Step("Wysyłanie: aktywności", 3, 8) == f"Wysyłanie: aktywności{NB}· 3 z{NB}8"
        step = Step("Pobieranie", 412 * 10**6, 15 * 10**8, in_bytes=True)
        assert step == f"Pobieranie{NB}· 412,0{NB}MB z{NB}1,5{NB}GB"


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def told():
    clock, shown, bar, later = Clock(), [], [], []
    reporter = Reporter(shown.append, bar=lambda done, total: bar.append((done, total)),
                        later=lambda seconds, fn: later.append((seconds, fn)), clock=clock)
    return reporter, clock, shown, bar, later


def test_the_words_change_at_most_once_a_second(told):
    reporter, clock, shown, _bar, later = told
    for n in range(1, 6):  # five files within half a second
        reporter(Step("Uploading activities", n, 9))
        clock.now += 0.1
    assert shown == [Step("Uploading activities", 1, 9)]
    # The step held is shown when its time comes, also if nothing else is said meanwhile.
    ((seconds, fn),) = later
    assert seconds == pytest.approx(0.9)  # a second after the step shown
    clock.now = 101.0
    fn()
    assert shown[-1] == Step("Uploading activities", 5, 9) and len(shown) == 2
    fn()  # nothing held any more: nothing again
    assert len(shown) == 2


def test_a_new_step_the_last_one_and_any_other_message_at_once(told):
    reporter, clock, shown, _bar, _later = told
    reporter(Step("Uploading activities", 1, 3))
    reporter(Step("Uploading monitoring", 2, 3))  # another head: at once
    reporter(Step("Uploading monitoring", 3, 3))  # the last one: at once
    reporter(Waiting("Checking for files from Garmin Connect…"))
    reporter("Looking for new files on the device…")
    assert [str(m) for m in shown] == [
        f"Uploading activities{NB}· 1 of 3", f"Uploading monitoring{NB}· 2 of 3",
        f"Uploading monitoring{NB}· 3 of 3", "Checking for files from Garmin Connect…",
        "Looking for new files on the device…"]


def test_a_message_drops_the_step_held_before_it(told):
    reporter, clock, shown, _bar, later = told
    reporter(Step("Uploading activities", 1, 9))
    reporter(Step("Uploading activities", 2, 9))
    reporter("TrueUp: writing daily totals to the device")
    clock.now += 2
    later[0][1]()
    assert shown[-1] == "TrueUp: writing daily totals to the device"


def test_the_bar_moves_more_often_than_the_words(told):
    reporter, clock, shown, bar, _later = told
    total = 10**9
    for done in range(0, total, 10**7):  # a hundred calls, each a hundredth of a second
        reporter(Step("Copying TopoActive Japan to the device", done, total, in_bytes=True))
        clock.now += 0.01
    assert len(shown) == 1 and 9 <= len(bar) <= 11


def test_reset_forgets_what_is_held(told):
    reporter, clock, shown, _bar, later = told
    reporter(Step("Uploading activities", 1, 9))
    reporter(Step("Uploading activities", 2, 9))
    reporter.reset()
    clock.now += 2
    later[0][1]()
    assert len(shown) == 1


class Stream(io.StringIO):
    def __init__(self, tty):
        super().__init__()
        self.tty = tty

    def isatty(self):
        return self.tty


def test_the_command_line_writes_one_line_over_itself_on_a_terminal(monkeypatch):
    from openexpress.cli import _Status

    err, out = Stream(True), Stream(False)
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(sys, "stdout", out)
    status = _Status()
    status(Step("Uploading activities", 1, 2))
    status(Step("Uploading activities", 2, 2))
    status("Checking for files from Garmin Connect…")
    status.close()
    assert err.getvalue() == ("\r\x1b[K  Uploading activities · 1 of 2"
                              "\r\x1b[K  Uploading activities · 2 of 2\n")
    assert out.getvalue() == "  Checking for files from Garmin Connect…\n"


@pytest.mark.parametrize("tty", [True, False], ids=["terminal", "elsewhere"])
def test_the_command_line_writes_its_progress_with_plain_spaces(tty, monkeypatch):
    """Its own streams too (not the command's, which write plain spaces anyway): every kind of
    message, on a terminal and elsewhere."""
    from openexpress.cli import _Status
    from openexpress.progress import TimedWait

    err, out = Stream(tty), Stream(False)
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(sys, "stdout", out)
    status = _Status()
    status(TimedWait("Waiting 3\u00a0min"))
    status(TimedWait("Waiting 3\u00a0min", done=1))
    status(Step("Copying a\u00a0map", 1, 2))
    status("Done in 2\u00a0s")
    status.close()
    if tty:
        assert err.getvalue() == ("\r  Waiting 3 min   0%\r  Waiting 3 min 100%\n"
                                  "\r\x1b[K  Copying a map · 1 of 2\n")
        assert out.getvalue() == "  Done in 2 s\n"
    else:
        assert err.getvalue() == ""
        assert out.getvalue() == "  Waiting 3 min\n  Copying a map\n  Done in 2 s\n"


def test_elsewhere_a_line_a_step(monkeypatch):
    from openexpress.cli import _Status

    err, out = Stream(False), Stream(False)
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(sys, "stdout", out)
    status = _Status()
    for n in (1, 2):
        status(Step("Uploading activities", n, 3))
    status(Step("Uploading monitoring", 3, 3))
    status.close()
    assert out.getvalue() == "  Uploading activities\n  Uploading monitoring\n"
    assert err.getvalue() == ""


def test_the_steps_of_bytes_and_nobody_listening():
    """byte_steps: a step in bytes of the file, of all the files (`before`, `total`), or with
    the count besides; None when nobody listens (no progress, or nothing), so that a copy
    over MTP goes its own way. say_to: what a task tells its steps to, always callable."""
    from openexpress.progress import byte_steps, nothing, say_to

    seen = []
    byte_steps(seen.append, "Copying Map")(1000, 4000)
    byte_steps(seen.append, "Copying Map", before=4000, total=10000)(1000, 6000)
    byte_steps(seen.append, "Copying music", before=10, total=100, n=2, count=5)(20, 40)
    assert [(s.head, s.done, s.total, s.in_bytes, s.bytes_done, s.bytes_total) for s in seen] == [
        ("Copying Map", 1000, 4000, True, None, None),
        ("Copying Map", 5000, 10000, True, None, None),
        ("Copying music", 2, 5, False, 30, 100)]
    assert all(isinstance(s, Step) for s in seen)
    assert byte_steps(None, "Copying Map") is None and byte_steps(nothing, "Copying Map") is None
    assert say_to(None) is nothing and say_to(seen.append) == seen.append
