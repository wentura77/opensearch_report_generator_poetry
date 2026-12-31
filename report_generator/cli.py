"""CLI-точка входа: загрузка настроек, запуск сервиса и экспорт отчётов."""

import argparse
import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from config import (
    Settings,
    apply_period_overrides,
    load_settings,
    resolve_project_path,
    validate_settings,
)
from report_generator.errors import ReportError
from report_generator.excel_exporter import export_excel
from report_generator.github_client import GitHubClient
from report_generator.pdf_exporter import export_pdf
from report_generator.product_config import ProductConfig, load_products
from report_generator.report_preset import (
    ReportPreset,
    apply_report_preset,
    load_report_preset,
    load_report_presets,
    select_preset_products,
)
from report_generator.report_service import ReportService
from report_generator.translator import Translator

BASE_DIR = Path(__file__).resolve().parent.parent
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CliArguments:
    """Аргументы командной строки генератора отчётов.

    Attributes:
        report: Имя preset отчёта из ``config/reports``.
        reports: Несколько имён preset для последовательной генерации.
        list_reports: Флаг вывода списка доступных presets без генерации.
        output_dir: Переопределение каталога результатов.
        start_date: Переопределение начала периода в ISO 8601 UTC.
        end_date: Переопределение конца периода в ISO 8601 UTC.
        period_label: Переопределение подписи периода.
    """

    report: str | None = None
    reports: tuple[str, ...] | None = None
    list_reports: bool = False
    output_dir: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    period_label: str | None = None


def _string_option(value: object) -> str | None:
    """Преобразует значение argparse в строку или ``None``.

    Args:
        value: Значение аргумента.

    Returns:
        Строка, если значение является строкой, иначе ``None``.
    """
    return value if isinstance(value, str) else None


def _report_names(value: object) -> tuple[str, ...] | None:
    """Преобразует аргумент ``--reports`` в уникальный список имён preset.

    Поддерживаются оба варианта записи: ``--reports etcd infrastructure``
    и ``--reports etcd,infrastructure``.

    Args:
        value: Значение аргумента argparse или ``None``, если он не задан.

    Returns:
        Кортеж уникальных имён в исходном порядке либо ``None``.
    """
    if value is None:
        return None
    if not isinstance(value, list):
        return ()
    names: list[str] = []
    for item in value:
        if not isinstance(item, str):
            continue
        for part in item.split(","):
            name = part.strip()
            if name and name not in names:
                names.append(name)
    return tuple(names)


def parse_arguments(argv: Sequence[str] | None = None) -> CliArguments:
    """Разбирает аргументы командной строки.

    Args:
        argv: Список аргументов без имени программы; ``None`` использует sys.argv.

    Returns:
        Типизированные аргументы CLI.

    Raises:
        SystemExit: При некорректных аргументах argparse.
    """
    parser = argparse.ArgumentParser(
        description="Генератор отчётов по релизам, уязвимостям и issues продуктов.",
    )
    report_group = parser.add_mutually_exclusive_group()
    report_group.add_argument(
        "--report",
        metavar="NAME",
        help="Имя preset отчёта из config/reports/<NAME>.yaml",
    )
    report_group.add_argument(
        "--reports",
        nargs="+",
        metavar="NAME",
        help=(
            "Несколько preset отчётов через пробел или запятую; "
            "для каждого создаётся отдельный комплект файлов"
        ),
    )
    report_group.add_argument(
        "--list-reports",
        action="store_true",
        help="Вывести список доступных presets отчётов и выйти",
    )
    parser.add_argument(
        "--output-dir",
        metavar="PATH",
        help="Каталог для сохранения .xlsx/.pdf/.html",
    )
    parser.add_argument(
        "--start-date",
        metavar="ISO8601",
        help="Начало отчётного периода в ISO 8601 UTC",
    )
    parser.add_argument(
        "--end-date",
        metavar="ISO8601",
        help="Конец отчётного периода в ISO 8601 UTC",
    )
    parser.add_argument(
        "--period-label",
        metavar="TEXT",
        help="Подпись отчётного периода",
    )
    parsed = parser.parse_args(list(argv) if argv is not None else None)
    values = vars(parsed)
    reports = _report_names(values.get("reports"))
    if reports is not None and not reports:
        parser.error("--reports должен содержать хотя бы одно имя отчёта")
    return CliArguments(
        report=_string_option(values.get("report")),
        reports=reports,
        list_reports=bool(values.get("list_reports")),
        output_dir=_string_option(values.get("output_dir")),
        start_date=_string_option(values.get("start_date")),
        end_date=_string_option(values.get("end_date")),
        period_label=_string_option(values.get("period_label")),
    )


def apply_cli_arguments(settings: Settings, arguments: CliArguments) -> Settings:
    """Применяет CLI-переопределения к настройкам отчёта.

    Args:
        settings: Настройки после учёта preset и окружения.
        arguments: Разобранные аргументы CLI.

    Returns:
        Настройки с переопределёнными значениями.

    Raises:
        ConfigError: При некорректной дате периода.
    """
    if arguments.output_dir is not None:
        settings = replace(settings, output_dir=arguments.output_dir)
    if (
        arguments.start_date is not None
        or arguments.end_date is not None
        or arguments.period_label is not None
    ):
        settings = apply_period_overrides(
            settings,
            start_date=arguments.start_date,
            end_date=arguments.end_date,
            report_period_label=arguments.period_label,
        )
    return settings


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
        products: Конфигурации продуктов и их линий версий.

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

    client = GitHubClient(
        settings.github_token,
        timeout=settings.request_timeout,
        base_url=settings.github_base_url,
        per_page=settings.github_per_page,
        max_pages=settings.github_max_pages,
        releases_per_page=settings.github_releases_per_page,
        releases_max_pages=settings.github_releases_max_pages,
        rate_limit_max_wait=settings.github_rate_limit_max_wait,
        rate_limit_warn_threshold=settings.github_rate_limit_warn_threshold,
        retry_total=settings.github_retry_total,
        retry_backoff_factor=settings.github_retry_backoff_factor,
        retry_statuses=settings.github_retry_statuses,
    )
    translator = Translator(
        enabled=settings.enable_auto_translate,
        request_delay=settings.translate_request_delay,
        workers=settings.translate_workers,
        source_language=settings.translate_source_language,
        target_language=settings.translate_target_language,
        max_text_length=settings.translate_max_text_length,
        cache_max_entries=settings.translate_cache_max_entries,
        max_retries=settings.translate_max_retries,
        retry_backoff_base=settings.translate_retry_backoff_base,
        retry_backoff_max=settings.translate_retry_backoff_max,
    )
    logger.info("1. Сбор данных из GitHub API и перевод...")
    data = ReportService(settings, products, client, translator).collect()

    timestamp = datetime.now().strftime(settings.timestamp_format)
    base_name = settings.output_filename_template.format(timestamp=timestamp)
    xlsx_file = output_dir / f"{base_name}.xlsx"
    html_file = output_dir / f"{base_name}.html"
    pdf_file = output_dir / f"{base_name}.pdf"

    logger.info("2. Генерация многопродуктового Excel (.xlsx)...")
    export_excel(xlsx_file, data, settings)
    logger.info("3. Генерация PDF через Jinja2 + WeasyPrint...")
    templates_dir = resolve_project_path(settings.templates_dir)
    export_pdf(html_file, pdf_file, data, settings, templates_dir=templates_dir)

    logger.info("Готово! Сформированы файлы:")
    logger.info(" - Excel:             %s", xlsx_file)
    logger.info(" - PDF:               %s", pdf_file)
    logger.info(" - HTML:              %s", html_file)


def _resolve_report_names(
    settings: Settings,
    arguments: CliArguments,
) -> tuple[str | None, ...]:
    """Определяет список preset для запуска с учётом приоритетов CLI и env.

    Args:
        settings: Настройки из окружения.
        arguments: Разобранные аргументы CLI.

    Returns:
        Имена preset в порядке запуска; ``None`` означает общий отчёт без preset.
    """
    if arguments.reports is not None:
        return arguments.reports
    preset_name = arguments.report or settings.report_preset
    return (preset_name,) if preset_name else (None,)


def _load_report_products(
    settings: Settings,
    arguments: CliArguments,
    preset_name: str | None,
) -> tuple[Settings, tuple[ProductConfig, ...]]:
    """Загружает настройки, preset и продукты с учётом приоритетов.

    Args:
        settings: Настройки из окружения.
        arguments: Разобранные аргументы CLI.
        preset_name: Имя preset для этого отчёта или ``None``.

    Returns:
        Итоговые настройки и выбранные продукты.
    """
    preset = (
        load_report_preset(
            preset_name,
            reports_dir=resolve_project_path(settings.reports_dir),
            default_products_dir=settings.products_file,
        )
        if preset_name
        else None
    )
    if preset is not None:
        settings = apply_report_preset(settings, preset)
    settings = apply_cli_arguments(settings, arguments)
    validate_settings(settings)
    products = load_products(settings)
    if preset is not None:
        products = select_preset_products(products, preset)
    return settings, products


def _preset_selection_label(preset: ReportPreset) -> str:
    """Формирует описание выбора продуктов preset для вывода в списке.

    Args:
        preset: Preset отчёта.

    Returns:
        Строка с ключами продуктов, группами или отметкой всех продуктов.
    """
    parts: list[str] = []
    if preset.product_keys:
        parts.append(f"products: {', '.join(preset.product_keys)}")
    if preset.groups:
        parts.append(f"groups: {', '.join(preset.groups)}")
    return "; ".join(parts) if parts else "все продукты"


def format_report_presets(presets: Sequence[ReportPreset]) -> tuple[str, ...]:
    """Формирует строки для вывода списка доступных отчётов.

    Args:
        presets: Загруженные presets в нужном порядке.

    Returns:
        Кортеж человекочитаемых строк по одному отчёту на строку.
    """
    lines: list[str] = []
    for preset in presets:
        selection = _preset_selection_label(preset)
        if preset.title:
            lines.append(f"{preset.name} — {preset.title} ({selection})")
        else:
            lines.append(f"{preset.name} — {selection}")
    return tuple(lines)


def _log_report_presets() -> None:
    """Загружает presets и выводит их список в лог."""
    presets = load_report_presets()
    logger.info("Доступные отчёты:")
    if not presets:
        logger.info(" - presets не найдены")
        return
    for line in format_report_presets(presets):
        logger.info(" - %s", line)


def main(argv: Sequence[str] | None = None) -> None:
    """Запускает CLI с централизованной обработкой доменных ошибок.

    Args:
        argv: Аргументы командной строки без имени программы.

    Raises:
        SystemExit: С кодом ``1`` при ошибке конфигурации или генерации.
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        arguments = parse_arguments(argv)
        if arguments.list_reports:
            _log_report_presets()
            return
        base_settings = load_settings()
        for preset_name in _resolve_report_names(base_settings, arguments):
            settings, products = _load_report_products(
                base_settings,
                arguments,
                preset_name,
            )
            run(settings, products)
    except ReportError as exc:
        logger.error("Ошибка: %s", exc)
        raise SystemExit(1) from exc
