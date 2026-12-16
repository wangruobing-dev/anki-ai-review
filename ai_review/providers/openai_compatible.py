"""Synchronous Chat Completions client; invoke from a background worker."""
import json
import re
import socket
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .base import ProviderError
from .vision import attach, check_images
from ..core.grading import build_messages, validate_result
from ..core.reasoning import reasoning_parameter, request_options
from ..core.learning import build_learning_messages, validate_learning_result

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

class ProviderText(str):
    """String-compatible response with explicit reasoning fallback metadata."""
    def __new__(cls, value, *, reasoning_fallback=False, elapsed_ms=0, total_tokens=None):
        instance = super().__new__(cls, value)
        instance.reasoning_fallback = reasoning_fallback
        instance.elapsed_ms = elapsed_ms
        instance.total_tokens = total_tokens
        return instance


class ConnectionResult(float):
    """Elapsed milliseconds, with explicit reasoning fallback metadata."""
    def __new__(cls, value, *, reasoning_fallback=False):
        instance = super().__new__(cls, value)
        instance.reasoning_fallback = reasoning_fallback
        return instance


def _unsupported_reasoning_error(exc):
    """Only structured 400/422 errors explicitly naming this parameter qualify."""
    if exc.code not in (400, 422):
        return False
    try:
        data = json.loads(exc.read(8193).decode("utf-8"))
        error = data.get("error", {})
        if not isinstance(error, dict):
            return False
        param = error.get("param")
        code = str(error.get("code") or "").lower()
        message = str(error.get("message") or "").lower()
        mentions = param == "reasoning_effort" or "reasoning_effort" in message
        unsupported = any(term in code or term in message for term in ("unsupported", "not supported", "unknown parameter", "unrecognized parameter"))
        return mentions and unsupported
    except (ValueError, UnicodeError, AttributeError, TypeError, OSError):
        return False


def _request(config, messages, *, connection_test=False, feature="grading", report_fallback=False):
    started = time.monotonic()
    url = _endpoint(config.get("base_url", ""))
    model, key = config.get("model"), config.get("api_key", "")
    timeout = config.get("timeout", 60)
    temperature, max_tokens = config.get("temperature", 0.2), config.get("max_tokens", 1024)
    top_p = config.get("top_p")
    if (not isinstance(model, str) or not model.strip() or not isinstance(key, str)
        or type(timeout) not in (int, float) or not 0 < timeout <= 600
        or type(temperature) not in (int, float) or not 0 <= temperature <= 2
        or type(max_tokens) is not int or not 1 <= max_tokens <= 131072
        or top_p is not None and (type(top_p) not in (int, float) or not 0 < top_p <= 1)):
        raise ProviderError("invalid_config")
    effort = reasoning_parameter(config, feature)
    allow_fallback, sampling, token_parameter = request_options(config)
    host = urlsplit(url).hostname
    deepseek_flash = host == "api.deepseek.com" and model.strip().lower() == "deepseek-flash"
    openai_reasoning = host == "api.openai.com" and re.match(r"^o[1-9](?:$|[-.])", model.strip(), re.IGNORECASE)
    limit = (256 if deepseek_flash or effort is not None else 16) if connection_test else max_tokens
    if token_parameter == "auto":
        token_parameter = "max_completion_tokens" if openai_reasoning else "max_tokens"
    body = {"model": model.strip(), "messages": messages, token_parameter: limit}
    if sampling not in ("omit_temperature", "omit_both") and not (openai_reasoning and sampling == "auto"):
        body["temperature"] = temperature
    if top_p is not None and sampling not in ("omit_top_p", "omit_both") and not (openai_reasoning and sampling == "auto"):
        body["top_p"] = top_p
    if effort is not None:
        body["reasoning_effort"] = effort
    if deepseek_flash and effort is None:
        body["thinking"] = {"type": "disabled"}
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key.strip():
        headers["Authorization"] = "Bearer " + key.strip()
    fallback_used = False
    while True:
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
            if (isinstance(content, list) and content and all(
                    isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str)
                    for part in content)):
                content = "".join(part["text"] for part in content)
            if content is None or isinstance(content, str) and not content.strip():
                raise ProviderError("empty_response")
            if not isinstance(content, str):
                raise ValueError()
            usage = payload.get("usage")
            tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
            return ProviderText(content, reasoning_fallback=fallback_used,
                                elapsed_ms=round((time.monotonic() - started) * 1000),
                                total_tokens=tokens if type(tokens) is int and tokens >= 0 else None)
        except ProviderError:
            raise
        except HTTPError as exc:
            unsupported = "reasoning_effort" in body and _unsupported_reasoning_error(exc)
            if unsupported and allow_fallback and not fallback_used and not report_fallback:
                # Callers must explicitly promise to surface the metadata;
                # otherwise a successful fallback would be invisible to users.
                raise ProviderError("reasoning_fallback_notice_required") from None
            if unsupported and allow_fallback and not fallback_used:
                del body["reasoning_effort"]
                fallback_used = True
                continue
            if unsupported:
                code = "unsupported_reasoning_parameter"
            elif exc.code in (401, 403):
                code = "authentication_error"
            elif exc.code == 402 and host == "api.deepseek.com":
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


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _grading_object(content):
    """Accept a single complete object, never guess a score from prose."""
    text = content.strip().lstrip("\ufeff").strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.I | re.S)
    if fence:
        text = fence.group(1)
    try:
        result = json.loads(text, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise ProviderError("grading_json") from None
    if not isinstance(result, dict):
        raise ProviderError("grading_fields")
    rating = result.get("rating")
    if isinstance(rating, str) and re.fullmatch("[1-4]", rating.strip()):
        result["rating"] = int(rating.strip())
    confidence = result.get("confidence")
    if isinstance(confidence, str) and re.fullmatch(r"(?:0(?:\.\d+)?|1(?:\.0+)?)", confidence.strip()):
        result["confidence"] = float(confidence.strip())
    if isinstance(result.get("correctness"), str):
        result["correctness"] = result["correctness"].strip().lower()
    return result


def grade(config, context, answer):
    # Exact recall of a single original text blank needs no model inference.
    if (getattr(context, "original_cloze", False) and context.supported and not context.images
            and len(context.targets) == 1 and isinstance(answer, str) and answer.strip()
            and "[…]" not in context.targets[0] and answer.strip() == context.targets[0].strip()):
        explanation = ("Exact match for the current blank." if config.get("reply_language") == "en-US"
                       else "与本次填空的标准答案完全一致。")
        return {"rating": 3, "correctness": "correct", "confidence": 1.0,
                "explanation": explanation, "missing_points": [], "incorrect_points": []}
    references, status = _scoped_references(config, "grading", context, answer)
    messages = build_messages(config, context, answer, _prompt_references(references)) if references else build_messages(config, context, answer)
    attach(messages, context, grading=True)
    try:
        content = _request(config, messages, report_fallback=True)
    except ProviderError as exc:
        if getattr(context, "images", ()) and exc.code == "http_error":
            raise ProviderError("image_model") from None
        raise
    result = _grading_object(content)
    check_images(result, context)
    try:
        checked = validate_result(result)
    except ProviderError:
        raise ProviderError("grading_fields") from None
    if getattr(context, "images", ()):
        checked["explanation"] += "\n" + "\n".join(
            f"[Image {i}] {text[:500]}" for i, text in enumerate(result["image_observations"], 1)
        )
    if status != "disabled":
        checked["rag_status"] = status
    if references:
        raw = result.get("citations")
        if isinstance(raw, list):
            used = {n for n in raw if type(n) is int}
            checked["sources"] = [item for item in references if item["number"] in used and item.get("title")]
        conflict = result.get("conflict")
        if isinstance(conflict, str) and conflict.strip():
            checked["conflict"] = conflict.strip()[:2000]
    return _with_request_stats(checked, content)


def learn(config, feature, context, answer="", first_result=None, follow_up=None):
    references, status = _scoped_references(config, feature, context, answer, first_result, follow_up)
    messages = build_learning_messages(feature, context, answer, first_result, follow_up,
                                       _prompt_references(references), config=config)
    content = _request(config, attach(messages, context),
                       feature="follow_up" if feature == "follow_up_feedback" else feature, report_fallback=True)
    try:
        value = json.loads(content)
    except (ValueError, TypeError):
        raise ProviderError("invalid_response") from None
    result = validate_learning_result(feature, value, context.targets, config=config, references=references)
    if status != "disabled":
        result["rag_status"] = status
    return _with_request_stats(result, content)


def _with_request_stats(result, response):
    if getattr(response, "reasoning_fallback", False):
        result["reasoning_fallback"] = True
    for key in ("elapsed_ms", "total_tokens"):
        value = getattr(response, key, None)
        if type(value) is int and value >= 0:
            result[key] = value
    return result


def _prompt_references(references):
    return [{key: item[key] for key in ("number", "title", "section", "page", "text") if key in item}
            for item in references]


def _scoped_references(config, feature, context, answer, first_result=None, conversation=None):
    settings = config.get("knowledge", {})
    feature = "follow_up" if feature == "follow_up_feedback" else feature
    features = settings.get("features") if isinstance(settings, dict) else None
    features = features if isinstance(features, dict) else {}
    if (not isinstance(settings, dict) or settings.get("enabled") is not True
            or settings.get("remote_context_consent") is not True
            or features.get(feature, feature != "grading") is not True):
        return [], "disabled"
    query = [context.question, *context.targets]
    if feature != "questioning":
        query.append(answer)
    if feature == "follow_up" and isinstance(first_result, dict):
        for key in ("missing_points", "incorrect_points"):
            query.extend(first_result.get(key, []))
    if isinstance(conversation, dict):
        query.extend(conversation.get(key, "") for key in ("user_question", "response", "question"))
    try:
        found = _learning_references(config, context, " ".join(v for v in query if isinstance(v, str))[:4000])
        return found, ("keyword_fallback" if any(row.get("fallback_error") for row in found)
                       else "found" if found else "empty")
    except (OSError, ValueError, TypeError, RuntimeError, ProviderError):
        return [], "failed"


def _learning_references(config, context, query):
    """Guard explicit consent even when directly called outside the review flow."""
    from pathlib import Path
    import sqlite3
    from ..core.knowledge import KnowledgeError, retrieve_knowledge
    settings = config.get("knowledge", {})
    if settings.get("enabled") is not True or settings.get("remote_context_consent") is not True:
        return []
    legacy = not config.get("knowledge_db_path") and isinstance(settings.get("db_path"), str)
    if legacy:
        legacy_path, library = settings["db_path"], settings.get("library_id")
        if not legacy_path or not Path(legacy_path).is_file() or not isinstance(library, str) or not library:
            return []
        config = {**config, "knowledge_db_path": legacy_path, "knowledge_retrieval": {"library_ids": [library]}}
    try:
        items = retrieve_knowledge(config, context, query or " ".join((context.question, *context.targets)))
    except KnowledgeError as exc:
        if legacy and exc.code == "unknown_knowledge_library":
            return []
        raise RuntimeError("knowledge index unavailable") from None
    except sqlite3.Error:
        raise RuntimeError("knowledge index unavailable") from None
    return [{"number": i, **{key: row[key] for key in ("title", "section", "page", "chunk_index", "text", "fallback_error") if key in row}}
            for i, row in enumerate(items, 1)]

def test_connection(config, feature="grading", *, report_fallback=False):
    started = time.monotonic()
    content = _request(config, [{"role": "user", "content": "Reply OK."}], connection_test=True, feature=feature,
                       report_fallback=report_fallback)
    return ConnectionResult((time.monotonic() - started) * 1000, reasoning_fallback=content.reasoning_fallback)

# Prevent pytest collecting this public API if imported into test modules.
test_connection.__test__ = False
