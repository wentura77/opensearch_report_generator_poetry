"""Построение листов Excel-отчёта: сводка, релизы и таблицы Open/Closed."""

from collections.abc import Sequence

import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from config import Settings
from report_generator.excel.report_texts import ExcelTexts
from report_generator.excel.styling import (
    ExcelStyles,
    apply_banner_cell_style,
    apply_body_row_style,
    apply_column_widths,
    apply_header_row_style,
    apply_issue_row_style,
    apply_support_row_style,
)
from report_generator.models import ProductReport, Release, ReportData, SummaryItem
from report_generator.report_rules import ReportRules
from report_generator.report_service import resolve_max_severity

_SUPPORT_STATUS_COLUMN = 4


def build_overview_sheet(
    ws: Worksheet,
    data: ReportData,
    settings: Settings,
    styles: ExcelStyles,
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
    ws["A1"] = f"{settings.report_title} — {settings.report_period_label} ({texts.banner_suffix})"
    apply_banner_cell_style(ws["A1"], styles)
    ws.row_dimensions[1].height = styles.row_heights["title"]

    ws["A3"] = texts.overview.title
    ws["A3"].font = styles.font_subhdr
    ws.append(headers)
    apply_header_row_style(ws, ws.max_row, len(headers), styles)

    _append_product_overview_rows(ws, data, len(headers), styles, texts)
    if data.products:
        _append_period_row(ws, settings, len(headers), styles, texts)
    _build_support_section(ws, data, styles, texts, rules)
    apply_column_widths(ws, styles.column_widths["overview"])


def _append_product_overview_rows(
    ws: Worksheet,
    data: ReportData,
    col_count: int,
    styles: ExcelStyles,
    texts: ExcelTexts,
) -> None:
    """Добавляет на сводный лист строки продуктов, линий и нераспределённых записей.

    Args:
        ws: Сводный лист книги.
        data: Полный набор данных отчёта.
        col_count: Количество столбцов таблицы.
        styles: Набор стилей книги.
        texts: Тексты Excel-отчёта.
    """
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
            apply_body_row_style(ws, ws.max_row, col_count, styles)
        if product.unassigned_open or product.unassigned_closed:
            _append_unassigned_overview_row(ws, product, col_count, styles, texts)


def _append_unassigned_overview_row(
    ws: Worksheet,
    product: ProductReport,
    col_count: int,
    styles: ExcelStyles,
    texts: ExcelTexts,
) -> None:
    """Добавляет строку нераспределённых записей продукта.

    Args:
        ws: Сводный лист книги.
        product: Продукт с нераспределёнными открытыми и закрытыми записями.
        col_count: Количество столбцов таблицы.
        styles: Набор стилей книги.
        texts: Тексты Excel-отчёта.
    """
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
    apply_body_row_style(ws, ws.max_row, col_count, styles)


def _append_period_row(
    ws: Worksheet,
    settings: Settings,
    col_count: int,
    styles: ExcelStyles,
    texts: ExcelTexts,
) -> None:
    """Добавляет строку периода отчёта на сводный лист.

    Args:
        ws: Сводный лист книги.
        settings: Глобальные настройки отчёта.
        col_count: Количество столбцов таблицы.
        styles: Набор стилей книги.
        texts: Тексты Excel-отчёта.
    """
    period_row = [
        texts.overview.period_label,
        f"{settings.start_date[:10]} — {settings.end_date[:10]}",
        settings.report_period_label,
        *[texts.empty_value] * max(0, col_count - 3),
    ]
    ws.append(period_row)
    apply_body_row_style(ws, ws.max_row, col_count, styles)


def _build_support_section(
    ws: Worksheet,
    data: ReportData,
    styles: ExcelStyles,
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
    apply_header_row_style(ws, ws.max_row, len(headers), styles)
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
                apply_support_row_style(
                    ws,
                    ws.max_row,
                    len(headers),
                    styles,
                    status=item.status,
                    supported_status=rules.support.supported_status,
                    status_col=_SUPPORT_STATUS_COLUMN,
                )


def build_releases_sheet(
    wb: openpyxl.Workbook,
    data: ReportData,
    styles: ExcelStyles,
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
    apply_header_row_style(ws, 1, len(headers), styles)
    ws.row_dimensions[1].height = styles.row_heights["header"]

    product_titles = {product.key: product.title for product in data.products}
    releases = data.all_releases()
    if not releases:
        _append_empty_releases_row(ws, len(headers), styles, texts)
    else:
        for release in releases:
            _append_release_row(ws, release, len(headers), styles, texts, product_titles)
    _finalize_table(ws, len(headers), styles.column_widths["releases"])


def _append_empty_releases_row(
    ws: Worksheet,
    col_count: int,
    styles: ExcelStyles,
    texts: ExcelTexts,
) -> None:
    """Добавляет строку-заглушку на лист релизов при отсутствии релизов.

    Args:
        ws: Лист релизов.
        col_count: Количество столбцов таблицы.
        styles: Набор стилей книги.
        texts: Тексты Excel-отчёта.
    """
    empty_row = [texts.empty_value] * col_count
    if len(empty_row) >= 2:
        empty_row[-2] = texts.releases.empty_note
    ws.append(empty_row)
    apply_body_row_style(ws, ws.max_row, col_count, styles)


def _append_release_row(
    ws: Worksheet,
    release: Release,
    col_count: int,
    styles: ExcelStyles,
    texts: ExcelTexts,
    product_titles: dict[str, str],
) -> None:
    """Добавляет на лист релизов строку одного релиза.

    Args:
        ws: Лист релизов.
        release: Запись релиза.
        col_count: Количество столбцов таблицы.
        styles: Набор стилей книги.
        texts: Тексты Excel-отчёта.
        product_titles: Соответствие ключей продуктов их отображаемым именам.
    """
    ws.append(
        [
            product_titles.get(release.product_key, release.product_key),
            f"{release.line}{texts.line_suffix}" if release.line else "",
            release.repo,
            release.version,
            release.date,
            "; ".join(release.notes),
            release.url,
        ]
    )
    row_idx = ws.max_row
    apply_body_row_style(ws, row_idx, col_count, styles)
    if release.url:
        link_cell = ws.cell(row=row_idx, column=col_count)
        link_cell.hyperlink = release.url
        link_cell.font = styles.font_link


def build_summary_sheet(
    wb: openpyxl.Workbook,
    title: str,
    entries: list[SummaryItem],
    date_column_name: str,
    styles: ExcelStyles,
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
    apply_header_row_style(ws, 1, len(headers), styles)
    ws.row_dimensions[1].height = styles.row_heights["header"]

    for entry in entries:
        _append_summary_row(ws, entry, len(headers), len(before), styles)
    _finalize_table(ws, len(headers), styles.column_widths["summary"])


def _append_summary_row(
    ws: Worksheet,
    entry: SummaryItem,
    col_count: int,
    severity_col: int,
    styles: ExcelStyles,
) -> None:
    """Добавляет на сводную вкладку строку issue или advisory.

    Args:
        ws: Сводная вкладка Open или Closed.
        entry: Строка сводной таблицы.
        col_count: Количество столбцов таблицы.
        severity_col: Номер колонки критичности.
        styles: Набор стилей книги.
    """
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
    apply_issue_row_style(
        ws,
        row_idx,
        col_count,
        styles,
        severity=item.severity,
        has_url=bool(item.url),
        severity_col=severity_col,
        url_col=col_count,
    )
    if item.url:
        ws.cell(row=row_idx, column=col_count).hyperlink = item.url


def _finalize_table(ws: Worksheet, col_count: int, widths: Sequence[int]) -> None:
    """Настраивает автофильтр и ширины колонок готовой таблицы.

    Args:
        ws: Лист Excel.
        col_count: Количество столбцов таблицы.
        widths: Ширины колонок в порядке слева направо.
    """
    if ws.max_row > 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(col_count)}{ws.max_row}"
    apply_column_widths(ws, widths)
