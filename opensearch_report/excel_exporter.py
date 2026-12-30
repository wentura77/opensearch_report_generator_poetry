"""Экспорт многопродуктового отчёта в Excel-книгу."""

from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from config import Settings
from opensearch_report.models import IssueItem, ReportData, SupportStatus
from opensearch_report.report_service import resolve_max_severity


class _Styles:
    """Набор переиспользуемых стилей Excel."""

    def __init__(self) -> None:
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


def _style_header_row(ws, row_idx: int, col_count: int, styles: _Styles) -> None:
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.font = styles.font_hdr
        cell.fill = styles.fill_hdr
        cell.border = styles.border


def _style_body_row(ws, row_idx: int, col_count: int, styles: _Styles) -> None:
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.font = styles.font_body
        cell.border = styles.border
        cell.alignment = Alignment(wrap_text=True, vertical="top")


def _build_overview(ws, data: ReportData, settings: Settings, styles: _Styles) -> None:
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

    ws["A3"] = "1. Сводка по продуктам и мажорным линиям"
    ws["A3"].font = styles.font_subhdr
    ws.append(
        [
            "Продукт",
            "Major",
            "Последняя версия",
            "Открыто",
            "Закрыто",
            "Макс. критичность",
        ]
    )
    _style_header_row(ws, ws.max_row, 6, styles)

    for product in data.products:
        for major in product.majors:
            max_severity, _ = resolve_max_severity(major.all_items())
            ws.append(
                [
                    product.title,
                    f"{major.major}.x",
                    major.latest_version,
                    len(major.open_items),
                    len(major.closed_items),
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


def _build_support_section(ws, data: ReportData, styles: _Styles) -> None:
    start_row = ws.max_row + 2
    ws.cell(
        row=start_row,
        column=1,
        value="2. Статус поддержки релизов (Upstream Maintenance Policy)",
    ).font = styles.font_subhdr
    ws.append(["Продукт", "Major", "Версия", "Статус поддержки", "Примечание и целевой путь обновления"])
    _style_header_row(ws, ws.max_row, 5, styles)
    for product in data.products:
        for major in product.majors:
            for item in major.support_matrix:
                ws.append(
                    [
                        product.title,
                        f"{major.major}.x",
                        item.version,
                        item.status,
                        item.note,
                    ]
                )
                _style_support_row(ws, ws.max_row, item, styles)


def _style_support_row(ws, row_idx: int, item: SupportStatus, styles: _Styles) -> None:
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
    ws = wb.create_sheet("Releases")
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"
    headers = [
        "Продукт",
        "Major",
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
                    f"{release.major}.x" if release.major else "",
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


def _populate_issue_tab(
    wb: openpyxl.Workbook,
    title: str,
    items: list[IssueItem],
    date_column_name: str,
    styles: _Styles,
) -> None:
    ws = wb.create_sheet(title)
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"
    headers = [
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

    for item in items:
        ws.append(
            [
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
        ws.auto_filter.ref = f"A1:H{ws.max_row}"
    for idx, width in enumerate([18, 22, 16, 15, 16, 26, 58, 42], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _style_issue_row(get_cell, row_idx: int, col_count: int, item: IssueItem, styles: _Styles) -> None:
    for col_idx in range(1, col_count + 1):
        cell = get_cell(row=row_idx, column=col_idx)
        cell.border = styles.border
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if col_idx == 4:
            severity = item.severity.lower()
            if "high" in severity or "critical" in severity:
                cell.fill = styles.fill_high
                cell.font = styles.font_high
            elif "medium" in severity:
                cell.fill = styles.fill_med
                cell.font = styles.font_medium
            else:
                cell.font = styles.font_body
        elif col_idx == 8 and item.url:
            cell.hyperlink = item.url
            cell.font = styles.font_link
        else:
            cell.font = styles.font_body


def export_excel(path: str | Path, data: ReportData, settings: Settings) -> None:
    """Сохраняет многопродуктовый ReportData в Excel-книгу с динамическими вкладками."""
    wb = openpyxl.Workbook()
    styles = _Styles()
    _build_overview(wb.active, data, settings, styles)
    _build_releases_sheet(wb, data, styles)
    for product in data.products:
        for major in product.majors:
            _populate_issue_tab(
                wb,
                f"{product.sheet_prefix}-{major.major}-Open",
                major.open_items,
                "Дата создания",
                styles,
            )
            _populate_issue_tab(
                wb,
                f"{product.sheet_prefix}-{major.major}-Closed",
                major.closed_items,
                "Дата закрытия",
                styles,
            )
        if product.unassigned_open or product.unassigned_closed:
            _populate_issue_tab(
                wb,
                f"{product.sheet_prefix}-Other-Open",
                product.unassigned_open,
                "Дата создания",
                styles,
            )
            _populate_issue_tab(
                wb,
                f"{product.sheet_prefix}-Other-Closed",
                product.unassigned_closed,
                "Дата закрытия",
                styles,
            )
    wb.save(path)
