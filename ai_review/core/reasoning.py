"""Explicit opt-in reasoning parameter selection for compatible providers."""

from ..providers.base import ProviderError

LEVELS = frozenset(("default", "none", "minimal", "low", "medium", "high", "xhigh", "max"))
FEATURES = frozenset(("grading", "questioning", "follow_up", "explanation"))


def reasoning_parameter(config, feature):
    """Return the configured provider value, or None when not explicitly enabled."""
    if feature not in FEATURES:
        raise ProviderError("invalid_config")
    settings = config.get("reasoning")
    if settings is None:
        return None
    if not isinstance(settings, dict) or type(settings.get("enabled", False)) is not bool:
        raise ProviderError("invalid_config")
    if not settings.get("enabled", False):
        return None
    levels = settings.get("features", {})
    supported = settings.get("supported_levels", [])
    mapping = settings.get("mapping", {})
    if not isinstance(levels, dict) or not isinstance(supported, list) or not isinstance(mapping, dict):
        raise ProviderError("invalid_config")
    level = levels.get(feature, "inherit")
    if level == "inherit":
        level = settings.get("default", "default")
    if not isinstance(level, str) or level not in LEVELS:
        raise ProviderError("invalid_config")
    if level == "default":
        return None
    if level not in supported:
        raise ProviderError("invalid_config")
    value = mapping.get(level, level)
    if not isinstance(value, str) or not value.strip():
        raise ProviderError("invalid_config")
    return value.strip()


def request_options(config):
    """Validate explicit compatibility options without enabling reasoning."""
    settings = config.get("reasoning")
    if settings is None:
        settings = {}
    if not isinstance(settings, dict):
        raise ProviderError("invalid_config")
    allow_fallback = settings.get("allow_fallback", False)
    sampling = settings.get("sampling", "auto")
    token_parameter = settings.get("token_parameter", "auto")
    if (type(allow_fallback) is not bool
            or sampling not in ("auto", "omit_temperature", "omit_top_p", "omit_both")
            or token_parameter not in ("auto", "max_tokens", "max_completion_tokens")):
        raise ProviderError("invalid_config")
    return allow_fallback, sampling, token_parameter
