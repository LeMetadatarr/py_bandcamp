# Tests for the arrkit plugin

These tests cover `py_bandcamp/arr.py` against a fake Bandcamp on loopback. They need arrkit, which is not on PyPI, so the repository's CI (`test_path: test`) does not run them. Run them before every change to the plugin.

From a checkout, with a clone of arrkit next to it (Python 3.12 or later):

    git clone https://github.com/LeMetadatarr/arrkit ../arrkit
    uv venv && uv pip install --prerelease=allow ../arrkit -e '.[test]'
    python -m pytest test tests_arr -q

The suite runs without network access.
