"""A harvest that is stopped and run again: no row twice, no band lost. Made-up pages."""
import json
import logging
import os
from pathlib import Path

import pytest
import requests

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


class Away(Site):
    """The network is gone from request number *at* on."""

    def get(self, url, **kwargs):
        self.asked += 1
        if self.asked >= self.at:
            if self.error == 403:
                reply = Reply("")
                reply.ok, reply.status_code = False, 403
                return reply
            raise self.error("gone")
        return Reply(page(url.rstrip("/")))


@pytest.mark.parametrize("error", [requests.ConnectionError, requests.Timeout, 403],
                         ids=["no-connection", "timeout", "403"])
@pytest.mark.parametrize("at", range(1, 16))
def test_a_network_that_goes_away_loses_no_band(use, tmp_path, at, error):
    out = tmp_path / "rows.jsonl"
    use(Away(at, error))
    harvest(out)
    use(Site())
    harvest(out)
    assert sorted(names(out)) == list("abcde")
    assert not Path(f"{out}.next").exists()


def test_the_run_says_how_many_addresses_wait(use, tmp_path, caplog):
    out = tmp_path / "rows.jsonl"
    use(Away(1, requests.ConnectionError))
    with caplog.at_level(logging.WARNING, "py_bandcamp.dataset"):
        assert harvest(out) == 0
    waiting = [r.getMessage() for r in caplog.records if "wait in" in r.getMessage()]
    assert waiting == [f"2 addresses wait in {out}.next for the next run"]
    assert Path(f"{out}.next").read_text().split() == SEEDS


def test_an_address_without_a_page_does_not_wait(use, tmp_path):
    class Gone(Site):
        def get(self, url, **kwargs):
            reply = Reply("")
            reply.ok, reply.status_code = False, 404
            return reply

    use(Gone())
    out = tmp_path / "rows.jsonl"
    assert harvest(out) == 0 and not Path(f"{out}.next").exists()


@pytest.mark.parametrize("suffix", [".seen", ".next"])
def test_a_state_file_is_replaced_in_one_step(use, tmp_path, monkeypatch, suffix):
    out = tmp_path / "rows.jsonl"
    state = Path(f"{out}{suffix}")
    state.write_text("https://z.bandcamp.com\n")
    use(Away(1, requests.ConnectionError))

    real = os.replace

    def stopped(source, target):
        if str(target).endswith(suffix):
            raise KeyboardInterrupt
        real(source, target)

    monkeypatch.setattr(os, "replace", stopped)
    with pytest.raises(KeyboardInterrupt):
        harvest(out)
    assert state.read_text() == "https://z.bandcamp.com\n"
    assert not list(tmp_path.glob("*.tmp"))


def test_a_linked_state_file_stays_a_link(use, tmp_path):
    real = tmp_path / "kept"
    real.write_text("")
    link = tmp_path / "rows.jsonl.seen"
    link.symlink_to(real)
    use(Site())
    harvest(tmp_path / "rows.jsonl")
    assert link.is_symlink() and "https://a.bandcamp.com" in real.read_text()


@pytest.mark.parametrize("content", [b"\xff\xfe\x00a", b"\x00" * 8], ids=["binary", "zeros"])
@pytest.mark.parametrize("suffix", [".seen", ".next"])
def test_a_state_file_that_is_not_text_is_named(use, tmp_path, suffix, content):
    out = tmp_path / "rows.jsonl"
    Path(f"{out}{suffix}").write_bytes(content)
    use(Site())
    with pytest.raises(ValueError, match=f"rows.jsonl{suffix} is not a text file"):
        harvest(out)


# a limit below the graph, so that both files are written
@pytest.mark.parametrize("limit", range(1, 5))
def test_a_failed_second_state_write_loses_no_band(use, tmp_path, monkeypatch, limit):
    out = tmp_path / "rows.jsonl"
    use(Site())
    real, writes = os.replace, []

    def full(source, target):
        writes.append(target)
        if len(writes) == 2:
            raise OSError("disk full")
        real(source, target)

    monkeypatch.setattr(os, "replace", full)
    with pytest.raises(OSError):
        harvest(out, max_artists=limit)
    monkeypatch.setattr(os, "replace", real)
    harvest(out)
    assert set(names(out)) == set("abcde")


def test_a_linked_next_file_with_nothing_left_is_emptied(use, tmp_path):
    real = tmp_path / "kept"
    real.write_text("https://d.bandcamp.com\n")
    link = tmp_path / "rows.jsonl.next"
    link.symlink_to(real)
    use(Site())
    harvest(tmp_path / "rows.jsonl")
    assert link.is_symlink() and real.read_text() == ""


@pytest.mark.parametrize("suffix", [".seen", ".next"])
def test_a_link_into_no_folder_fails_before_the_harvest(use, tmp_path, suffix):
    Path(f"{tmp_path}/rows.jsonl{suffix}").symlink_to(tmp_path / "nowhere" / "state")
    site = Site()
    use(site)
    with pytest.raises(FileNotFoundError, match=f"rows.jsonl{suffix} is a link to"):
        dataset.export_jsonl(tmp_path / "rows.jsonl", delay=0)
    assert site.asked == 0 and not (tmp_path / "rows.jsonl").exists()
