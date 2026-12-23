from __future__ import annotations

import pytest

from app.services.anonymize import DEFAULT_POLICY, anonymize

INN_12 = "770123456789"


def test_email_is_redacted() -> None:
    text, count = anonymize("mail me at alice@example.com")
    assert "[EMAIL_1]" in text
    assert count == 1
    assert "alice@example" not in text


def test_phone_is_redacted() -> None:
    text, count = anonymize("call +7 916 123 45 67 or 8 903 1112233")
    assert "[PHONE_1]" in text and "[PHONE_2]" in text
    assert count == 2
    assert "916" not in text


def test_card_is_redacted() -> None:
    card = "4111 1111 1111 1111"
    text, count = anonymize(f"pay with {card}")
    assert "[CARD_1]" in text
    assert count == 1
    assert "4111" not in text


def test_passport_is_redacted() -> None:
    text, count = anonymize("passport 4502 123456")
    assert "[PASSPORT_1]" in text
    assert count == 1


def test_snils_is_redacted() -> None:
    text, count = anonymize("snils 123-456-789 01")
    assert "[SNILS_1]" in text
    assert count == 1


def test_inn_is_redacted_as_12_digits() -> None:
    text, count = anonymize(f"inn {INN_12}")
    assert "[INN_1]" in text
    assert count == 1


def test_api_key_value_keeps_label() -> None:
    text, count = anonymize("api_key: sk-superwidevalue123456")
    assert text.startswith("api_key: [SECRET_1]")
    assert count == 1
    assert "sk-superwide" not in text


def test_short_password_value_is_masked() -> None:
    text, count = anonymize("root password=abc")
    assert "[SECRET_1]" in text
    assert "abc" not in text
    assert count == 1


def test_short_key_value_is_masked() -> None:
    text, count = anonymize("key=xyz")
    assert "[SECRET_1]" in text
    assert "xyz" not in text
    assert count == 1


def test_empty_secret_value_is_not_masked() -> None:
    text, count = anonymize("password= ")
    assert "[SECRET" not in text
    assert count == 0


def test_standalone_secret_token_is_redacted() -> None:
    text, count = anonymize("AWS access key AKIAIOSFODNN7EXAMPLE")
    assert "[SECRET_1]" in text
    assert count == 1
    assert "AKIA" not in text


def test_default_policy_is_pii() -> None:
    assert DEFAULT_POLICY == "pii"


def test_pii_policy_redacts_email() -> None:
    text, count = anonymize("a@b.com secret value 1234567890abc")
    assert "[EMAIL_1]" in text
    assert count >= 1


def test_secrets_policy_ignores_email() -> None:
    text, count = anonymize("contact a@b.com password=abcdefgh12345", "secrets")
    assert "a@b.com" in text  # email untouched
    assert "[SECRET_1]" in text
    assert count == 1


def test_strict_policy_redacts_long_digit_sequences() -> None:
    long_digits = "12345678901234567890"
    text, count = anonymize(f"token {long_digits}", "strict")
    assert "[SECRET_1]" in text
    assert count == 1


def test_pii_policy_ignores_long_digit_sequences() -> None:
    long_digits = "12345678901234567890"
    text, count = anonymize(f"token {long_digits}", "pii")
    assert long_digits in text
    assert count == 0


def test_indices_increment_across_same_type() -> None:
    text, count = anonymize("a@x.com b@y.com c@z.com")
    assert "[EMAIL_1]" in text and "[EMAIL_2]" in text and "[EMAIL_3]" in text
    assert count == 3


def test_invalid_policy_raises() -> None:
    with pytest.raises(ValueError):
        anonymize("a@b.com", "nonsense")  # type: ignore[arg-type]


def test_email_detector_is_linear_on_long_unbroken_text() -> None:
    """A 50k-letter token used to take seconds (quadratic email regex) and
    freeze the single backend event loop; it must now finish instantly."""
    import time

    started = time.perf_counter()
    text, count = anonymize("a" * 50_000, "pii")
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5
    assert count == 0
    assert len(text) == 50_000


def test_email_and_phone_are_still_redacted() -> None:
    text, count = anonymize("user.name+tag@example.com, +7 999 123-45-67")
    assert "[EMAIL_1]" in text
    assert "[PHONE_1]" in text
    assert count == 2
