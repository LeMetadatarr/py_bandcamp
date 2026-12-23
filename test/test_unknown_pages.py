"""A 200 page that Bandcamp does not serve for a band, album or track."""
import gzip
from pathlib import Path

import pytest
import yaml

from py_bandcamp import BandCamp, UnreadableReply
from py_bandcamp.models import BandcampAlbum, BandcampArtist, BandcampLabel
from py_bandcamp.session import get_session, set_session

HERE = Path(__file__).parent
BAND = "https://a.bandcamp.com"


def recorded(name, part):
    """The body of a saved reply of the cassette *name* whose address ends in *part*."""
    cassette = yaml.safe_load((HERE / "cassettes" / name).read_text(encoding="utf-8"))
    for interaction in cassette["interactions"]:
        if interaction["request"]["uri"].endswith(part):
            body = interaction["response"]["body"]["string"]
            body = body.encode() if isinstance(body, str) else body
            return (gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body).decode()
    raise LookupError(part)


UNKNOWN = ['<html><body><h1>Back soon</h1></body></html>',
           recorded("test_artist_vcr/test_tags_returns_flat_list.yaml", "/tags")]
SIGNUP = (HERE / "fixtures" / "signup.html").read_text(encoding="utf-8")
# a band without releases: the two marks that every saved band page has
EMPTY_BAND = '<html><body><p id="band-name-location"><span class="title">Nobody</span></p></body></html>'


class Reply:
    ok, status_code, headers = True, 200, {}

    def __init__(self, text):
        self.text, self.content = text, text.encode()


@pytest.fixture
def serve():
    original = get_session()

    def serve(text):
        class Session:
            def get(self, url, **kwargs):
                return Reply(text)

        set_session(Session())

    yield serve
    set_session(original)


CALLS = {
    "get_albums": lambda: BandcampArtist.get_albums(BAND),
    "get_singles": lambda: BandcampArtist.get_singles(BAND),
    "recommendations": lambda: BandcampAlbum.get_recommendations(BAND + "/album/x"),
    "lyrics": lambda: BandCamp.get_track_lyrics(BAND + "/track/x"),
    "artist": lambda: BandcampArtist.from_url(BAND).data,
    "label": lambda: BandcampLabel({"url": BAND}).data,
    "roster": lambda: list(BandCamp.get_label_artists(BAND)),
}


@pytest.mark.parametrize("page", UNKNOWN, ids=["plain", "tags"])
@pytest.mark.parametrize("call", CALLS.values(), ids=CALLS)
def test_an_unknown_page_raises(serve, call, page):
    serve(page)
    with pytest.raises(UnreadableReply):
        call()


@pytest.mark.parametrize("page", [SIGNUP, EMPTY_BAND], ids=["signup", "empty-band"])
@pytest.mark.parametrize("name", CALLS)
def test_a_known_page_without_items_stays_empty(serve, name, page):
    serve(page)
    result = CALLS[name]()
    if name == "lyrics":
        assert result == "lyrics unavailable"
    elif name in ("artist", "label"):
        assert result["url"] == BAND
    else:
        assert result == []


ALBUM_PAGE = recorded("test_album_vcr/test_get_recommendations_returns_typed_releases.yaml",
                      "/album/run-the-jewels")


def test_a_saved_album_page_is_known_without_recommendations(serve):
    serve(ALBUM_PAGE.replace('id="recommendations_container"', 'id="gone"'))
    assert BandcampAlbum.get_recommendations(BAND + "/album/x") == []


@pytest.mark.parametrize("kind", ["MusicGroup", "MusicAlbum", "MusicRecording"])
@pytest.mark.parametrize("name", CALLS)
def test_the_ld_json_of_a_music_page_is_a_mark(serve, name, kind):
    serve(f'<html><script type="application/ld+json">{{"@type": "{kind}"}}</script></html>')
    CALLS[name]()


def test_crawl_reads_a_band_again_after_an_unknown_page(serve, caplog):
    seen = set()
    serve(UNKNOWN[0])
    assert list(BandCamp.crawl([BAND], seen=seen)) == [] and BAND not in seen
    assert "crawl skips" in caplog.text
    serve(EMPTY_BAND)
    assert [entity.name for entity in BandCamp.crawl([BAND], seen=seen)] == ["Nobody"]
