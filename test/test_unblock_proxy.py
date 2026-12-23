"""A proxy set on the ``unblock`` session carries the request."""
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from py_bandcamp.transport import default_session


@contextmanager
def _server(body):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield "http://127.0.0.1:%d" % server.server_port, hits
    finally:
        server.shutdown()
        server.server_close()


def test_session_proxies_are_used(monkeypatch):
    pytest.importorskip("curl_cffi", reason="only the curl_cffi path can bypass session.proxies")
    for name in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("PYBANDCAMP_TRANSPORT", "unblock")
    session = default_session()
    with _server(b"direct") as (target, direct), _server(b"proxied") as (proxy, proxied):
        session.proxies = {"http": proxy}
        response = session.get(target + "/page", timeout=10)
    assert (response.content, direct, proxied) == (b"proxied", [], [target + "/page"])
