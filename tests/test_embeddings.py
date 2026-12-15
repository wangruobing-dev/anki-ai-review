import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from ai_review.providers.base import ProviderError
from ai_review.providers.embeddings import embed_texts, embedding_model_key, test_connection


class MockServer:
    def __init__(self, *, status=200, response=None):
        self.requests = []
        self.status = status
        self.response = response
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                owner.requests.append((self.path, dict(self.headers), json.loads(body.decode("utf-8"))))
                self.send_response(owner.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                if owner.status == 200:
                    value = owner.response or {"data": [
                        {"index": index, "embedding": [float(index + 1), 0.5]}
                        for index in reversed(range(len(owner.requests[-1][2]["input"])))
                    ]}
                    self.wfile.write(json.dumps(value).encode("utf-8"))
                else:
                    self.wfile.write(b'{"error":"safe test body"}')

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}/v1"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


@pytest.fixture
def mock_server():
    server = MockServer()
    try:
        yield server
    finally:
        server.close()


def config_for(server, **changes):
    return {
        "base_url": server.base_url,
        "api_key": "synthetic-embedding-key",
        "model": "embed-test",
        "dimensions": 2,
        "batch_size": 8,
        "timeout": 3,
        "allow_upload": True,
        **changes,
    }


def test_embedding_batches_are_sorted_and_use_independent_auth(mock_server):
    cfg = config_for(mock_server)
    vectors = embed_texts(cfg, ["第一段", "second block"])

    assert vectors == [[1.0, 0.5], [2.0, 0.5]]
    path, headers, body = mock_server.requests[0]
    assert path == "/v1/embeddings"
    assert headers["Authorization"] == "Bearer synthetic-embedding-key"
    assert body == {"model": "embed-test", "input": ["第一段", "second block"], "dimensions": 2}


def test_upload_consent_is_required_before_any_request(mock_server):
    cfg = config_for(mock_server, allow_upload=False)
    with pytest.raises(ProviderError, match="embedding_upload_not_authorized"):
        embed_texts(cfg, ["must not leave local machine"])
    assert mock_server.requests == []


def test_remote_http_is_rejected_but_loopback_http_is_allowed(mock_server):
    assert embed_texts(config_for(mock_server), ["local test"])
    with pytest.raises(ProviderError, match="invalid_embedding_config"):
        embed_texts(config_for(mock_server, base_url="http://example.com/v1"), ["remote cleartext"])


def test_invalid_vectors_and_http_failures_have_redacted_codes():
    malformed = MockServer(response={"data": [{"index": 0, "embedding": [float("nan"), 1.0]}]})
    try:
        with pytest.raises(ProviderError, match="invalid_embedding_response"):
            embed_texts(config_for(malformed), ["x"])
    finally:
        malformed.close()

    unavailable = MockServer(status=401)
    try:
        with pytest.raises(ProviderError, match="authentication_error"):
            embed_texts(config_for(unavailable), ["x"])
    finally:
        unavailable.close()


def test_connection_test_uses_only_synthetic_probe_and_model_namespace_ignores_key(mock_server):
    cfg = config_for(mock_server)
    elapsed = test_connection(cfg)
    assert elapsed >= 0
    assert mock_server.requests[0][2]["input"] == ["AI Review embedding connection test"]
    other_key = embedding_model_key({**cfg, "api_key": "different-secret"})
    other_model = embedding_model_key({**cfg, "model": "other-model"})
    other_endpoint = embedding_model_key({**cfg, "base_url": cfg["base_url"] + "/proxy"})
    assert embedding_model_key(cfg) == other_key
    assert len({other_key, other_model, other_endpoint}) == 3
