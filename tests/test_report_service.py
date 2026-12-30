from datetime import datetime, timezone

import pytest

import config
from opensearch_report.errors import GitHubApiError
from opensearch_report.models import (
    IssueItem,
    MajorReport,
    ProductReport,
    RawAdvisory,
    RawIssue,
    RawRelease,
    RawVulnerability,
    Release,
)
from opensearch_report.product_config import MajorLineConfig, ProductConfig
from opensearch_report.report_service import (
    ReportService,
    build_summary_items,
    build_support_matrix,
    detect_type_and_severity,
    extract_release_notes,
    finalize_items,
    format_major_labels,
    in_period,
    localize_report,
    parse_version,
    resolve_max_severity,
    sanitize_url,
)
from opensearch_report.translator import Translator

BASE_ENV = {
    "START_DATE": "2026-12-01T00:00:00Z",
    "END_DATE": "2026-12-31T23:59:59Z",
    "MAX_ISSUES_PER_TAB": "10",
    "PRODUCTS_FILE": "products.yaml",
}


def make_products() -> tuple[ProductConfig, ...]:
    opensearch = ProductConfig(
        key="opensearch",
        title="OpenSearch",
        sheet_prefix="OpenSearch",
        release_repos=("opensearch-project/OpenSearch",),
        tracking_repo="opensearch-project/OpenSearch",
        majors=(
            MajorLineConfig(
                major="2",
                initial_latest="2.19.9",
                used_versions=("2.15", "2.19"),
                support_note="Поддержка до 4.0.",
            ),
            MajorLineConfig(
                major="3",
                initial_latest="3.10.1",
                used_versions=("3.0", "3.3", "3.10"),
            ),
        ),
    )
    dashboards = ProductConfig(
        key="dashboards",
        title="OpenSearch Dashboards",
        sheet_prefix="Dashboards",
        release_repos=("opensearch-project/OpenSearch-Dashboards",),
        tracking_repo="opensearch-project/OpenSearch-Dashboards",
        majors=(
            MajorLineConfig(
                major="2",
                initial_latest="2.18.0",
                used_versions=("2.19",),
            ),
            MajorLineConfig(
                major="3",
                initial_latest="3.0.0",
                used_versions=("3.10",),
            ),
        ),
    )
    return (opensearch, dashboards)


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


def test_format_major_labels_sorts_numeric_and_other():
    assert format_major_labels({"3", "2", "Other"}) == "2, 3, Other"
    assert format_major_labels({"Other"}) == "Other"


def test_build_summary_items_deduplicates_joins_majors_and_limits():
    shared = make_item(id="#1", url="u1", date="2026-12-05")
    second = make_item(id="#2", url="u2", date="2026-12-06")
    other = make_item(id="#3", url="u3", date="2026-12-04")
    summary = build_summary_items(
        {"2": [shared, second], "3": [shared]},
        [other],
        limit=2,
    )
    assert [(entry.major, entry.item.id) for entry in summary] == [
        ("2", "#2"),
        ("2, 3", "#1"),
    ]
    assert build_summary_items({}, [other], limit=5)[0].major == "Other"


def test_build_support_matrix_handles_supported_eol_and_missing():
    matrix = build_support_matrix(["2.15", "2.19"], "2.19.9", "Поддержка до 4.0.")
    statuses = {row.version: row.status for row in matrix}
    assert statuses == {
        "2.15": "Не поддерживается",
        "2.19": "На поддержке",
    }
    assert "4.0" in matrix[1].note
    missing = build_support_matrix(["3.0"], "")
    assert missing[0].status == "Нет данных"
    assert "3.x" in missing[0].note


def test_localize_report_translates_final_texts_and_fills_release_fallback():
    major = MajorReport(
        major="3",
        latest_version="3.10.1",
        releases=[
            Release(repo="OpenSearch", version="3.10.1", date="2026-12-01", url="", notes=["Change"]),
            Release(repo="OpenSearch", version="3.10.0", date="2026-12-02", url="", notes=[]),
        ],
        open_items=[make_item(title="Bug title")],
    )
    product = ProductReport(
        key="opensearch",
        title="OpenSearch",
        sheet_prefix="OpenSearch",
        majors=[major],
        unassigned_open=[make_item(title="Other title", url="https://example.com/other")],
    )
    translator = FakeTranslator()
    localize_report([product], translator)
    assert major.releases[0].notes == ["RU:Change"]
    assert "Плановый выпуск" in major.releases[1].notes[0]
    assert major.open_items[0].title == "RU:Bug title"
    assert product.unassigned_open[0].title == "RU:Other title"


class FakeClient:
    def __init__(self):
        self.calls = []
        self.releases = {
            "opensearch-project/OpenSearch": [
                RawRelease("2.19.9", "2026-12-16T10:00:00Z", "https://example/release", "- fix bug"),
                RawRelease("3.10.1", "2026-12-17T10:00:00Z", "https://example/release3", "- fix 3"),
                RawRelease("2.20.0", "2027-01-02T10:00:00Z", "https://example/future", "- future"),
                RawRelease("2.19.8", "2026-11-01T10:00:00Z", "https://example/old", "- old"),
            ],
            "opensearch-project/OpenSearch-Dashboards": [
                RawRelease("2.19.9", "2026-12-16T10:00:00Z", "https://example/dash2", "- dash 2"),
                RawRelease("3.10.1", "2026-12-17T10:00:00Z", "https://example/dash3", "- dash 3"),
            ],
        }
        self.advisories = {
            "opensearch-project/OpenSearch": [
                RawAdvisory(
                    "2026-12-05T00:00:00Z",
                    "https://example/adv-closed-2",
                    "CVE-1",
                    "Summary one",
                    "high",
                    (RawVulnerability(">= 2.0.0, < 2.19.1", "2.19.1"),),
                ),
                RawAdvisory(
                    "2026-12-06T00:00:00Z",
                    "https://example/adv-open-2",
                    "CVE-2",
                    "Summary two",
                    "medium",
                    (RawVulnerability(">= 2.0.0, < 3.0.0", None),),
                ),
                RawAdvisory(
                    "2026-12-07T00:00:00Z",
                    "https://example/adv-closed-3",
                    "CVE-3",
                    "Summary three",
                    "low",
                    (RawVulnerability(">= 3.0.0, < 3.10.1", "3.10.1"),),
                ),
                RawAdvisory(
                    "2026-12-08T00:00:00Z",
                    "https://example/adv-other-closed",
                    "CVE-4",
                    "Summary four",
                    "high",
                    (RawVulnerability(">= 4.0.0", "4.0.1"),),
                ),
                RawAdvisory(
                    "2026-12-09T00:00:00Z",
                    "https://example/adv-other-open",
                    "CVE-5",
                    "Summary five",
                    "critical",
                    (RawVulnerability("see advisory", None),),
                ),
            ],
            "opensearch-project/OpenSearch-Dashboards": [],
        }
        self.issues = {
            ("opensearch-project/OpenSearch", "open"): [
                RawIssue(10, "https://example/issue10", "Issue 10", "2026-12-03T00:00:00Z", "", "3.3", ("bug",), False),
                RawIssue(11, "https://example/pr", "PR", "2026-12-03T00:00:00Z", "", "3.3", (), True),
                RawIssue(
                    12,
                    "https://example/issue12",
                    "Issue 12",
                    "2026-12-04T00:00:00Z",
                    "",
                    "",
                    ("backport/2.x", "backport/3.x"),
                    False,
                ),
                RawIssue(13, "https://example/issue13", "Issue 13", "2026-12-02T00:00:00Z", "", "4.0.0", ("bug",), False),
                RawIssue(14, "https://example/issue14", "Issue 14", "2026-12-01T00:00:00Z", "", "", ("bug",), False),
            ],
            ("opensearch-project/OpenSearch", "closed"): [
                RawIssue(
                    20,
                    "https://example/issue20",
                    "Issue 20",
                    "2026-11-01T00:00:00Z",
                    "2026-12-10T00:00:00Z",
                    "2.19.0",
                    ("bug",),
                    False,
                ),
                RawIssue(
                    21,
                    "https://example/issue21",
                    "Issue 21",
                    "2026-11-01T00:00:00Z",
                    "2026-11-20T00:00:00Z",
                    "2.19.0",
                    ("bug",),
                    False,
                ),
                RawIssue(
                    22,
                    "https://example/issue22",
                    "Issue 22",
                    "2026-11-01T00:00:00Z",
                    "2026-12-11T00:00:00Z",
                    "",
                    ("backport/3.x",),
                    False,
                ),
            ],
            ("opensearch-project/OpenSearch-Dashboards", "open"): [
                RawIssue(
                    30,
                    "https://example/dash30",
                    "Dash issue 30",
                    "2026-12-04T00:00:00Z",
                    "",
                    "3.0.0",
                    ("bug",),
                    False,
                ),
                RawIssue(
                    31,
                    "https://example/dash31",
                    "Dash issue 31",
                    "2026-12-05T00:00:00Z",
                    "",
                    "",
                    ("bug",),
                    False,
                ),
            ],
            ("opensearch-project/OpenSearch-Dashboards", "closed"): [],
        }

    def list_releases(self, repo, stop_before=None):
        self.calls.append(("releases", repo))
        return self.releases[repo]

    def list_security_advisories(self, repo):
        self.calls.append(("advisories", repo))
        return self.advisories[repo]

    def list_issues(self, repo, state, since):
        self.calls.append((f"issues-{state}", repo))
        return self.issues[(repo, state)]


def test_report_service_collects_products_majors_and_other():
    settings = config.load_settings(BASE_ENV)
    translator = FakeTranslator()
    data = ReportService(settings, make_products(), FakeClient(), translator).collect()

    assert [product.key for product in data.products] == ["opensearch", "dashboards"]
    opensearch, dashboards = data.products

    major2 = opensearch.majors[0]
    major3 = opensearch.majors[1]
    assert major2.latest_version == "2.19.9"
    assert major3.latest_version == "3.10.1"
    assert [release.version for release in major2.releases] == ["2.19.9"]
    assert [release.version for release in major3.releases] == ["3.10.1"]
    assert major2.releases[0].notes == ["RU:fix bug"]
    assert major2.releases[0].product_key == "opensearch"
    assert major2.releases[0].major == "2"

    assert [item.id for item in major2.open_items] == ["CVE-2", "#12"]
    assert [item.id for item in major2.closed_items] == ["#20", "CVE-1"]
    assert [item.id for item in major3.open_items] == ["#12", "#10"]
    assert [item.id for item in major3.closed_items] == ["#22", "CVE-3"]
    assert [item.id for item in opensearch.unassigned_open] == ["CVE-5", "#13", "#14"]
    assert [item.id for item in opensearch.unassigned_closed] == ["CVE-4"]

    open3 = {item.id: item for item in major3.open_items}
    assert open3["#10"].majors == ("3",)
    assert open3["#10"].title == "RU:Issue 10"
    assert major2.open_items[0].severity == "Medium"
    assert opensearch.unassigned_open[0].versions == "see advisory (патч ожидается)"

    assert [(entry.major, entry.item.id) for entry in opensearch.summary_open] == [
        ("Other", "CVE-5"),
        ("2", "CVE-2"),
        ("2, 3", "#12"),
        ("3", "#10"),
        ("Other", "#13"),
        ("Other", "#14"),
    ]
    assert [(entry.major, entry.item.id) for entry in opensearch.summary_closed] == [
        ("3", "#22"),
        ("2", "#20"),
        ("Other", "CVE-4"),
        ("3", "CVE-3"),
        ("2", "CVE-1"),
    ]
    assert opensearch.summary_open[0].item.title == "RU:Summary five"

    assert {row.version for row in major2.support_matrix} == {"2.15", "2.19"}
    assert major2.support_matrix[1].status == "На поддержке"
    assert "4.0" in major2.support_matrix[1].note
    assert major2.support_matrix[0].status == "Не поддерживается"

    dash_major2, dash_major3 = dashboards.majors
    assert dash_major2.latest_version == "2.19.9"
    assert dash_major3.latest_version == "3.10.1"
    assert [item.id for item in dash_major3.open_items] == ["#30"]
    assert [item.id for item in dashboards.unassigned_open] == ["#31"]
    assert dashboards.unassigned_closed == []
    assert [release.version for release in dashboards.releases] == ["2.19.9", "3.10.1"]
    assert [(entry.major, entry.item.id) for entry in dashboards.summary_open] == [
        ("Other", "#31"),
        ("3", "#30"),
    ]
    assert dashboards.summary_closed == []
    assert len(data.all_releases()) == 4


def test_summary_splits_mixed_advisory_status_by_major():
    repo = "owner/repo"
    products = (
        ProductConfig(
            key="custom",
            title="Custom",
            sheet_prefix="Custom",
            release_repos=(repo,),
            tracking_repo=repo,
            majors=(
                MajorLineConfig("2", "2.19.9", ("2.19",)),
                MajorLineConfig("3", "3.10.1", ("3.10",)),
            ),
        ),
    )

    class MixedClient(FakeClient):
        def __init__(self):
            super().__init__()
            self.releases[repo] = []
            self.advisories[repo] = [
                RawAdvisory(
                    "2026-12-05T00:00:00Z",
                    "https://example/mixed",
                    "CVE-9",
                    "Mixed advisory",
                    "high",
                    (
                        RawVulnerability(">= 2.0.0, < 2.19.1", "2.19.1"),
                        RawVulnerability(">= 3.0.0, < 3.10.1", None),
                    ),
                )
            ]
            self.issues[(repo, "open")] = []
            self.issues[(repo, "closed")] = []

    settings = config.load_settings(BASE_ENV)
    data = ReportService(settings, products, MixedClient(), FakeTranslator()).collect()
    product = data.products[0]
    assert [(entry.major, entry.item.id) for entry in product.summary_open] == [("3", "CVE-9")]
    assert [(entry.major, entry.item.id) for entry in product.summary_closed] == [("2", "CVE-9")]


def test_repository_data_provider_caches_shared_repositories():
    shared_repo = "owner/shared"
    products = (
        ProductConfig(
            key="first",
            title="First",
            sheet_prefix="First",
            release_repos=(shared_repo,),
            tracking_repo=shared_repo,
            majors=(MajorLineConfig("1", "1.0.0", ("1.0",)),),
        ),
        ProductConfig(
            key="second",
            title="Second",
            sheet_prefix="Second",
            release_repos=(shared_repo,),
            tracking_repo=shared_repo,
            majors=(MajorLineConfig("1", "1.0.0", ("1.0",)),),
        ),
    )

    class CountingClient(FakeClient):
        def __init__(self):
            super().__init__()
            self.releases[shared_repo] = []
            self.advisories[shared_repo] = []
            self.issues[(shared_repo, "open")] = []
            self.issues[(shared_repo, "closed")] = []

    client = CountingClient()
    settings = config.load_settings(BASE_ENV)
    data = ReportService(settings, products, client, FakeTranslator()).collect()
    assert [product.key for product in data.products] == ["first", "second"]
    assert client.calls.count(("releases", shared_repo)) == 1
    assert client.calls.count(("advisories", shared_repo)) == 1
    assert client.calls.count(("issues-open", shared_repo)) == 1
    assert client.calls.count(("issues-closed", shared_repo)) == 1


def test_report_service_handles_api_errors_gracefully():
    class FailingClient(FakeClient):
        def list_releases(self, repo, stop_before=None):
            raise GitHubApiError("boom")

        def list_security_advisories(self, repo):
            raise GitHubApiError("boom")

        def list_issues(self, repo, state, since):
            raise GitHubApiError("boom")

    settings = config.load_settings(BASE_ENV)
    data = ReportService(settings, make_products(), FailingClient(), FakeTranslator()).collect()
    assert data.all_releases() == []
    assert data.all_items() == []
    opensearch = data.products[0]
    assert opensearch.majors[0].latest_version == "2.19.9"
    assert opensearch.majors[1].latest_version == "3.10.1"
