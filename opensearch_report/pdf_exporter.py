"""Рендер HTML и экспорт PDF-бюллетеня через Jinja2 и WeasyPrint."""

from datetime import datetime, timezone
from pathlib import Path

import weasyprint
from jinja2 import Environment, FileSystemLoader, select_autoescape

from config import Settings
from opensearch_report.models import ReportData
from opensearch_report.report_service import resolve_max_severity


def render_report_html(
    data: ReportData,
    settings: Settings,
    templates_dir: str | Path,
    generated_at: str | None = None,
) -> str:
    """Рендерит HTML-бюллетень с включённым autoescape для защиты от инъекций."""
    max_severity, max_badge = resolve_max_severity(data.all_items())
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("report_template.html")
    generated_at = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return template.render(
        period=settings.report_period_label,
        start_date=settings.start_date[:10],
        end_date=settings.end_date[:10],
        releases=data.releases,
        os_open=data.os_open,
        os_closed=data.os_closed,
        dash_open=data.dash_open,
        dash_closed=data.dash_closed,
        support_matrix=data.support_matrix,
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
    """Сохраняет HTML и сгенерированный из него PDF-файл."""
    rendered = render_report_html(data, settings, templates_dir)
    Path(html_path).write_text(rendered, encoding="utf-8")
    weasyprint.HTML(filename=str(html_path)).write_pdf(str(pdf_path))
