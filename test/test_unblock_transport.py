"""Session selection with and without the optional ``unblock_requests`` package."""
import sys
import types

import pytest
import requests

from py_bandcamp import BandCamp, BandcampBlocked
from py_bandcamp.transport import default_session


class FakeCloudflare(requests.Session):
    def __init__(self, **kwargs):
        super().__init__()
        self.kwargs = kwargs


def _install(monkeypatch, cls):
    module = types.ModuleType("unblock_requests")
    module.CloudflareSession = cls
    monkeypatch.setitem(sys.modules, "unblock_requests", module)


def _remove(monkeypatch):
    monkeypatch.setitem(sys.modules, "unblock_requests", None)


def test_extra_present_selects_cloudflare_session(monkeypatch):
    monkeypatch.delenv("PYBANDCAMP_TRANSPORT", raising=False)
    _install(monkeypatch, FakeCloudflare)
    session = default_session()
    assert isinstance(session, FakeCloudflare)
    assert session.kwargs == {"env_prefix": "PYBANDCAMP", "wayback_fallback": False}
    assert session.headers["User-Agent"].startswith("Mozilla/5.0 (X11; Linux x86_64)")

def test_extra_absent_selects_fallback(monkeypatch):
    monkeypatch.delenv("PYBANDCAMP_TRANSPORT", raising=False)
    _remove(monkeypatch)
    session = default_session()
    assert type(session) is requests.Session
    assert "python-requests" not in session.headers["User-Agent"]

def test_construction_error_is_not_hidden(monkeypatch):
    class Broken(requests.Session):
        def __init__(self, **kwargs):
            raise ValueError("bad configuration")

    monkeypatch.delenv("PYBANDCAMP_TRANSPORT", raising=False)
    _install(monkeypatch, Broken)
    with pytest.raises(ValueError, match="bad configuration"):
        default_session()


def test_curl_cffi_env_wins_over_cloudflare(monkeypatch):
    marker = object()
    curl = types.ModuleType("curl_cffi")
    curl.requests = types.ModuleType("curl_cffi.requests")
    curl.requests.Session = lambda **kwargs: marker
    monkeypatch.setitem(sys.modules, "curl_cffi", curl)
    monkeypatch.setitem(sys.modules, "curl_cffi.requests", curl.requests)
    monkeypatch.setenv("PYBANDCAMP_TRANSPORT", "curl_cffi")
    _install(monkeypatch, FakeCloudflare)
    assert default_session() is marker


def test_explicit_other_transport_skips_cloudflare(monkeypatch):
    monkeypatch.setenv("PYBANDCAMP_TRANSPORT", "requests")
    _install(monkeypatch, FakeCloudflare)
    assert type(default_session()) is requests.Session


def test_injected_session_wins(monkeypatch):
    def forbidden(**kwargs):
        raise AssertionError("a default session was built")

    _install(monkeypatch, forbidden)
    mine = requests.Session()
    assert BandCamp(session=mine)._session is mine


class Challenged(FakeCloudflare):
    """A blocked fetch: an archived page with the Wayback fallback, else an error."""

    def request(self, method, url, **kwargs):
        if not self.kwargs["wayback_fallback"]:
            raise RuntimeError(self.message)
        archived = requests.Response()
        archived.status_code = 200
        archived._content = b"<html></html>"
        return archived


@pytest.mark.parametrize("message", ["Cloudflare challenge served", "bot challenge served"])
def test_challenge_raises_bandcamp_blocked(monkeypatch, message):
    monkeypatch.delenv("PYBANDCAMP_TRANSPORT", raising=False)
    monkeypatch.setattr(Challenged, "message", message, raising=False)
    _install(monkeypatch, Challenged)
    with pytest.raises(BandcampBlocked):
        list(BandCamp(session=default_session()).search_albums("x"))


def test_other_runtime_error_is_not_a_block(monkeypatch):
    monkeypatch.delenv("PYBANDCAMP_TRANSPORT", raising=False)
    monkeypatch.setattr(Challenged, "message", "something else", raising=False)
    _install(monkeypatch, Challenged)
    with pytest.raises(RuntimeError) as caught:
        default_session().get("http://bandcamp.invalid")
    assert not isinstance(caught.value, BandcampBlocked)
