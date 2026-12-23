from __future__ import annotations

import dataclasses
import json
import logging
import os
import shutil
import sys
import time
from collections import deque
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
from typing import Optional

from py_bandcamp import BandCamp, BandcampBlocked

# without seeds, a harvest starts from bands that a search for these genres gives
_DEFAULT_GENRES = ("electronic", "hip-hop", "jazz", "metal", "folk")
_BANDS_PER_GENRE = 3

LOG = logging.getLogger(__name__)


def _default_seeds(seen: set, delay: float) -> tuple[list[str], bool]:
    """Up to :data:`_BANDS_PER_GENRE` band addresses for each default genre
    that are not in *seen*, one search request for each genre; and whether
    the searches found any band."""
    taken, genres, any_found = set(seen), [], False
    for number, genre in enumerate(_DEFAULT_GENRES):
        if number and delay > 0:
            time.sleep(delay)
        try:
            found = list(BandCamp.search(genre, albums=False, tracks=False, artists=True, max_pages=1))
        except BandcampBlocked as error:
            LOG.warning("no %s bands, the bot check blocked the search (%s); set "
                        "PYBANDCAMP_TRANSPORT=unblock, PYBANDCAMP_FLARESOLVERR_URL to a FlareSolverr "
                        "server and PYBANDCAMP_FLARESOLVERR_FALLBACK=1", genre, error)
            continue
        except Exception as error:  # one genre, not the harvest
            LOG.warning("no %s bands, the search failed (%s: %s)", genre, type(error).__name__, error)
            continue
        urls = [url for url in (((entity.extra or {}).get("artist_url") or "").rstrip("/")
                                for entity in found) if url]
        if not urls:
            LOG.warning("no %s bands, the search gave no band; the reply can be a page that "
                        "the library does not know", genre)
        any_found = any_found or bool(urls)
        bands = []
        for url in urls:
            if url not in taken and len(bands) < _BANDS_PER_GENRE:
                bands.append(url)
                taken.add(url)
        genres.append(bands)
    # one band of each genre in turn, so that max_artists cuts all of them alike
    return [url for turn in zip_longest(*genres) for url in turn if url], any_found


def _read_state(path: Path) -> str:
    """The text of a state file of a harvest, or ``""`` if there is none."""
    if not path.exists():
        return ""
    try:
        text = path.read_text("utf-8")
        if "\0" not in text:
            return text
    except UnicodeDecodeError:
        pass
    raise ValueError(f"{path} is not a text file: remove it or restore it")


def _check_link(path: Path) -> None:
    """Fail before the harvest, not after it, for a link that cannot be written."""
    if path.is_symlink():
        target = Path(os.path.realpath(path))
        if not target.parent.is_dir():
            raise FileNotFoundError(f"{path} is a link to {target}, whose folder does not exist")


def _write_state(path: Path, text: str) -> None:
    """Replace *path* in one step, so that a stop leaves the old file or the new one."""
    target = Path(os.path.realpath(path))  # a link stays a link
    temporary = target.with_name(target.name + ".tmp")
    try:
        temporary.write_text(text, "utf-8")
        if target.exists():
            shutil.copymode(target, temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _entity_to_dict(entity) -> dict:
    if hasattr(entity, "model_dump"):
        return entity.model_dump()
    if dataclasses.is_dataclass(entity):
        return dataclasses.asdict(entity)
    return vars(entity)


def export_jsonl(
    path: str | Path,
    *,
    seeds: Optional[list[str]] = None,
    max_artists: int = 0,
    seen: Optional[set] = None,
    delay: float = 1.0,
    verbose: bool = False,
) -> int:
    path = Path(path)
    sidecar = Path(str(path) + ".seen")

    pending = Path(str(path) + ".next")
    _check_link(sidecar)
    _check_link(pending)

    if seen is None:
        seen = set()
    for line in _read_state(sidecar).splitlines():
        line = line.strip()
        if line:
            seen.add(line)

    queue = deque(_read_state(pending).split())

    default_seeds, all_read = seeds is None, False
    if default_seeds:
        seeds, any_found = _default_seeds(seen, delay)
        all_read = any_found and not seeds

    count, stopped = 0, True
    try:
        crawl = BandCamp.crawl(seeds, max_artists=max_artists, seen=seen, queue=queue)
        # closing: the crawl puts its failed addresses back before the queue is written
        with path.open("a", encoding="utf-8") as fout, closing(crawl):
            for entity in crawl:
                try:
                    fout.write(json.dumps(_entity_to_dict(entity), default=str) + "\n")
                    fout.flush()
                except BaseException:  # no row: the band is still to read
                    url = entity.extra["artist_url"]
                    seen.discard(url)
                    queue.appendleft(url)
                    raise
                count += 1
                if verbose and count % 25 == 0:
                    print(f"[bandcamp] {count} entities written", flush=True)
                if delay > 0:
                    time.sleep(delay)
        stopped = False
    finally:
        try:
            # .next first: with the old .seen a band is read twice, never lost
            left = [url for url in dict.fromkeys(queue) if url.rstrip("/") not in seen]
            if left:
                _write_state(pending, "\n".join(left) + "\n")
                LOG.warning("%d addresses wait in %s for the next run", len(left), pending)
            elif pending.is_symlink():
                _write_state(pending, "")  # the link stays
            else:
                pending.unlink(missing_ok=True)
            _write_state(sidecar, "\n".join(sorted(seen)) + "\n")
        except OSError as error:
            if not stopped:
                raise
            LOG.warning("%s and %s cannot be written: %s", sidecar, pending, error)

    if default_seeds and not count:
        why = "earlier runs already read all the bands that the searches found" if all_read \
            else "no band of the default genres gave a row"
        LOG.warning("this run wrote no row: %s; give artist or label addresses as seeds= "
                    "(--seeds)", why)
    return count


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Export Bandcamp entities to JSONL")
    parser.add_argument("--out", default="bandcamp.jsonl", help="Output JSONL file")
    parser.add_argument("--limit", type=int, default=0, help="Max artists (0=unlimited)")
    parser.add_argument("--seeds", nargs="+", default=None, help="Artist or label URLs to start from (default: bands of five genres)")
    parser.add_argument("--delay", type=float, default=1.0, help="Delay between requests")
    parser.add_argument("--quiet", action="store_true", help="Suppress progress output")
    args = parser.parse_args()

    n = export_jsonl(
        args.out,
        seeds=args.seeds,
        max_artists=args.limit,
        delay=args.delay,
        verbose=not args.quiet,
    )
    print(f"Done: {n} entities written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
