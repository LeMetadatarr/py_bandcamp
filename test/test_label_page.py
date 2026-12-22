"""Release grids of label pages, and tracks and albums with missing fields.

``fixtures/label_music_grid.html`` is the music grid of sargenthouse.bandcamp.com/music:
16 list items, and 202 more releases in ``data-client-items``.
"""
import html
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from py_bandcamp import BandCamp
from py_bandcamp.models import BandcampAlbum, BandcampArtist, BandcampTrack
from py_bandcamp.utils import get_stream_data

LABEL = "https://sargenthouse.bandcamp.com"
GRID = (Path(__file__).parent / "fixtures" / "label_music_grid.html").read_text()


def _item(href, title):
    return f'<a href="{href}"><p class="title">{title}</p></a>'


def test_label_page_gives_every_release_once_in_page_order():
    albums, singles = BandcampArtist.albums_from_page(GRID, LABEL, include_singles=True)
    assert len(albums) + len(singles) == 218
    assert len({r.url for r in albums + singles}) == 218
    assert [a.title for a in albums[:2]] == ["Nine", "...And the Battle Begun (20th Anniversary Edition)"]


def test_label_page_release_from_list_item():
    single = BandcampArtist.albums_from_page(GRID, LABEL, include_singles=True)[1][0]
    assert single.url == ("https://howtodresswellmusic.bandcamp.com/track/the-only-true-joy-on-earth"
                          "-nick-le-n-true-joy-4am-mix?label=3074265780&tab=music")
    assert single.title == "The Only True Joy on Earth (Nick León True Joy 4am Mix)"
    assert single.artist == "How To Dress Well, Nick León"


def test_label_page_release_from_client_items():
    albums = BandcampArtist.albums_from_page(GRID, LABEL)
    album = next(a for a in albums if a.title == "I Am Toward You")
    assert album.url == ("https://howtodresswellmusic.bandcamp.com/album/i-am-toward-you"
                         "?label=3074265780&tab=music")
    assert album.data["artist"] == "How To Dress Well"
    assert album.image == "https://f4.bcbits.com/img/a0724317420_2.jpg"


def test_label_page_lazy_image_is_the_real_image():
    albums = BandcampArtist.albums_from_page(GRID, LABEL)
    assert not [a.image for a in albums if not a.image.startswith("https://")]


def test_relative_and_absolute_links_and_repeats():
    client = [{"page_url": "/album/one", "title": "One", "type": "album", "art_id": None},
              {"page_url": "/track/two", "title": "Two", "type": "track", "art_id": None}]
    page = (f'<ol data-client-items="{html.escape(json.dumps(client))}"></ol>'
            + _item("https://other.bandcamp.com/album/x", "X") + _item("/album/one?tab=music", "One"))
    albums, singles = BandcampArtist.albums_from_page(page, LABEL + "/music", include_singles=True)
    assert [a.url for a in albums] == ["https://other.bandcamp.com/album/x", LABEL + "/album/one?tab=music"]
    assert [s.url for s in singles] == [LABEL + "/track/two"]


def _page(ld, tralbum):
    return (f'<html data-tralbum="{html.escape(json.dumps(tralbum))}">'
            f'<script type="application/ld+json">{json.dumps(ld)}</script></html>')


NO_FILE = _page({"@id": LABEL + "/track/t", "name": "T"}, {"trackinfo": [{"file": None, "duration": 3.5}]})


def test_track_with_null_file_has_no_stream():
    with patch("py_bandcamp.models.requests") as m:
        m.get.return_value.text = NO_FILE
        track = BandcampTrack.from_url(LABEL + "/track/t")
    assert (track.title, track.stream, track.duration) == ("T", None, 3)


def test_stream_data_with_null_file_has_no_stream():
    with patch("py_bandcamp.utils.requests") as m:
        m.get.return_value.text = NO_FILE
        assert "stream" not in get_stream_data(LABEL + "/track/t")


def test_album_without_keywords_has_none():
    page = _page({"@id": LABEL + "/album/a", "name": "A"}, {})
    assert BandcampAlbum.data_from_page(page, LABEL + "/album/a")["keywords"] == []


def test_search_result_with_empty_tags_has_no_tags():
    page = "".join(
        f'<li class="searchresult"><div class="itemtype">{kind}</div><div class="heading">'
        f'<a href="{LABEL}/{kind}">X</a></div><div class="subhead">by B</div><div class="tags">tags:</div></li>'
        for kind in ("ALBUM", "TRACK", "ARTIST", "LABEL"))
    with patch("py_bandcamp.models.requests"):
        found = BandCamp.parse_search_page(page, labels=True)
    assert [x.data["tags"] for x in found] == [[], [], [], []]


@pytest.mark.parametrize("raw", ["", "null", '[{"page_url": "/album/b", "ti', "{}"])
def test_unreadable_client_items_leave_the_listed_releases(raw, caplog):
    page = f'<ol data-client-items="{html.escape(raw)}"></ol>' + _item("/album/a", "A")
    assert [a.title for a in BandcampArtist.albums_from_page(page, LABEL)] == ["A"]
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_a_bad_client_item_is_skipped_alone(caplog):
    client = [{"page_url": "/album/no-title"}, None, {"title": "no url"}, {"page_url": "/album/null", "title": None},
              {"page_url": "/album/b", "title": "B", "art_id": "7"}]
    page = f'<ol data-client-items="{html.escape(json.dumps(client))}"></ol>' + _item("/album/a", "A")
    assert [a.title for a in BandcampArtist.albums_from_page(page, LABEL)] == ["A", "B"]
    assert [r.levelname for r in caplog.records] == ["WARNING"] * 4


def test_a_grid_without_artist_names_gives_no_artist():
    client = [{"page_url": "/album/b", "title": "B", "artist": None}, {"page_url": "/track/c", "title": "C"}]
    page = (f'<div id="band-name-location"><span class="title">Owner</span></div>'
            f'<ol data-client-items="{html.escape(json.dumps(client))}"></ol>' + _item("/album/a", "A") + _item("/track/d", "D"))
    albums, singles = BandcampArtist.albums_from_page(page, LABEL, include_singles=True)
    assert [("artist" in r.data) for r in albums + singles] == [False] * 4


def test_scheme_and_final_slash_do_not_make_a_second_release():
    client = [{"page_url": "https://a.bandcamp.com/album/x", "title": "X"}, {"page_url": "/album/y/", "title": "Y"}]
    page = f'<ol data-client-items="{html.escape(json.dumps(client))}"></ol>' + _item("/album/x/", "X") + _item("/album/y", "Y")
    albums = BandcampArtist.albums_from_page(page, "http://a.bandcamp.com")
    assert [a.url for a in albums] == ["http://a.bandcamp.com/album/x/", "http://a.bandcamp.com/album/y"]
