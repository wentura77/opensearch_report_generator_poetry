from datetime import datetime, timezone

import pytest

import config
from report_generator.errors import ConfigError


def test_env_helpers_parse_values() -> None:
    env = {
        "BOOL_TRUE": "yes",
        "BOOL_FALSE": "off",
        "INT": "42",
        "FLOAT": "0.5",
    }
    assert config._env_bool(env, "BOOL_TRUE", False) is True
    assert config._env_bool(env, "BOOL_FALSE", True) is False
    assert config._env_bool({}, "MISSING", True) is True
    assert config._env_int(env, "INT", 1) == 42
    assert config._env_float(env, "FLOAT", 1.0) == 0.5
    assert config._env_int({"INT": "bad"}, "INT", 1) == 1
    assert config._env_float({"FLOAT": "bad"}, "FLOAT", 1.0) == 1.0


def test_parse_iso_utc_handles_naive_and_zulu() -> None:
    zulu = config._parse_iso_utc("2026-12-01T00:00:00Z")
    naive = config._parse_iso_utc("2026-12-01T00:00:00")
    assert zulu == naive
    assert zulu.tzinfo is not None


def test_get_previous_month_range_uses_previous_calendar_month() -> None:
    now = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
    start, end, label = config.get_previous_month_range(now)
    assert start == "2025-12-01T00:00:00Z"
    assert end == "2025-12-31T23:59:59Z"
    assert label == "Декабрь 2025"


def test_load_settings_parses_env_and_defaults() -> None:
    settings = config.load_settings({})
    assert settings.start_dt == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert settings.end_dt.microsecond == 999999
    assert settings.products_file == "products.d"
    assert settings.report_title == "Бюллетень безопасности и релизов продуктов"
    assert settings.max_issues_per_tab == 25
    assert settings.enable_auto_translate is True


def test_load_settings_reads_custom_global_values() -> None:
    settings = config.load_settings(
        {
            "PRODUCTS_FILE": "custom.yaml",
            "REPORT_TITLE": "Свой отчёт",
            "MAX_ISSUES_PER_TAB": "10",
            "MAX_WORKERS": "4",
            "TRANSLATE_WORKERS": "2",
            "REQUEST_TIMEOUT": "30",
        }
    )
    assert settings.products_file == "custom.yaml"
    assert settings.report_title == "Свой отчёт"
    assert settings.max_issues_per_tab == 10
    assert settings.max_workers == 4
    assert settings.translate_workers == 2
    assert settings.request_timeout == 30


def test_load_settings_rejects_bad_dates() -> None:
    with pytest.raises(ConfigError):
        config.load_settings({"START_DATE": "not-a-date"})


def test_validate_settings_reports_all_errors() -> None:
    settings = config.load_settings(
        {
            "START_DATE": "2026-12-31T00:00:00Z",
            "END_DATE": "2026-12-01T00:00:00Z",
            "MAX_ISSUES_PER_TAB": "0",
            "TRANSLATE_REQUEST_DELAY": "-1",
            "MAX_WORKERS": "0",
            "TRANSLATE_WORKERS": "0",
            "REQUEST_TIMEOUT": "0",
            "PRODUCTS_FILE": " ",
            "REPORT_TITLE": " ",
        }
    )
    with pytest.raises(ConfigError) as exc_info:
        config.validate_settings(settings)
    message = str(exc_info.value)
    for expected in (
        "START_DATE",
        "MAX_ISSUES_PER_TAB",
        "TRANSLATE_REQUEST_DELAY",
        "MAX_WORKERS",
        "TRANSLATE_WORKERS",
        "REQUEST_TIMEOUT",
        "PRODUCTS_FILE",
        "REPORT_TITLE",
    ):
        assert expected in message


def test_validate_settings_accepts_valid_settings() -> None:
    config.validate_settings(config.load_settings({}))


def test_load_settings_reads_report_preset() -> None:
    """Проверяет чтение имени preset из окружения."""
    settings = config.load_settings({"REPORT_PRESET": " etcd "})
    assert settings.report_preset == "etcd"
    assert config.load_settings({}).report_preset == ""


def test_apply_period_overrides_recomputes_dates_and_label() -> None:
    """Проверяет переопределение периода с автоматической подписью."""
    settings = config.load_settings({})
    updated = config.apply_period_overrides(
        settings,
        start_date="2026-02-01T00:00:00Z",
        end_date="2026-02-28T23:59:59Z",
    )
    assert updated.start_date == "2026-02-01T00:00:00Z"
    assert updated.start_dt == datetime(2026, 2, 1, tzinfo=timezone.utc)
    assert updated.end_dt.microsecond == 999999
    assert updated.report_period_label == "2026-02-01 — 2026-02-28"


def test_apply_period_overrides_respects_explicit_label() -> None:
    """Проверяет явную подпись и сохранение старого периода без дат."""
    settings = config.load_settings({})
    updated = config.apply_period_overrides(
        settings,
        start_date="2026-02-01T00:00:00Z",
        report_period_label="Февраль 2026",
    )
    assert updated.report_period_label == "Февраль 2026"
    unchanged = config.apply_period_overrides(settings)
    assert unchanged == settings


def test_apply_period_overrides_rejects_bad_date() -> None:
    """Проверяет ошибку конфигурации при некорректной дате из CLI."""
    with pytest.raises(ConfigError):
        config.apply_period_overrides(
            config.load_settings({}),
            start_date="not-a-date",
        )


def test_validate_settings_rejects_empty_label_and_output_dir() -> None:
    """Проверяет запрет пустых подписи периода и каталога результатов."""
    settings = config.load_settings(
        {
            "REPORT_PERIOD_LABEL": " ",
            "OUTPUT_DIR": " ",
        }
    )
    with pytest.raises(ConfigError) as exc_info:
        config.validate_settings(settings)
    message = str(exc_info.value)
    assert "REPORT_PERIOD_LABEL" in message
    assert "OUTPUT_DIR" in message
