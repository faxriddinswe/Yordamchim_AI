from __future__ import annotations

import pytest
from app.core.config import Settings, load_settings, load_settings_or_exit
from app.core.errors import ConfigError

from tests.conftest import VALID_KEY, VALID_TOKEN


def test_valid_settings(valid_env: dict[str, str]) -> None:
    s = Settings(_env_file=None)
    assert s.owner_telegram_id == 42
    assert s.default_tz == "Asia/Tashkent"
    assert s.is_sqlite
    assert s.health_host == "127.0.0.1"


def test_secrets_not_in_repr(valid_env: dict[str, str]) -> None:
    s = Settings(_env_file=None)
    assert VALID_TOKEN not in repr(s)
    assert VALID_KEY not in repr(s)
    assert VALID_TOKEN not in str(s)


def test_missing_all_lists_every_field(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("TELEGRAM_BOT_TOKEN", "OWNER_TELEGRAM_ID", "DATABASE_URL", "APP_ENCRYPTION_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir("/")  # .env topilmasin
    with pytest.raises(ConfigError) as ei:
        load_settings()
    msg = str(ei.value)
    for name in ("TELEGRAM_BOT_TOKEN", "OWNER_TELEGRAM_ID", "DATABASE_URL", "APP_ENCRYPTION_KEY"):
        assert name in msg
    assert "majburiy" in msg


@pytest.mark.parametrize(
    ("var", "value", "needle"),
    [
        ("TELEGRAM_BOT_TOKEN", "not-a-token", "TELEGRAM_BOT_TOKEN"),
        ("OWNER_TELEGRAM_ID", "0", "OWNER_TELEGRAM_ID"),
        ("OWNER_TELEGRAM_ID", "@username", "OWNER_TELEGRAM_ID"),
        ("DATABASE_URL", "sqlite:///x.db", "DATABASE_URL"),
        ("APP_ENCRYPTION_KEY", "short", "APP_ENCRYPTION_KEY"),
        ("DEFAULT_TZ", "Mars/Base", "DEFAULT_TZ"),
        ("HEALTH_PORT", "70000", "HEALTH_PORT"),
    ],
)
def test_invalid_values_fail_fast_without_leaking(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, var: str, value: str, needle: str
) -> None:
    monkeypatch.setenv(var, value)
    with pytest.raises(ConfigError) as ei:
        load_settings()
    assert needle in str(ei.value)
    if var in ("TELEGRAM_BOT_TOKEN", "APP_ENCRYPTION_KEY"):
        assert value not in str(ei.value)  # sirlar xabarga tushmasin


def test_key_wrong_length(valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    import base64

    monkeypatch.setenv("APP_ENCRYPTION_KEY", base64.urlsafe_b64encode(b"x" * 16).decode())
    with pytest.raises(ConfigError, match="32 bayt"):
        load_settings()


def test_exit_code_1(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from app.core import config

    for k in ("TELEGRAM_BOT_TOKEN", "OWNER_TELEGRAM_ID", "DATABASE_URL", "APP_ENCRYPTION_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir("/")
    config.get_settings.cache_clear()
    with pytest.raises(SystemExit) as ei:
        load_settings_or_exit()
    assert ei.value.code == 1
    assert "TELEGRAM_BOT_TOKEN" in capsys.readouterr().err
    config.get_settings.cache_clear()


def test_prod_rejects_debug_log_level(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    with pytest.raises(Exception, match="LOG_LEVEL=DEBUG taqiqlangan"):
        load_settings()
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    assert load_settings().app_env == "prod"
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    assert load_settings().log_level == "DEBUG"
