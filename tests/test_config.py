import importlib

import config


def test_env_bool_parses_truthy_and_falsy(monkeypatch):
    monkeypatch.setenv("TEST_BOOL", "yes")
    assert config._env_bool("TEST_BOOL", False) is True
    monkeypatch.setenv("TEST_BOOL", "off")
    assert config._env_bool("TEST_BOOL", True) is False
    monkeypatch.delenv("TEST_BOOL", raising=False)
    assert config._env_bool("TEST_BOOL", True) is True


def test_env_list_strips_and_skips_empty(monkeypatch):
    monkeypatch.setenv("TEST_LIST", "a, b ,,c")
    assert config._env_list("TEST_LIST") == ["a", "b", "c"]


def test_env_int_and_float_fall_back_on_invalid(monkeypatch):
    monkeypatch.setenv("TEST_INT", "42")
    monkeypatch.setenv("TEST_FLOAT", "0.5")
    assert config._env_int("TEST_INT", 1) == 42
    assert config._env_float("TEST_FLOAT", 1.0) == 0.5
    monkeypatch.setenv("TEST_INT", "not-a-number")
    monkeypatch.setenv("TEST_FLOAT", "not-a-number")
    assert config._env_int("TEST_INT", 1) == 1
    assert config._env_float("TEST_FLOAT", 1.0) == 1.0


def test_env_pairs_supports_colon_and_equals(monkeypatch):
    monkeypatch.setenv("TEST_PAIRS", "2:2.19.9, 3=3.10.1")
    assert config._env_pairs("TEST_PAIRS") == {"2": "2.19.9", "3": "3.10.1"}


def test_parse_iso_utc_handles_naive_and_zulu():
    zulu = config._parse_iso_utc("2026-12-01T00:00:00Z")
    naive = config._parse_iso_utc("2026-12-01T00:00:00")
    assert zulu == naive
    assert zulu.tzinfo is not None


def test_get_previous_month_range_uses_previous_calendar_month(monkeypatch):
    class FixedDatetime(config.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 15, 12, 0, 0, tzinfo=tz)

    monkeypatch.setattr(importlib.import_module("config"), "datetime", FixedDatetime)
    start, end, label = config.get_previous_month_range()
    assert start == "2025-12-01T00:00:00Z"
    assert end == "2025-12-31T23:59:59Z"
    assert label == "Декабрь 2025"
