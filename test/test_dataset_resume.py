"""A harvest that is stopped and run again: no row twice, no band lost. Made-up pages."""
import json
from pathlib import Path

import pytest

from py_bandcamp import dataset
from py_bandcamp.session import get_session, set_session

# who the albums of each band recommend
GRAPH = {"a": "bc", "b": "d", "c": "", "d": "", "e": ""}
SEEDS = ["https://a.bandcamp.com", "https://e.bandcamp.com"]


def page(url):
    host, _, path = url.removeprefix("https://").partition("/")
    band = host.split(".")[0]
    if path.startswith("album/"):
        items = "".join(
            f'<li class="recommended-album"><a class="album-link" href="https://{other}.bandcamp.com/album/x">'
            f'<span class="release-title">t</span><span class="by-artist">by {other}</span></a></li>'
            for other in GRAPH[band])
        return f'<html><body data-tralbum="{{}}"><div id="recommendations_container"><ul>{items}</ul></div></body></html>'
    return (f'<html><body><p id="band-name-location"><span class="title">{band}</span></p>'
            '<ol id="music-grid"><li><a href="/album/x"><p class="title">X</p></a></li></ol></body></html>')


class Reply:
    ok, status_code, headers = True, 200, {}

    def __init__(self, text):
        self.text, self.content = text, text.encode()


class Site:
    """Raises *error* at request number *at*."""

    def __init__(self, at=None, error=KeyboardInterrupt):
        self.at, self.error, self.asked = at, error, 0

    def get(self, url, **kwargs):
        self.asked += 1
        if self.asked == self.at:
            raise self.error
        return Reply(page(url.rstrip("/")))


@pytest.fixture
def use():
    original = get_session()
    yield set_session
    set_session(original)


def names(path):
    return [json.loads(line)["name"] for line in path.read_text("utf-8").splitlines()]


def harvest(out, **kwargs):
    return dataset.export_jsonl(out, seeds=SEEDS, delay=0, **kwargs)


def test_a_run_reads_the_whole_graph(use, tmp_path):
    site = Site()
    use(site)
    out = tmp_path / "rows.jsonl"
    assert harvest(out) == 5 and sorted(names(out)) == list("abcde")
    assert not Path(f"{out}.next").exists()


# each request of a whole run, so a stop while a band, its albums or its recommendations are read
@pytest.mark.parametrize("at", range(1, 16))
def test_ctrl_c_at_any_request_loses_no_band(use, tmp_path, at):
    out = tmp_path / "rows.jsonl"
    site = Site(at)
    use(site)
    try:
        harvest(out)
    except KeyboardInterrupt:
        pass
    use(Site())
    harvest(out)
    assert sorted(names(out)) == list("abcde")


@pytest.mark.parametrize("error", [KeyboardInterrupt, OSError("disk full")], ids=["ctrl-c", "exception"])
def test_a_stop_after_two_rows(use, tmp_path, monkeypatch, error):
    out = tmp_path / "rows.jsonl"
    use(Site())
    waits = []

    def stop_at_the_second(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            raise error

    monkeypatch.setattr(dataset.time, "sleep", stop_at_the_second)
    with pytest.raises(type(error) if isinstance(error, Exception) else error):
        dataset.export_jsonl(out, seeds=SEEDS, delay=1)
    assert len(names(out)) == 2
    harvest(out)
    assert sorted(names(out)) == list("abcde")


def test_a_row_that_was_not_written_is_read_again(use, tmp_path, monkeypatch):
    out = tmp_path / "rows.jsonl"
    use(Site())
    real, rows = json.dumps, []

    def fails_at_the_third(*args, **kwargs):
        rows.append(1)
        if len(rows) == 3:
            raise OSError("disk full")
        return real(*args, **kwargs)

    monkeypatch.setattr(dataset.json, "dumps", fails_at_the_third)
    with pytest.raises(OSError):
        harvest(out)
    monkeypatch.setattr(dataset.json, "dumps", real)
    harvest(out)
    assert sorted(names(out)) == list("abcde")


def test_a_state_file_that_cannot_be_written_does_not_hide_the_stop(use, tmp_path, monkeypatch, caplog):
    use(Site(at=4))

    def full(self, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", full)
    with pytest.raises(KeyboardInterrupt):
        harvest(tmp_path / "rows.jsonl")
    assert "cannot be written" in caplog.text


def test_a_state_file_that_cannot_be_written_raises_after_a_whole_run(use, tmp_path, monkeypatch):
    use(Site())

    def full(self, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", full)
    with pytest.raises(OSError):
        harvest(tmp_path / "rows.jsonl")
