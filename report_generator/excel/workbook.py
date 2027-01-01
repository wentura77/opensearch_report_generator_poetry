"""Сборка Excel-книги отчёта из отдельных листов и её сохранение."""

from pathlib import Path
from typing import cast

import openpyxl
from openpyxl.worksheet.worksheet import Worksheet

from config import Settings
from report_generator.excel.report_style import ExcelStyle, get_report_style
from report_generator.excel.report_texts import ExcelTexts, get_report_texts
from report_generator.excel.sheets import (
    build_overview_sheet,
    build_releases_sheet,
    build_summary_sheet,
)
from report_generator.excel.styling import ExcelStyles
from report_generator.models import ReportData
from report_generator.report_rules import ReportRules, get_report_rules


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
    workbook = build_workbook(
        data,
        settings,
        style=active_style,
        texts=active_texts,
        rules=active_rules,
    )
    workbook.save(path)


def build_workbook(
    data: ReportData,
    settings: Settings,
    *,
    style: ExcelStyle,
    texts: ExcelTexts,
    rules: ReportRules,
) -> openpyxl.Workbook:
    """Создаёт книгу Excel со всеми листами многопродуктового отчёта.

    Args:
        data: Полный набор данных отчёта.
        settings: Глобальные настройки отчёта.
        style: Стилевые параметры Excel.
        texts: Тексты Excel-отчёта.
        rules: Бизнес-правила отчёта.

    Returns:
        Сформированная книга Excel, готовая к сохранению.
    """
    workbook = openpyxl.Workbook()
    styles = ExcelStyles(style)
    overview_sheet = cast(Worksheet, workbook.active)
    build_overview_sheet(overview_sheet, data, settings, styles, texts, rules)
    build_releases_sheet(workbook, data, styles, texts)
    _build_product_summary_sheets(workbook, data, styles, texts)
    return workbook


def _build_product_summary_sheets(
    workbook: openpyxl.Workbook,
    data: ReportData,
    styles: ExcelStyles,
    texts: ExcelTexts,
) -> None:
    """Добавляет пары листов Open/Closed для каждого продукта отчёта.

    Args:
        workbook: Книга Excel.
        data: Полный набор данных отчёта.
        styles: Набор стилей книги.
        texts: Тексты Excel-отчёта.
    """
    for product in data.products:
        build_summary_sheet(
            workbook,
            f"{product.sheet_prefix}{texts.sheets.open_suffix}",
            product.summary_open,
            texts.summary.open_date_column,
            styles,
            texts,
        )
        build_summary_sheet(
            workbook,
            f"{product.sheet_prefix}{texts.sheets.closed_suffix}",
            product.summary_closed,
            texts.summary.closed_date_column,
            styles,
            texts,
        )
