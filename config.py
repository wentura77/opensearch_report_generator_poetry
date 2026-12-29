import os
from datetime import datetime, timezone, timedelta
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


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

IN_USE_VERSIONS = ["2.15", "2.19", "3.0", "3.3", "3.10"]
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")

CORE_AND_PLUGIN_REPOS = [
    "opensearch-project/OpenSearch",
    "opensearch-project/security",
    "opensearch-project/alerting",
    "opensearch-project/ml-commons",
]

DASHBOARDS_REPO = "opensearch-project/OpenSearch-Dashboards"
MAX_ISSUES_PER_TAB = 25
ENABLE_AUTO_TRANSLATE = _env_bool("ENABLE_AUTO_TRANSLATE", True)
OUTPUT_DIR = os.getenv("OUTPUT_DIR", "output")
