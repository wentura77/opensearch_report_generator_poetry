"""CLI-точка входа: загрузка настроек, запуск сервиса и экспорт отчётов."""

import logging
from datetime import datetime
from pathlib import Path

from config import Settings, load_settings, validate_settings
from opensearch_report.errors import ReportError
from opensearch_report.excel_exporter import export_excel
from opensearch_report.github_client import GitHubClient
from opensearch_report.pdf_exporter import export_pdf
from opensearch_report.product_config import ProductConfig, load_products
from opensearch_report.report_service import ReportService
from opensearch_report.translator import Translator

BASE_DIR = Path(__file__).resolve().parent.parent
logger = logging.getLogger(__name__)


def resolve_output_dir(settings: Settings) -> Path:
    """Возвращает абсолютный путь к каталогу результатов.

    Args:
        settings: Глобальные настройки отчёта.

    Returns:
        Абсолютный путь; относительный путь разрешается от корня проекта.
    """
    output_dir = Path(settings.output_dir)
    return output_dir if output_dir.is_absolute() else BASE_DIR / output_dir


def run(settings: Settings, products: tuple[ProductConfig, ...]) -> None:
    """Выполняет полный цикл генерации отчёта.

    Args:
        settings: Глобальные настройки отчёта.
        products: Конфигурации продуктов и их мажорных линий.

    Raises:
        GitHubApiError: При ошибке обращения к GitHub API.
        OSError: При ошибке записи итоговых файлов.
    """
    output_dir = resolve_output_dir(settings)
    output_dir.mkdir(parents=True, exist_ok=True)
    logger.info(
        "Период отчета: %s (%s — %s)",
        settings.report_period_label,
        settings.start_date[:10],
        settings.end_date[:10],
    )
    logger.info(
        "Продукты: %s",
        ", ".join(product.title for product in products),
    )

    client = GitHubClient(settings.github_token, timeout=settings.request_timeout)
    translator = Translator(
        enabled=settings.enable_auto_translate,
        request_delay=settings.translate_request_delay,
        workers=settings.translate_workers,
    )
    logger.info("1. Сбор данных из GitHub API и перевод...")
    data = ReportService(settings, products, client, translator).collect()

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    xlsx_file = output_dir / f"OpenSearch_Report_{timestamp}.xlsx"
    html_file = output_dir / f"OpenSearch_Report_{timestamp}.html"
    pdf_file = output_dir / f"OpenSearch_Report_{timestamp}.pdf"

    logger.info("2. Генерация многопродуктового Excel (.xlsx)...")
    export_excel(xlsx_file, data, settings)
    logger.info("3. Генерация PDF через Jinja2 + WeasyPrint...")
    export_pdf(html_file, pdf_file, data, settings, templates_dir=BASE_DIR / "templates")

    logger.info("Готово! Сформированы файлы:")
    logger.info(" - Excel:             %s", xlsx_file)
    logger.info(" - PDF:               %s", pdf_file)
    logger.info(" - HTML:              %s", html_file)


def main() -> None:
    """Запускает CLI с централизованной обработкой доменных ошибок.

    Raises:
        SystemExit: С кодом ``1`` при ошибке конфигурации или генерации.
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        settings = load_settings()
        validate_settings(settings)
        products = load_products(settings)
        run(settings, products)
    except ReportError as exc:
        logger.error("Ошибка: %s", exc)
        raise SystemExit(1) from exc
