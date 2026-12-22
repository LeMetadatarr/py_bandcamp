"""arrkit is private and not on PyPI: nothing may require it by name."""
import importlib
import sys
from pathlib import Path

import pytest


def test_no_requirement_names_arrkit():
    text = (Path(__file__).parent.parent / "pyproject.toml").read_text()
    assert not [line for line in text.splitlines() if '"arrkit' in line and "arrkit." not in line]


def test_plugin_without_arrkit_says_how_to_get_it(monkeypatch):
    import py_bandcamp  # the library itself needs no arrkit

    for name in [n for n in sys.modules if n == "py_bandcamp.arr" or n.split(".")[0] == "arrkit"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "arrkit", None)
    with pytest.raises(ImportError, match="from a clone of https://github.com/LeMetadatarr/arrkit"):
        importlib.import_module("py_bandcamp.arr")
