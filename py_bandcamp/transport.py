"""Pluggable HTTP transport for py_bandcamp.

By default we use a plain :class:`requests.Session` with a realistic
User-Agent. The Bandcamp search endpoint is currently fronted by a Fastly
bot challenge that rejects vanilla ``requests`` traffic on TLS-fingerprint
grounds — set ``PYBANDCAMP_TRANSPORT=curl_cffi`` (and install the
``[stealth]`` extra) to route through ``curl_cffi`` impersonating Chrome,
which does not always pass the challenge.

Selection rules for :func:`default_session`:

* ``PYBANDCAMP_TRANSPORT=curl_cffi`` AND ``curl_cffi`` is importable
  → ``curl_cffi.requests.Session(impersonate="chrome")``.
* ``PYBANDCAMP_TRANSPORT=unblock``
  → ``unblock_requests.CloudflareSession``; ImportError if not installed.
* otherwise → ``requests.Session`` with a Chrome-ish ``User-Agent``.

The env var is read on each call so tests can flip it at runtime.
"""
from __future__ import annotations

import os
import re

import requests

from py_bandcamp.errors import BandcampBlocked, of_transport, status_error, unreachable

# Realistic Chrome desktop UA — the default ``python-requests/X.Y`` UA is
# the easiest single signal a bot wall keys off of.
_DEFAULT_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


# names that requests and curl_cffi give a wrong URL or header
_CALLER_FAULTS = frozenset(("MissingSchema", "InvalidSchema", "InvalidURL", "InvalidHeader"))


_CHALLENGE = re.compile(rb"<title\s*>\s*client\s+challenge\s*</title\s*>", re.IGNORECASE)


def _check_not_blocked(response):
    """Raise :class:`BandcampBlocked` for a refusal status or a challenge page."""
    if response.status_code in (403, 429, 503):
        raise BandcampBlocked(f"Bandcamp refused the request (HTTP {response.status_code})", response)
    content = response.content
    challenge = (isinstance(content, bytes) and _CHALLENGE.search(content[:8192])
                 and b"searchresult" not in content)
    headers = getattr(response, "headers", None) or {}
    if challenge or headers.get("cf-mitigated") == "challenge":
        raise BandcampBlocked("Bandcamp served a bot challenge; see docs/transport.md for the transports", response)


def fetch(http, url, **kwargs):
    """``http.get(url)``, with a failed request or reply raised as an error of the package."""
    what = url.split("?")[0]
    try:
        response = http.get(url, **kwargs)
    except BandcampBlocked:
        raise
    except OSError as error:  # the errors of requests and of curl_cffi
        if any(kind.__name__ in _CALLER_FAULTS for kind in type(error).__mro__):
            raise  # a wrong argument, not an outage
        status = getattr(getattr(error, "response", None), "status_code", None)
        if isinstance(status, int) and status >= 400:
            try:
                _check_not_blocked(error.response)
                out = status_error(error.response, what)
            except BandcampBlocked as blocked:
                out = blocked
            raise of_transport(out, error) from error
        out = unreachable(what, error)
        out.status = None  # a status below 400 on an error is no answer
        raise out from error
    _check_not_blocked(response)
    if not response.ok:
        raise status_error(response, what)
    return response


def _make_requests_session():
    s = requests.Session()
    # ``requests.Session`` ships with ``python-requests/X.Y`` as the UA,
    # which is the single easiest signal a bot wall keys off — overwrite
    # rather than ``setdefault``.
    s.headers["User-Agent"] = _DEFAULT_UA
    return s


def _make_curl_cffi_session():
    """Return a ``curl_cffi`` Session impersonating Chrome.

    Raises :class:`ImportError` if ``curl_cffi`` isn't installed — callers
    should catch this and fall back to the plain ``requests`` session.
    """
    from curl_cffi import requests as curl_requests  # type: ignore

    return curl_requests.Session(impersonate="chrome")


def _make_unblock_session():
    """Return a ``CloudflareSession`` that raises what this package raises."""
    try:
        from unblock_requests import CloudflareSession
    except ImportError as e:
        raise ImportError("PYBANDCAMP_TRANSPORT=unblock needs unblock_requests: "
                          "uv pip install --prerelease=allow 'py_bandcamp[stealth]' "
                          "(without uv: pip install --pre 'py_bandcamp[stealth]')") from e

    class Session(CloudflareSession):
        def request(self, method, url, **kwargs):
            try:
                return super().request(method, url, **kwargs)
            except requests.RequestException:
                raise
            except OSError as e:  # curl_cffi errors
                error = requests.Timeout if "Timeout" in type(e).__name__ else requests.ConnectionError
                raise error(e) from e
            except RuntimeError as e:
                if not str(e).endswith("challenge served"):
                    raise
                raise BandcampBlocked(f"Bandcamp {e}: {url}") from e

    # without an explicit mode the package reads PYBANDCAMP_TRANSPORT as its own
    return Session(mode="curl_cffi", env_prefix="PYBANDCAMP")


def default_session():
    """Build the default HTTP session per the env-var contract.

    Returns a session-shaped object exposing ``get``/``post``/etc.
    """
    transport = os.environ.get("PYBANDCAMP_TRANSPORT", "").strip().lower()
    if transport == "unblock":
        return _make_unblock_session()
    if transport == "curl_cffi":
        try:
            return _make_curl_cffi_session()
        except ImportError:
            # curl_cffi requested but not installed — fall through to
            # plain requests so the user isn't hard-blocked.
            pass
    return _make_requests_session()
