"""Shared pytest config — VCR cassettes for HTTP-backed scraper tests.

Cassettes live under ``test/cassettes/<module>/<test>.yaml`` and replay
real upstream Bandcamp responses captured once. Re-record with::

    pytest --vcr-record=all test/test_*_vcr.py

Live re-validation runs in the nightly CI workflow (no cassettes,
hits real endpoints) so cassette drift surfaces within 24 h.
"""
from __future__ import annotations

import os
import socket
from pathlib import Path

import pytest

# the global session is built at import, so clear this before any test module loads
os.environ.pop("PYBANDCAMP_TRANSPORT", None)


def pytest_configure(config):
    config.addinivalue_line("markers", "live: the test connects to real services")


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch):
    """Fail a test that connects to another host, unless it is marked ``live`` or ``vcr``.

    It sees Python sockets only: ``curl_cffi`` connects in C, outside this guard.
    """
    if request.node.get_closest_marker("live") or request.node.get_closest_marker("vcr"):
        yield
        return
    attempts = []

    def guard(real):
        def connect(sock, address):
            if (sock.family in (socket.AF_INET, socket.AF_INET6)
                    and address[0] not in ("localhost", "::1")
                    and not address[0].startswith("127.")):
                attempts.append(address[:2])
                raise ConnectionRefusedError(f"test reached the network: {address[:2]}")
            return real(sock, address)
        return connect

    monkeypatch.setattr(socket.socket, "connect", guard(socket.socket.connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guard(socket.socket.connect_ex))
    yield
    if attempts:
        pytest.fail(f"test reached the network: {sorted(set(attempts))}", pytrace=False)


@pytest.fixture(scope="module")
def vcr_config():
    return {
        "filter_headers": ["User-Agent", "Cookie", "Authorization"],
        "decode_compressed_response": True,
        "record_mode": "none",
    }


@pytest.fixture(scope="module")
def vcr_cassette_dir(request):
    return str(Path(request.module.__file__).parent / "cassettes" /
               Path(request.module.__file__).stem)
