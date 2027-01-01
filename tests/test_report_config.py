from pathlib import Path

import pytest
import yaml

from report_generator.errors import ConfigError
from report_generator.excel.report_style import load_report_style
from report_generator.excel.report_texts import load_report_texts
from report_generator.report_rules import load_report_rules


def test_load_default_report_rules() -> None:
    """Проверяет загрузку правил отчёта из YAML по умолчанию."""
    rules = load_report_rules()
    assert rules.releases.max_notes == 6
    assert rules.support.supported_status == "На поддержке"
    assert rules.issues.default_type == "Bug"
    assert rules.severity.labels["critical"].badge == "badge-high"


def test_load_custom_report_rules(tmp_path: Path) -> None:
    """Проверяет загрузку изменённых правил из временного YAML."""
    data = {
        "support": {
            "supported_status": "Активна",
            "eol_status": "Закрыта",
            "no_data_status": "Неизвестно",
            "default_support_note": "Обновления доступны.",
            "missing_latest_note": "Нет релиза {series}.x.",
            "supported_note": "Ветка {series}.x актуальна ({latest}).",
            "eol_note": "Обновитесь до {latest}.",
        },
        "releases": {"max_notes": 2, "fallback_note": "Без изменений."},
        "issues": {
            "default_advisory_title": "Security advisory",
            "default_milestone": "Без milestone",
            "default_type": "Task",
            "security_type": "Security",
            "enhancement_type": "Feature",
            "default_severity": "Low",
            "critical_severity": "Critical",
            "high_severity": "High",
            "low_severity": "Low",
            "type_keywords": {
                "security": ["security"],
                "enhancement": ["feature"],
            },
            "severity_keywords": {
                "critical": ["critical"],
                "high": ["high"],
                "low": ["low"],
            },
            "no_vulnerabilities_note": "Нет данных.",
            "vulnerability_range_fallback": "не указан",
            "vulnerability_patched_template": "{range} -> {version}",
            "vulnerability_pending_template": "{range} -> ожидается",
        },
        "severity": {
            "no_data_label": "НЕТ",
            "no_data_badge": "badge-eol",
            "default_key": "low",
            "ranks": {"low": 1, "medium": 2, "high": 3, "critical": 4},
            "labels": {
                "low": {"text": "LOW", "badge": "badge-low"},
                "medium": {"text": "MEDIUM", "badge": "badge-medium"},
                "high": {"text": "HIGH", "badge": "badge-high"},
                "critical": {"text": "CRITICAL", "badge": "badge-high"},
            },
        },
    }
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    rules = load_report_rules(path)
    assert rules.releases.max_notes == 2
    assert rules.issues.default_type == "Task"
    assert rules.severity.default_key == "low"


def test_load_report_rules_rejects_invalid_structure(tmp_path: Path) -> None:
    """Проверяет ошибку при некорректной структуре правил."""
    path = tmp_path / "rules.yaml"
    path.write_text("support: []\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_report_rules(path)


def test_load_default_report_style() -> None:
    """Проверяет загрузку стилей Excel из YAML по умолчанию."""
    style = load_report_style()
    assert style.font_family == "Calibri"
    assert style.fills["banner"] == "0F172A"
    assert style.fonts["link"].underline == "single"
    assert style.column_widths["overview"] == (30, 16, 24, 14, 14, 24)


def test_load_default_report_texts() -> None:
    """Проверяет загрузку текстов Excel из YAML по умолчанию."""
    texts = load_report_texts()
    assert texts.sheets.overview == "Overview"
    assert texts.sheets.open_suffix == "-Open"
    assert texts.overview.headers[0] == "Продукт"
    assert texts.summary.closed_date_column == "Дата закрытия"


def test_load_report_texts_rejects_invalid_structure(tmp_path: Path) -> None:
    """Проверяет ошибку при неполной структуре текстов Excel."""
    path = tmp_path / "texts.yaml"
    path.write_text("excel: {}\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_report_texts(path)
