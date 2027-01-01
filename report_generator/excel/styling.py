"""Адаптация YAML-стилей Excel к объектам openpyxl и применение оформления."""

from collections.abc import Sequence
from typing import Literal, cast

from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from report_generator.excel.report_style import ExcelStyle, FontStyle

BorderStyle = Literal[
    "dashDot",
    "dashDotDot",
    "dashed",
    "dotted",
    "double",
    "hair",
    "medium",
    "mediumDashDot",
    "mediumDashDotDot",
    "mediumDashed",
    "none",
    "slantDashDot",
    "thick",
    "thin",
]
UnderlineStyle = Literal[
    "single",
    "double",
    "singleAccounting",
    "doubleAccounting",
    "none",
]

_WRAP_TOP_ALIGNMENT = Alignment(wrap_text=True, vertical="top")
_BANNER_ALIGNMENT = Alignment(horizontal="left", vertical="center", indent=1)


def _make_font(family: str, spec: FontStyle) -> Font:
    """Создаёт шрифт openpyxl из конфигурации стиля.

    Args:
        family: Имя семейства шрифтов.
        spec: Параметры шрифта из YAML.

    Returns:
        Настроенный объект ``Font``.
    """
    return Font(
        name=family,
        size=spec.size,
        bold=spec.bold,
        color=spec.color,
        underline=cast(UnderlineStyle | None, spec.underline),
    )


def _make_fill(color: str) -> PatternFill:
    """Создаёт сплошную заливку openpyxl заданного цвета.

    Args:
        color: Цвет в HEX без ``#``.

    Returns:
        Настроенная заливка ``PatternFill``.
    """
    return PatternFill(start_color=color, end_color=color, fill_type="solid")


class ExcelStyles:
    """Набор переиспользуемых стилей для оформления книги Excel.

    Attributes:
        border: Граница ячеек таблиц.
        fill_banner: Заливка верхнего баннера.
        fill_hdr: Заливка строки заголовков.
        fill_high: Заливка критичных и высоких рисков.
        fill_med: Заливка средних рисков.
        fill_ok: Заливка статуса поддержки.
        fill_eol: Заливка неподдерживаемых версий.
        font_banner: Шрифт баннера.
        font_hdr: Шрифт заголовков таблиц.
        font_subhdr: Шрифт подзаголовков разделов.
        font_body: Базовый шрифт содержимого.
        font_link: Шрифт гиперссылок.
        font_high: Шрифт высоких рисков.
        font_medium: Шрифт средних рисков.
        font_ok: Шрифт статуса поддержки.
        row_heights: Высоты строк по назначению.
        column_widths: Ширины колонок по листам.
    """

    def __init__(self, style: ExcelStyle) -> None:
        """Инициализирует набор стилей Excel из конфигурации.

        Args:
            style: Стилевые параметры Excel из YAML.
        """
        thin = Side(
            style=cast(BorderStyle, style.border_style),
            color=style.border_color,
        )
        self.border = Border(left=thin, right=thin, top=thin, bottom=thin)
        self.fill_banner = _make_fill(style.fills["banner"])
        self.fill_hdr = _make_fill(style.fills["header"])
        self.fill_high = _make_fill(style.fills["high"])
        self.fill_med = _make_fill(style.fills["medium"])
        self.fill_ok = _make_fill(style.fills["ok"])
        self.fill_eol = _make_fill(style.fills["eol"])
        family = style.font_family
        self.font_banner = _make_font(family, style.fonts["banner"])
        self.font_hdr = _make_font(family, style.fonts["header"])
        self.font_subhdr = _make_font(family, style.fonts["subheader"])
        self.font_body = _make_font(family, style.fonts["body"])
        self.font_link = _make_font(family, style.fonts["link"])
        self.font_high = _make_font(family, style.fonts["high"])
        self.font_medium = _make_font(family, style.fonts["medium"])
        self.font_ok = _make_font(family, style.fonts["ok"])
        self.row_heights = style.row_heights
        self.column_widths = style.column_widths


def apply_banner_cell_style(cell: Cell, styles: ExcelStyles) -> None:
    """Оформляет ячейку верхнего баннера листа.

    Args:
        cell: Ячейка баннера.
        styles: Набор стилей книги.
    """
    cell.font = styles.font_banner
    cell.fill = styles.fill_banner
    cell.alignment = _BANNER_ALIGNMENT


def apply_header_row_style(
    ws: Worksheet,
    row_idx: int,
    col_count: int,
    styles: ExcelStyles,
) -> None:
    """Применяет стиль заголовка к строке листа.

    Args:
        ws: Лист Excel.
        row_idx: Номер строки заголовка.
        col_count: Количество столбцов таблицы.
        styles: Набор стилей книги.
    """
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.font = styles.font_hdr
        cell.fill = styles.fill_hdr
        cell.border = styles.border


def apply_body_row_style(
    ws: Worksheet,
    row_idx: int,
    col_count: int,
    styles: ExcelStyles,
) -> None:
    """Применяет базовый стиль и перенос текста к строке данных.

    Args:
        ws: Лист Excel.
        row_idx: Номер строки данных.
        col_count: Количество столбцов таблицы.
        styles: Набор стилей книги.
    """
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.font = styles.font_body
        cell.border = styles.border
        cell.alignment = _WRAP_TOP_ALIGNMENT


def apply_support_row_style(
    ws: Worksheet,
    row_idx: int,
    col_count: int,
    styles: ExcelStyles,
    *,
    status: str,
    supported_status: str,
    status_col: int,
) -> None:
    """Оформляет строку матрицы поддержки версий.

    Args:
        ws: Лист Excel.
        row_idx: Номер строки.
        col_count: Количество колонок таблицы поддержки.
        styles: Набор стилей книги.
        status: Статус версии в строке.
        supported_status: Текст статуса поддерживаемой версии.
        status_col: Номер колонки статуса поддержки.
    """
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.border = styles.border
        cell.alignment = _WRAP_TOP_ALIGNMENT
        if col_idx == status_col and status == supported_status:
            cell.fill = styles.fill_ok
            cell.font = styles.font_ok
        elif col_idx == status_col:
            cell.fill = styles.fill_eol
            cell.font = styles.font_body
        else:
            cell.font = styles.font_body


def apply_issue_row_style(
    ws: Worksheet,
    row_idx: int,
    col_count: int,
    styles: ExcelStyles,
    *,
    severity: str,
    has_url: bool,
    severity_col: int,
    url_col: int,
) -> None:
    """Оформляет строку сводной таблицы issues/advisories.

    Args:
        ws: Лист Excel.
        row_idx: Номер строки.
        col_count: Количество столбцов таблицы.
        styles: Набор стилей книги.
        severity: Критичность записи.
        has_url: Есть ли у записи ссылка на источник.
        severity_col: Номер колонки критичности.
        url_col: Номер колонки ссылки на источник.
    """
    normalized_severity = severity.lower()
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.border = styles.border
        cell.alignment = _WRAP_TOP_ALIGNMENT
        if col_idx == severity_col:
            if "high" in normalized_severity or "critical" in normalized_severity:
                cell.fill = styles.fill_high
                cell.font = styles.font_high
            elif "medium" in normalized_severity:
                cell.fill = styles.fill_med
                cell.font = styles.font_medium
            else:
                cell.font = styles.font_body
        elif col_idx == url_col and has_url:
            cell.font = styles.font_link
        else:
            cell.font = styles.font_body


def apply_column_widths(ws: Worksheet, widths: Sequence[int]) -> None:
    """Задаёт ширины колонок листа.

    Args:
        ws: Лист Excel.
        widths: Ширины колонок в порядке слева направо.
    """
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
