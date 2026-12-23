"""A blocked artist page raises instead of giving an empty artist."""
from unittest.mock import MagicMock

import pytest

from py_bandcamp import BandcampBlocked, session
from py_bandcamp.models import BandcampArtist


@pytest.fixture
def reply():
    """Install a global session that gives one reply, or raises one error."""
    original = session.SESSION

    def install(status=200, text="<html></html>", error=None):
        response = MagicMock(status_code=status, ok=status < 400, text=text, content=text.encode())
        fake = MagicMock()
        fake.get.side_effect = error
        fake.get.return_value = response
        session.set_session(fake)

    yield install
    session.set_session(original)


@pytest.mark.parametrize("status, text", [
    (403, ""), (429, ""), (503, ""),
    (200, "<html><title>Client Challenge</title></html>"),
])
def test_blocked_artist_page_raises(reply, status, text):
    reply(status, text)
    with pytest.raises(BandcampBlocked):
        BandcampArtist.from_url("https://a.bandcamp.com")


def test_block_raised_by_the_session_is_not_swallowed(reply):
    reply(error=BandcampBlocked("challenge"))
    with pytest.raises(BandcampBlocked):
        BandcampArtist.from_url("https://a.bandcamp.com")


def test_missing_artist_page_is_not_a_block(reply):
    reply(404)
    assert BandcampArtist.from_url("https://a.bandcamp.com").band_id is None
