"""Загрузка и валидация глобальных настроек отчёта из переменных окружения (и .env).

Описание продуктов и их линий версий вынесено в каталог products.d и
загружается модулем report_generator.product_config.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

from report_generator.errors import ConfigError

load_dotenv(Path(__file__).resolve().parent / ".env")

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


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Создаёт глобальные настройки из переменных окружения.

    Args:
        env: Отображение переменных окружения; по умолчанию ``os.environ``.

    Returns:
        Заполненный экземпляр ``Settings``.

    Raises:
        ConfigError: Если даты начала или конца периода некорректны.
    """
    source = os.environ if env is None else env
    if _env_bool(source, "AUTO_PREVIOUS_MONTH", False):
        start_date, end_date, report_period_label = get_previous_month_range()
    else:
        start_date = source.get("START_DATE", "2026-12-01T00:00:00Z")
        end_date = source.get("END_DATE", "2026-12-31T23:59:59Z")
        report_period_label = source.get("REPORT_PERIOD_LABEL", "Декабрь 2026")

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
        report_title=source.get("REPORT_TITLE", "Бюллетень безопасности и релизов продуктов"),
        report_preset=source.get("REPORT_PRESET", "").strip(),
        github_token=source.get("GITHUB_TOKEN", ""),
        products_file=source.get("PRODUCTS_FILE", "products.d"),
        max_issues_per_tab=_env_int(source, "MAX_ISSUES_PER_TAB", 25),
        enable_auto_translate=_env_bool(source, "ENABLE_AUTO_TRANSLATE", True),
        translate_request_delay=_env_float(source, "TRANSLATE_REQUEST_DELAY", 0.3),
        output_dir=source.get("OUTPUT_DIR", "output"),
        max_workers=_env_int(source, "MAX_WORKERS", 8),
        translate_workers=_env_int(source, "TRANSLATE_WORKERS", 4),
        request_timeout=_env_int(source, "REQUEST_TIMEOUT", 15),
    )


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

    if errors:
        raise ConfigError("; ".join(errors))
