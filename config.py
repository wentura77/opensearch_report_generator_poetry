import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_list(name: str) -> list[str]:
    value = os.getenv(name, "")
    return [item.strip() for item in value.split(",") if item.strip()]


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return float(value.strip())
    except ValueError:
        return default


def _env_pairs(name: str) -> dict[str, str]:
    """Разбирает пары 'ключ:значение,ключ:значение' (или через '=') из переменной окружения."""
    value = os.getenv(name, "")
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


def get_previous_month_range():
    """Автоматически вычисляет границы предыдущего календарного месяца в UTC."""
    now = datetime.now(timezone.utc)
    first_day_curr = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last_day_prev = first_day_curr - timedelta(seconds=1)
    first_day_prev = last_day_prev.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    months_ru = [
        "", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
        "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"
    ]
    label = f"{months_ru[first_day_prev.month]} {first_day_prev.year}"
    return (
        first_day_prev.strftime("%Y-%m-%dT%H:%M:%SZ"),
        last_day_prev.strftime("%Y-%m-%dT%H:%M:%SZ"),
        label,
    )


AUTO_PREVIOUS_MONTH = _env_bool("AUTO_PREVIOUS_MONTH", False)

if AUTO_PREVIOUS_MONTH:
    START_DATE, END_DATE, REPORT_PERIOD_LABEL = get_previous_month_range()
else:
    START_DATE = os.getenv("START_DATE", "2026-12-01T00:00:00Z")
    END_DATE = os.getenv("END_DATE", "2026-12-31T23:59:59Z")
    REPORT_PERIOD_LABEL = os.getenv("REPORT_PERIOD_LABEL", "Декабрь 2026")

START_DT = _parse_iso_utc(START_DATE)
END_DT = _parse_iso_utc(END_DATE)
if END_DT.microsecond == 0:
    END_DT = END_DT.replace(microsecond=999999)

IN_USE_VERSIONS = ["2.15", "2.19", "3.0", "3.3", "3.10"]
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")

# Репозитории, по которым отслеживаются релизы и собираются issues (список в .env)
RELEASE_REPOS = _env_list("RELEASE_REPOS")
DASHBOARDS_REPOS = _env_list("DASHBOARDS_REPOS")
VERSION_TRACKING_REPO = os.getenv("VERSION_TRACKING_REPO", "")

# Начальные значения последних версий веток, обновляются по релизам VERSION_TRACKING_REPO
INITIAL_BRANCH_VERSIONS = _env_pairs("INITIAL_BRANCH_VERSIONS") or {"2": "2.19.9", "3": "3.10.1"}

MAX_ISSUES_PER_TAB = _env_int("MAX_ISSUES_PER_TAB", 25)
ENABLE_AUTO_TRANSLATE = _env_bool("ENABLE_AUTO_TRANSLATE", True)
# Минимальная пауза между запросами к Google Translate (лимит — 5 запросов/сек)
TRANSLATE_REQUEST_DELAY = _env_float("TRANSLATE_REQUEST_DELAY", 0.3)
OUTPUT_DIR = os.getenv("OUTPUT_DIR", "output")
