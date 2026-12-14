"""Synchronous Chat Completions client; invoke from a background worker."""
import json
import re
import socket
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .base import ProviderError
from ..core.grading import build_messages, validate_result

MAX_RESPONSE = 2 * 1024 * 1024

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _endpoint(raw):
    try:
        parts = urlsplit(raw.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError()
        path = parts.path.rstrip("/")
        if parts.hostname.lower() == "api.openai.com" and not path:
            path = "/v1"
        if not path.endswith("/chat/completions"):
            path += "/chat/completions"
        return urlunsplit((parts.scheme, parts.netloc, path, "", ""))
    except (AttributeError, ValueError):
        raise ProviderError("invalid_config") from None

def _request(config, messages, *, connection_test=False):
    url = _endpoint(config.get("base_url", ""))
    model, key = config.get("model"), config.get("api_key", "")
    timeout = config.get("timeout", 60)
    temperature, max_tokens = config.get("temperature", 0.2), config.get("max_tokens", 1024)
    if (not isinstance(model, str) or not model.strip() or not isinstance(key, str)
        or type(timeout) not in (int, float) or not 0 < timeout <= 600
        or type(temperature) not in (int, float) or not 0 <= temperature <= 2
        or type(max_tokens) is not int or not 1 <= max_tokens <= 131072):
        raise ProviderError("invalid_config")
    body = {"model": model.strip(), "messages": messages, "temperature": temperature, "max_tokens": 16 if connection_test else max_tokens}
    deepseek_flash = (urlsplit(url).hostname == "api.deepseek.com" and model.strip().lower() == "deepseek-flash")
    if deepseek_flash:
        body["thinking"] = {"type": "disabled"}
        if connection_test:
            body["max_tokens"] = 256
    # Only apply OpenAI-specific rules on its official host; compatible APIs may
    # use the same model identifiers with different parameter support.
    if urlsplit(url).hostname == "api.openai.com" and re.match(r"^o[1-9](?:$|[-.])", model.strip(), re.IGNORECASE):
        body.pop("temperature")
        body["max_completion_tokens"] = body.pop("max_tokens")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key.strip():
        headers["Authorization"] = "Bearer " + key.strip()
    try:
        req = Request(url, json.dumps(body, ensure_ascii=False).encode("utf-8"), headers, method="POST")
        with build_opener(_NoRedirect()).open(req, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ProviderError("invalid_response")
        payload = json.loads(raw.decode("utf-8"))
        choice = payload["choices"][0]
        if choice.get("finish_reason") == "length":
            raise ProviderError("output_truncated")
        content = choice["message"]["content"]
        if content is None or isinstance(content, str) and not content.strip():
            raise ProviderError("empty_response")
        if not isinstance(content, str):
            raise ValueError()
        return content
    except ProviderError:
        raise
    except HTTPError as exc:
        if exc.code in (401, 403):
            code = "authentication_error"
        elif exc.code == 402 and urlsplit(url).hostname == "api.deepseek.com":
            code = "insufficient_balance"
        elif exc.code == 429:
            code = "rate_limit"
        elif 500 <= exc.code <= 599:
            code = "server_error"
        else:
            code = "http_error"
        raise ProviderError(code) from None
    except (TimeoutError, socket.timeout):
        raise ProviderError("timeout") from None
    except URLError as exc:
        raise ProviderError("timeout" if isinstance(exc.reason, (TimeoutError, socket.timeout)) else "network_error") from None
    except (UnicodeError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        raise ProviderError("invalid_response") from None

def grade(config, context, answer):
    content = _request(config, build_messages(config, context, answer))
    try:
        result = json.loads(content)
    except (ValueError, TypeError):
        raise ProviderError("invalid_response") from None
    return validate_result(result)

def test_connection(config):
    started = time.monotonic()
    _request(config, [{"role": "user", "content": "Reply OK."}], connection_test=True)
    return (time.monotonic() - started) * 1000

# Prevent pytest collecting this public API if imported into test modules.
test_connection.__test__ = False
