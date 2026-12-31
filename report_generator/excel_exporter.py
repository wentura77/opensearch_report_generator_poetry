"""Экспорт многопродуктового отчёта в Excel-книгу."""

from collections.abc import Callable
from pathlib import Path
from typing import cast

import openpyxl
from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from config import Settings
from report_generator.models import IssueItem, ReportData, SummaryItem, SupportStatus
from report_generator.report_service import resolve_max_severity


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
    """

    def __init__(self) -> None:
        """Инициализирует набор стилей Excel.

        Returns:
            ``None``.
        """
        thin = Side(style="thin", color="CBD5E1")
        self.border = Border(left=thin, right=thin, top=thin, bottom=thin)
        self.fill_banner = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
        self.fill_hdr = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        self.fill_high = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
        self.fill_med = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
        self.fill_ok = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
        self.fill_eol = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
        self.font_banner = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
        self.font_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        self.font_subhdr = Font(name="Calibri", size=11, bold=True, color="0F172A")
        self.font_body = Font(name="Calibri", size=10, color="1E293B")
        self.font_link = Font(name="Calibri", size=10, color="0284C7", underline="single")
        self.font_high = Font(name="Calibri", size=10, bold=True, color="B91C1C")
        self.font_medium = Font(name="Calibri", size=10, bold=True, color="B45309")
        self.font_ok = Font(name="Calibri", size=10, bold=True, color="15803D")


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


def _build_overview(ws: Worksheet, data: ReportData, settings: Settings, styles: _Styles) -> None:
    """Заполняет лист ``Overview`` сводкой по продуктам и статусу поддержки.

    Args:
        ws: Целевой лист книги.
        data: Полный набор данных отчёта.
        settings: Глобальные настройки отчёта.
        styles: Набор стилей книги.
    """
    ws.title = "Overview"
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells("A1:F1")
    ws["A1"] = (
        f"{settings.report_title} — {settings.report_period_label} (Self-Hosted / Upstream)"
    )
    ws["A1"].font = styles.font_banner
    ws["A1"].fill = styles.fill_banner
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 30

    ws["A3"] = "1. Сводка по продуктам и линиям версий"
    ws["A3"].font = styles.font_subhdr
    ws.append(
        [
            "Продукт",
            "Линия",
            "Последняя версия",
            "Открыто",
            "Закрыто",
            "Макс. критичность",
        ]
    )
    _style_header_row(ws, ws.max_row, 6, styles)

    for product in data.products:
        for line in product.lines:
            max_severity, _ = resolve_max_severity(line.all_items())
            ws.append(
                [
                    product.title,
                    f"{line.line}.x",
                    line.latest_version_label,
                    len(line.open_items),
                    len(line.closed_items),
                    max_severity,
                ]
            )
            _style_body_row(ws, ws.max_row, 6, styles)
        if product.unassigned_open or product.unassigned_closed:
            max_severity, _ = resolve_max_severity(
                [*product.unassigned_open, *product.unassigned_closed]
            )
            ws.append(
                [
                    product.title,
                    "Other",
                    "—",
                    len(product.unassigned_open),
                    len(product.unassigned_closed),
                    max_severity,
                ]
            )
            _style_body_row(ws, ws.max_row, 6, styles)

    if data.products:
        ws.append(
            [
                "Отчетный период",
                f"{settings.start_date[:10]} — {settings.end_date[:10]}",
                settings.report_period_label,
                "",
                "",
                "",
            ]
        )
        _style_body_row(ws, ws.max_row, 6, styles)

    _build_support_section(ws, data, styles)

    for idx, width in enumerate([30, 16, 24, 14, 14, 24], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _build_support_section(ws: Worksheet, data: ReportData, styles: _Styles) -> None:
    """Добавляет на лист ``Overview`` таблицу статуса поддержки версий.

    Args:
        ws: Лист ``Overview``.
        data: Полный набор данных отчёта.
        styles: Набор стилей книги.
    """
    start_row = ws.max_row + 2
    ws.cell(
        row=start_row,
        column=1,
        value="2. Статус поддержки релизов (Upstream Maintenance Policy)",
    ).font = styles.font_subhdr
    ws.append(["Продукт", "Линия", "Версия", "Статус поддержки", "Примечание и целевой путь обновления"])
    _style_header_row(ws, ws.max_row, 5, styles)
    for product in data.products:
        for line in product.lines:
            for item in line.support_matrix:
                ws.append(
                    [
                        product.title,
                        f"{line.line}.x",
                        item.version,
                        item.status,
                        item.note,
                    ]
                )
                _style_support_row(ws, ws.max_row, item, styles)


def _style_support_row(ws: Worksheet, row_idx: int, item: SupportStatus, styles: _Styles) -> None:
    """Оформляет строку матрицы поддержки.

    Args:
        ws: Лист Excel.
        row_idx: Номер строки.
        item: Строка статуса поддержки.
        styles: Набор стилей книги.
    """
    for col_idx in range(1, 6):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.border = styles.border
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if col_idx == 4 and item.status == "На поддержке":
            cell.fill = styles.fill_ok
            cell.font = styles.font_ok
        elif col_idx == 4:
            cell.fill = styles.fill_eol
            cell.font = styles.font_body
        else:
            cell.font = styles.font_body


def _build_releases_sheet(wb: openpyxl.Workbook, data: ReportData, styles: _Styles) -> None:
    """Создаёт лист ``Releases`` с релизами всех продуктов.

    Args:
        wb: Книга Excel.
        data: Полный набор данных отчёта.
        styles: Набор стилей книги.
    """
    ws = wb.create_sheet("Releases")
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"
    headers = [
        "Продукт",
        "Линия",
        "Компонент",
        "Версия",
        "Дата выхода",
        "Ключевые изменения",
        "Ссылка на релиз",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers), styles)
    ws.row_dimensions[1].height = 24

    product_titles = {product.key: product.title for product in data.products}
    releases = data.all_releases()
    if not releases:
        ws.append(["—", "—", "—", "—", "—", "В данном периоде новых релизов не выходило", "—"])
        _style_body_row(ws, ws.max_row, len(headers), styles)
    else:
        for release in releases:
            ws.append(
                [
                    product_titles.get(release.product_key, release.product_key),
                    f"{release.line}.x" if release.line else "",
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
                link_cell = ws.cell(row=row_idx, column=7)
                link_cell.hyperlink = release.url
                link_cell.font = styles.font_link

    if ws.max_row > 1:
        ws.auto_filter.ref = f"A1:G{ws.max_row}"
    for idx, width in enumerate([22, 10, 22, 16, 16, 58, 42], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _populate_summary_tab(
    wb: openpyxl.Workbook,
    title: str,
    entries: list[SummaryItem],
    date_column_name: str,
    styles: _Styles,
) -> None:
    """Создаёт сводную вкладку Open или Closed для продукта.

    Args:
        wb: Книга Excel.
        title: Имя создаваемого листа.
        entries: Строки сводной таблицы.
        date_column_name: Заголовок столбца даты.
        styles: Набор стилей книги.
    """
    ws = wb.create_sheet(title)
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"
    headers = [
        "Линия",
        "ID / CVE",
        "Компонент",
        "Тип",
        "Критичность",
        date_column_name,
        "Затронутые / Целевые версии",
        "Описание проблемы / исправления",
        "Ссылка на источник",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers), styles)
    ws.row_dimensions[1].height = 24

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
        _style_issue_row(ws.cell, row_idx, len(headers), item, styles)

    if ws.max_row > 1:
        ws.auto_filter.ref = f"A1:I{ws.max_row}"
    for idx, width in enumerate([12, 18, 22, 16, 15, 16, 26, 58, 42], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _style_issue_row(
    get_cell: Callable[..., Cell],
    row_idx: int,
    col_count: int,
    item: IssueItem,
    styles: _Styles,
) -> None:
    """Оформляет строку сводной таблицы issues/advisories.

    Args:
        get_cell: Функция получения ячейки листа.
        row_idx: Номер строки.
        col_count: Количество столбцов таблицы.
        item: Запись issue или advisory.
        styles: Набор стилей книги.
    """
    for col_idx in range(1, col_count + 1):
        cell = get_cell(row=row_idx, column=col_idx)
        cell.border = styles.border
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if col_idx == 5:
            severity = item.severity.lower()
            if "high" in severity or "critical" in severity:
                cell.fill = styles.fill_high
                cell.font = styles.font_high
            elif "medium" in severity:
                cell.fill = styles.fill_med
                cell.font = styles.font_medium
            else:
                cell.font = styles.font_body
        elif col_idx == 9 and item.url:
            cell.hyperlink = item.url
            cell.font = styles.font_link
        else:
            cell.font = styles.font_body


def export_excel(path: str | Path, data: ReportData, settings: Settings) -> None:
    """Сохраняет данные отчёта в Excel-книгу.

    В книгу добавляются листы ``Overview``, ``Releases`` и по два сводных
    листа Open/Closed для каждого продукта.

    Args:
        path: Путь для сохранения файла ``.xlsx``.
        data: Полный набор данных отчёта.
        settings: Глобальные настройки отчёта.

    Raises:
        OSError: Если не удалось записать файл.
    """
    wb = openpyxl.Workbook()
    styles = _Styles()
    _build_overview(cast(Worksheet, wb.active), data, settings, styles)
    _build_releases_sheet(wb, data, styles)
    for product in data.products:
        _populate_summary_tab(
            wb,
            f"{product.sheet_prefix}-Open",
            product.summary_open,
            "Дата создания",
            styles,
        )
        _populate_summary_tab(
            wb,
            f"{product.sheet_prefix}-Closed",
            product.summary_closed,
            "Дата закрытия",
            styles,
        )
    wb.save(path)
