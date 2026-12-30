"""Рендер HTML и экспорт многопродуктового PDF-бюллетеня через Jinja2 и WeasyPrint."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import weasyprint
from jinja2 import Environment, FileSystemLoader, select_autoescape

from config import Settings
from opensearch_report.models import IssueItem, Release, ReportData, SummaryItem, SupportStatus
from opensearch_report.report_service import resolve_max_severity


@dataclass(frozen=True, slots=True)
class _MajorView:
    """Представление мажорной линии для HTML-шаблона PDF.

    Attributes:
        major: Номер мажорной линии.
        latest_version: Последняя известная версия линии.
        releases: Релизы линии.
        support_matrix: Матрица статуса поддержки.
        open_items: Открытые записи линии.
        closed_items: Закрытые записи линии.
        max_severity: Подпись максимальной критичности.
        max_badge: CSS-класс максимальной критичности.
    """
    major: str
    latest_version: str
    releases: list[Release]
    support_matrix: list[SupportStatus]
    open_items: list[IssueItem]
    closed_items: list[IssueItem]
    max_severity: str
    max_badge: str

    @property
    def open_count(self) -> int:
        """Возвращает количество открытых записей линии.

        Returns:
            Число открытых записей.
        """
        return len(self.open_items)

    @property
    def closed_count(self) -> int:
        """Возвращает количество закрытых записей линии.

        Returns:
            Число закрытых записей.
        """
        return len(self.closed_items)


@dataclass(frozen=True, slots=True)
class _ProductView:
    """Представление продукта для HTML-шаблона PDF.

    Attributes:
        key: Ключ продукта.
        title: Отображаемое название продукта.
        majors: Представления мажорных линий.
        unassigned_open: Нераспределённые открытые записи.
        unassigned_closed: Нераспределённые закрытые записи.
        unassigned_max_severity: Максимальная критичность записей Other.
        unassigned_max_badge: CSS-класс критичности записей Other.
        summary_open: Сводные открытые записи продукта.
        summary_closed: Сводные закрытые записи продукта.
    """
    key: str
    title: str
    majors: list[_MajorView]
    unassigned_open: list[IssueItem]
    unassigned_closed: list[IssueItem]
    unassigned_max_severity: str
    unassigned_max_badge: str
    summary_open: list[SummaryItem]
    summary_closed: list[SummaryItem]

    @property
    def has_unassigned(self) -> bool:
        """Проверяет наличие нераспределённых записей продукта.

        Returns:
            ``True``, если есть открытые или закрытые записи Other.
        """
        return bool(self.unassigned_open or self.unassigned_closed)


def _build_views(data: ReportData) -> list[_ProductView]:
    """Преобразует доменные модели отчёта в представления для шаблона.

    Args:
        data: Полный набор данных отчёта.

    Returns:
        Список представлений продуктов.
    """
    views: list[_ProductView] = []
    for product in data.products:
        major_views: list[_MajorView] = []
        for major in product.majors:
            severity, badge = resolve_max_severity(major.all_items())
            major_views.append(
                _MajorView(
                    major=major.major,
                    latest_version=major.latest_version,
                    releases=major.releases,
                    support_matrix=major.support_matrix,
                    open_items=major.open_items,
                    closed_items=major.closed_items,
                    max_severity=severity,
                    max_badge=badge,
                )
            )
        unassigned_items = [*product.unassigned_open, *product.unassigned_closed]
        unassigned_severity, unassigned_badge = resolve_max_severity(unassigned_items)
        views.append(
            _ProductView(
                key=product.key,
                title=product.title,
                majors=major_views,
                unassigned_open=product.unassigned_open,
                unassigned_closed=product.unassigned_closed,
                unassigned_max_severity=unassigned_severity,
                unassigned_max_badge=unassigned_badge,
                summary_open=product.summary_open,
                summary_closed=product.summary_closed,
            )
        )
    return views


def render_report_html(
    data: ReportData,
    settings: Settings,
    templates_dir: str | Path,
    generated_at: str | None = None,
) -> str:
    """Рендерит HTML-бюллетень через Jinja2 с включённым autoescape.

    Args:
        data: Полный набор данных отчёта.
        settings: Глобальные настройки отчёта.
        templates_dir: Каталог с HTML-шаблонами.
        generated_at: Необязательная подпись времени генерации.

    Returns:
        Готовый HTML-документ.
    """
    max_severity, max_badge = resolve_max_severity(data.all_items())
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("report_template.html")
    generated_at = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return template.render(
        report_title=settings.report_title,
        period=settings.report_period_label,
        start_date=settings.start_date[:10],
        end_date=settings.end_date[:10],
        products=_build_views(data),
        max_severity=max_severity,
        max_badge=max_badge,
        generated_at=generated_at,
    )


def export_pdf(
    html_path: str | Path,
    pdf_path: str | Path,
    data: ReportData,
    settings: Settings,
    templates_dir: str | Path,
) -> None:
    """Сохраняет HTML-бюллетень и сгенерированный из него PDF-файл.

    Args:
        html_path: Путь для сохранения HTML.
        pdf_path: Путь для сохранения PDF.
        data: Полный набор данных отчёта.
        settings: Глобальные настройки отчёта.
        templates_dir: Каталог с HTML-шаблонами.

    Raises:
        OSError: Если не удалось записать HTML или PDF-файл.
    """
    rendered = render_report_html(data, settings, templates_dir)
    Path(html_path).write_text(rendered, encoding="utf-8")
    weasyprint.HTML(filename=str(html_path)).write_pdf(str(pdf_path))
