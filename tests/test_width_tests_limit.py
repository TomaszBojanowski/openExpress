"""The window-width tests (test_narrow_window.py) make about 1300 windows, and a window a test
destroys stays in memory until its process ends: all of them in one process take many
gigabytes. The tests' conftest refuses such a run before it starts."""

import types

import conftest
import pytest

FEW = conftest.MOST_WIDTH_TESTS
DISPLAY = {}  # the environment of an ordinary run, with a display


def collected(count, module="test_narrow_window", others=0):
    """What pytest collected: `count` tests whose functions are of `module`, `others` of another
    file, one thing that is no function."""
    def test():
        pass

    def other():
        pass

    test.__module__, other.__module__ = module, "test_sync"
    return ([types.SimpleNamespace(function=test) for _n in range(count)]
            + [types.SimpleNamespace(function=other) for _n in range(others)]
            + [types.SimpleNamespace()])


def test_too_many_width_tests_in_one_process_are_refused_with_what_to_do():
    said = conftest.width_tests_refusal(collected(FEW + 1, others=5000), DISPLAY)
    assert said is not None and str(FEW + 1) in said
    assert "tests/test_narrow_window.py" in said and conftest.ALL_WINDOWS + "=1" in said


def test_a_part_of_them_and_any_number_of_other_tests_run():
    assert conftest.width_tests_refusal(collected(FEW, others=5000), DISPLAY) is None
    assert conftest.width_tests_refusal(collected(0, others=20000), DISPLAY) is None


def test_they_count_in_whatever_file_they_were_collected():
    """A file that imports them with `*` runs them all as its own."""
    borrowed = collected(FEW + 1)
    for item in borrowed[:-1]:
        item.module = types.SimpleNamespace(__name__="test_of_another_file")
    assert conftest.width_tests_refusal(borrowed, DISPLAY) is not None


@pytest.mark.parametrize("environ", [
    {conftest.NO_DISPLAY: "1"},  # they are skipped: no window is made
    {conftest.ALL_WINDOWS: "1"},  # asked for
    {"PYTEST_XDIST_WORKER": "gw3"},  # a worker collects all and runs its share
])
def test_a_run_that_makes_no_such_pile_of_windows_is_not_refused(environ):
    assert conftest.width_tests_refusal(collected(FEW + 1), environ) is None


def test_the_run_stops_before_its_first_test(monkeypatch):
    for name in (conftest.NO_DISPLAY, conftest.ALL_WINDOWS, "PYTEST_XDIST_WORKER"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(pytest.UsageError, match="tests/test_narrow_window.py"):
        conftest.pytest_collection_modifyitems(None, collected(FEW + 1))
    conftest.pytest_collection_modifyitems(None, collected(FEW))
