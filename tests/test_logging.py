from __future__ import annotations

import io
import json
import logging

from app.core.logging import REDACTED, redact_text, setup_logging


def capture(level: str = "INFO") -> io.StringIO:
    buf = io.StringIO()
    setup_logging(level, stream=buf)
    return buf


def test_json_output_and_extras() -> None:
    buf = capture()
    logging.getLogger("t").info("hello", extra={"event": "x.y", "duration_ms": 12})
    rec = json.loads(buf.getvalue())
    assert rec["msg"] == "hello"
    assert rec["event"] == "x.y"
    assert rec["duration_ms"] == 12
    assert rec["level"] == "INFO"
    assert rec["ts"].endswith("+00:00")


def test_token_redacted_in_message() -> None:
    buf = capture()
    tok = "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    logging.getLogger("t").error("failed with %s", tok)
    out = buf.getvalue()
    assert tok not in out
    assert REDACTED in out


def test_sensitive_extra_keys_dropped() -> None:
    buf = capture()
    logging.getLogger("t").info(
        "m",
        extra={"message_text": "salom", "amount_minor": 2500000, "email_body": "b", "ctx": "ok"},
    )
    rec = json.loads(buf.getvalue())
    assert rec["message_text"] == REDACTED
    assert rec["amount_minor"] == REDACTED
    assert rec["email_body"] == REDACTED
    assert rec["ctx"] == "ok"


def test_card_phone_amount_patterns() -> None:
    assert "8600" not in redact_text("karta 8600 1234 5678 9012 ok")
    assert "998" not in redact_text("tel +998 90 123 45 67")
    assert "25000" not in redact_text("taksi 25000 so'm")
    assert "5 mln" not in redact_text("maosh 5 mln")
    assert "$12.5" not in redact_text("paid $12.5")
    assert "Authorization" not in redact_text("Authorization: Bearer abcdefghijklmnop").replace(
        "authorization", "Authorization"
    ) or "abcdefghijklmnop" not in redact_text("Authorization: Bearer abcdefghijklmnop")


def test_exception_logs_type_and_redacts() -> None:
    buf = capture()
    try:
        raise ValueError("token=abc123secret")
    except ValueError:
        logging.getLogger("t").exception("boom")
    out = buf.getvalue()
    assert "abc123secret" not in out
    assert json.loads(out)["exc_type"] == "ValueError"


def test_plain_ids_not_mangled() -> None:
    assert redact_text("user_id=42 update_id=1234567") == "user_id=42 update_id=1234567"


def test_exception_text_and_traceback_text_not_logged() -> None:
    buf = capture()
    secret = "Maxfiy qator: parol hunter2 karta"

    def inner() -> None:
        password_in_local = secret  # noqa: F841
        raise ValueError(secret)

    try:
        inner()
    except ValueError:
        logging.getLogger("t").exception("boom")
    out = buf.getvalue()
    assert "hunter2" not in out
    assert "Maxfiy" not in out
    assert "Traceback" not in out
    assert "raise ValueError" not in out
    rec = json.loads(out)
    assert rec["exc_type"] == "ValueError"
    assert "exc" not in rec
    assert any(f.endswith(":inner") and "test_logging.py:" in f for f in rec["exc_frames"])
    assert all(f.count(":") == 2 for f in rec["exc_frames"])


def test_bot_token_in_url_redacted() -> None:
    tok = "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw0"
    for url in (
        f"https://api.telegram.org/bot{tok}/getMe",
        f"https://api.telegram.org/file/bot{tok}/voice/file_1.oga",
    ):
        out = redact_text(f"404 {url}")
        assert "AAHdq" not in out
        assert "123456789" not in out


def test_provider_keys_redacted() -> None:
    gem = "AIza" + "SyA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q"  # soxta, bo'laklardan yig'ilgan (gitleaks)
    for key in (
        gem,
        "sk-ant-api03-abcdEFGH1234ijklMNOP5678",
        "sk-proj-abcdEFGH1234ijklMNOP5678qrst",
        "sk-abcdEFGH1234ijklMNOP5678",
        "ghp_abcdEFGH1234ijklMNOP5678",
    ):
        out = redact_text(f"error key={key} end; again {key}")
        assert key not in out, key
        assert key[6:20] not in out


def test_generic_long_token_redacted_but_words_kept() -> None:
    tok = "Zm9vYmFyMTIzNDU2Nzg5MGFiY2RlZjEyMzQ1Njc4OTA"
    assert tok not in redact_text(f"value {tok}")
    assert redact_text("handler app/core/logging.py failed") == "handler app/core/logging.py failed"
    assert redact_text("internationalization_configuration_management_service") == (
        "internationalization_configuration_management_service"
    )


def test_registered_secret_literal_replaced() -> None:
    from app.core.logging import clear_secrets, register_secrets

    register_secrets(["short-but-known-secret"])
    try:
        assert redact_text("x short-but-known-secret y") == f"x {REDACTED} y"
    finally:
        clear_secrets()


def test_prod_clamps_levels() -> None:
    setup_logging("DEBUG", io.StringIO(), prod=True)
    assert logging.getLogger().level == logging.INFO
    for name in ("anthropic", "openai", "httpx", "httpcore", "aiohttp", "google", "google_genai"):
        assert logging.getLogger(name).level >= logging.WARNING
    setup_logging("DEBUG", io.StringIO())
    assert logging.getLogger().level == logging.DEBUG
    assert logging.getLogger("anthropic").level == logging.WARNING
    setup_logging("INFO", io.StringIO())
