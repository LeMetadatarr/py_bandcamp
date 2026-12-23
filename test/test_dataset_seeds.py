"""The start of ``dataset.export_jsonl`` without seeds. Saved search pages."""
from pathlib import Path

import pytest
import requests

from py_bandcamp import dataset
from py_bandcamp.session import get_session, set_session

FIXTURES = Path(__file__).parent / "fixtures"
GENRES = ["electronic", "hip-hop", "jazz", "metal", "folk"]
# the first three bands (not labels) of each saved search page, one of each genre in turn
BANDS = [f"https://{host}" for host in (
    "electronic-gems.bandcamp.com", "bombhiphop.bandcamp.com", "jazzinbritain.co.uk",
    "metalonmetalrecords.bandcamp.com", "folkreels.bandcamp.com",
    "electronicemergencies.bandcamp.com", "everybodyshiphop.bandcamp.com", "jazzspastiks.bandcamp.com",
    "gametal.bandcamp.com", "liturgicalfolk.bandcamp.com",
    "electronicexplorations.bandcamp.com", "dojohiphop.bandcamp.com", "jazzsabbath.bandcamp.com",
    "metroidmetal.bandcamp.com", "forfolkssake.bandcamp.com")]
# a band without releases: the mark that every saved band page has
BAND_PAGE = '<html><body><p id="band-name-location"><span class="title">Somebody</span></p></body></html>'
CHALLENGE = "<html><head><title>Client Challenge</title></head><body></body></html>"


class Reply:
    ok, status_code, headers = True, 200, {}

    def __init__(self, text):
        self.text, self.content = text, text.encode()


@pytest.fixture
def site():
    """A Bandcamp of saved search pages. ``site(failed)`` makes the searches of *failed* genres fail."""
    original = get_session()

    def site(failed=()):
        searches, bands = [], []
        failed_with = dict(failed)

        class Session:
            def get(self, url, params=None, **kwargs):
                if url != "https://bandcamp.com/search":
                    bands.append(url.rstrip("/"))
                    return Reply(BAND_PAGE)
                searches.append(params)
                fault = failed_with.get(params["q"])
                if isinstance(fault, Exception):
                    raise fault
                return Reply(fault or (FIXTURES / f"search_{params['q']}.html").read_text("utf-8"))

        set_session(Session())
        return searches, bands

    yield site
    set_session(original)


def harvest(tmp_path, **kwargs):
    return dataset.export_jsonl(tmp_path / "bandcamp.jsonl", delay=0, **kwargs)


def crawled(addresses):
    return [url for url in dict.fromkeys(addresses) if url.count("/") == 2]


def test_a_harvest_without_seeds_starts_from_bands_of_each_genre(site, tmp_path, caplog):
    searches, bands = site()
    assert harvest(tmp_path) == 15
    assert searches == [{"page": 1, "q": genre, "item_type": "b"} for genre in GENRES]
    assert crawled(bands) == BANDS
    assert not caplog.records


def test_max_artists_takes_the_genres_evenly(site, tmp_path):
    _, bands = site()
    assert harvest(tmp_path, max_artists=5) == 5
    assert crawled(bands) == BANDS[:5]


def test_a_later_run_starts_from_bands_that_were_not_read(site, tmp_path):
    site()
    harvest(tmp_path, max_artists=5)
    _, bands = site()
    harvest(tmp_path, max_artists=5)
    assert len(crawled(bands)) == 5 and not set(crawled(bands)) & set(BANDS[:5])


def test_a_blocked_search_costs_its_genre_and_names_the_solver(site, tmp_path, caplog):
    _, bands = site({"jazz": CHALLENGE})
    assert harvest(tmp_path) == 12
    assert crawled(bands) == [url for url in BANDS if "jazz" not in url]
    [warning] = [r.getMessage() for r in caplog.records]
    assert "jazz" in warning and "PYBANDCAMP_TRANSPORT=unblock" in warning
    assert "PYBANDCAMP_FLARESOLVERR_URL" in warning and "PYBANDCAMP_FLARESOLVERR_FALLBACK=1" in warning


def test_a_search_that_gets_no_answer_costs_its_genre(site, tmp_path, caplog):
    site({"metal": requests.ConnectionError("no network")})
    assert harvest(tmp_path) == 12
    [warning] = [r.getMessage() for r in caplog.records]
    assert "metal" in warning and "FLARESOLVERR" not in warning


def test_when_each_search_fails_the_warning_says_how_to_give_seeds(site, tmp_path, caplog):
    site({genre: CHALLENGE for genre in GENRES})
    assert harvest(tmp_path) == 0
    messages = [r.getMessage() for r in caplog.records]
    assert len(messages) == 6 and "--seeds" in messages[-1]


def test_seeds_of_the_caller_need_no_search(site, tmp_path, caplog):
    searches, bands = site()
    assert harvest(tmp_path, seeds=["https://a.bandcamp.com"]) == 1
    assert searches == [] and crawled(bands) == ["https://a.bandcamp.com"] and not caplog.records


def test_when_earlier_runs_read_all_the_bands_the_warning_says_so(site, tmp_path, caplog):
    site()
    seen = set()
    while harvest(tmp_path, seen=seen):
        caplog.clear()
    assert "earlier runs already read all the bands" in caplog.records[-1].getMessage()
    assert "--seeds" in caplog.records[-1].getMessage()


def test_a_search_that_gives_an_unknown_page_warns(site, tmp_path, caplog):
    site({"folk": "<html><body><h1>Back soon</h1></body></html>"})
    assert harvest(tmp_path) == 12
    [warning] = [r.getMessage() for r in caplog.records]
    assert "folk" in warning and "gave no band" in warning
