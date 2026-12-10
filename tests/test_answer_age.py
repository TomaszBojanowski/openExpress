"""The age of an answer of Garmin's update server as a line of its own (words.answer_age_line,
under the heading of the maps on the device and of the Updates page): in English and in each
language of po/LINGUAS its first letter is a capital and the rest is as the text after a state
says it ("checked {when}"). A new language is checked here as soon as it is in po/LINGUAS: its
words for it must begin with a word that takes a capital."""
from datetime import timedelta
from pathlib import Path

import pytest
from fakes import in_language

LINGUAS = (Path(__file__).resolve().parent.parent / "po" / "LINGUAS").read_text().split()


@pytest.mark.parametrize("language", ["en", *LINGUAS])
def test_the_line_of_the_age_begins_with_a_capital_and_the_rest_is_as_after_a_state(clock,
                                                                                    language):
    from openexpress.gui import words

    at = (clock.current - timedelta(minutes=30)).timestamp()
    with in_language(language):
        after = words.answer_age(at)
        line = words.answer_age_line(at)
    assert after and line[:1].isupper(), (language, line)
    assert line == after[:1].upper() + after[1:], (language, line, after)


def test_an_answer_of_now_has_no_line(clock):
    from openexpress.gui import words

    assert words.answer_age_line(clock.current.timestamp()) == ""
    assert words.answer_age_line(None) == ""
