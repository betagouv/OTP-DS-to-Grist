"""Rejeu des requêtes HTTP quand Grist enregistre puis ne confirme pas.

Un vrai serveur HTTP local est utilisé : le retry est porté par urllib3, sous
`requests`, qu'un faux branché sur `GristClient._get_session` court-circuite.
"""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

import utils.rate_limited_session as rate_limited_session
from grist.client import GristClient


class _Server(ThreadingHTTPServer):
    """Enregistre chaque requête reçue, puis répond selon `mode`."""

    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.received: list[str] = []
        self.mode = "502"


class _Handler(BaseHTTPRequestHandler):
    def _handle(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.received.append(self.command)
        mode = self.server.mode

        if mode == "coupure":
            self.close_connection = True
            return
        if mode == "lenteur":
            time.sleep(0.5)
            mode = "200"
        if mode == "429_puis_200":
            mode = "429" if len(self.server.received) == 1 else "200"

        self.send_response(int(mode.split("_")[0]))
        if mode in ("429", "503_retry_after"):
            self.send_header("Retry-After", "0")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    do_GET = do_POST = do_PATCH = _handle

    def log_message(self, *args):
        pass

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            pass  # client parti après son timeout


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    sleep = time.sleep
    # Raccourcit les attentes entre deux tentatives
    monkeypatch.setattr(time, "sleep", lambda seconds: sleep(min(seconds, 0.5)))
    http_server = _Server()
    threading.Thread(target=http_server.serve_forever, daemon=True).start()
    yield http_server
    http_server.shutdown()
    http_server.server_close()


def _client(server) -> GristClient:
    return GristClient(f"http://127.0.0.1:{server.server_port}", "cle", "doc")


def _write(client, method):
    if method == "POST":
        return client.post_records("t", [{"fields": {"dossier_number": "1"}}])

    return client.patch_records("t", [{"id": 1, "fields": {"dossier_number": "1"}}])


class TestGristWritesAreNotReplayed:
    @pytest.mark.parametrize("method", ["POST", "PATCH"])
    @pytest.mark.parametrize("mode", ["500", "502", "503_retry_after", "504"])
    def test_server_error_sends_write_once(self, server, method, mode):
        server.mode = mode

        response = _write(_client(server), method)

        assert response.status_code == int(mode.split("_")[0])
        assert server.received == [method]

    def test_read_timeout_sends_post_once(self, server, monkeypatch):
        server.mode = "lenteur"
        monkeypatch.setattr(rate_limited_session, "HTTP_TIMEOUT_MAX_SECONDS", 0.1)

        with pytest.raises(requests.RequestException):
            _write(_client(server), "POST")

        assert server.received == ["POST"]

    def test_dropped_connection_sends_post_once(self, server):
        server.mode = "coupure"

        with pytest.raises(requests.RequestException):
            _write(_client(server), "POST")

        assert server.received == ["POST"]


class TestSafeRetriesAreKept:
    def test_grist_read_is_retried(self, server):
        response = _client(server).get_records("t")

        assert response.status_code == 502
        assert len(server.received) == 4

    def test_rate_limited_post_is_retried(self, server):
        server.mode = "429_puis_200"

        response = _write(_client(server), "POST")

        assert response.status_code == 200
        assert server.received == ["POST", "POST"]

    def test_default_session_still_retries_post(self, server):
        """DN : ses requêtes GraphQL sont des lectures envoyées en POST."""
        session = rate_limited_session.build_rate_limited_session(3, 1, 0)

        session.post(f"http://127.0.0.1:{server.server_port}/graphql", json={})

        assert len(server.received) == 4
