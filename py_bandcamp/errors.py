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

#: what the parsing of a reply with an unknown layout can raise
BAD_REPLY = (AttributeError, IndexError, KeyError, OverflowError, RecursionError,
             TypeError, ValueError)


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
        public, bases = getattr(kind, "_joins", (kind, ()))
        return _copy, (public, bases, self.args, _state(self))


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


def _header(response, name):
    """A header of *response*; a reply object of a caller may have none."""
    return (getattr(response, "headers", None) or {}).get(name)


def _seconds(response):
    """The Retry-After header, as seconds or as a date, in seconds from now."""
    wait = _header(response, "Retry-After")
    if not isinstance(wait, str):
        return None
    if wait.isdecimal():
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
def also(error, *bases):
    """The class that is *error* and each of *bases*, with the name of *error*.

    A base that two C layouts forbid, and each one after it, is left out.
    """
    extra = tuple(b for b in bases if not issubclass(error, b))
    while extra:
        try:
            return type(error.__name__, (error, *extra),
                        {"__module__": error.__module__, "_joins": (error, extra)})
        except TypeError:
            extra = extra[:-1]
    return error


def _copy(error, bases, args, state):
    kind = also(error, *bases)
    layout = OSError if issubclass(kind, OSError) else BaseException
    out = layout.__new__(kind, *args)
    out.args = args
    for name, value in state.items():
        setattr(out, name, value)  # errno is not kept in __dict__
    return out


def _state(error):
    state = dict(error.__dict__)
    if getattr(error, "errno", None) is not None:
        state["errno"] = error.errno
    return state


def _json_too(error, response=None):
    """*error*, which ``except json.JSONDecodeError`` catches too."""
    public, bases = getattr(type(error), "_joins", (type(error), ()))
    out = _copy(public, (*bases, json.JSONDecodeError), error.args, _state(error))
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
    out = also(Unavailable, base, type(error))(f"no reply for {what} ({name})")
    out.request = getattr(error, "request", None)
    out.response = getattr(error, "response", None)
    for extra in ("errno", "code"):
        if getattr(error, extra, None) is not None:
            setattr(out, extra, getattr(error, extra))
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


def of_transport(out, error):
    """*out* for a transport error that carries a refusal reply, as a
    ``raise_for_status`` hook gives it: it is also what the transport raised."""
    public, bases = getattr(type(out), "_joins", (type(out), ()))
    return _copy(public, (*bases, type(error)), out.args, _state(out))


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
        except BAD_REPLY as exc:
            error = exc
            LOG.warning("skipped a %s that cannot be read (%s)", what, type(exc).__name__)
    if error is not None and not out:
        raise also(UnreadableReply, type(error))(f"no {what} of the reply can be read") from error
    return out
