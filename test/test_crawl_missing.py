"""An address that has no page gives no artist. Offline."""
import logging
from pathlib import Path

import pytest

from py_bandcamp import BandCamp
from py_bandcamp.session import get_session, set_session

# Bandcamp redirects a name that nobody has to this page
SIGNUP = (Path(__file__).parent / "fixtures" / "signup.html").read_text(encoding="utf-8")
# a band without releases: the mark that every saved band page has
BAND = '<html><body><p id="band-name-location"><span class="title">Somebody</span></p></body></html>'
GONE, THERE = "https://gone.bandcamp.com", "https://there.bandcamp.com"


class Reply:
    headers = {}

    def __init__(self, status, text):
        self.status_code, self.ok = status, status < 400
        self.text, self.content = text, text.encode()


@pytest.fixture
def site():
    original = get_session()

    def site(gone):
        class Session:
            def get(self, url, **kwargs):
                return gone if url.startswith(GONE) else Reply(200, BAND)

        set_session(Session())

    yield site
    set_session(original)


@pytest.mark.parametrize("gone", [Reply(404, ""), Reply(410, ""), Reply(200, SIGNUP)],
                         ids=["404", "410", "signup"])
def test_an_address_without_a_page_gives_no_artist_and_the_rest_goes_on(site, gone, caplog):
    site(gone)
    seen = set()
    with caplog.at_level(logging.WARNING):
        names = [entity.name for entity in BandCamp.crawl([GONE, THERE], seen=seen)]
    assert names == ["Somebody"]
    assert GONE in seen and f"crawl skips {GONE}" in caplog.text


def test_a_band_page_with_a_signup_form_is_a_band(site):
    site(Reply(200, BAND.replace("<body>", '<body><form id="signupform"></form>')))
    assert [entity.name for entity in BandCamp.crawl([GONE])] == ["Somebody"]
