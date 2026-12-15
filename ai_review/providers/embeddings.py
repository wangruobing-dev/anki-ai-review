"""OpenAI-compatible Embeddings client with an explicit upload-consent guard."""

from __future__ import annotations

import json
import math
import re
import socket
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .base import ProviderError


MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_BATCH_SIZE = 256
MAX_INPUT_CHARS = 200_000


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _endpoint(raw: str) -> str:
    try:
        parts = urlsplit(raw.strip())
        if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.username
                or parts.password or parts.query or parts.fragment):
            raise ValueError()
        if parts.scheme == "http" and parts.hostname.casefold() not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError()
        path = parts.path.rstrip("/")
        if path.endswith("/embeddings"):
            endpoint_path = path
        else:
            endpoint_path = path + "/embeddings"
        return urlunsplit((parts.scheme, parts.netloc, endpoint_path, "", ""))
    except (AttributeError, ValueError):
        raise ProviderError("invalid_embedding_config") from None


def embedding_model_key(config: dict) -> str:
    """Return a non-secret namespace distinguishing endpoint/model/dimensions."""
    import hashlib
    endpoint = _endpoint(config.get("base_url", ""))
    model = config.get("model")
    dimensions = config.get("dimensions", 0)
    if not isinstance(model, str) or not model.strip():
        raise ProviderError("invalid_embedding_config")
    if type(dimensions) is not int or dimensions < 0 or dimensions > 65536:
        raise ProviderError("invalid_embedding_config")
    identity = f"{endpoint}\n{model.strip()}\n{dimensions}"
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _validate_config(config: dict) -> tuple[str, str, str, int, float]:
    if not isinstance(config, dict):
        raise ProviderError("invalid_embedding_config")
    if config.get("allow_upload") is not True:
        raise ProviderError("embedding_upload_not_authorized")
    endpoint = _endpoint(config.get("base_url", ""))
    model, key = config.get("model"), config.get("api_key", "")
    dimensions = config.get("dimensions", 0)
    batch_size = config.get("batch_size", 16)
    timeout = config.get("timeout", 30)
    if (not isinstance(model, str) or not model.strip() or not isinstance(key, str)
            or type(dimensions) is not int or not 0 <= dimensions <= 65536
            or type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH_SIZE
            or type(timeout) not in (int, float) or not 0 < timeout <= 600):
        raise ProviderError("invalid_embedding_config")
    return endpoint, model.strip(), key.strip(), dimensions, float(timeout)


def embed_texts(config: dict, texts: list[str]) -> list[list[float]]:
    """Embed a small batch; only the user's explicit allow_upload setting permits transmission."""
    endpoint, model, api_key, dimensions, timeout = _validate_config(config)
    if not isinstance(texts, list) or len(texts) > MAX_BATCH_SIZE:
        raise ProviderError("invalid_embedding_input")
    if not texts:
        return []
    if any(not isinstance(text, str) or not text.strip() or len(text) > MAX_INPUT_CHARS for text in texts):
        raise ProviderError("invalid_embedding_input")
    body = {"model": model, "input": texts}
    if dimensions:
        body["dimensions"] = dimensions
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    request = Request(endpoint, json.dumps(body, ensure_ascii=False).encode("utf-8"), headers, method="POST")
    try:
        with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderError("embedding_response_too_large")
        payload = json.loads(raw.decode("utf-8"))
        rows = payload["data"]
        if not isinstance(rows, list) or len(rows) != len(texts):
            raise ValueError()
        indexes = [row.get("index") for row in rows]
        if any(type(index) is not int for index in indexes) or sorted(indexes) != list(range(len(texts))):
            raise ValueError()
        rows.sort(key=lambda item: item.get("index", -1))
        vectors = []
        expected_size = dimensions or None
        for row in rows:
            vector = row["embedding"]
            if not isinstance(vector, list) or not vector or expected_size and len(vector) != expected_size:
                raise ValueError()
            normalized = []
            for value in vector:
                if type(value) not in (int, float) or not math.isfinite(value):
                    raise ValueError()
                normalized.append(float(value))
            vectors.append(normalized)
        actual_dimensions = len(vectors[0])
        if any(len(vector) != actual_dimensions for vector in vectors):
            raise ValueError()
        return vectors
    except ProviderError:
        raise
    except HTTPError as exc:
        if exc.code in (401, 403):
            code = "authentication_error"
        elif exc.code == 429:
            code = "rate_limit"
        elif 500 <= exc.code <= 599:
            code = "server_error"
        else:
            code = "embedding_http_error"
        raise ProviderError(code) from None
    except (TimeoutError, socket.timeout):
        raise ProviderError("timeout") from None
    except URLError as exc:
        raise ProviderError("timeout" if isinstance(exc.reason, (TimeoutError, socket.timeout)) else "network_error") from None
    except (UnicodeError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        raise ProviderError("invalid_embedding_response") from None


def test_connection(config: dict) -> float:
    """Send one synthetic string to validate endpoint, auth, model and dimensions."""
    started = time.monotonic()
    embed_texts(config, ["AI Review embedding connection test"])
    return (time.monotonic() - started) * 1000


test_connection.__test__ = False
