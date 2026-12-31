from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import cast

import pytest
import yaml

import config
from report_generator.errors import ConfigError


def _write_settings(tmp_path: Path, overrides: dict[str, dict[str, object]]) -> Path:
    """Создаёт временный settings.yaml на основе настроек по умолчанию.

    Args:
        tmp_path: Временный каталог теста.
        overrides: Переопределения секций YAML.

    Returns:
        Путь к созданному файлу.
    """
    raw = yaml.safe_load(config.DEFAULT_SETTINGS_PATH.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    data = cast(dict[str, dict[str, object]], raw)
    for section, values in overrides.items():
        data.setdefault(section, {}).update(values)
    path = tmp_path / "settings.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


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


def test_load_settings_parses_yaml_defaults() -> None:
    settings = config.load_settings({})
    assert settings.start_dt == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert settings.end_dt.microsecond == 999999
    assert settings.products_file == "products.d"
    assert settings.report_title == "Бюллетень безопасности и релизов продуктов"
    assert settings.max_issues_per_tab == 25
    assert settings.enable_auto_translate is True


def test_load_settings_reads_custom_values_from_yaml(tmp_path: Path) -> None:
    path = _write_settings(
        tmp_path,
        {
            "report": {
                "title": "Свой отчёт",
                "preset": " etcd ",
                "products_file": "custom.yaml",
                "max_issues_per_tab": 10,
                "output_dir": "custom/output",
            },
            "translation": {
                "enabled": False,
                "request_delay": 0.5,
                "workers": 2,
            },
            "github": {"max_workers": 4, "timeout": 30},
        },
    )
    settings = config.load_settings({}, path)
    assert settings.report_title == "Свой отчёт"
    assert settings.report_preset == "etcd"
    assert settings.products_file == "custom.yaml"
    assert settings.max_issues_per_tab == 10
    assert settings.output_dir == "custom/output"
    assert settings.enable_auto_translate is False
    assert settings.translate_request_delay == 0.5
    assert settings.translate_workers == 2
    assert settings.max_workers == 4
    assert settings.request_timeout == 30


def test_load_settings_uses_previous_month_when_enabled(tmp_path: Path) -> None:
    path = _write_settings(tmp_path, {"period": {"auto_previous_month": True}})
    settings = config.load_settings({}, path)
    assert settings.start_dt < settings.end_dt
    assert settings.report_period_label


def test_load_settings_reads_only_github_token_from_env() -> None:
    settings = config.load_settings(
        {
            "GITHUB_TOKEN": "test-token",
            "PRODUCTS_FILE": "ignored.yaml",
            "REPORT_TITLE": "Игнорируется",
            "OUTPUT_DIR": "ignored",
            "MAX_ISSUES_PER_TAB": "999",
            "START_DATE": "not-a-date",
        }
    )
    assert settings.github_token == "test-token"
    assert settings.products_file == "products.d"
    assert settings.report_title == "Бюллетень безопасности и релизов продуктов"
    assert settings.output_dir == "output"
    assert settings.max_issues_per_tab == 25
    assert settings.start_date == "2026-12-01T00:00:00Z"


def test_load_settings_rejects_bad_dates(tmp_path: Path) -> None:
    path = _write_settings(tmp_path, {"period": {"start_date": "not-a-date"}})
    with pytest.raises(ConfigError, match="START_DATE/END_DATE"):
        config.load_settings({}, path)


def test_validate_settings_reports_all_errors() -> None:
    settings = replace(
        config.load_settings({}),
        start_date="2026-12-31T00:00:00Z",
        end_date="2026-12-01T00:00:00Z",
        start_dt=datetime(2026, 12, 31, tzinfo=timezone.utc),
        end_dt=datetime(2026, 12, 1, tzinfo=timezone.utc),
        max_issues_per_tab=0,
        translate_request_delay=-1.0,
        max_workers=0,
        translate_workers=0,
        request_timeout=0,
        products_file=" ",
        report_title=" ",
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


def test_load_settings_reads_report_preset(tmp_path: Path) -> None:
    """Проверяет чтение имени preset из YAML-настроек."""
    path = _write_settings(tmp_path, {"report": {"preset": " etcd "}})
    assert config.load_settings({}, path).report_preset == "etcd"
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
    settings = replace(
        config.load_settings({}),
        report_period_label=" ",
        output_dir=" ",
    )
    with pytest.raises(ConfigError) as exc_info:
        config.validate_settings(settings)
    message = str(exc_info.value)
    assert "REPORT_PERIOD_LABEL" in message
    assert "OUTPUT_DIR" in message
