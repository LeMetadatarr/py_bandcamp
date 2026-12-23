"""``PYBANDCAMP_TRANSPORT``: the default session is unchanged, ``unblock`` is opt-in."""
import sys
import types

import pytest
import requests
import unblock_requests.session as unblock

from py_bandcamp import BandCamp, BandcampBlocked
from py_bandcamp.transport import _DEFAULT_UA, default_session

VAR = "PYBANDCAMP_TRANSPORT"
CHALLENGE = b"<html><head><title>Just a moment...</title></head></html>"
ARCHIVED = "<html>archived</html>"


def _page(content, status=200):
    response = requests.Response()
    response.status_code = status
    response._content = content
    response._content_consumed = True
    response.headers["Content-Type"] = "text/html"
    return response


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """A clean environment, no curl_cffi, and a Wayback Machine that always has a page."""
    for suffix in ("TRANSPORT", "WAYBACK_FALLBACK", "FLARESOLVERR_URL", "FLARESOLVERR_FALLBACK"):
        monkeypatch.delenv(VAR.replace("TRANSPORT", suffix), raising=False)
    monkeypatch.setitem(sys.modules, "curl_cffi", None)
    monkeypatch.setattr(unblock, "wayback_html", lambda *a, **k: ARCHIVED)


def _network(monkeypatch, result):
    """Make the unblock session's live request return or raise *result*."""
    def live(self, method, url, **kwargs):
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(unblock.CloudflareSession, "_via_curl", live)


def _unblock(monkeypatch):
    monkeypatch.setenv(VAR, "unblock")
    return default_session()


def _fake_curl(monkeypatch, session):
    curl = types.ModuleType("curl_cffi")
    curl.requests = types.ModuleType("curl_cffi.requests")
    curl.requests.Session = session
    curl.BrowserType = [types.SimpleNamespace(value="firefox120")]
    monkeypatch.setitem(sys.modules, "curl_cffi", curl)
    monkeypatch.setitem(sys.modules, "curl_cffi.requests", curl.requests)


@pytest.mark.parametrize("installed", [True, False])
@pytest.mark.parametrize("value", [None, "", "requests", "flaresolverr", "browserless", "wayback"])
def test_default_session_does_not_depend_on_the_package(monkeypatch, installed, value):
    if not installed:
        monkeypatch.setitem(sys.modules, "unblock_requests", None)
    if value is not None:
        monkeypatch.setenv(VAR, value)
    session = default_session()
    assert type(session) is requests.Session
    assert session.headers["User-Agent"] == _DEFAULT_UA


def test_unblock_without_the_package_names_the_extra(monkeypatch):
    monkeypatch.setitem(sys.modules, "unblock_requests", None)
    with pytest.raises(ImportError, match=r"py_bandcamp\[stealth\]"):
        _unblock(monkeypatch)


def test_unblock_is_not_read_as_a_mode_of_the_package(monkeypatch):
    _network(monkeypatch, _page(b"live"))
    monkeypatch.setattr(requests.Session, "request",
                        lambda *a, **k: pytest.fail("the package fell back to plain requests"))
    assert _unblock(monkeypatch).get("http://site.invalid").content == b"live"


@pytest.mark.parametrize("raised, expected", [
    (type("ConnectionError", (OSError,), {})(), requests.ConnectionError),
    (type("ReadTimeout", (OSError,), {})(), requests.Timeout),
    (requests.ConnectionError(), requests.ConnectionError),
])
def test_failed_request_raises_and_returns_no_archived_page(monkeypatch, raised, expected):
    _network(monkeypatch, raised)
    with pytest.raises(expected):
        _unblock(monkeypatch).get("http://site.invalid")


def test_challenge_raises_the_client_error(monkeypatch):
    _network(monkeypatch, _page(CHALLENGE))
    with pytest.raises(BandcampBlocked):
        _unblock(monkeypatch).get("http://site.invalid")


def test_wayback_is_on_only_when_asked(monkeypatch):
    _network(monkeypatch, _page(CHALLENGE))
    monkeypatch.setenv(VAR.replace("TRANSPORT", "WAYBACK_FALLBACK"), "1")
    assert _unblock(monkeypatch).get("http://site.invalid").text == ARCHIVED


def test_flaresolverr_fallback_solves_a_blocked_page(monkeypatch):
    _network(monkeypatch, _page(CHALLENGE))
    monkeypatch.setattr(unblock.CloudflareSession, "_via_flaresolverr",
                        lambda self, url, proxy=None: _page(b"solved"))
    monkeypatch.setenv(VAR.replace("TRANSPORT", "FLARESOLVERR_URL"), "http://solver.invalid")
    monkeypatch.setenv(VAR.replace("TRANSPORT", "FLARESOLVERR_FALLBACK"), "1")
    assert _unblock(monkeypatch).get("http://site.invalid").content == b"solved"


def test_curl_cffi_selection_does_not_depend_on_the_package(monkeypatch):
    marker = object()
    _fake_curl(monkeypatch, lambda **kwargs: marker)
    monkeypatch.setenv(VAR, "curl_cffi")
    assert default_session() is marker


def test_search_on_a_challenge_raises_bandcamp_blocked(monkeypatch):
    _network(monkeypatch, _page(CHALLENGE))
    with pytest.raises(BandcampBlocked):
        list(BandCamp(session=_unblock(monkeypatch)).search_albums("x"))


def test_injected_session_wins(monkeypatch):
    monkeypatch.setenv(VAR, "unblock")
    mine = requests.Session()
    assert BandCamp(session=mine)._session is mine
