"""An error keeps every class that a caller caught, its status and its wait."""
import copy
import json
import pickle
from email.utils import formatdate

import pytest
import requests
from harvestkit.testkit import FakeSite

from py_bandcamp import BandCamp, BandcampError, NotFound, Unavailable, UnreadableReply, errors
from py_bandcamp.models import BandcampAlbum, BandcampTrack
from py_bandcamp.session import get_session, set_session
from py_bandcamp.utils import get_stream_data

SITE = "https://a.bandcamp.com"
ALBUM = SITE + "/album/one"


def reply(status, headers=None, body=b""):
    response = requests.Response()
    response.status_code = status
    response.headers.update(headers or {})
    response._content = body
    return response


class Session:
    def __init__(self, result):
        self.result, self.limits = result, []

    def get(self, url, **kwargs):
        self.limits.append(kwargs.get("timeout"))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def use():
    original = get_session()

    def use(result):
        session = Session(result)
        set_session(session)
        return session

    yield use
    set_session(original)


def raised(call, kind=BandcampError):
    with pytest.raises(kind) as error:
        call()
    return error.value


def copies(error):
    return copy.copy(error), copy.deepcopy(error), pickle.loads(pickle.dumps(error))


@pytest.mark.parametrize("kind", [
    requests.exceptions.ChunkedEncodingError, requests.exceptions.ContentDecodingError,
    requests.TooManyRedirects, requests.exceptions.SSLError, requests.exceptions.ProxyError,
    requests.ConnectionError, requests.ConnectTimeout, requests.ReadTimeout,
])
def test_no_reply_is_also_the_error_of_requests(use, kind):
    use(kind("no"))
    error = raised(lambda: BandcampAlbum.get_album_data(ALBUM), Unavailable)
    assert isinstance(error, kind) and type(error).__name__ == "Unavailable"
    for other in copies(error):
        assert isinstance(other, kind) and isinstance(other, Unavailable) and str(other) == str(error)


@pytest.mark.parametrize("kind", [requests.exceptions.MissingSchema, requests.exceptions.InvalidURL,
                                  requests.exceptions.InvalidSchema])
def test_a_malformed_url_is_not_unavailable(use, kind):
    use(kind("bad"))
    with pytest.raises(kind) as error:
        BandcampAlbum.get_album_data("x")
    assert not isinstance(error.value, Unavailable)


@pytest.mark.parametrize("status", [400, 404, 406, 408, 410, 451, 401, 429, 500])
def test_each_status_is_on_the_error(use, status):
    use(reply(status))
    error = raised(lambda: BandcampAlbum.get_album_data(ALBUM))
    assert error.status == status
    if status not in (429,):
        assert isinstance(error, requests.HTTPError)
    for other in copies(error):
        assert type(other).__name__ == type(error).__name__ and other.status == status
        assert other.response.status_code == status


def test_408_is_unavailable(use):
    use(reply(408))
    assert isinstance(raised(lambda: BandcampAlbum.get_album_data(ALBUM)), Unavailable)


@pytest.mark.parametrize("value, low, high", [("30", 30, 30), (None, None, None), ("soon", None, None),
                                              (90, 80, 90), (-90, 0, 0)])
def test_retry_after(use, value, low, high):
    if isinstance(value, int):
        value = formatdate(__import__("time").time() + value, usegmt=True)
    use(reply(503, {"Retry-After": value} if value else {}))
    wait = raised(lambda: BandcampAlbum.get_album_data(ALBUM), Unavailable).retry_after
    assert wait is None if low is None else low <= wait <= high


@pytest.mark.parametrize("result", [reply(404), reply(200, body=b"<html>x</html>")],
                         ids=["deleted album", "no ld+json"])
def test_a_caller_that_catches_the_json_error_still_does(use, result):
    use(result)
    error = raised(lambda: BandcampAlbum.get_album_data(ALBUM))
    assert isinstance(error, json.JSONDecodeError) and isinstance(error, (NotFound, UnreadableReply))
    assert (error.msg, error.doc, error.pos) == (str(error), "", 0)
    for other in copies(error):
        assert isinstance(other, json.JSONDecodeError) and str(other) == str(error)


@pytest.mark.parametrize("call", [
    lambda bc: bc.tags(), lambda bc: bc.get_stream_url(ALBUM), lambda bc: bc.get_streams([ALBUM]),
    lambda bc: bc.album_to_release(ALBUM), lambda bc: bc.track_to_release(ALBUM),
    lambda bc: bc.get_recommendations(ALBUM), lambda bc: bc.get_related_artists(ALBUM),
    lambda bc: list(bc.get_label_artists(SITE)), lambda bc: list(bc.crawl([SITE])),
    lambda bc: bc.search("x"), lambda bc: list(bc.browse_tag("x")), lambda bc: bc.get_track_lyrics(ALBUM),
], ids=["tags", "stream_url", "streams", "album_to_release", "track_to_release", "recommendations",
        "related", "label artists", "crawl", "search", "browse_tag", "lyrics"])
def test_the_time_limit_of_the_object_holds_for_each_call(use, call):
    session = use(reply(404))
    try:
        result = call(BandCamp(timeout=5))
        list(result) if hasattr(result, "__next__") else result
    except BandcampError:
        pass
    assert session.limits and set(session.limits) == {5}
    del session.limits[:]
    try:
        BandcampAlbum.get_album_data(ALBUM)
    except BandcampError:
        pass
    assert session.limits == [30]


class CurlTimeout(OSError):  # the shape of the errors of curl_cffi
    def __init__(self, message, code=0):
        super().__init__(message)
        self.code = code


class CurlConnectionError(CurlTimeout):
    pass


CurlTimeout.__name__, CurlConnectionError.__name__ = "Timeout", "ConnectionError"


@pytest.mark.parametrize("cause, also", [
    (CurlTimeout("no", 28), requests.ReadTimeout),
    (CurlConnectionError("no", 7), requests.ConnectionError),
    (TimeoutError(110, "no"), requests.ReadTimeout),
    (ConnectionResetError(104, "no"), requests.ConnectionError),
], ids=["curl timeout", "curl connection", "builtin timeout", "reset"])
def test_an_error_of_another_family_can_be_copied(use, cause, also):
    use(cause)
    error = raised(lambda: BandcampAlbum.get_album_data(ALBUM), Unavailable)
    for one in (error, *copies(error)):
        assert isinstance(one, also) and isinstance(one, type(cause)) and isinstance(one, Unavailable)
        assert one.errno == cause.errno and str(one) == str(error)
        assert getattr(one, "code", None) == getattr(cause, "code", None)


def test_an_error_without_a_reply_keeps_the_request(use):
    request = requests.Request("GET", ALBUM).prepare()
    use(requests.ConnectionError("no", request=request))
    assert raised(lambda: BandcampAlbum.get_album_data(ALBUM), Unavailable).request is request


@pytest.mark.parametrize("call", [
    lambda: BandcampTrack.get_track_data(ALBUM), lambda: get_stream_data(ALBUM),
    lambda: BandcampAlbum.get_album_data(ALBUM),
], ids=["track", "stream", "album"])
@pytest.mark.parametrize("body", [b"<html>x</html>", b'<script type="application/ld+json">{</script>'],
                         ids=["no ld+json", "broken ld+json"])
def test_a_page_without_data_is_a_json_error(use, call, body):
    use(reply(200, body=body))
    assert isinstance(raised(call, UnreadableReply), json.JSONDecodeError)


def test_tags_that_are_not_json_are_a_json_error(use):
    use(reply(200, body=b'<div id="pagedata" data-blob="{"></div>'))
    assert isinstance(raised(BandCamp.tags, UnreadableReply), json.JSONDecodeError)


@pytest.mark.parametrize("status", [404, 410])
def test_a_missing_search_address_names_its_status(use, status):
    use(reply(status))
    assert f"HTTP {status}" in str(raised(lambda: list(BandCamp.search("x")), UnreadableReply))
