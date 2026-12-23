"""The default seeds of ``dataset.export_jsonl``. Saved replies only."""
import gzip
import json
from pathlib import Path

import pytest
import yaml

from py_bandcamp import dataset
from py_bandcamp.session import get_session, set_session

CASSETTES = Path(__file__).parent / "cassettes"
BAND = "https://runthejewels.bandcamp.com"


def saved():
    """Each saved reply, by its address without the last slash."""
    pages = {}
    for path in sorted(CASSETTES.glob("*/*.yaml")):
        for interaction in yaml.safe_load(path.read_text(encoding="utf-8"))["interactions"]:
            body = interaction["response"]["body"]["string"]
            body = body.encode() if isinstance(body, str) else body
            body = gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body
            pages[interaction["request"]["uri"].rstrip("/")] = body.decode()
    return pages


PAGES = saved()


class Reply:
    headers = {}

    def __init__(self, text):
        self.text, self.content = text or "", (text or "").encode()
        self.ok, self.status_code = text is not None, 200 if text is not None else 404


@pytest.fixture
def serve():
    original = get_session()

    def serve(page_of):
        asked = []

        class Session:
            def get(self, url, **kwargs):
                asked.append(url.rstrip("/"))
                return Reply(page_of(url.rstrip("/")))

        set_session(Session())
        return asked

    yield serve
    set_session(original)


def saved_site(url):
    # a tag address gives the saved tags page, which is no band
    return PAGES["https://bandcamp.com/tags"] if "/tag/" in url else PAGES.get(url)


def test_a_harvest_without_seeds_starts_from_a_band(serve, tmp_path, caplog):
    asked = serve(saved_site)
    out = tmp_path / "bandcamp.jsonl"
    assert dataset.export_jsonl(out, max_artists=1, delay=0) == 1
    assert json.loads(out.read_text("utf-8"))["name"] == "Run The Jewels"
    assert asked[0] == BAND and "no row" not in caplog.text


def test_the_harvest_goes_on_to_the_recommended_bands(serve, tmp_path):
    asked = serve(saved_site)
    dataset.export_jsonl(tmp_path / "bandcamp.jsonl", max_artists=2, delay=0)
    # a band that the saved album page recommends
    assert "https://jpegmafia.bandcamp.com" in asked


def test_a_harvest_without_seeds_that_finds_no_band_says_how_to_give_them(serve, tmp_path, caplog):
    serve(lambda url: "<html><body><h1>Back soon</h1></body></html>")
    assert dataset.export_jsonl(tmp_path / "bandcamp.jsonl", delay=0) == 0
    assert "no row from the default seed" in caplog.text and "--seeds" in caplog.text


def test_seeds_of_the_caller_give_no_such_warning(serve, tmp_path, caplog):
    serve(saved_site)
    assert dataset.export_jsonl(tmp_path / "bandcamp.jsonl", seeds=["https://bandcamp.com/tag/jazz"], delay=0) == 0
    assert "default seed" not in caplog.text


@pytest.mark.xfail(strict=True, reason="https://github.com/LeMetadatarr/py_bandcamp/issues/66")
def test_an_address_that_answers_404_gives_no_artist(serve, tmp_path):
    serve(lambda url: None)
    assert dataset.export_jsonl(tmp_path / "bandcamp.jsonl", seeds=[BAND], delay=0) == 0
