"""Each failure raises an error of the client contract. All replies come from a local server."""
import json

import pytest
import requests
from harvestkit.testkit import CASES, FakeSite, check_failures

from py_bandcamp import (
    AccessDenied, BandCamp, BandcampBlocked, BandcampError, NotFound, Unavailable, UnreadableReply, errors,
)
from py_bandcamp.models import BandcampAlbum, BandcampArtist, BandcampLabel, BandcampTrack
from py_bandcamp.session import get_session, set_session
from py_bandcamp.utils import get_stream_data

SITE = "https://a.bandcamp.com"
ALBUM, TRACK = SITE + "/album/one", SITE + "/track/one"
#: A time limit needs a session with a short one; the default stays 30 seconds.
NOT_TIMED = [name for name in CASES if name != "time limit"]
PAGE_GETTERS = {
    "track": lambda: BandcampTrack.from_url(TRACK),
    "stream": lambda: get_stream_data(TRACK),
    "album": lambda: BandcampAlbum.from_url(ALBUM),
    "album tracks": lambda: BandcampAlbum.get_tracks(ALBUM),
    "comments": lambda: BandcampAlbum.get_comments(ALBUM),
}


@pytest.fixture
def site(monkeypatch):
    original = get_session()
    set_session(requests.Session())
    with FakeSite() as site, site.everywhere():
        yield site
    set_session(original)


@pytest.mark.parametrize("name", PAGE_GETTERS)
def test_a_page_getter_keeps_the_contract(site, name):
    # the half body case cuts a good page in two
    data = {"name": "One", "track": {"itemListElement": []}, "description": "x" * 500}
    site.reply("/(album|track)/one", f'<script type="application/ld+json">{json.dumps(data)}</script>')
    check_failures(PAGE_GETTERS[name], errors, site, cases=NOT_TIMED)


#: An empty page is an empty result for these, so another layout is not a case.
FAILED_REQUESTS = ["refused", "429", "500", "503", "block 200", "block 403", "cut body", "401"]


@pytest.mark.parametrize("call", [
    lambda: list(BandCamp.search("x")),
    lambda: BandcampArtist.get_albums(SITE),
    lambda: BandcampArtist.from_url(SITE),
    lambda: BandcampLabel({"url": SITE}),
    lambda: BandcampAlbum.get_recommendations(ALBUM),
    lambda: list(BandCamp.get_label_artists(SITE)),
    lambda: BandCamp().get_track_lyrics(TRACK),
], ids=["search", "albums", "artist", "label", "recommendations", "label artists", "lyrics"])
def test_an_outage_is_never_an_empty_result(site, call):
    check_failures(call, errors, site, cases=FAILED_REQUESTS)


def test_a_deleted_page_is_not_found_with_its_reply(site):
    with pytest.raises(NotFound) as error:
        BandcampAlbum.from_url(ALBUM)
    assert error.value.response.status_code == 404
    assert isinstance(error.value, (ValueError, requests.HTTPError))


def test_what_was_empty_for_a_missing_page_stays_empty(site):
    assert BandcampArtist.get_albums(SITE) == []
    assert BandcampArtist.get_albums(SITE, include_singles=True) == ([], [])
    assert BandcampArtist.from_url(SITE).band_id is None
    assert BandcampAlbum.get_recommendations(ALBUM) == []
    assert list(BandCamp.get_label_artists(SITE)) == []
    assert BandCamp().get_track_lyrics(TRACK) == "lyrics unavailable"


@pytest.mark.parametrize("case, kinds", [
    ("500", (Unavailable, requests.HTTPError, ValueError)),
    ("503", (BandcampBlocked, RuntimeError, ValueError)),
    ("401", (AccessDenied, requests.HTTPError)),
    ("refused", (Unavailable, requests.ConnectionError, ValueError)),
])
def test_an_error_is_caught_by_what_callers_catch(site, case, kinds):
    site.fail(case)
    with pytest.raises(BandcampError) as error:
        BandcampTrack.from_url(TRACK)
    assert all(isinstance(error.value, kind) for kind in kinds)


def test_a_time_limit_is_a_timeout_of_requests(site):
    site.fail("time limit")
    with pytest.raises(requests.Timeout) as error:
        list(BandCamp(timeout=site.time_limit).search("x"))
    assert isinstance(error.value, Unavailable)


class Foreign(Exception):
    """As the session of the Music Assistant provider raises."""


def test_an_error_of_the_session_passes_through():
    class Session(requests.Session):
        def get(self, *args, **kwargs):
            raise Foreign

    original = get_session()
    set_session(Session())
    try:
        for call in (PAGE_GETTERS["album"], lambda: BandcampArtist.from_url(SITE),
                     lambda: list(BandCamp.get_label_artists(SITE))):
            with pytest.raises(Foreign):
                call()
    finally:
        set_session(original)


def result(name, link=True):
    heading = f'<a href="{SITE}/track/{name}">{name}</a>' if link else name
    return f'<li class="searchresult"><div class="itemtype">track</div><div class="heading">{heading}</div></li>'


def test_one_bad_search_result_is_skipped(site, caplog):
    site.reply("/search", result("one") + result("bad", link=False))
    assert [r.work.title for r in BandCamp.search("x", max_pages=1)] == ["one"]
    assert "skipped a search result" in caplog.text


def test_only_bad_search_results_are_unreadable(site):
    site.reply("/search", result("bad", link=False))
    with pytest.raises(UnreadableReply):
        list(BandCamp.search("x", max_pages=1))


def test_one_bad_release_of_a_discography_is_skipped(site):
    site.reply("/", '<a href="/album/one"><p class="title">One</p></a>'
                    '<a href="/album/bad"><div class="art"><img></div><p class="title">Bad</p></a>')
    assert [a.title for a in BandcampArtist.get_albums(SITE)] == ["One"]


@pytest.mark.parametrize("case", ["500", "503", "404"])
def test_a_later_search_page_that_fails_keeps_the_earlier_results(site, case):
    site.reply("/search", result("one"))
    site.fail(case, after=1)
    assert [r.work.title for r in BandCamp.search("x")] == ["one"]


def test_crawl_leaves_a_profile_that_was_not_read_out_of_seen(site):
    site.fail("500")
    seen = set()
    assert list(BandCamp.crawl([SITE], seen=seen)) == []
    assert seen == set()
