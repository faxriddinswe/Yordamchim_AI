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
