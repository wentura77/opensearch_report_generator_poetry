"""Экспорт отчёта в Excel-книгу из 5 вкладок."""

from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from config import Settings
from opensearch_report.models import IssueItem, ReportData, SupportStatus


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


def _build_overview(ws, data: ReportData, settings: Settings, styles: _Styles) -> None:
    ws.title = "Overview"
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells("A1:E1")
    ws["A1"] = (
        f"Обзор исправлений и выявленных багов OpenSearch — {settings.report_period_label} "
        "(Self-Hosted / Upstream)"
    )
    ws["A1"].font = styles.font_banner
    ws["A1"].fill = styles.fill_banner
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 30

    ws["A3"] = "1. Сводка за отчетный период"
    ws["A3"].font = styles.font_subhdr
    ws.append(["Показатель", "Значение", "Детализация / Источник"])
    _style_header_row(ws, 4, 3, styles)

    metrics_rows = [
        ["Отчетный период", f"{settings.start_date[:10]} — {settings.end_date[:10]}", settings.report_period_label],
        ["Инфраструктура", "Self-Hosted (Upstream)", "Облачные сервисы (AWS) исключены из отчета"],
        ["OpenSearch-Open", len(data.os_open), "Открытые баги и уязвимости ядра и плагинов за период"],
        ["OpenSearch-Closed", len(data.os_closed), "Закрытые баги и CVE ядра и плагинов за период"],
        ["OpenSearchDashboard-Open", len(data.dash_open), "Открытые дефекты и уязвимости зависимостей Dashboards"],
        [
            "OpenSearchDashboard-Closed",
            len(data.dash_closed),
            "Закрытые дефекты и обновленные зависимости Dashboards",
        ],
    ]
    for row in metrics_rows:
        ws.append(row)
        for col_idx in range(1, 4):
            cell = ws.cell(row=ws.max_row, column=col_idx)
            cell.font = styles.font_body
            cell.border = styles.border
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    _build_releases_section(ws, data, styles)
    _build_support_section(ws, data.support_matrix, styles)

    for idx, width in enumerate([28, 22, 24, 55, 42], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _build_releases_section(ws, data: ReportData, styles: _Styles) -> None:
    start_row = ws.max_row + 2
    ws.cell(row=start_row, column=1, value="2. Выпущенные релизы в отчетном периоде").font = styles.font_subhdr
    ws.append(["Компонент", "Версия", "Дата выхода", "Ключевые изменения", "Ссылка на релиз"])
    _style_header_row(ws, ws.max_row, 5, styles)
    if not data.releases:
        ws.append(["—", "—", "—", "В данном периоде новых релизов не выходило", "—"])
        return
    for release in data.releases:
        ws.append([release.repo, release.version, release.date, "; ".join(release.notes), release.url])
        current_row = ws.max_row
        for col_idx in range(1, 6):
            cell = ws.cell(row=current_row, column=col_idx)
            cell.border = styles.border
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if col_idx == 5 and release.url:
                cell.hyperlink = release.url
                cell.font = styles.font_link
            else:
                cell.font = styles.font_body


def _build_support_section(ws, matrix: list[SupportStatus], styles: _Styles) -> None:
    start_row = ws.max_row + 2
    ws.cell(
        row=start_row,
        column=1,
        value="3. Статус поддержки релизов (Upstream Maintenance Policy)",
    ).font = styles.font_subhdr
    ws.append(["Версия", "Статус поддержки", "Примечание и целевой путь обновления"])
    _style_header_row(ws, ws.max_row, 3, styles)
    for item in matrix:
        ws.append([item.version, item.status, item.note])
        current_row = ws.max_row
        for col_idx in range(1, 4):
            cell = ws.cell(row=current_row, column=col_idx)
            cell.border = styles.border
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if col_idx == 2 and item.status == "На поддержке":
                cell.fill = styles.fill_ok
                cell.font = styles.font_ok
            elif col_idx == 2:
                cell.fill = styles.fill_eol
                cell.font = styles.font_body
            else:
                cell.font = styles.font_body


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
    """Сохраняет ReportData в Excel-книгу из 5 вкладок."""
    wb = openpyxl.Workbook()
    styles = _Styles()
    _build_overview(wb.active, data, settings, styles)
    _populate_issue_tab(wb, "OpenSearch-Open", data.os_open, "Дата создания", styles)
    _populate_issue_tab(wb, "OpenSearch-Closed", data.os_closed, "Дата закрытия", styles)
    _populate_issue_tab(wb, "OpenSearchDashboard-Open", data.dash_open, "Дата создания", styles)
    _populate_issue_tab(wb, "OpenSearchDashboard-Closed", data.dash_closed, "Дата закрытия", styles)
    wb.save(path)
