from datetime import datetime, timezone

import pytest

import config
from opensearch_report.errors import ConfigError

BASE_ENV = {
    "RELEASE_REPOS": "opensearch-project/OpenSearch,opensearch-project/OpenSearch-Dashboards",
    "DASHBOARDS_REPOS": "opensearch-project/OpenSearch-Dashboards",
    "VERSION_TRACKING_REPO": "opensearch-project/OpenSearch",
}


def test_env_helpers_parse_values():
    env = {
        "BOOL_TRUE": "yes",
        "BOOL_FALSE": "off",
        "LIST": "a, b ,,c",
        "INT": "42",
        "FLOAT": "0.5",
        "PAIRS": "2:2.19.9, 3=3.10.1",
    }
    assert config._env_bool(env, "BOOL_TRUE", False) is True
    assert config._env_bool(env, "BOOL_FALSE", True) is False
    assert config._env_bool({}, "MISSING", True) is True
    assert config._env_list(env, "LIST") == ("a", "b", "c")
    assert config._env_int(env, "INT", 1) == 42
    assert config._env_float(env, "FLOAT", 1.0) == 0.5
    assert config._env_int({"INT": "bad"}, "INT", 1) == 1
    assert config._env_float({"FLOAT": "bad"}, "FLOAT", 1.0) == 1.0
    assert config._env_pairs(env, "PAIRS") == {"2": "2.19.9", "3": "3.10.1"}


def test_parse_iso_utc_handles_naive_and_zulu():
    zulu = config._parse_iso_utc("2026-12-01T00:00:00Z")
    naive = config._parse_iso_utc("2026-12-01T00:00:00")
    assert zulu == naive
    assert zulu.tzinfo is not None


def test_get_previous_month_range_uses_previous_calendar_month():
    now = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
    start, end, label = config.get_previous_month_range(now)
    assert start == "2025-12-01T00:00:00Z"
    assert end == "2025-12-31T23:59:59Z"
    assert label == "Декабрь 2025"


def test_load_settings_parses_env_and_defaults():
    settings = config.load_settings(BASE_ENV)
    assert settings.start_dt == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert settings.end_dt.microsecond == 999999
    assert settings.release_repos == (
        "opensearch-project/OpenSearch",
        "opensearch-project/OpenSearch-Dashboards",
    )
    assert settings.initial_branch_versions == {"2": "2.19.9", "3": "3.10.1"}
    assert settings.in_use_versions == ("2.15", "2.19", "3.0", "3.3", "3.10")
    assert settings.max_issues_per_tab == 25
    assert settings.enable_auto_translate is True


def test_load_settings_reads_in_use_versions_from_env():
    settings = config.load_settings({**BASE_ENV, "IN_USE_VERSIONS": "2.19, 3.0"})
    assert settings.in_use_versions == ("2.19", "3.0")


def test_load_settings_rejects_bad_dates():
    with pytest.raises(ConfigError):
        config.load_settings({**BASE_ENV, "START_DATE": "not-a-date"})


def test_validate_settings_reports_all_errors():
    settings = config.load_settings({"START_DATE": "2026-12-31T00:00:00Z", "END_DATE": "2026-12-01T00:00:00Z"})
    with pytest.raises(ConfigError) as exc_info:
        config.validate_settings(settings)
    message = str(exc_info.value)
    assert "START_DATE" in message
    assert "RELEASE_REPOS" in message
    assert "DASHBOARDS_REPOS" in message
    assert "VERSION_TRACKING_REPO" in message


def test_validate_settings_checks_repo_relations():
    env = {
        **BASE_ENV,
        "RELEASE_REPOS": "bad repo,opensearch-project/OpenSearch",
        "DASHBOARDS_REPOS": "other/repo",
        "VERSION_TRACKING_REPO": "missing/repo",
    }
    with pytest.raises(ConfigError) as exc_info:
        config.validate_settings(config.load_settings(env))
    message = str(exc_info.value)
    assert "некорректный формат репозитория" in message
    assert "подмножеством" in message
    assert "VERSION_TRACKING_REPO" in message
