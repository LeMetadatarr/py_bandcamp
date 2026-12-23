"""The errors of py_bandcamp, as the client contract of the org names them.

Each one is also a ``ValueError`` and, when a request failed, the matching error
of ``requests``, so that a caller that catches those still does.
"""
import functools
import json
import logging
import time
from email.utils import parsedate_to_datetime

import requests

LOG = logging.getLogger("py_bandcamp")


class BandcampError(Exception):
    """Base class of every error that this package raises.

    ``response`` is the reply that caused it, or ``None``; ``status`` is its
    HTTP status, or ``None``.
    """

    def __init__(self, message, response=None):
        super().__init__(message)
        self.response = response
        self.request = getattr(response, "request", None)
        status = getattr(response, "status_code", None)
        self.status = status if isinstance(status, int) else None

    def __reduce__(self):
        kind = type(self)
        public, base = getattr(kind, "_joins", (kind, None))
        return _copy, (public, base, self.args, dict(self.__dict__))


class NotFound(BandcampError, ValueError, requests.HTTPError):
    """Bandcamp answered that the page does not exist (404 or 410)."""


class AccessDenied(BandcampError, ValueError, requests.HTTPError):
    """Bandcamp asks for a login: 401."""


class UnreadableReply(BandcampError, ValueError, requests.RequestException):
    """The reply has a layout that the library does not know."""


class Unavailable(BandcampError, ValueError, requests.RequestException):
    """No usable answer: time limit, connection, 429, 5xx or a block page.

    ``retry_after`` is the seconds that the reply asks for, or ``None``.
    """

    def __init__(self, message, response=None):
        super().__init__(message, response)
        self.retry_after = _seconds(response)


def _seconds(response):
    """The Retry-After header, as seconds or as a date, in seconds from now."""
    wait = response.headers.get("Retry-After") if response is not None else None
    if not isinstance(wait, str):
        return None
    if wait.isdigit():
        return int(wait)
    try:
        return max(0, int(parsedate_to_datetime(wait).timestamp() - time.time()))
    except (TypeError, ValueError):
        return None


class BandcampBlocked(Unavailable, RuntimeError):
    """Bandcamp answered with a refusal or a bot challenge instead of the page."""


class _Refused(Unavailable, requests.HTTPError):
    """An HTTP status that says to try again later."""


class _HTTPUnreadable(UnreadableReply, requests.HTTPError):
    pass


@functools.lru_cache(maxsize=None)
def also(error, base):
    """The class that is both *error* and *base*, with the name of *error*."""
    if issubclass(error, base):
        return error
    try:
        return type(error.__name__, (error, base),
                    {"__module__": error.__module__, "_joins": (error, base)})
    except TypeError:  # two C layouts cannot be one class
        return error


def _copy(error, base, args, state):
    kind = error if base is None else also(error, base)
    layout = OSError if issubclass(kind, OSError) else BaseException
    out = layout.__new__(kind, *args)
    out.args = args
    out.__dict__.update(state)
    return out


def _json_too(error, response=None):
    """*error*, which ``except json.JSONDecodeError`` catches too."""
    out = _copy(type(error), json.JSONDecodeError, error.args, error.__dict__)
    out.msg, out.doc, out.pos, out.lineno, out.colno = str(error), "", 0, 1, 1
    return out


def unreadable_page(message):
    """For a page without the data that the library reads."""
    return _json_too(UnreadableReply(message))


def unreachable(what, error):
    """The :class:`Unavailable` for a request that got no reply. It is also
    what the transport raised."""
    name = type(error).__name__
    base = type(error)
    if not isinstance(error, requests.RequestException):  # an error of curl_cffi
        if name == "ConnectTimeout":
            base = requests.ConnectTimeout
        elif "Timeout" in name:
            base = requests.ReadTimeout
        elif "Connect" in name:
            base = requests.ConnectionError
    out = also(Unavailable, base)(f"no reply for {what} ({name})")
    if not isinstance(out, type(error)):
        kind = also(type(out), type(error))
        out = _copy(*getattr(kind, "_joins", (kind, None)), out.args, out.__dict__)
    return out


def status_error(response, what):
    """The error for a reply with a status that is not a success."""
    status = response.status_code
    message = f"HTTP {status} fetching {what}"
    if status in (404, 410):
        return _json_too(NotFound(message, response))
    if status == 401:
        return AccessDenied(message, response)
    if isinstance(status, int) and (status == 408 or status >= 500):
        return _Refused(message, response)
    return _HTTPUnreadable(message, response)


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
