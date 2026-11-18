from __future__ import annotations

import pytest

from app.core.config import DEFAULT_JWT_SECRET, Settings


def test_production_rejects_default_jwt_secret() -> None:
    settings = Settings(environment="production", jwt_secret=DEFAULT_JWT_SECRET)
    with pytest.raises(RuntimeError, match="SYNCHRO_JWT_SECRET"):
        settings.validate_for_startup()


def test_production_rejects_low_entropy_jwt_secret() -> None:
    settings = Settings(environment="production", jwt_secret="A" * 32)
    with pytest.raises(RuntimeError, match="SYNCHRO_JWT_SECRET"):
        settings.validate_for_startup()


def test_production_accepts_high_entropy_jwt_secret() -> None:
    settings = Settings(
        environment="production",
        jwt_secret="t7#kG2@vP9!qR4%nM8^aL5&cZ3*bD6$wE1",
        # The provider default is now openai_compatible; a production box must
        # configure a base URL, otherwise validate_for_startup() fails (mock is
        # never a product default).
        ai_provider="mock",
    )
    settings.validate_for_startup()


def test_openai_compatible_requires_base_url() -> None:
    settings = Settings(
        environment="test",
        ai_provider="openai_compatible",
        ai_base_url="   ",
    )
    with pytest.raises(RuntimeError, match="SYNCHRO_AI_BASE_URL"):
        settings.validate_for_startup()


def test_openai_compatible_allows_keyless_local_provider() -> None:
    settings = Settings(
        environment="test",
        ai_provider="openai_compatible",
        ai_base_url="http://127.0.0.1:11434/v1",
    )
    settings.validate_for_startup()
    assert settings.ai_api_key_value == ""


def test_ai_prices_are_parsed_from_configuration() -> None:
    settings = Settings(ai_prices={"model-a": [10, 20]})
    assert settings.ai_prices == {"model-a": (10.0, 20.0)}


def test_empty_ai_prices_from_env_are_allowed() -> None:
    settings = Settings(ai_prices="")
    assert settings.ai_prices == {}


def test_invalid_ai_prices_json_is_rejected() -> None:
    with pytest.raises(ValueError, match="SYNCHRO_AI_PRICES"):
        Settings(ai_prices="{not json}")


def test_vision_models_accept_comma_and_json(monkeypatch) -> None:
    """SYNCHRO_VISION_MODELS must accept a comma string (not only JSON)."""
    from app.core.config import Settings

    monkeypatch.setenv("SYNCHRO_VISION_MODELS", "deepseek-v4.1-flash,qwen3.7-flash")
    settings = Settings()
    assert settings.vision_models == ["deepseek-v4.1-flash", "qwen3.7-flash"]

    monkeypatch.setenv("SYNCHRO_VISION_MODELS", '["a","b"]')
    settings = Settings()
    assert settings.vision_models == ["a", "b"]


def test_auto_approve_skills_accept_comma(monkeypatch) -> None:
    from app.core.config import Settings

    monkeypatch.setenv("SYNCHRO_AUTO_APPROVE_SKILLS", "git_commit,write_file")
    settings = Settings()
    assert settings.auto_approve_skills == ["git_commit", "write_file"]


def test_cors_origins_accept_comma_separated_value() -> None:
    settings = Settings(cors_origins="http://a.test, http://b.test")
    assert settings.cors_origins == ["http://a.test", "http://b.test"]


def test_default_model_is_added_to_model_list() -> None:
    settings = Settings(default_model="custom-model", available_models="a,b")
    assert settings.model_list == ["custom-model", "a", "b"]
