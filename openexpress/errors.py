"""What the errors that are a message for the user have in common."""

import errno

from openexpress.i18n import _


def sentence(error) -> str:
    """The text of an error as a sentence of its own: with a full stop when it ends without
    one, before the next sentence of a message ("…did not answer in time. Unplug…")."""
    text = str(error).rstrip()
    return text if text.endswith((".", "!", "?", "…")) else text + "."


def computer_full_text(error: OSError) -> str | None:
    """What is said of a file on this computer (not the device's) that could not be written, when
    its disk is full, else None. The system's words speak of "the device"."""
    if error.errno not in (errno.ENOSPC, errno.EDQUOT):
        return None
    # TRANSLATORS: error: the disk of the computer (not of the Garmin device) is full
    return _("There is not enough space on this computer.")


class UserFacingError(Exception):
    """An error whose words are meant for the user: they say what happened or what to do,
    and the program shows them as they are (the device not ready yet, not on the account,
    an answer of a server, a refusal). The window's log writes it in one line, without the
    traceback kept for an error nobody expected."""


class OrdinaryStop(UserFacingError):
    """Not an error: the program stopped as it should, waiting for the user or for something
    else to end (the choice of the first sync, another sync running, a notice about the USB
    mode of the device…). The user is shown its words; the log says it in one line of INFO,
    `log_reason`, never as a failure."""

    log_reason = "stopped as it should"


class WindowClosed(Exception):
    """The window was closed during a task that lets it close (gui.tasks.lets_the_window_close):
    its work stopped. Nobody is left to tell."""
