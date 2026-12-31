"""Экспорт многопродуктового отчёта в Excel-книгу."""

from collections.abc import Callable
from pathlib import Path
from typing import Literal, cast

import openpyxl
from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from config import Settings
from report_generator.models import IssueItem, ReportData, SummaryItem, SupportStatus
from report_generator.report_rules import ReportRules, get_report_rules
from report_generator.report_service import resolve_max_severity
from report_generator.report_style import ExcelStyle, FontStyle, get_report_style
from report_generator.report_texts import ExcelTexts, get_report_texts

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


class _Styles:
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


def _style_header_row(ws: Worksheet, row_idx: int, col_count: int, styles: _Styles) -> None:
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


def _style_body_row(ws: Worksheet, row_idx: int, col_count: int, styles: _Styles) -> None:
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
        cell.alignment = Alignment(wrap_text=True, vertical="top")


def _build_overview(
    ws: Worksheet,
    data: ReportData,
    settings: Settings,
    styles: _Styles,
    texts: ExcelTexts,
    rules: ReportRules,
) -> None:
    """Заполняет лист сводки продуктами, линиями и статусом поддержки.

    Args:
        ws: Целевой лист книги.
        data: Полный набор данных отчёта.
        settings: Глобальные настройки отчёта.
        styles: Набор стилей книги.
        texts: Тексты Excel-отчёта.
        rules: Бизнес-правила отчёта.
    """
    ws.title = texts.sheets.overview
    ws.views.sheetView[0].showGridLines = True
    headers = list(texts.overview.headers)
    end_column = get_column_letter(len(headers))
    ws.merge_cells(f"A1:{end_column}1")
    ws["A1"] = (
        f"{settings.report_title} — {settings.report_period_label} ({texts.banner_suffix})"
    )
    ws["A1"].font = styles.font_banner
    ws["A1"].fill = styles.fill_banner
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = styles.row_heights["title"]

    ws["A3"] = texts.overview.title
    ws["A3"].font = styles.font_subhdr
    ws.append(headers)
    _style_header_row(ws, ws.max_row, len(headers), styles)

    for product in data.products:
        for line in product.lines:
            max_severity, _ = resolve_max_severity(line.all_items())
            ws.append(
                [
                    product.title,
                    f"{line.line}{texts.line_suffix}",
                    line.latest_version_label,
                    len(line.open_items),
                    len(line.closed_items),
                    max_severity,
                ]
            )
            _style_body_row(ws, ws.max_row, len(headers), styles)
        if product.unassigned_open or product.unassigned_closed:
            max_severity, _ = resolve_max_severity(
                [*product.unassigned_open, *product.unassigned_closed]
            )
            ws.append(
                [
                    product.title,
                    texts.other_line,
                    texts.empty_value,
                    len(product.unassigned_open),
                    len(product.unassigned_closed),
                    max_severity,
                ]
            )
            _style_body_row(ws, ws.max_row, len(headers), styles)

    if data.products:
        period_row = [
            texts.overview.period_label,
            f"{settings.start_date[:10]} — {settings.end_date[:10]}",
            settings.report_period_label,
            *[texts.empty_value] * max(0, len(headers) - 3),
        ]
        ws.append(period_row)
        _style_body_row(ws, ws.max_row, len(headers), styles)

    _build_support_section(ws, data, styles, texts, rules)

    for idx, width in enumerate(styles.column_widths["overview"], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _build_support_section(
    ws: Worksheet,
    data: ReportData,
    styles: _Styles,
    texts: ExcelTexts,
    rules: ReportRules,
) -> None:
    """Добавляет на сводный лист таблицу статуса поддержки версий.

    Args:
        ws: Сводный лист книги.
        data: Полный набор данных отчёта.
        styles: Набор стилей книги.
        texts: Тексты Excel-отчёта.
        rules: Бизнес-правила отчёта.
    """
    start_row = ws.max_row + 2
    ws.cell(row=start_row, column=1, value=texts.support.title).font = styles.font_subhdr
    headers = list(texts.support.headers)
    ws.append(headers)
    _style_header_row(ws, ws.max_row, len(headers), styles)
    for product in data.products:
        for line in product.lines:
            for item in line.support_matrix:
                ws.append(
                    [
                        product.title,
                        f"{line.line}{texts.line_suffix}",
                        item.version,
                        item.status,
                        item.note,
                    ]
                )
                _style_support_row(
                    ws,
                    ws.max_row,
                    item,
                    styles,
                    rules.support.supported_status,
                    len(headers),
                )


def _style_support_row(
    ws: Worksheet,
    row_idx: int,
    item: SupportStatus,
    styles: _Styles,
    supported_status: str,
    col_count: int,
) -> None:
    """Оформляет строку матрицы поддержки.

    Args:
        ws: Лист Excel.
        row_idx: Номер строки.
        item: Строка статуса поддержки.
        styles: Набор стилей книги.
        supported_status: Текст статуса поддерживаемой версии.
        col_count: Количество колонок таблицы поддержки.
    """
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.border = styles.border
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if col_idx == 4 and item.status == supported_status:
            cell.fill = styles.fill_ok
            cell.font = styles.font_ok
        elif col_idx == 4:
            cell.fill = styles.fill_eol
            cell.font = styles.font_body
        else:
            cell.font = styles.font_body


def _build_releases_sheet(
    wb: openpyxl.Workbook,
    data: ReportData,
    styles: _Styles,
    texts: ExcelTexts,
) -> None:
    """Создаёт лист релизов всех продуктов.

    Args:
        wb: Книга Excel.
        data: Полный набор данных отчёта.
        styles: Набор стилей книги.
        texts: Тексты Excel-отчёта.
    """
    ws = wb.create_sheet(texts.sheets.releases)
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"
    headers = list(texts.releases.headers)
    ws.append(headers)
    _style_header_row(ws, 1, len(headers), styles)
    ws.row_dimensions[1].height = styles.row_heights["header"]

    product_titles = {product.key: product.title for product in data.products}
    releases = data.all_releases()
    if not releases:
        empty_row = [texts.empty_value] * len(headers)
        if len(empty_row) >= 2:
            empty_row[-2] = texts.releases.empty_note
        ws.append(empty_row)
        _style_body_row(ws, ws.max_row, len(headers), styles)
    else:
        for release in releases:
            ws.append(
                [
                    product_titles.get(release.product_key, release.product_key),
                    (
                        f"{release.line}{texts.line_suffix}"
                        if release.line
                        else ""
                    ),
                    release.repo,
                    release.version,
                    release.date,
                    "; ".join(release.notes),
                    release.url,
                ]
            )
            row_idx = ws.max_row
            _style_body_row(ws, row_idx, len(headers), styles)
            if release.url:
                link_cell = ws.cell(row=row_idx, column=len(headers))
                link_cell.hyperlink = release.url
                link_cell.font = styles.font_link

    if ws.max_row > 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"
    for idx, width in enumerate(styles.column_widths["releases"], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _populate_summary_tab(
    wb: openpyxl.Workbook,
    title: str,
    entries: list[SummaryItem],
    date_column_name: str,
    styles: _Styles,
    texts: ExcelTexts,
) -> None:
    """Создаёт сводную вкладку Open или Closed для продукта.

    Args:
        wb: Книга Excel.
        title: Имя создаваемого листа.
        entries: Строки сводной таблицы.
        date_column_name: Заголовок столбца даты.
        styles: Набор стилей книги.
        texts: Тексты Excel-отчёта.
    """
    ws = wb.create_sheet(title)
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"
    before = list(texts.summary.headers_before_date)
    after = list(texts.summary.headers_after_date)
    headers = [*before, date_column_name, *after]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers), styles)
    ws.row_dimensions[1].height = styles.row_heights["header"]

    for entry in entries:
        item = entry.item
        ws.append(
            [
                entry.line,
                item.id,
                item.component,
                item.type,
                item.severity,
                item.date,
                item.versions,
                item.title,
                item.url,
            ]
        )
        row_idx = ws.max_row
        _style_issue_row(
            ws.cell,
            row_idx,
            len(headers),
            item,
            styles,
            severity_col=len(before),
            url_col=len(headers),
        )

    if ws.max_row > 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"
    for idx, width in enumerate(styles.column_widths["summary"], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _style_issue_row(
    get_cell: Callable[..., Cell],
    row_idx: int,
    col_count: int,
    item: IssueItem,
    styles: _Styles,
    *,
    severity_col: int,
    url_col: int,
) -> None:
    """Оформляет строку сводной таблицы issues/advisories.

    Args:
        get_cell: Функция получения ячейки листа.
        row_idx: Номер строки.
        col_count: Количество столбцов таблицы.
        item: Запись issue или advisory.
        styles: Набор стилей книги.
        severity_col: Номер колонки критичности.
        url_col: Номер колонки ссылки на источник.
    """
    for col_idx in range(1, col_count + 1):
        cell = get_cell(row=row_idx, column=col_idx)
        cell.border = styles.border
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if col_idx == severity_col:
            severity = item.severity.lower()
            if "high" in severity or "critical" in severity:
                cell.fill = styles.fill_high
                cell.font = styles.font_high
            elif "medium" in severity:
                cell.fill = styles.fill_med
                cell.font = styles.font_medium
            else:
                cell.font = styles.font_body
        elif col_idx == url_col and item.url:
            cell.hyperlink = item.url
            cell.font = styles.font_link
        else:
            cell.font = styles.font_body


def export_excel(
    path: str | Path,
    data: ReportData,
    settings: Settings,
    *,
    style: ExcelStyle | None = None,
    texts: ExcelTexts | None = None,
    rules: ReportRules | None = None,
) -> None:
    """Сохраняет данные отчёта в Excel-книгу.

    В книгу добавляются листы сводки, релизов и по два сводных листа
    Open/Closed для каждого продукта. Названия и оформление берутся из
    конфигурационных YAML-файлов.

    Args:
        path: Путь для сохранения файла ``.xlsx``.
        data: Полный набор данных отчёта.
        settings: Глобальные настройки отчёта.
        style: Необязательные стилевые параметры Excel.
        texts: Необязательные тексты Excel.
        rules: Необязательные бизнес-правила отчёта.

    Raises:
        OSError: Если не удалось записать файл.
    """
    active_style = style or get_report_style()
    active_texts = texts or get_report_texts()
    active_rules = rules or get_report_rules()
    wb = openpyxl.Workbook()
    styles = _Styles(active_style)
    _build_overview(
        cast(Worksheet, wb.active),
        data,
        settings,
        styles,
        active_texts,
        active_rules,
    )
    _build_releases_sheet(wb, data, styles, active_texts)
    for product in data.products:
        _populate_summary_tab(
            wb,
            f"{product.sheet_prefix}{active_texts.sheets.open_suffix}",
            product.summary_open,
            active_texts.summary.open_date_column,
            styles,
            active_texts,
        )
        _populate_summary_tab(
            wb,
            f"{product.sheet_prefix}{active_texts.sheets.closed_suffix}",
            product.summary_closed,
            active_texts.summary.closed_date_column,
            styles,
            active_texts,
        )
    wb.save(path)
