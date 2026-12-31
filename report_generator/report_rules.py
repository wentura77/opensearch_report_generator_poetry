"""Загрузка бизнес-правил и текстовых шаблонов отчёта из YAML."""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from config import PROJECT_ROOT
from report_generator.errors import ConfigError
from report_generator.yaml_config import YamlNode, load_yaml_node

DEFAULT_REPORT_RULES_PATH = PROJECT_ROOT / "config" / "report_rules.yaml"


@dataclass(frozen=True, slots=True)
class SupportRules:
    """Правила статусов и примечаний матрицы поддержки версий.

    Attributes:
        supported_status: Статус поддерживаемой версии.
        eol_status: Статус версии без поддержки.
        no_data_status: Статус при отсутствии данных о релизе.
        default_support_note: Примечание поддержки по умолчанию.
        missing_latest_note: Шаблон примечания без данных о последнем релизе.
        supported_note: Шаблон примечания поддерживаемой версии.
        eol_note: Шаблон примечания устаревшей версии.
    """

    supported_status: str
    eol_status: str
    no_data_status: str
    default_support_note: str
    missing_latest_note: str
    supported_note: str
    eol_note: str


@dataclass(frozen=True, slots=True)
class ReleaseRules:
    """Правила формирования списка изменений релизов.

    Attributes:
        max_notes: Максимальное количество пунктов changelog.
        fallback_note: Текст при отсутствии changelog.
    """

    max_notes: int
    fallback_note: str


@dataclass(frozen=True, slots=True)
class IssueRules:
    """Правила классификации issues и описания advisories.

    Attributes:
        default_advisory_title: Заголовок advisory без summary.
        default_milestone: Подпись milestone по умолчанию.
        default_type: Тип issue по умолчанию.
        security_type: Тип записи безопасности.
        enhancement_type: Тип улучшения.
        default_severity: Критичность по умолчанию.
        critical_severity: Отображаемая критичность ``critical``.
        high_severity: Отображаемая критичность ``high``.
        low_severity: Отображаемая критичность ``low``.
        security_type_keywords: Ключевые слова типа безопасности.
        enhancement_type_keywords: Ключевые слова улучшения.
        critical_severity_keywords: Ключевые слова критичной важности.
        high_severity_keywords: Ключевые слова высокой важности.
        low_severity_keywords: Ключевые слова низкой важности.
        no_vulnerabilities_note: Текст при отсутствии уязвимостей.
        vulnerability_range_fallback: Диапазон уязвимости по умолчанию.
        vulnerability_patched_template: Шаблон исправленной уязвимости.
        vulnerability_pending_template: Шаблон неисправленной уязвимости.
    """

    default_advisory_title: str
    default_milestone: str
    default_type: str
    security_type: str
    enhancement_type: str
    default_severity: str
    critical_severity: str
    high_severity: str
    low_severity: str
    security_type_keywords: tuple[str, ...]
    enhancement_type_keywords: tuple[str, ...]
    critical_severity_keywords: tuple[str, ...]
    high_severity_keywords: tuple[str, ...]
    low_severity_keywords: tuple[str, ...]
    no_vulnerabilities_note: str
    vulnerability_range_fallback: str
    vulnerability_patched_template: str
    vulnerability_pending_template: str


@dataclass(frozen=True, slots=True)
class SeverityLabel:
    """Подпись критичности и CSS-класс её бейджа.

    Attributes:
        text: Отображаемый текст критичности.
        badge: CSS-класс бейджа.
    """

    text: str
    badge: str


@dataclass(frozen=True, slots=True)
class SeverityRules:
    """Правила ранжирования и отображения критичности.

    Attributes:
        no_data_label: Подпись отсутствия данных.
        no_data_badge: CSS-класс бейджа отсутствия данных.
        default_key: Ключ критичности по умолчанию.
        ranks: Веса критичности для выбора максимума.
        labels: Подписи и бейджи по ключам критичности.
    """

    no_data_label: str
    no_data_badge: str
    default_key: str
    ranks: Mapping[str, int]
    labels: Mapping[str, SeverityLabel]


@dataclass(frozen=True, slots=True)
class ReportRules:
    """Совокупность бизнес-правил отчёта.

    Attributes:
        support: Правила матрицы поддержки.
        releases: Правила релизов.
        issues: Правила issues и advisories.
        severity: Правила критичности.
    """

    support: SupportRules
    releases: ReleaseRules
    issues: IssueRules
    severity: SeverityRules


def _parse_support_rules(section: YamlNode) -> SupportRules:
    """Разбирает секцию правил поддержки.

    Args:
        section: Узел секции ``support``.

    Returns:
        Правила поддержки.
    """
    return SupportRules(
        supported_status=section.string("supported_status"),
        eol_status=section.string("eol_status"),
        no_data_status=section.string("no_data_status"),
        default_support_note=section.string("default_support_note"),
        missing_latest_note=section.string("missing_latest_note"),
        supported_note=section.string("supported_note"),
        eol_note=section.string("eol_note"),
    )


def _parse_release_rules(section: YamlNode) -> ReleaseRules:
    """Разбирает секцию правил релизов.

    Args:
        section: Узел секции ``releases``.

    Returns:
        Правила релизов.

    Raises:
        ConfigError: Если лимит changelog не положителен.
    """
    max_notes = section.integer("max_notes")
    if max_notes <= 0:
        raise ConfigError(
            f"{section.path}.max_notes: должно быть положительным числом"
        )
    return ReleaseRules(
        max_notes=max_notes,
        fallback_note=section.string("fallback_note"),
    )


def _parse_issue_rules(section: YamlNode) -> IssueRules:
    """Разбирает секцию правил issues и advisories.

    Args:
        section: Узел секции ``issues``.

    Returns:
        Правила issues и advisories.
    """
    type_keywords = section.mapping("type_keywords")
    severity_keywords = section.mapping("severity_keywords")
    return IssueRules(
        default_advisory_title=section.string("default_advisory_title"),
        default_milestone=section.string("default_milestone"),
        default_type=section.string("default_type"),
        security_type=section.string("security_type"),
        enhancement_type=section.string("enhancement_type"),
        default_severity=section.string("default_severity"),
        critical_severity=section.string("critical_severity"),
        high_severity=section.string("high_severity"),
        low_severity=section.string("low_severity"),
        security_type_keywords=type_keywords.string_tuple("security"),
        enhancement_type_keywords=type_keywords.string_tuple("enhancement"),
        critical_severity_keywords=severity_keywords.string_tuple("critical"),
        high_severity_keywords=severity_keywords.string_tuple("high"),
        low_severity_keywords=severity_keywords.string_tuple("low"),
        no_vulnerabilities_note=section.string("no_vulnerabilities_note"),
        vulnerability_range_fallback=section.string("vulnerability_range_fallback"),
        vulnerability_patched_template=section.string("vulnerability_patched_template"),
        vulnerability_pending_template=section.string("vulnerability_pending_template"),
    )


def _parse_severity_rules(section: YamlNode) -> SeverityRules:
    """Разбирает секцию правил критичности.

    Args:
        section: Узел секции ``severity``.

    Returns:
        Правила критичности.

    Raises:
        ConfigError: Если ранги или подписи пусты либо не согласованы.
    """
    ranks_node = section.mapping("ranks")
    ranks = {key: ranks_node.integer(key) for key in ranks_node}
    labels_node = section.mapping("labels")
    labels: dict[str, SeverityLabel] = {}
    for key in labels_node:
        label = labels_node.mapping(key)
        labels[key] = SeverityLabel(
            text=label.string("text"),
            badge=label.string("badge"),
        )
    default_key = section.string("default_key")
    if not ranks or not labels:
        raise ConfigError(f"{section.path}: ranks и labels не могут быть пустыми")
    if default_key not in ranks or default_key not in labels:
        raise ConfigError(
            f"{section.path}.default_key: ключ '{default_key}' отсутствует в ranks или labels"
        )
    return SeverityRules(
        no_data_label=section.string("no_data_label"),
        no_data_badge=section.string("no_data_badge"),
        default_key=default_key,
        ranks=ranks,
        labels=labels,
    )


def load_report_rules(path: Path | None = None) -> ReportRules:
    """Загружает бизнес-правила и текстовые шаблоны отчёта.

    Args:
        path: Необязательный путь к YAML-файлу правил.

    Returns:
        Провалидированная конфигурация правил отчёта.

    Raises:
        ConfigError: Если файл отсутствует или структура некорректна.
    """
    rules_path = path or DEFAULT_REPORT_RULES_PATH
    root = load_yaml_node(rules_path)
    return ReportRules(
        support=_parse_support_rules(root.mapping("support")),
        releases=_parse_release_rules(root.mapping("releases")),
        issues=_parse_issue_rules(root.mapping("issues")),
        severity=_parse_severity_rules(root.mapping("severity")),
    )


@lru_cache(maxsize=1)
def get_report_rules() -> ReportRules:
    """Возвращает закэшированные правила отчёта по умолчанию.

    Returns:
        Конфигурация правил отчёта.
    """
    return load_report_rules()
