import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
import pytest
from ai_review.providers.openai_compatible import grade, test_connection, _endpoint
from ai_review.providers.base import ProviderError

class Handler(BaseHTTPRequestHandler):
    status = 200
    content = json.dumps({"rating": 3, "correctness": "correct", "confidence": 0.9, "explanation": "ok", "missing_points": [], "incorrect_points": []})
    def do_POST(self):
        self.server.last_path = self.path
        self.server.last_request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(self.status)
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": self.content}}]}).encode())
    def log_message(self, *args): pass

@pytest.fixture
def server():
    Handler.status = 200
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join()

def config(server):
    return {"base_url": f"http://127.0.0.1:{server.server_port}/v1", "model": "mock", "api_key": "secret"}

def test_grade_and_connection(server):
    ctx = SimpleNamespace(supported=True, targets=("answer",), question="q", context="c")
    assert grade(config(server), ctx, "answer")["rating"] == 3
    assert server.last_path == "/v1/chat/completions"
    assert test_connection(config(server)) >= 0


def test_reasoning_effort_sent_only_when_explicitly_enabled(server):
    cfg = config(server)
    test_connection(cfg)
    assert "reasoning_effort" not in server.last_request
    cfg["reasoning"] = {"enabled": True, "default": "high", "supported_levels": ["high"]}
    test_connection(cfg)
    assert server.last_request["reasoning_effort"] == "high"
    cfg["reasoning"]["features"] = {"grading": "default"}
    test_connection(cfg)
    assert "reasoning_effort" not in server.last_request

def test_provider_http_error_redacted(server):
    Handler.status = 401
    with pytest.raises(ProviderError) as error:
        test_connection(config(server))
    assert error.value.code == "authentication_error"
    assert "secret" not in str(error.value)

@pytest.mark.parametrize("url,expected", [("https://host/v1/", "https://host/v1/chat/completions"), ("https://host/v1/chat/completions", "https://host/v1/chat/completions"), ("http://localhost:11434", "http://localhost:11434/chat/completions")])
def test_endpoints(url, expected):
    assert _endpoint(url) == expected

def test_reject_credentials_in_url():
    with pytest.raises(ProviderError): _endpoint("https://user:secret@host/v1")


def test_openai_bare_host():
    assert _endpoint("https://api.openai.com/") == "https://api.openai.com/v1/chat/completions"
    assert _endpoint("https://api.openai.com/v1") == "https://api.openai.com/v1/chat/completions"

def test_openai_reasoning_parameters(monkeypatch):
    from ai_review.providers import openai_compatible as provider
    captured = {}
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, size): return b'{"choices":[{"message":{"content":"OK"}}]}'
    class Opener:
        def open(self, req, timeout):
            captured.update(json.loads(req.data))
            return Response()
    monkeypatch.setattr(provider, "build_opener", lambda *a: Opener())
    provider.test_connection({"base_url": "https://api.openai.com", "model": "o3-mini"})
    assert "temperature" not in captured and "max_tokens" not in captured
    assert captured["max_completion_tokens"] == 16
    captured.clear()
    provider.test_connection({"base_url": "https://api.deepseek.com", "model": "deepseek-flash"})
    assert captured["temperature"] == 0.2 and captured["max_tokens"] == 256
    assert captured["thinking"] == {"type": "disabled"}
    assert "max_completion_tokens" not in captured


def test_deepseek_flash_grading_request_only_on_official_host(monkeypatch):
    from ai_review.providers import openai_compatible as provider
    captured = []
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, size):
            result = {"rating": 3, "correctness": "correct", "confidence": 0.9, "explanation": "ok", "missing_points": [], "incorrect_points": []}
            return json.dumps({"choices": [{"message": {"content": json.dumps(result)}, "finish_reason": "stop"}]}).encode()
    class Opener:
        def open(self, req, timeout):
            captured.append(json.loads(req.data))
            return Response()
    monkeypatch.setattr(provider, "build_opener", lambda *a: Opener())
    ctx = SimpleNamespace(supported=True, targets=("answer",), question="q", context="c")
    for base, model in [("https://api.deepseek.com/v1", "deepseek-flash"), ("https://example.com/v1", "deepseek-flash"), ("https://api.deepseek.com", "deepseek-v4-pro")]:
        assert provider.grade({"base_url": base, "model": model, "max_tokens": 512}, ctx, "answer")["rating"] == 3
    assert captured[0]["thinking"] == {"type": "disabled"} and captured[0]["max_tokens"] == 512
    assert all("thinking" not in body for body in captured[1:])


@pytest.mark.parametrize("finish,content,expected", [("length", "partial", "output_truncated"), ("length", "", "output_truncated"), ("stop", "", "empty_response"), ("stop", None, "empty_response"), ("stop", {"bad": "type"}, "invalid_response")])
def test_response_failures_are_distinct_without_retry(monkeypatch, finish, content, expected):
    from ai_review.providers import openai_compatible as provider
    calls = []
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, size): return json.dumps({"choices": [{"message": {"content": content}, "finish_reason": finish}]}).encode()
    class Opener:
        def open(self, req, timeout):
            calls.append(1)
            return Response()
    monkeypatch.setattr(provider, "build_opener", lambda *a: Opener())
    with pytest.raises(ProviderError) as exc:
        provider.test_connection({"base_url": "https://api.deepseek.com", "model": "deepseek-flash"})
    assert exc.value.code == expected and len(calls) == 1


def test_deepseek_balance_error_is_specific(monkeypatch):
    from urllib.error import HTTPError
    from ai_review.providers import openai_compatible as provider
    class Opener:
        def open(self, req, timeout): raise HTTPError(req.full_url, 402, "private detail", {}, None)
    monkeypatch.setattr(provider, "build_opener", lambda *a: Opener())
    for host, expected in [("https://api.deepseek.com", "insufficient_balance"), ("https://example.com", "http_error")]:
        with pytest.raises(ProviderError) as exc:
            provider.test_connection({"base_url": host, "model": "deepseek-flash"})
        assert exc.value.code == expected and "private detail" not in str(exc.value)


def reasoning_config(**options):
    return {"base_url": "https://example.com/v1", "model": "fake", "max_tokens": 512, "top_p": 0.8,
            "reasoning": {"enabled": True, "default": "low", "features": {"questioning": "high"},
                          "supported_levels": ["low", "high"], **options}}


def test_connection_checks_selected_feature_and_sampling_parameters(monkeypatch):
    from ai_review.providers import openai_compatible as provider
    requests = []
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, n): return b'{"choices":[{"message":{"content":"OK"}}]}'
    class Opener:
        def open(self, request, timeout):
            requests.append(json.loads(request.data))
            return Response()
    monkeypatch.setattr(provider, "build_opener", lambda *args: Opener())
    cfg = reasoning_config(sampling="omit_both", token_parameter="max_completion_tokens")
    result = provider.test_connection(cfg, feature="questioning")
    assert isinstance(result, float) and result.reasoning_fallback is False
    assert requests[0]["reasoning_effort"] == "high"
    assert "temperature" not in requests[0] and "top_p" not in requests[0]
    assert requests[0]["max_completion_tokens"] == 256 and "max_tokens" not in requests[0]


@pytest.mark.parametrize("allow,expected_count,expected", [(False, 1, "unsupported_reasoning_parameter"), (True, 2, "success")])
def test_explicit_reasoning_rejection_only_retries_with_permission(monkeypatch, allow, expected_count, expected):
    from urllib.error import HTTPError
    from io import BytesIO
    from ai_review.providers import openai_compatible as provider
    requests = []
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, n): return b'{"choices":[{"message":{"content":"OK"}}]}'
    class Opener:
        def open(self, request, timeout):
            requests.append(json.loads(request.data))
            if len(requests) == 1:
                body = b'{"error":{"param":"reasoning_effort","code":"unsupported_parameter"}}'
                raise HTTPError(request.full_url, 400, "bad", {}, BytesIO(body))
            return Response()
    monkeypatch.setattr(provider, "build_opener", lambda *args: Opener())
    if allow:
        result = provider.test_connection(reasoning_config(allow_fallback=True), report_fallback=True)
        assert result.reasoning_fallback is True
        assert "reasoning_effort" not in requests[1]
    else:
        with pytest.raises(ProviderError) as exc:
            provider.test_connection(reasoning_config())
        assert exc.value.code == expected
    assert len(requests) == expected_count


@pytest.mark.parametrize("status,body", [(400, b'{"error":{"param":"temperature","code":"unsupported_parameter"}}'),
                                         (401, b'{"error":{"param":"reasoning_effort","code":"unsupported_parameter"}}'),
                                         (400, b'{"error":{"message":"bad request"}}')])
def test_other_errors_never_trigger_reasoning_retry(monkeypatch, status, body):
    from urllib.error import HTTPError
    from io import BytesIO
    from ai_review.providers import openai_compatible as provider
    calls = []
    class Opener:
        def open(self, request, timeout):
            calls.append(1)
            raise HTTPError(request.full_url, status, "private", {}, BytesIO(body))
    monkeypatch.setattr(provider, "build_opener", lambda *args: Opener())
    with pytest.raises(ProviderError): provider.test_connection(reasoning_config(allow_fallback=True))
    assert len(calls) == 1


def test_fallback_requires_caller_to_surface_notice(monkeypatch):
    from io import BytesIO
    from urllib.error import HTTPError
    from ai_review.providers import openai_compatible as provider
    calls = []
    class Opener:
        def open(self, request, timeout):
            calls.append(1)
            raise HTTPError(request.full_url, 400, "bad", {}, BytesIO(b'{"error":{"param":"reasoning_effort","code":"unsupported_parameter"}}'))
    monkeypatch.setattr(provider, "build_opener", lambda *args: Opener())
    with pytest.raises(ProviderError) as exc:
        provider.test_connection(reasoning_config(allow_fallback=True))
    assert exc.value.code == "reasoning_fallback_notice_required" and len(calls) == 1
