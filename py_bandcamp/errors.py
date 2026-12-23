"""The errors of py_bandcamp, as the client contract of the org names them.

Each one is also a ``ValueError`` and, when a request failed, the matching error
of ``requests``, so that a caller that catches those still does.
"""
import logging

import requests

LOG = logging.getLogger("py_bandcamp")


class BandcampError(Exception):
    """Base class of every error that this package raises.

    ``response`` is the reply that caused it, or ``None``.
    """

    def __init__(self, message, response=None):
        super().__init__(message)
        self.response = response
        self.request = getattr(response, "request", None)


class NotFound(BandcampError, ValueError, requests.HTTPError):
    """Bandcamp answered that the page does not exist (404 or 410)."""


class AccessDenied(BandcampError, ValueError, requests.HTTPError):
    """Bandcamp asks for a login: 401."""


class UnreadableReply(BandcampError, ValueError, requests.RequestException):
    """The reply has a layout that the library does not know."""


class Unavailable(BandcampError, ValueError, requests.RequestException):
    """No usable answer: time limit, connection, 429, 5xx or a block page.

    ``status`` is the HTTP status or ``None``, ``retry_after`` the seconds that
    the reply asks for, or ``None``.
    """

    def __init__(self, message, response=None):
        super().__init__(message, response)
        status = getattr(response, "status_code", None)
        self.status = status if isinstance(status, int) else None
        wait = response.headers.get("Retry-After") if response is not None else None
        self.retry_after = int(wait) if isinstance(wait, str) and wait.isdigit() else None


class BandcampBlocked(Unavailable, RuntimeError):
    """Bandcamp answered with a refusal or a bot challenge instead of the page."""


class _Refused(Unavailable, requests.HTTPError):
    """An HTTP status that says to try again later."""


class _Timeout(Unavailable, requests.ReadTimeout):
    pass


class _ConnectTimeout(Unavailable, requests.ConnectTimeout):
    pass


class _Connection(Unavailable, requests.ConnectionError):
    pass


def unreachable(what, error):
    """The :class:`Unavailable` for a request that got no reply."""
    name = type(error).__name__
    if isinstance(error, requests.ConnectTimeout) or name == "ConnectTimeout":
        kind = _ConnectTimeout
    elif isinstance(error, requests.Timeout) or "Timeout" in name:
        kind = _Timeout
    elif isinstance(error, requests.ConnectionError) or "Connect" in name:
        kind = _Connection
    else:
        kind = Unavailable
    return kind(f"no reply for {what} ({name})")


def status_error(response, what):
    """The error for a reply with a status that is not a success."""
    status = response.status_code
    message = f"HTTP {status} fetching {what}"
    if status in (404, 410):
        return NotFound(message, response)
    if status == 401:
        return AccessDenied(message, response)
    if isinstance(status, int) and status >= 500:
        return _Refused(message, response)
    return UnreadableReply(message, response)


def each(entries, convert, what):
    """``convert`` of each entry. A bad entry is left out with a warning.

    Raises :class:`UnreadableReply` when there are entries and none can be read.
    An outage is not a bad entry: it is raised.
    """
    out, error = [], None
    for entry in entries:
        try:
            out.append(convert(entry))
        except (Unavailable, AccessDenied):
            raise
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
            error = exc
            LOG.warning("skipped a %s that cannot be read (%s)", what, type(exc).__name__)
    if error is not None and not out:
        raise UnreadableReply(f"no {what} of the reply can be read") from error
    return out
