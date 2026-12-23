# Errors

The errors are in `py_bandcamp.errors`, and `py_bandcamp` exports them. The base class is `BandcampError`. Each error is also a `ValueError`. `response` is the reply that caused it, or `None`. `status` is its HTTP status, or `None`.

| Class | When | Also |
| :--- | :--- | :--- |
| `NotFound` | HTTP 404 or 410 | `requests.HTTPError`, `json.JSONDecodeError` |
| `Unavailable` | no reply, HTTP 408, 429 or 5xx, a refusal or a bot check. It has `retry_after` in seconds, from the number or the date of `Retry-After` | `requests.RequestException`; the class that the session raised, for example `SSLError` or `ChunkedEncodingError`; `HTTPError` for 408 and for 5xx other than 503 |
| `BandcampBlocked` | a subclass of `Unavailable`: HTTP 403, 429, 503 or a challenge page | `RuntimeError` |
| `AccessDenied` | HTTP 401 | `requests.HTTPError` |
| `UnreadableReply` | a page that the library cannot read, or another HTTP status | `requests.RequestException`; `HTTPError` for a status; `json.JSONDecodeError` for a page without ld+json that can be read, and for a tags page whose data is not JSON |

An error that your own session raises is not changed, unless it is an `OSError`. A malformed URL or header raises the error of `requests`, or of `curl_cffi` with that transport (`MissingSchema`, `InvalidSchema`, `InvalidURL`, `InvalidHeader`), because the argument is wrong.

An error of the session that carries a reply with a status of 400 or more, for example from a `raise_for_status` hook, gives the class of that status, which is also the class that the session raised. Below 400, it is `Unavailable` with no `status`. A list skips an item that it cannot read; an `UnreadableReply` for a whole reply is also the `TypeError` or `KeyError` that the parser met. The label page of a search result and the band id of an artist are extra requests: when one fails, the record comes without that data, with a warning.

```python
from py_bandcamp import BandcampAlbum, NotFound, Unavailable

try:
    album = BandcampAlbum.from_url("https://artist.bandcamp.com/album/name")
except NotFound:
    album = None  # deleted: do not ask again
except Unavailable as error:
    print("try later", error.status, error.retry_after)
```

## Empty results

A failed request is not an empty result. These stay empty for a page that does not exist:

- `BandcampArtist.get_albums` and `get_singles`: `[]`
- `BandcampArtist.from_url` and `BandcampLabel`: an object without data
- `BandcampAlbum.get_recommendations`: `[]`
- `BandCamp.get_label_artists`: no items
- `BandCamp.get_track_lyrics`: `"lyrics unavailable"`

A list skips an item that it cannot read, with a warning. When it has items and can read none, it raises `UnreadableReply`. A search page without results has no mark that the library knows, so another layout of that page reads as no results.

A page with HTTP 200 that is not a band, album or track page of Bandcamp raises
`UnreadableReply` in these calls, so it does not read as empty. The library knows
such a page by `data-band`, `data-tralbum`, `band-name-location`,
`music-grid`, or ld+json of type `MusicGroup`, `MusicAlbum` or
`MusicRecording`. The signup page, which Bandcamp serves for a name that nobody has,
is a page that does not exist. `crawl` skips an unknown page with a warning and
leaves it out of `seen`. It also skips an address without a page (HTTP 404 or
410, or the signup page), which stays in `seen`. A known page with a changed list layout can still
read as empty. In the RSS feed of the indexer, such a followed page is a page
that was not read.

A search keeps the results of the earlier pages when a later page is refused or gives an HTTP error. A later page without a reply, or one that cannot be read, raises.

## Time limit

Each request has a time limit of 30 seconds, unless your session has its own. `BandCamp(timeout=5)` sets it for the calls on that object. A record that a call gives uses the default limit for what it loads later.

## Change the code of a caller

| Call | 1.0.0a1 | This version |
| :--- | :--- | :--- |
| `from_url` of a track, `get_stream_data`: HTTP error or no ld+json | `ValueError` | a class from the table above |
| Each call: no reply | error of `requests` | `Unavailable`, also the same error of `requests` |
| Album calls (`from_url`, tracks, releases, comments, artist): failed page | `ValueError` from the parser | a class from the table above |
| Album or track page that is a JSON reply | empty data, or a `ValueError` | `UnreadableReply` |
| `BandCamp.tags`: failed page | `TypeError` | a class from the table above |
| `get_albums`: HTTP error other than 404, or a challenge | `[]` | `Unavailable`, `AccessDenied` or `UnreadableReply` |
| `BandcampArtist` of a URL: HTTP 5xx, or no reply | an artist without data | `Unavailable` |
| `BandcampArtist` or `BandcampLabel` of a URL: HTTP 401, or a 4xx other than 403, 404, 410 and 429 | an object without data | `AccessDenied` for 401, `UnreadableReply` for the others |
| `BandcampLabel` of a URL: HTTP 5xx, refusal, or no reply | a label without data | `Unavailable` |
| `get_recommendations`: HTTP error other than 404 | `[]` | a class from the table above |
| `get_label_artists`: failed page other than 404 | no items | a class from the table above |
| `get_track_lyrics`: HTTP error other than 404 | `"lyrics unavailable"` | a class from the table above |
| Search, first page: HTTP error | no results | a class from the table above |
| `get_albums`, `get_singles`, recommendations, lyrics, artist, label, roster: a 200 page that is not of a band, album or track | empty | `UnreadableReply` |
| `crawl`: a profile that was not read | stays in `seen` | left out of `seen` |
