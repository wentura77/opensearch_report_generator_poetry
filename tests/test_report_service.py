from datetime import datetime, timezone

import pytest

import config
from opensearch_report.errors import GitHubApiError
from opensearch_report.models import IssueItem, RawAdvisory, RawIssue, RawRelease
from opensearch_report.report_service import (
    ReportService,
    build_support_matrix,
    detect_type_and_severity,
    extract_release_notes,
    finalize_items,
    in_period,
    localize_report,
    parse_version,
    resolve_max_severity,
    sanitize_url,
)
from opensearch_report.translator import Translator

BASE_ENV = {
    "RELEASE_REPOS": "opensearch-project/OpenSearch,opensearch-project/OpenSearch-Dashboards",
    "DASHBOARDS_REPOS": "opensearch-project/OpenSearch-Dashboards",
    "VERSION_TRACKING_REPO": "opensearch-project/OpenSearch",
}


class FakeTranslator(Translator):
    def __init__(self, mapping=None):
        super().__init__(enabled=True, request_delay=0, workers=1)
        self.calls = []
        self.mapping = mapping or {}

    def translate_many(self, texts):
        self.calls.extend(texts)
        return {text: f"RU:{text}" for text in texts if text}


def make_item(**overrides):
    data = {
        "id": "#1",
        "component": "OpenSearch",
        "type": "Bug",
        "severity": "Medium",
        "date": "2026-12-01",
        "versions": "3.0",
        "title": "Bug title",
        "url": "https://example.com/1",
    }
    data.update(overrides)
    return IssueItem(**data)


def test_parse_version_compares_numerically():
    assert parse_version("3.10.1") > parse_version("3.9.9")
    assert parse_version("3.10") == (3, 10)
    assert parse_version("3.x") == (3, 0)


def test_detect_type_and_severity_by_labels():
    assert detect_type_and_severity(["security", "P0"]) == ("Security / CVE", "Critical")
    assert detect_type_and_severity(["enhancement"]) == ("Enhancement", "Medium")
    assert detect_type_and_severity(["priority:p3"]) == ("Bug", "Low")


def test_in_period_handles_boundaries():
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)
    assert in_period("2026-12-01T00:00:00Z", start, end) is True
    assert in_period("2026-12-31T23:59:59.500Z", start, end) is True
    assert in_period("2027-01-01T00:00:00Z", start, end) is False
    assert in_period("2026-11-30T23:59:59Z", start, end) is False
    assert in_period("", start, end) is False
    assert in_period("not-a-date", start, end) is False


def test_sanitize_url_allows_only_http():
    assert sanitize_url("https://github.com/a/b") == "https://github.com/a/b"
    assert sanitize_url("javascript:alert(1)") == ""
    assert sanitize_url("") == ""


def test_extract_release_notes_limits_bullets():
    body = "- one\n* two\ntext\n- three\n- four\n- five\n- six\n- seven"
    assert extract_release_notes(body) == ["one", "two", "three", "four", "five", "six"]


def test_finalize_items_deduplicates_sorts_and_limits():
    items = [
        make_item(url="u1", date="2026-12-01"),
        make_item(url="u2", date="2026-12-03"),
        make_item(url="u3", date="2026-12-02"),
        make_item(url="u1", date="2026-12-04"),
    ]
    assert [item.url for item in finalize_items(items, 2)] == ["u2", "u3"]


@pytest.mark.parametrize(
    ("severities", "expected"),
    [
        ([], ("НЕТ ДАННЫХ", "badge-eol")),
        (["Low"], ("LOW / НИЗКИЙ", "badge-low")),
        (["Low", "Medium"], ("MEDIUM / СРЕДНИЙ", "badge-medium")),
        (["High", "Critical"], ("CRITICAL / КРИТИЧЕСКИЙ", "badge-high")),
    ],
)
def test_resolve_max_severity(severities, expected):
    items = [make_item(severity=severity) for severity in severities]
    assert resolve_max_severity(items) == expected


def test_build_support_matrix_handles_supported_eol_and_missing():
    matrix = build_support_matrix(["2.15", "2.19", "3.0"], {"2": "2.19.9", "3": ""})
    statuses = {row.version: row.status for row in matrix}
    assert statuses == {
        "2.15": "Не поддерживается",
        "2.19": "На поддержке",
        "3.0": "Нет данных",
    }
    assert "3.x" in matrix[2].note


def test_localize_report_translates_final_texts_and_fills_release_fallback():
    from opensearch_report.models import Release

    releases = [
        Release(repo="OpenSearch", version="1.0", date="2026-12-01", url="", notes=["Change"]),
        Release(repo="OpenSearch", version="1.1", date="2026-12-02", url="", notes=[]),
    ]
    items = [make_item(title="Bug title")]
    translator = FakeTranslator()
    localize_report(releases, [items], translator)
    assert releases[0].notes == ["RU:Change"]
    assert "Плановый выпуск" in releases[1].notes[0]
    assert items[0].title == "RU:Bug title"
    assert translator.calls == ["Change", "Bug title"]


class FakeClient:
    def __init__(self):
        self.releases = {
            "opensearch-project/OpenSearch": [
                RawRelease("2.19.9", "2026-12-16T10:00:00Z", "https://example/release", "- fix bug"),
                RawRelease("2.19.8", "2026-11-01T10:00:00Z", "https://example/old", "- old"),
            ],
            "opensearch-project/OpenSearch-Dashboards": [],
        }
        self.advisories = {
            "opensearch-project/OpenSearch": [
                RawAdvisory(
                    "2026-12-05T00:00:00Z",
                    "https://example/adv-closed",
                    "CVE-1",
                    "Summary one",
                    "high",
                    ">=2.0.0",
                    "2.19.1",
                ),
                RawAdvisory(
                    "2026-12-06T00:00:00Z",
                    "https://example/adv-open",
                    "CVE-2",
                    "Summary two",
                    "medium",
                    ">=2.0.0",
                    None,
                ),
            ],
            "opensearch-project/OpenSearch-Dashboards": [],
        }
        self.issues = {
            ("opensearch-project/OpenSearch", "open"): [
                RawIssue(10, "https://example/issue10", "Open issue", "2026-12-03T00:00:00Z", "", "3.3", ("bug",), False),
                RawIssue(11, "https://example/pr", "PR", "2026-12-03T00:00:00Z", "", "3.3", (), True),
            ],
            ("opensearch-project/OpenSearch", "closed"): [],
            ("opensearch-project/OpenSearch-Dashboards", "open"): [
                RawIssue(
                    20,
                    "https://example/dash20",
                    "Dash issue",
                    "2026-12-04T00:00:00Z",
                    "",
                    "",
                    ("bug",),
                    False,
                )
            ],
            ("opensearch-project/OpenSearch-Dashboards", "closed"): [],
        }

    def list_releases(self, repo, stop_before=None):
        return self.releases[repo]

    def list_security_advisories(self, repo):
        return self.advisories[repo]

    def list_issues(self, repo, state, since):
        return self.issues[(repo, state)]


def test_report_service_collects_and_splits_dashboard_groups():
    settings = config.load_settings({**BASE_ENV, "MAX_ISSUES_PER_TAB": "10"})
    translator = FakeTranslator()
    data = ReportService(settings, FakeClient(), translator).collect()

    assert [release.version for release in data.releases] == ["2.19.9"]
    assert data.releases[0].notes == ["RU:fix bug"]
    assert [item.id for item in data.os_open] == ["CVE-2", "#10"]
    assert [item.id for item in data.os_closed] == ["CVE-1"]
    assert [item.id for item in data.dash_open] == ["#20"]
    assert data.latest_by_branch == {"2": "2.19.9", "3": "3.10.1"}
    assert data.os_open[0].title == "RU:Summary two"
    assert {row.version for row in data.support_matrix} == {"2.15", "2.19", "3.0", "3.3", "3.10"}


def test_report_service_handles_api_errors_gracefully():
    class FailingClient(FakeClient):
        def list_releases(self, repo, stop_before=None):
            raise GitHubApiError("boom")

        def list_security_advisories(self, repo):
            raise GitHubApiError("boom")

        def list_issues(self, repo, state, since):
            raise GitHubApiError("boom")

    settings = config.load_settings(BASE_ENV)
    data = ReportService(settings, FailingClient(), FakeTranslator()).collect()
    assert data.releases == []
    assert data.os_open == [] and data.os_closed == []
    assert data.dash_open == [] and data.dash_closed == []
