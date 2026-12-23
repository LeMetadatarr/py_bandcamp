# Search and discovery

## Keyword search

All search methods are on `BandCamp` (`py_bandcamp/__init__.py:435`). They
paginate automatically and deduplicate results by URL across pages.

```python
from py_bandcamp import BandCamp

# Mixed search: yields Release or Entity depending on result type
for result in BandCamp.search("electric wizard", albums=True, tracks=True,
                               artists=True, labels=False, max_pages=5):
    print(type(result).__name__, result)

# Single-type helpers
for release in BandCamp.search_tracks("astronaut problems"):
    print(release.work.title, release.uri)

for release in BandCamp.search_albums("black metal"):
    print(release.work.title)

for entity in BandCamp.search_artists("Perturbator"):
    print(entity.name, entity.extra.get("genre"))

for entity in BandCamp.search_labels("season of mist"):
    print(entity.name, entity.extra.get("location"))
```

When only one result type is requested, `search()` sends Bandcamp's
`item_type` filter parameter (`t` / `a` / `b`) for more precise results.

### Bot challenge caveat

Bandcamp's `/search` endpoint is fronted by a Fastly JS challenge. With
plain `requests` the answer is a challenge page, and the search raises
`BandcampBlocked`. Install `[stealth]` and set `PYBANDCAMP_TRANSPORT=curl_cffi`. If the check still blocks the search, see
`PYBANDCAMP_TRANSPORT=unblock` in [transport.md](transport.md).

Tag search (`search_tag`, `browse_tag`) uses the same endpoint and is affected too.
Direct page fetches (`album_to_release`, etc.) are not.

---

## Tag browse

```python
# Normalises spaces to hyphens automatically
for release in BandCamp.search_tag("doom-metal", albums=True, tracks=False,
                                    artists=False, max_pages=2):
    print(release.work.title, release.uri)

# All known genre and subgenre tag names
tags = BandCamp.tags()                 # flat list[str]
tags_dict = BandCamp.tags(tag_list=False)  # {"genres": [...], "subgenres": {...}}
```

`BandCamp.search_tag`: `py_bandcamp/__init__.py:404`
`BandCamp.tags`: `py_bandcamp/__init__.py:391`

---

## Recommendations

```python
from py_bandcamp import BandCamp, BandcampAlbum

# "If you like..." section: list[Release]
recs = BandCamp.get_recommendations("https://naxatras.bandcamp.com/album/iii")
for r in recs:
    print(r.work.title, r.uri)

# Unique artists from those recommendations: list[Entity]
artists = BandCamp.get_related_artists("https://naxatras.bandcamp.com/album/iii")
for a in artists:
    print(a.name, a.extra.get("artist_url"))

# Via the model directly
album = BandcampAlbum.from_url("https://naxatras.bandcamp.com/album/iii")
for rec in album.recommendations:      # list[BandcampAlbum]
    print(rec.title, rec.url)
for a in album.related_artists:        # list[BandcampArtist]
    print(a.name, a.url)
```

`BandCamp.get_recommendations`: `py_bandcamp/__init__.py:511`
`BandcampAlbum.get_recommendations`: `py_bandcamp/models.py:438`

Bandcamp populates the recommendations widget only for albums with enough
fan and purchase data. `get_recommendations` returns an empty list when the
widget is absent.

---

## Continuous discovery with crawl()

`BandCamp.crawl()` does a breadth-first walk of the artist graph without
touching the Cloudflare-protected `bandcamp.com/search` endpoint.

```python
from py_bandcamp import BandCamp

# Yield Entity objects starting from one seed, stop after 20 artists
for entity in BandCamp.crawl(["https://enslaved.bandcamp.com"], max_artists=20):
    print(entity.name, entity.extra.get("location"))

# albums_per_artist controls how deeply each artist's catalog is checked
# for "fans also bought" recommendations.  Lower = faster, narrower graph.
for entity in BandCamp.crawl(
    ["https://neurosis.bandcamp.com"],
    albums_per_artist=5,
    max_artists=50,
):
    print(entity.name, entity.extra.get("genre"))
```

### Resumable crawls with a shared `seen` set

Pass a `seen` set to prevent revisiting URLs across multiple `crawl()` calls:

```python
seen = set()

# First run: start from one seed
for entity in BandCamp.crawl(
    ["https://enslaved.bandcamp.com"],
    max_artists=100,
    seen=seen,
):
    print(entity.name)

# Second run: add a new seed. URLs already in seen are skipped
for entity in BandCamp.crawl(
    ["https://neurosis.bandcamp.com"],
    max_artists=100,
    seen=seen,
):
    print(entity.name)
```

`seen` is mutated in-place, so it accumulates visited URLs across runs.

### Label expansion

When `BandcampArtist.data["is_label"]` is `True`, `crawl()` calls
`BandCamp.get_label_artists(url)` to pull the label roster and enqueue
each signed artist into the frontier, letting a single label seed expand
into the full signed catalog.

`BandCamp.crawl`: `py_bandcamp/__init__.py:587`

## Export a dataset

`dataset.export_jsonl(path)` runs `crawl()` and adds one JSON line for each
artist to `path`. Give `seeds`, which are artist or label addresses:

```python
from py_bandcamp import dataset

dataset.export_jsonl("bandcamp.jsonl", seeds=["https://enslaved.bandcamp.com"], max_artists=20)
```

The command for the same is
`python -m py_bandcamp.dataset --out bandcamp.jsonl --limit 20 --seeds https://enslaved.bandcamp.com`.

Without `seeds`, a run first searches Bandcamp for bands of five genres
(electronic, hip-hop, jazz, metal and folk), one request for each, and starts
from up to three bands of each genre that earlier runs did not read. The search
matches names, so these are bands with the genre in their name, and the crawl
goes on through their recommendations.

A default harvest needs search, and Bandcamp can ask for a bot check there. Then
use a [FlareSolverr server](transport.md): set `PYBANDCAMP_TRANSPORT=unblock`,
`PYBANDCAMP_FLARESOLVERR_URL` and `PYBANDCAMP_FLARESOLVERR_FALLBACK=1`. A genre
whose search fails is left out, with a warning. A run without `seeds` that writes
no row also logs a warning. The file `<path>.seen` holds the addresses of
earlier runs, and they are not read again.

A run can stop at any point, also with Ctrl-C. The file `<path>.next` then holds
the addresses that are still to read, and the next run with the same `path` goes
on with them, after its seeds. A run with `--limit` leaves such a file too.
A run that is killed writes neither file, and the next run writes its rows again.
`<path>.next` is written before `<path>.seen`. When only the second write fails,
the next run can write rows again, but it loses no band.

An address whose request fails (timeout, 403, no connection) also waits in
`<path>.next`, and a warning says how many addresses wait there. An address
without a page does not. A line `again:<address>` is a band that has its row,
but whose albums, recommendations or roster failed. The next run reads them and
does not write the row again.

An address that always answers 403 stays in `<path>.next`, and each run asks for
it again. Delete its line to stop that.

A `.seen` file that is not text stops the run with a `ValueError` that names it,
and so does a `.next` file that is not text. Both files can be links. When no
address is left, a linked `.next` stays and its target is emptied. A link into a
folder that does not exist raises `FileNotFoundError` before the harvest starts.

---
[← Model reference](models.md) · [Home](index.md) · [mediavocab converters →](converters.md)
