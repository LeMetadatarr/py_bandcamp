from __future__ import annotations

import dataclasses
import json
import logging
import sys
import time
from itertools import zip_longest
from pathlib import Path
from typing import Optional

from py_bandcamp import BandCamp, BandcampBlocked

# without seeds, a harvest starts from bands that a search for these genres gives
_DEFAULT_GENRES = ("electronic", "hip-hop", "jazz", "metal", "folk")
_BANDS_PER_GENRE = 3

LOG = logging.getLogger(__name__)


def _default_seeds(seen: set, delay: float) -> list[str]:
    """Up to :data:`_BANDS_PER_GENRE` band addresses for each default genre
    that are not in *seen*, one search request for each genre."""
    taken, genres = set(seen), []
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
        bands = []
        for entity in found:
            url = ((entity.extra or {}).get("artist_url") or "").rstrip("/")
            if url and url not in taken and len(bands) < _BANDS_PER_GENRE:
                bands.append(url)
                taken.add(url)
        genres.append(bands)
    # one band of each genre in turn, so that max_artists cuts all of them alike
    return [url for turn in zip_longest(*genres) for url in turn if url]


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

    if seen is None:
        seen = set()
    if sidecar.exists():
        for line in sidecar.read_text().splitlines():
            line = line.strip()
            if line:
                seen.add(line)

    default_seeds = seeds is None
    if default_seeds:
        seeds = _default_seeds(seen, delay)

    count = 0
    with path.open("a", encoding="utf-8") as fout:
        for entity in BandCamp.crawl(seeds, max_artists=max_artists, seen=seen):
            row = _entity_to_dict(entity)
            fout.write(json.dumps(row, default=str) + "\n")
            fout.flush()
            count += 1
            if verbose and count % 25 == 0:
                print(f"[bandcamp] {count} entities written", flush=True)
            if delay > 0:
                time.sleep(delay)

    sidecar.write_text("\n".join(sorted(seen)) + "\n")
    if default_seeds and not count:
        LOG.warning("this run wrote no row from the default genres; give artist or label "
                    "addresses as seeds= (--seeds)")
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
