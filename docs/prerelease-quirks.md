# Prerelease quirks

This file tracks user-visible changes, deprecations, and known transient quirks
since the last stable release. Entries are newest first. The file is reset at
each stable release.

## 0.14.3a3

- An artist or label page gives all the releases of its music grid. A large
  label page gives hundreds of releases. With `scrap=True`, each album costs one
  request.

- A grid title does not contain the artist name. `data["artist"]` holds it.

- A track with no stream parses. A release with no keywords or tags has an
  empty list.

## 0.12.1a2

- Add `dataset.py` JSONL dumper for Bandcamp releases.
