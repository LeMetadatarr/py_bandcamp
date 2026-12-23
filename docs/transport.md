# Transport / HTTP session

## Default session: `py_bandcamp/transport.py:52`

On import, `py_bandcamp.session` calls `transport.default_session()` and
stores the result as the module-global `SESSION`. All submodules proxy
requests through `py_bandcamp.session.HTTP`, which resolves to `SESSION` at
call time so `set_session()` takes effect immediately everywhere.

The default session is a `requests.Session` with a Chrome-ish `User-Agent`
replacing the `python-requests/X.Y` default.

## `PYBANDCAMP_TRANSPORT=curl_cffi`

Bandcamp's `/search` endpoint is fronted by a Fastly bot challenge that keys
off the TLS fingerprint of vanilla `requests`. Setting this env var makes
`default_session()` return a `curl_cffi.requests.Session(impersonate="chrome")`
which presents a real browser TLS/JA3 fingerprint. It does not always pass the check: see
`PYBANDCAMP_TRANSPORT=unblock` below.

```bash
uv pip install --prerelease=allow "py_bandcamp[stealth]"
export PYBANDCAMP_TRANSPORT=curl_cffi
python your_script.py
```

If `curl_cffi` is not installed the env var is silently ignored and the
plain `requests` session is used. Nothing hard-breaks, but a challenged
search raises `BandcampBlocked`.

The env var is read on each call to `default_session()`, so tests can flip it
at runtime without restarting the process.

`transport.default_session`: `py_bandcamp/transport.py:52`

## `PYBANDCAMP_TRANSPORT=unblock`

The default session becomes an `unblock_requests.CloudflareSession`. Nothing selects it
except this value: an installed `unblock_requests` alone changes nothing.

```bash
uv pip install --prerelease=allow "py_bandcamp[stealth]"
export PYBANDCAMP_TRANSPORT=unblock
export PYBANDCAMP_FLARESOLVERR_URL=http://localhost:8191
export PYBANDCAMP_FLARESOLVERR_FALLBACK=1
```

Use it when Bandcamp serves its bot check (HTTP 200, title "Client Challenge"). The check is
intermittent, and both plain `requests` and `curl_cffi` can get it. `curl_cffi` alone does not
pass it. Only a [FlareSolverr](https://github.com/FlareSolverr/FlareSolverr) server does, so set
its address and the fallback flag. The session then asks the solver for a blocked page only, and
keeps the pass cookie for the next requests.

Limits:

- Without a solver, a blocked page raises `BandcampBlocked`, on search, album and track pages alike.
- Network errors raise `requests.ConnectionError` or `requests.Timeout`.
- A proxy from the environment, `session.proxies` or `proxies=` applies. For the order and the cases
  where a request can still go direct, see
  [proxies in unblock_requests](https://github.com/LeMetadatarr/unblock_requests/blob/dev/docs/proxies.md).
- The Wayback Machine is off. `PYBANDCAMP_WAYBACK_FALLBACK=1` turns it on, and a failed or
  blocked request can then return an old archived page.
- Without `unblock_requests`, `import py_bandcamp` raises `ImportError`.
- `PYBANDCAMP_FLARESOLVERR_*` and `PYBANDCAMP_WAYBACK_FALLBACK` have an effect with this value only.

## Global session replacement: `py_bandcamp/session.py:13`

```python
from py_bandcamp import set_session, get_session

# Swap in any session-shaped object
import requests
s = requests.Session()
s.headers["User-Agent"] = "my-app/1.0"
set_session(s)

# Read back the current session
current = get_session()
```

The session object must implement `.get(url, **kwargs)` returning a response
with `.text`, `.content`, `.ok`, and `.status_code`.

## Per-instance session: `py_bandcamp/__init__.py:387`

```python
from py_bandcamp import BandCamp
from py_bandcamp.transport import default_session

bc = BandCamp(session=default_session())
for r in bc.search_tracks("doom metal"):
    print(r.work.title)
```

Per-instance sessions leave the global `SESSION` untouched. The `_hybridmethod`
descriptor on `BandCamp` routes `BandCamp.method()` (class-style) through the
global proxy and `bc.method()` (instance-style) through `bc._session`.

## Timeouts and refusals

Every request carries a 30-second timeout (`py_bandcamp.session.DEFAULT_TIMEOUT`) unless the
caller passes its own, on the global session and on a per-instance one alike. This holds for
`get`, `post`, `head`, `put`, `patch`, `delete`, `options` and `request`. A session that
carries its own numeric `timeout` attribute, as a `curl_cffi` session built with one does, keeps it. A search that
Bandcamp answers with 403, 429 or 503, or with the "Client Challenge" page, raises
`py_bandcamp.BandcampBlocked` instead of returning an empty result. `BandcampArtist.from_url` raises it for a blocked
artist page too. A block that arrives on
the second or a later results page ends the iteration with a logged warning, because
the pages already yielded are kept and a raise would discard them for callers that build a list.
[Errors](errors.md) lists every error class.

## What the bot challenge affects

| Operation | Affected by Fastly? |
|---|---|
| `BandCamp.search(...)` | Yes, keyword search hits `/search` |
| `BandCamp.search_tag(...)`, `BandCamp.browse_tag(...)` | Yes, both query `/search` |
| `BandCamp.album_to_release(url)` | No, fetches album page directly |
| `BandCamp.track_to_release(url)` | No, fetches track page directly |
| `BandCamp.get_stream_url(url)` | No, parses `data-tralbum` from track page |
| `BandCamp.get_recommendations(url)` | No, parses `#recommendations_container` |

---
[← mediavocab converters](converters.md) · [Home](index.md)
