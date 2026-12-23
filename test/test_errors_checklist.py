"""The faults that reviews of the clients found, one test each."""
import copy
import json
import pickle

import pytest
import requests

from py_bandcamp import BandCamp, BandcampBlocked, NotFound, Unavailable, UnreadableReply
from py_bandcamp.models import BandcampAlbum
from py_bandcamp.session import get_session, set_session

ALBUM = "https://a.bandcamp.com/album/one"


class Reply:  # a reply object of a caller, with no headers
    def __init__(self, status, content=b""):
        self.status_code, self.content, self.text = status, content, content.decode()
        self.ok = status < 400


class Session:
    def __init__(self, result):
        self.result = result

    def get(self, url, **kwargs):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def use():
    original = get_session()
    yield lambda result: set_session(Session(result))
    set_session(original)


def raised(call, kind=Exception):
    with pytest.raises(kind) as error:
        call()
    return error.value


def album():
    return BandcampAlbum.get_album_data(ALBUM)


def reply(status, headers=None):
    response = requests.Response()
    response.status_code = status
    response.headers.update(headers or {})
    response._content = b""
    return response


@pytest.mark.parametrize("status, kind", [(404, NotFound), (410, NotFound), (429, BandcampBlocked),
                                          (500, Unavailable)])
@pytest.mark.parametrize("error", [requests.HTTPError, requests.TooManyRedirects])
def test_an_error_with_a_reply_keeps_it(use, error, status, kind):
    response = reply(status)
    use(error("hook", response=response))
    out = raised(album, kind)
    assert isinstance(out, error)
    assert (out.status, out.response) == (status, response)
    for other in (copy.copy(out), copy.deepcopy(out), pickle.loads(pickle.dumps(out))):
        assert isinstance(other, error) and isinstance(other, kind) and other.status == status


class CurlError(OSError):  # the shape of the errors of curl_cffi
    def __init__(self, message, code=0, response=None):
        super().__init__(message)
        self.code, self.response = code, response


@pytest.mark.parametrize("status", [0, 200, 302])
def test_a_reply_below_400_is_no_answer(use, status):
    use(CurlError("cut", response=reply(status)))
    out = raised(album, Unavailable)
    assert out.status is None and out.response.status_code == status


@pytest.mark.parametrize("name", ["InvalidURL", "InvalidSchema", "MissingSchema", "InvalidHeader"])
@pytest.mark.parametrize("family", ["curl", "requests"])
def test_a_fault_of_the_caller_is_raised_on(use, name, family):
    error = (getattr(requests.exceptions, name) if family == "requests"
             else type(name, (CurlError, ValueError), {}))("bad")
    use(error)
    assert raised(album) is error


def test_a_retry_after_that_is_no_decimal(use):
    use(reply(503, {"Retry-After": "\u00b2"}))
    assert raised(album, Unavailable).retry_after is None


@pytest.mark.parametrize("status, kind", [(404, NotFound), (503, BandcampBlocked), (500, Unavailable)])
def test_a_reply_without_headers(use, status, kind):
    use(Reply(status))
    assert raised(album, kind).status == status


@pytest.mark.parametrize("body", [b'<script type="application/ld+json">' + b"[" * 100_000 + b"</script>",
                                  b'<script type="application/ld+json">' + b"9" * 5000 + b"</script>"],
                         ids=["deep", "huge"])
def test_a_page_that_python_cannot_read(use, body):
    use(Reply(200, body))
    assert isinstance(raised(album, UnreadableReply), json.JSONDecodeError)


def test_tags_of_an_odd_page_are_also_a_type_error(use):
    use(Reply(200, b'<div id="pagedata" data-blob="[1]"></div>'))
    assert isinstance(raised(BandCamp.tags, UnreadableReply), TypeError)


def result(name):
    return (f'<li class="searchresult"><div class="itemtype">ARTIST</div><div class="heading">'
            f'<a href="https://{name}.bandcamp.com?x=1">{name}</a></div></li>')


def search_two_pages(second):
    """The results of a search with one good page, then *second*; and what it raised."""
    pages = [Reply(200, (result("one") + '<a class="next">next</a>').encode()), second]

    class Pages:
        def get(self, url, params=None, **kwargs):
            page = pages[params["page"] - 1]
            if isinstance(page, Exception):
                raise page
            return page

    set_session(Pages())
    results = BandCamp.search("x")
    assert next(results)
    return raised(lambda: list(results))


def test_a_bad_later_search_page_raises_after_the_first_results(use):
    bad = Reply(200, b'<li class="searchresult"><div class="itemtype">ARTIST</div></li>')
    assert isinstance(search_two_pages(bad), UnreadableReply)


@pytest.mark.parametrize("status", [0, 200])
def test_a_connection_lost_on_a_later_page_raises(use, status):
    error = search_two_pages(CurlError("cut", response=reply(status)))
    assert isinstance(error, Unavailable) and isinstance(error, CurlError)


def test_a_subclass_that_sets_only_the_session(use):
    class Own(BandCamp):
        def __init__(self):
            self._session = None

    use(reply(404))
    assert Own().get_recommendations(ALBUM) == []
