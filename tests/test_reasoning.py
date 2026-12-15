import pytest

from ai_review.core.reasoning import reasoning_parameter, request_options
from ai_review.providers.base import ProviderError


def test_reasoning_is_opt_in_and_default_is_omitted():
    assert reasoning_parameter({}, "grading") is None
    assert reasoning_parameter({"reasoning": {"enabled": True}}, "grading") is None


def test_feature_override_inheritance_and_mapping():
    config = {"reasoning": {"enabled": True, "default": "low", "supported_levels": ["low", "high"],
                            "features": {"questioning": "high"}, "mapping": {"high": "provider-high"}}}
    assert reasoning_parameter(config, "grading") == "low"
    assert reasoning_parameter(config, "questioning") == "provider-high"
    assert reasoning_parameter(config, "follow_up") == "low"


def test_unsupported_level_fails_closed():
    config = {"reasoning": {"enabled": True, "default": "high", "supported_levels": ["low"]}}
    with pytest.raises(ProviderError):
        reasoning_parameter(config, "grading")


def test_default_override_and_invalid_mapping():
    config = {"reasoning": {"enabled": True, "default": "high", "supported_levels": ["high"],
                            "features": {"grading": "default"}, "mapping": {"high": ""}}}
    assert reasoning_parameter(config, "grading") is None
    with pytest.raises(ProviderError):
        reasoning_parameter(config, "explanation")


def test_compatibility_options_are_explicit_and_disabled_by_default():
    assert request_options({}) == (False, "auto", "auto")
    config = {"reasoning": {"allow_fallback": True, "sampling": "omit_both", "token_parameter": "max_completion_tokens"}}
    assert request_options(config) == (True, "omit_both", "max_completion_tokens")


@pytest.mark.parametrize("value", [{"allow_fallback": "yes"}, {"sampling": "unknown"}, {"token_parameter": "other"}])
def test_invalid_compatibility_options_fail_closed(value):
    with pytest.raises(ProviderError): request_options({"reasoning": value})
