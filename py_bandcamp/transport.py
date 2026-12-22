"""Pluggable HTTP transport for py_bandcamp.

Without ``unblock_requests`` the default is a plain :class:`requests.Session` with a realistic
User-Agent. The Bandcamp search endpoint is currently fronted by a Fastly
bot challenge that rejects vanilla ``requests`` traffic on TLS-fingerprint
grounds — set ``PYBANDCAMP_TRANSPORT=curl_cffi`` (and install the
``[stealth]`` extra) to route through ``curl_cffi`` impersonating Chrome,
which clears the challenge.

Selection rules for :func:`default_session`:

* ``PYBANDCAMP_TRANSPORT=curl_cffi`` AND ``curl_cffi`` is importable
  → ``curl_cffi.requests.Session(impersonate="chrome")``.
* env var unset AND ``unblock_requests`` is importable
  → ``CloudflareSession`` with a Chrome-ish ``User-Agent``.
* otherwise → ``requests.Session`` with a Chrome-ish ``User-Agent``.

The env var is read on each call so tests can flip it at runtime.
"""
from __future__ import annotations

import os

import requests

# Realistic Chrome desktop UA — the default ``python-requests/X.Y`` UA is
# the easiest single signal a bot wall keys off of.
_DEFAULT_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


class BandcampBlocked(RuntimeError):
    """Bandcamp answered with a refusal or a bot challenge instead of the page."""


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


def default_session():
    """Build the default HTTP session per the env-var contract.

    Returns a session-shaped object exposing ``get``/``post``/etc.
    """
    transport = os.environ.get("PYBANDCAMP_TRANSPORT", "").strip().lower()
    if not transport:
        # No explicit transport requested → prefer unblock_requests'
        # CloudflareSession (curl_cffi impersonation + Wayback fallback) as a
        # drop-in session when available; fall through otherwise.
        try:
            from unblock_requests import CloudflareSession
        except ImportError:
            pass
        else:
            class Session(CloudflareSession):
                """Raise a detected bot challenge as :class:`BandcampBlocked`."""

                def request(self, method, url, **kwargs):
                    try:
                        return super().request(method, url, **kwargs)
                    except RuntimeError as e:
                        if not str(e).endswith("challenge served"):
                            raise
                        raise BandcampBlocked(f"Bandcamp {e}") from e

            # an archived page must not stand in for a live one
            s = Session(env_prefix="PYBANDCAMP", wayback_fallback=False)
            s.headers["User-Agent"] = _DEFAULT_UA
            return s
    if transport == "curl_cffi":
        try:
            return _make_curl_cffi_session()
        except ImportError:
            # curl_cffi requested but not installed — fall through to
            # plain requests so the user isn't hard-blocked.
            pass
    return _make_requests_session()
