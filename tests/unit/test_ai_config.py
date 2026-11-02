"""AI settings merge, validation and masking."""
from __future__ import annotations

import pytest

from app.ai import config as ai_config
from app.models import AiConfig


def test_validate_base_url_accepts_gateway_shapes() -> None:
    for value in ("https://api.example.com/v1", "http://host.docker.internal:9090/v1"):
        assert ai_config.validate_base_url(value) == value.rstrip("/")


@pytest.mark.parametrize("value", [
    "",
    "   ",
    "ftp://api.example.com",
    "api.example.com/v1",
    "https://user:secret@api.example.com/v1",
    "https://169.254.169.254/latest/meta-data",
    "https://api.example.com/v1?key=1",
    "https://api.example.com/v1#frag",
    "https://api.example.com/a b",
    123,
])
def test_validate_base_url_rejects(value: object) -> None:
    with pytest.raises(ai_config.ConfigError):
        ai_config.validate_base_url(value)


def test_coerce_ranges() -> None:
    assert ai_config.coerce("ai_max_tokens", 4096) == 4096
    assert ai_config.coerce("ai_temperature", 0.5) == 0.5
    assert ai_config.coerce("ai_json_mode", True) is True
    for key, bad in (("ai_max_tokens", 64), ("ai_max_tokens", 99_999), ("ai_max_tokens", "4096"),
                     ("ai_temperature", 2.5), ("ai_json_mode", "yes"), ("ai_model", ""),
                     ("unknown_key", 1)):
        with pytest.raises(ai_config.ConfigError):
            ai_config.coerce(key, bad)


def test_public_view_never_carries_the_key() -> None:
    row = AiConfig(id=1, values={"ai_model": "gateway-model"}, api_key="super-secret")
    view = ai_config.public(row, {**ai_config.merge(row), "ai_api_key": row.api_key})
    assert "api_key" not in view and "ai_api_key" not in view
    flat = repr(view)
    assert "super-secret" not in flat
    assert view["key_present"] is True and view["key_source"] == "db"
    assert view["model"] == "gateway-model" and view["overridden"] == ["ai_model"]
