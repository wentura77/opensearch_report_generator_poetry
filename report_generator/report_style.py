"""Загрузка параметров оформления Excel-отчёта из YAML."""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from config import PROJECT_ROOT
from report_generator.yaml_config import YamlNode, load_yaml_node

DEFAULT_REPORT_STYLE_PATH = PROJECT_ROOT / "config" / "report_style.yaml"
REQUIRED_FILL_KEYS = ("banner", "header", "high", "medium", "ok", "eol")
REQUIRED_FONT_KEYS = (
    "banner",
    "header",
    "subheader",
    "body",
    "link",
    "high",
    "medium",
    "ok",
)
REQUIRED_ROW_HEIGHT_KEYS = ("title", "header")
REQUIRED_COLUMN_WIDTH_KEYS = ("overview", "releases", "summary")


@dataclass(frozen=True, slots=True)
class FontStyle:
    """Параметры шрифта ячейки Excel.

    Attributes:
        size: Размер шрифта в пунктах.
        bold: Признак жирного начертания.
        color: Цвет шрифта в HEX без ``#``.
        underline: Тип подчёркивания или ``None``.
    """

    size: int
    bold: bool
    color: str
    underline: str | None


@dataclass(frozen=True, slots=True)
class ExcelStyle:
    """Стилевые параметры Excel-книги.

    Attributes:
        font_family: Имя семейства шрифтов.
        border_style: Стиль границы ячеек.
        border_color: Цвет границы в HEX без ``#``.
        fills: Цвета заливок по назначению.
        fonts: Параметры шрифтов по назначению.
        row_heights: Высоты строк по назначению.
        column_widths: Ширины колонок по листам.
    """

    font_family: str
    border_style: str
    border_color: str
    fills: Mapping[str, str]
    fonts: Mapping[str, FontStyle]
    row_heights: Mapping[str, int]
    column_widths: Mapping[str, tuple[int, ...]]


def _parse_fills(excel: YamlNode) -> dict[str, str]:
    """Разбирает цвета заливок Excel.

    Args:
        excel: Узел секции ``excel``.

    Returns:
        Словарь заливок.

    Raises:
        ConfigError: Если отсутствуют обязательные цвета заливок.
    """
    fills = excel.mapping("fills")
    fills.require_keys(REQUIRED_FILL_KEYS)
    return {key: fills.string(key) for key in fills}


def _parse_fonts(excel: YamlNode) -> dict[str, FontStyle]:
    """Разбирает шрифты Excel.

    Args:
        excel: Узел секции ``excel``.

    Returns:
        Словарь шрифтов по назначению.

    Raises:
        ConfigError: Если отсутствуют обязательные шрифты или их поля.
    """
    fonts_node = excel.mapping("fonts")
    fonts_node.require_keys(REQUIRED_FONT_KEYS)
    fonts: dict[str, FontStyle] = {}
    for key in fonts_node:
        font = fonts_node.mapping(key)
        fonts[key] = FontStyle(
            size=font.integer("size"),
            bold=font.boolean("bold"),
            color=font.string("color"),
            underline=font.optional_string("underline"),
        )
    return fonts


def _parse_row_heights(excel: YamlNode) -> dict[str, int]:
    """Разбирает высоты строк Excel.

    Args:
        excel: Узел секции ``excel``.

    Returns:
        Словарь высот строк.

    Raises:
        ConfigError: Если отсутствуют обязательные высоты строк.
    """
    heights = excel.mapping("row_heights")
    heights.require_keys(REQUIRED_ROW_HEIGHT_KEYS)
    return {key: heights.integer(key) for key in heights}


def _parse_column_widths(excel: YamlNode) -> dict[str, tuple[int, ...]]:
    """Разбирает ширины колонок листов Excel.

    Args:
        excel: Узел секции ``excel``.

    Returns:
        Словарь ширин колонок по листам.

    Raises:
        ConfigError: Если отсутствуют обязательные ширины колонок.
    """
    widths = excel.mapping("column_widths")
    widths.require_keys(REQUIRED_COLUMN_WIDTH_KEYS)
    return {key: widths.integer_tuple(key) for key in widths}


def load_report_style(path: Path | None = None) -> ExcelStyle:
    """Загружает стилевые параметры Excel-отчёта.

    Args:
        path: Необязательный путь к YAML-файлу стилей.

    Returns:
        Провалидированная конфигурация стилей.

    Raises:
        ConfigError: Если файл отсутствует или структура некорректна.
    """
    style_path = path or DEFAULT_REPORT_STYLE_PATH
    root = load_yaml_node(style_path)
    excel = root.mapping("excel")
    return ExcelStyle(
        font_family=excel.string("font_family"),
        border_style=excel.string("border_style"),
        border_color=excel.string("border_color"),
        fills=_parse_fills(excel),
        fonts=_parse_fonts(excel),
        row_heights=_parse_row_heights(excel),
        column_widths=_parse_column_widths(excel),
    )


@lru_cache(maxsize=1)
def get_report_style() -> ExcelStyle:
    """Возвращает закэшированные стилевые параметры по умолчанию.

    Returns:
        Конфигурация стилей Excel.
    """
    return load_report_style()
