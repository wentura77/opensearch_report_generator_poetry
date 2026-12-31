"""Загрузка и валидация глобальных настроек отчёта из YAML и переменных окружения.

Значения по умолчанию вынесены в ``config/settings.yaml``. Переменные
окружения (и ``.env``) используются только как необязательные переопределения.
Описание продуктов и их линий версий вынесено в каталог ``products.d``.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

from report_generator.errors import ConfigError
from report_generator.yaml_config import load_yaml_node

PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_SETTINGS_PATH = PROJECT_ROOT / "config" / "settings.yaml"

load_dotenv(PROJECT_ROOT / ".env")

MONTHS_RU = (
    "",
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
)


@dataclass(frozen=True, slots=True)
class Settings:
    """Глобальные настройки запуска отчёта.

    Attributes:
        start_date: Начало отчётного периода в ISO 8601 UTC.
        end_date: Конец отчётного периода в ISO 8601 UTC.
        start_dt: Начало периода как timezone-aware datetime.
        end_dt: Конец периода как timezone-aware datetime.
        report_period_label: Человекочитаемая подпись периода.
        report_title: Заголовок отчёта для Excel и PDF.
        report_preset: Необязательное имя preset отчёта из ``config/reports``.
        github_token: Токен доступа к GitHub API.
        products_file: Путь к файлу или каталогу описания продуктов.
        max_issues_per_tab: Лимит записей в сводной таблице продукта.
        enable_auto_translate: Флаг автоматического перевода текстов.
        translate_request_delay: Пауза между запросами перевода в секундах.
        output_dir: Каталог для сохранения результатов.
        max_workers: Число потоков для запросов к GitHub API.
        translate_workers: Число потоков для перевода.
        request_timeout: Таймаут HTTP-запроса в секундах.
        reports_dir: Каталог YAML-файлов preset отчётов.
        templates_dir: Каталог HTML-шаблонов отчёта.
        template_name: Имя HTML-шаблона отчёта.
        output_filename_template: Шаблон имени итоговых файлов.
        timestamp_format: Формат timestamp в именах итоговых файлов.
        generated_at_format: Формат подписи времени генерации в PDF.
        github_base_url: Базовый URL GitHub API.
        github_per_page: Размер страницы GitHub API для списочных запросов.
        github_max_pages: Максимум страниц для обычных списочных запросов.
        github_releases_per_page: Размер страницы для релизов.
        github_releases_max_pages: Максимум страниц для релизов.
        github_rate_limit_max_wait: Максимальная пауза при rate limit в секундах.
        github_rate_limit_warn_threshold: Порог остатка лимита для предупреждения.
        github_retry_total: Количество повторов HTTP-клиента.
        github_retry_backoff_factor: Множитель backoff HTTP-повторов.
        github_retry_statuses: HTTP-статусы, при которых выполняется повтор.
        translate_source_language: Исходный язык перевода.
        translate_target_language: Целевой язык перевода.
        translate_max_text_length: Максимальная длина переводимого текста.
        translate_cache_max_entries: Максимум записей в кэше переводов.
        translate_max_retries: Количество попыток перевода.
        translate_retry_backoff_base: Основание экспоненциальной паузы перевода.
        translate_retry_backoff_max: Максимальная пауза между попытками перевода.
    """

    start_date: str
    end_date: str
    start_dt: datetime
    end_dt: datetime
    report_period_label: str
    report_title: str
    report_preset: str
    github_token: str
    products_file: str
    max_issues_per_tab: int
    enable_auto_translate: bool
    translate_request_delay: float
    output_dir: str
    max_workers: int
    translate_workers: int
    request_timeout: int
    reports_dir: str
    templates_dir: str
    template_name: str
    output_filename_template: str
    timestamp_format: str
    generated_at_format: str
    github_base_url: str
    github_per_page: int
    github_max_pages: int
    github_releases_per_page: int
    github_releases_max_pages: int
    github_rate_limit_max_wait: float
    github_rate_limit_warn_threshold: int
    github_retry_total: int
    github_retry_backoff_factor: float
    github_retry_statuses: tuple[int, ...]
    translate_source_language: str
    translate_target_language: str
    translate_max_text_length: int
    translate_cache_max_entries: int
    translate_max_retries: int
    translate_retry_backoff_base: int
    translate_retry_backoff_max: int


def resolve_project_path(value: str | Path) -> Path:
    """Разрешает относительный путь от корня проекта.

    Args:
        value: Абсолютный или относительный путь.

    Returns:
        Абсолютный путь.
    """
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def _env_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    """Читает булево значение из переменных окружения.

    Args:
        env: Отображение переменных окружения.
        name: Имя переменной.
        default: Значение при отсутствии переменной.

    Returns:
        Истина для значений ``1``, ``true``, ``yes``, ``on``; иначе ложь.
    """
    value = env.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(env: Mapping[str, str], name: str, default: int) -> int:
    """Читает целое число из переменных окружения.

    Args:
        env: Отображение переменных окружения.
        name: Имя переменной.
        default: Значение при отсутствии или некорректном формате.

    Returns:
        Разобранное целое число или значение по умолчанию.
    """
    value = env.get(name)
    if value is None:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _env_float(env: Mapping[str, str], name: str, default: float) -> float:
    """Читает число с плавающей точкой из переменных окружения.

    Args:
        env: Отображение переменных окружения.
        name: Имя переменной.
        default: Значение при отсутствии или некорректном формате.

    Returns:
        Разобранное число или значение по умолчанию.
    """
    value = env.get(name)
    if value is None:
        return default
    try:
        return float(value.strip())
    except ValueError:
        return default


def _env_str(env: Mapping[str, str], name: str, default: str) -> str:
    """Читает строковое значение из переменных окружения.

    Args:
        env: Отображение переменных окружения.
        name: Имя переменной.
        default: Значение при отсутствии переменной.

    Returns:
        Значение переменной или значение по умолчанию.
    """
    value = env.get(name)
    return default if value is None else value


def _parse_iso_utc(value: str) -> datetime:
    """Преобразует ISO 8601 строку в timezone-aware datetime в UTC.

    Args:
        value: Строка даты и времени, допускающая суффикс ``Z``.

    Returns:
        Дата и время в часовом поясе UTC.

    Raises:
        ValueError: Если строку невозможно разобрать как ISO 8601.
    """
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_previous_month_range(now: datetime | None = None) -> tuple[str, str, str]:
    """Вычисляет границы предыдущего календарного месяца в UTC и подпись периода.

    Args:
        now: Опорный момент времени; по умолчанию используется текущее время UTC.

    Returns:
        Кортеж из начала периода, конца периода и русской подписи месяца.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    first_day_curr = current.astimezone(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    last_day_prev = first_day_curr - timedelta(seconds=1)
    first_day_prev = last_day_prev.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    label = f"{MONTHS_RU[first_day_prev.month]} {first_day_prev.year}"
    return (
        first_day_prev.strftime("%Y-%m-%dT%H:%M:%SZ"),
        last_day_prev.strftime("%Y-%m-%dT%H:%M:%SZ"),
        label,
    )


def load_settings(
    env: Mapping[str, str] | None = None,
    settings_path: Path | None = None,
) -> Settings:
    """Создаёт глобальные настройки из YAML-файла и переменных окружения.

    Args:
        env: Отображение переменных окружения; по умолчанию ``os.environ``.
        settings_path: Необязательный путь к YAML-файлу настроек.

    Returns:
        Заполненный экземпляр ``Settings``.

    Raises:
        ConfigError: Если YAML-файл некорректен или даты периода неверны.
    """
    source = os.environ if env is None else env
    path = settings_path or DEFAULT_SETTINGS_PATH
    root = load_yaml_node(path)
    period = root.mapping("period")
    report = root.mapping("report")
    translation = root.mapping("translation")
    github = root.mapping("github")

    auto_previous_month = _env_bool(
        source,
        "AUTO_PREVIOUS_MONTH",
        period.boolean("auto_previous_month"),
    )
    if auto_previous_month:
        start_date, end_date, report_period_label = get_previous_month_range()
    else:
        start_date = _env_str(
            source,
            "START_DATE",
            period.string("start_date"),
        )
        end_date = _env_str(
            source,
            "END_DATE",
            period.string("end_date"),
        )
        report_period_label = _env_str(
            source,
            "REPORT_PERIOD_LABEL",
            period.string("label"),
        )

    try:
        start_dt = _parse_iso_utc(start_date)
        end_dt = _parse_iso_utc(end_date)
    except ValueError as exc:
        raise ConfigError(f"Некорректная дата периода START_DATE/END_DATE: {exc}") from exc
    if end_dt.microsecond == 0:
        end_dt = end_dt.replace(microsecond=999999)

    return Settings(
        start_date=start_date,
        end_date=end_date,
        start_dt=start_dt,
        end_dt=end_dt,
        report_period_label=report_period_label,
        report_title=_env_str(
            source,
            "REPORT_TITLE",
            report.string("title"),
        ),
        report_preset=_env_str(
            source,
            "REPORT_PRESET",
            report.string("preset", allow_empty=True),
        ).strip(),
        github_token=source.get("GITHUB_TOKEN", ""),
        products_file=_env_str(
            source,
            "PRODUCTS_FILE",
            report.string("products_file"),
        ),
        max_issues_per_tab=_env_int(
            source,
            "MAX_ISSUES_PER_TAB",
            report.integer("max_issues_per_tab"),
        ),
        enable_auto_translate=_env_bool(
            source,
            "ENABLE_AUTO_TRANSLATE",
            translation.boolean("enabled"),
        ),
        translate_request_delay=_env_float(
            source,
            "TRANSLATE_REQUEST_DELAY",
            translation.number("request_delay"),
        ),
        output_dir=_env_str(
            source,
            "OUTPUT_DIR",
            report.string("output_dir"),
        ),
        max_workers=_env_int(
            source,
            "MAX_WORKERS",
            github.integer("max_workers"),
        ),
        translate_workers=_env_int(
            source,
            "TRANSLATE_WORKERS",
            translation.integer("workers"),
        ),
        request_timeout=_env_int(
            source,
            "REQUEST_TIMEOUT",
            github.integer("timeout"),
        ),
        reports_dir=report.string("reports_dir"),
        templates_dir=report.string("templates_dir"),
        template_name=report.string("template_name"),
        output_filename_template=report.string("output_filename_template"),
        timestamp_format=report.string("timestamp_format"),
        generated_at_format=report.string("generated_at_format"),
        github_base_url=github.string("base_url"),
        github_per_page=github.integer("per_page"),
        github_max_pages=github.integer("max_pages"),
        github_releases_per_page=github.integer("releases_per_page"),
        github_releases_max_pages=github.integer("releases_max_pages"),
        github_rate_limit_max_wait=github.number("rate_limit_max_wait"),
        github_rate_limit_warn_threshold=github.integer("rate_limit_warn_threshold"),
        github_retry_total=github.integer("retry_total"),
        github_retry_backoff_factor=github.number("retry_backoff_factor"),
        github_retry_statuses=github.integer_tuple("retry_statuses"),
        translate_source_language=translation.string("source_language"),
        translate_target_language=translation.string("target_language"),
        translate_max_text_length=translation.integer("max_text_length"),
        translate_cache_max_entries=translation.integer("cache_max_entries"),
        translate_max_retries=translation.integer("max_retries"),
        translate_retry_backoff_base=translation.integer("retry_backoff_base"),
        translate_retry_backoff_max=translation.integer("retry_backoff_max"),
    )


@lru_cache(maxsize=1)
def get_default_settings() -> Settings:
    """Возвращает закэшированные настройки из ``config/settings.yaml``.

    Переменные окружения при этом не учитываются, чтобы значения по умолчанию
    оставались детерминированными для клиентов и вспомогательных компонентов.

    Returns:
        Настройки со значениями по умолчанию из YAML.
    """
    return load_settings({})


def apply_period_overrides(
    settings: Settings,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    report_period_label: str | None = None,
) -> Settings:
    """Применяет переопределения периода отчёта из CLI.

    Args:
        settings: Исходные настройки.
        start_date: Новое начало периода в ISO 8601 UTC или ``None``.
        end_date: Новый конец периода в ISO 8601 UTC или ``None``.
        report_period_label: Новая подпись периода или ``None``.

    Returns:
        Новые настройки с пересчитанными ``start_dt`` и ``end_dt``.

    Raises:
        ConfigError: Если переданная дата не является корректным ISO 8601.
    """
    new_start = settings.start_date if start_date is None else start_date.strip()
    new_end = settings.end_date if end_date is None else end_date.strip()
    try:
        start_dt = _parse_iso_utc(new_start)
        end_dt = _parse_iso_utc(new_end)
    except ValueError as exc:
        raise ConfigError(f"Некорректная дата периода START_DATE/END_DATE: {exc}") from exc
    if end_dt.microsecond == 0:
        end_dt = end_dt.replace(microsecond=999999)
    if report_period_label is not None:
        label = report_period_label.strip()
    elif start_date is not None or end_date is not None:
        label = f"{new_start[:10]} — {new_end[:10]}"
    else:
        label = settings.report_period_label
    return replace(
        settings,
        start_date=new_start,
        end_date=new_end,
        start_dt=start_dt,
        end_dt=end_dt,
        report_period_label=label,
    )


def validate_settings(settings: Settings) -> None:
    """Проверяет согласованность глобальных настроек.

    Args:
        settings: Экземпляр настроек для проверки.

    Raises:
        ConfigError: Если найдена хотя бы одна ошибка валидации.
    """
    errors: list[str] = []

    if settings.start_dt > settings.end_dt:
        errors.append("START_DATE должен быть раньше или равен END_DATE")
    if settings.max_issues_per_tab <= 0:
        errors.append("MAX_ISSUES_PER_TAB должен быть положительным числом")
    if settings.translate_request_delay < 0:
        errors.append("TRANSLATE_REQUEST_DELAY не может быть отрицательным")
    if settings.max_workers <= 0:
        errors.append("MAX_WORKERS должен быть положительным числом")
    if settings.translate_workers <= 0:
        errors.append("TRANSLATE_WORKERS должен быть положительным числом")
    if settings.request_timeout <= 0:
        errors.append("REQUEST_TIMEOUT должен быть положительным числом")
    if not settings.products_file.strip():
        errors.append("не задан PRODUCTS_FILE")
    if not settings.report_title.strip():
        errors.append("REPORT_TITLE не может быть пустым")
    if not settings.report_period_label.strip():
        errors.append("REPORT_PERIOD_LABEL не может быть пустым")
    if not settings.output_dir.strip():
        errors.append("OUTPUT_DIR не может быть пустым")
    if not settings.reports_dir.strip():
        errors.append("REPORTS_DIR не может быть пустым")
    if not settings.templates_dir.strip():
        errors.append("TEMPLATES_DIR не может быть пустым")
    if not settings.template_name.strip():
        errors.append("TEMPLATE_NAME не может быть пустым")
    if "{timestamp}" not in settings.output_filename_template:
        errors.append("OUTPUT_FILENAME_TEMPLATE должен содержать {timestamp}")
    if not settings.timestamp_format.strip():
        errors.append("TIMESTAMP_FORMAT не может быть пустым")
    if not settings.generated_at_format.strip():
        errors.append("GENERATED_AT_FORMAT не может быть пустым")
    if not settings.github_base_url.strip():
        errors.append("GITHUB_BASE_URL не может быть пустым")
    if settings.github_per_page <= 0:
        errors.append("GITHUB_PER_PAGE должен быть положительным числом")
    if settings.github_max_pages <= 0:
        errors.append("GITHUB_MAX_PAGES должен быть положительным числом")
    if settings.github_releases_per_page <= 0:
        errors.append("GITHUB_RELEASES_PER_PAGE должен быть положительным числом")
    if settings.github_releases_max_pages <= 0:
        errors.append("GITHUB_RELEASES_MAX_PAGES должен быть положительным числом")
    if settings.github_rate_limit_max_wait <= 0:
        errors.append("GITHUB_RATE_LIMIT_MAX_WAIT должен быть положительным числом")
    if settings.github_rate_limit_warn_threshold < 0:
        errors.append("GITHUB_RATE_LIMIT_WARN_THRESHOLD не может быть отрицательным")
    if settings.github_retry_total < 0:
        errors.append("GITHUB_RETRY_TOTAL не может быть отрицательным")
    if settings.github_retry_backoff_factor < 0:
        errors.append("GITHUB_RETRY_BACKOFF_FACTOR не может быть отрицательным")
    if not settings.github_retry_statuses:
        errors.append("GITHUB_RETRY_STATUSES не может быть пустым")
    if not settings.translate_source_language.strip():
        errors.append("TRANSLATE_SOURCE_LANGUAGE не может быть пустым")
    if not settings.translate_target_language.strip():
        errors.append("TRANSLATE_TARGET_LANGUAGE не может быть пустым")
    if settings.translate_max_text_length <= 0:
        errors.append("TRANSLATE_MAX_TEXT_LENGTH должен быть положительным числом")
    if settings.translate_cache_max_entries <= 0:
        errors.append("TRANSLATE_CACHE_MAX_ENTRIES должен быть положительным числом")
    if settings.translate_max_retries <= 0:
        errors.append("TRANSLATE_MAX_RETRIES должен быть положительным числом")
    if settings.translate_retry_backoff_base <= 0:
        errors.append("TRANSLATE_RETRY_BACKOFF_BASE должен быть положительным числом")
    if settings.translate_retry_backoff_max < 0:
        errors.append("TRANSLATE_RETRY_BACKOFF_MAX не может быть отрицательным")

    if errors:
        raise ConfigError("; ".join(errors))
