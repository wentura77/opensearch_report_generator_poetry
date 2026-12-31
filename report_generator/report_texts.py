"""Загрузка заголовков и текстов Excel-отчёта из YAML."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from config import PROJECT_ROOT
from report_generator.yaml_config import YamlNode, load_yaml_node

DEFAULT_REPORT_TEXTS_PATH = PROJECT_ROOT / "config" / "report_texts.yaml"


@dataclass(frozen=True, slots=True)
class SheetNames:
    """Имена листов и суффиксы вкладок Excel.

    Attributes:
        overview: Имя сводного листа.
        releases: Имя листа релизов.
        open_suffix: Суффикс листа открытых записей.
        closed_suffix: Суффикс листа закрытых записей.
    """

    overview: str
    releases: str
    open_suffix: str
    closed_suffix: str


@dataclass(frozen=True, slots=True)
class OverviewTexts:
    """Тексты сводного листа Excel.

    Attributes:
        title: Заголовок раздела сводки.
        headers: Заголовки таблицы сводки.
        period_label: Подпись строки отчётного периода.
    """

    title: str
    headers: tuple[str, ...]
    period_label: str


@dataclass(frozen=True, slots=True)
class SupportTexts:
    """Тексты таблицы статуса поддержки.

    Attributes:
        title: Заголовок раздела поддержки.
        headers: Заголовки таблицы поддержки.
    """

    title: str
    headers: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReleaseTexts:
    """Тексты листа релизов.

    Attributes:
        headers: Заголовки таблицы релизов.
        empty_note: Текст при отсутствии релизов.
    """

    headers: tuple[str, ...]
    empty_note: str


@dataclass(frozen=True, slots=True)
class SummaryTexts:
    """Тексты сводных вкладок Open/Closed.

    Attributes:
        headers_before_date: Заголовки колонок до даты.
        headers_after_date: Заголовки колонок после даты.
        open_date_column: Заголовок даты для открытых записей.
        closed_date_column: Заголовок даты для закрытых записей.
    """

    headers_before_date: tuple[str, ...]
    headers_after_date: tuple[str, ...]
    open_date_column: str
    closed_date_column: str


@dataclass(frozen=True, slots=True)
class ExcelTexts:
    """Полный набор текстов Excel-отчёта.

    Attributes:
        sheets: Имена листов и суффиксы.
        banner_suffix: Суффикс верхнего баннера.
        line_suffix: Суффикс подписи линии версий.
        other_line: Подпись нераспределённых записей.
        empty_value: Значение пустой ячейки.
        overview: Тексты сводного листа.
        support: Тексты таблицы поддержки.
        releases: Тексты листа релизов.
        summary: Тексты сводных вкладок.
    """

    sheets: SheetNames
    banner_suffix: str
    line_suffix: str
    other_line: str
    empty_value: str
    overview: OverviewTexts
    support: SupportTexts
    releases: ReleaseTexts
    summary: SummaryTexts


def _parse_sheet_names(section: YamlNode) -> SheetNames:
    """Разбирает имена листов Excel.

    Args:
        section: Узел секции ``sheets``.

    Returns:
        Имена листов.
    """
    return SheetNames(
        overview=section.string("overview"),
        releases=section.string("releases"),
        open_suffix=section.string("open_suffix"),
        closed_suffix=section.string("closed_suffix"),
    )


def _parse_summary_texts(section: YamlNode) -> SummaryTexts:
    """Разбирает тексты сводных вкладок.

    Args:
        section: Узел секции ``summary``.

    Returns:
        Тексты сводных вкладок.
    """
    return SummaryTexts(
        headers_before_date=section.string_tuple("headers_before_date"),
        headers_after_date=section.string_tuple("headers_after_date"),
        open_date_column=section.string("open_date_column"),
        closed_date_column=section.string("closed_date_column"),
    )


def load_report_texts(path: Path | None = None) -> ExcelTexts:
    """Загружает заголовки и тексты Excel-отчёта.

    Args:
        path: Необязательный путь к YAML-файлу текстов.

    Returns:
        Провалидированная конфигурация текстов.

    Raises:
        ConfigError: Если файл отсутствует или структура некорректна.
    """
    texts_path = path or DEFAULT_REPORT_TEXTS_PATH
    root = load_yaml_node(texts_path)
    excel = root.mapping("excel")
    overview = excel.mapping("overview")
    support = excel.mapping("support")
    releases = excel.mapping("releases")
    return ExcelTexts(
        sheets=_parse_sheet_names(excel.mapping("sheets")),
        banner_suffix=excel.string("banner_suffix"),
        line_suffix=excel.string("line_suffix"),
        other_line=excel.string("other_line"),
        empty_value=excel.string("empty_value"),
        overview=OverviewTexts(
            title=overview.string("title"),
            headers=overview.string_tuple("headers"),
            period_label=overview.string("period_label"),
        ),
        support=SupportTexts(
            title=support.string("title"),
            headers=support.string_tuple("headers"),
        ),
        releases=ReleaseTexts(
            headers=releases.string_tuple("headers"),
            empty_note=releases.string("empty_note"),
        ),
        summary=_parse_summary_texts(excel.mapping("summary")),
    )


@lru_cache(maxsize=1)
def get_report_texts() -> ExcelTexts:
    """Возвращает закэшированные тексты Excel-отчёта по умолчанию.

    Returns:
        Конфигурация текстов Excel.
    """
    return load_report_texts()
