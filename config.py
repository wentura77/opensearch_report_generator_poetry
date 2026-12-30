"""Загрузка и валидация конфигурации отчёта из переменных окружения (и .env).

Модуль не содержит бизнес-логики: только преобразование недоверенных строк
окружения в типизированный объект Settings и его проверку на границе запуска.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

from opensearch_report.errors import ConfigError

load_dotenv(Path(__file__).resolve().parent / ".env")

REPO_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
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
    """Проверенные настройки запуска отчёта."""

    start_date: str
    end_date: str
    start_dt: datetime
    end_dt: datetime
    report_period_label: str
    in_use_versions: tuple[str, ...]
    github_token: str
    release_repos: tuple[str, ...]
    dashboards_repos: tuple[str, ...]
    version_tracking_repo: str
    initial_branch_versions: dict[str, str]
    max_issues_per_tab: int
    enable_auto_translate: bool
    translate_request_delay: float
    output_dir: str
    max_workers: int
    translate_workers: int
    request_timeout: int


def _env_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    value = env.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_list(env: Mapping[str, str], name: str) -> tuple[str, ...]:
    value = env.get(name, "")
    return tuple(item.strip() for item in value.split(",") if item.strip())


def _env_int(env: Mapping[str, str], name: str, default: int) -> int:
    value = env.get(name)
    if value is None:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _env_float(env: Mapping[str, str], name: str, default: float) -> float:
    value = env.get(name)
    if value is None:
        return default
    try:
        return float(value.strip())
    except ValueError:
        return default


def _env_pairs(env: Mapping[str, str], name: str) -> dict[str, str]:
    """Разбирает пары 'ключ:значение,ключ:значение' (или через '=') в словарь."""
    value = env.get(name, "")
    result: dict[str, str] = {}
    for item in value.split(","):
        item = item.strip()
        if not item:
            continue
        key, sep, val = item.partition(":")
        if not sep:
            key, sep, val = item.partition("=")
        if sep and key.strip() and val.strip():
            result[key.strip()] = val.strip()
    return result


def _parse_iso_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_previous_month_range(now: datetime | None = None) -> tuple[str, str, str]:
    """Вычисляет границы предыдущего календарного месяца в UTC и русскую подпись периода."""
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
    """Создаёт Settings из переменных окружения (или переданного отображения)."""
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
        in_use_versions=_env_list(source, "IN_USE_VERSIONS")
        or ("2.15", "2.19", "3.0", "3.3", "3.10"),
        github_token=source.get("GITHUB_TOKEN", ""),
        release_repos=_env_list(source, "RELEASE_REPOS"),
        dashboards_repos=_env_list(source, "DASHBOARDS_REPOS"),
        version_tracking_repo=source.get("VERSION_TRACKING_REPO", ""),
        initial_branch_versions=_env_pairs(source, "INITIAL_BRANCH_VERSIONS")
        or {"2": "2.19.9", "3": "3.10.1"},
        max_issues_per_tab=_env_int(source, "MAX_ISSUES_PER_TAB", 25),
        enable_auto_translate=_env_bool(source, "ENABLE_AUTO_TRANSLATE", True),
        translate_request_delay=_env_float(source, "TRANSLATE_REQUEST_DELAY", 0.3),
        output_dir=source.get("OUTPUT_DIR", "output"),
        max_workers=_env_int(source, "MAX_WORKERS", 8),
        translate_workers=_env_int(source, "TRANSLATE_WORKERS", 4),
        request_timeout=_env_int(source, "REQUEST_TIMEOUT", 15),
    )


def validate_settings(settings: Settings) -> None:
    """Проверяет настройки и выбрасывает ConfigError со списком всех проблем."""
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

    if not settings.release_repos:
        errors.append("не задан RELEASE_REPOS")
    if not settings.dashboards_repos:
        errors.append("не задан DASHBOARDS_REPOS")
    if not settings.version_tracking_repo:
        errors.append("не задан VERSION_TRACKING_REPO")

    for repo in (*settings.release_repos, *settings.dashboards_repos, settings.version_tracking_repo):
        if repo and not REPO_NAME_PATTERN.match(repo):
            errors.append(f"некорректный формат репозитория: {repo} (ожидается owner/repo)")

    if (
        settings.version_tracking_repo
        and settings.release_repos
        and settings.version_tracking_repo not in settings.release_repos
    ):
        errors.append("VERSION_TRACKING_REPO должен входить в RELEASE_REPOS")

    missing_dashboards = [r for r in settings.dashboards_repos if r not in settings.release_repos]
    if missing_dashboards and settings.release_repos:
        errors.append(
            "DASHBOARDS_REPOS должен быть подмножеством RELEASE_REPOS: " + ", ".join(missing_dashboards)
        )

    if errors:
        raise ConfigError("; ".join(errors))
