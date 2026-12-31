from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timezone

import pytest

import config
from report_generator.errors import GitHubApiError
from report_generator.models import (
    IssueItem,
    LineReport,
    ProductReport,
    RawAdvisory,
    RawIssue,
    RawRelease,
    RawVulnerability,
    Release,
)
from report_generator.product_config import ProductConfig, VersionLineConfig
from report_generator.report_service import (
    ReportService,
    build_summary_items,
    build_support_matrix,
    detect_type_and_severity,
    extract_release_notes,
    finalize_items,
    format_line_labels,
    in_period,
    localize_report,
    normalize_version,
    parse_version,
    resolve_max_severity,
    sanitize_url,
)
from report_generator.translator import Translator


def load_test_settings() -> config.Settings:
    """Создаёт настройки сервиса отчёта с лимитом сводной таблицы 10.

    Returns:
        Настройки из YAML с переопределённым лимитом записей.
    """
    return replace(config.load_settings({}), max_issues_per_tab=10)


def make_products() -> tuple[ProductConfig, ...]:
    opensearch = ProductConfig(
        key="opensearch",
        title="OpenSearch",
        sheet_prefix="OpenSearch",
        release_repos=("opensearch-project/OpenSearch",),
        tracking_repo="opensearch-project/OpenSearch",
        lines=(
            VersionLineConfig(
                line="2",
                initial_latest="2.19.9",
                used_versions=("2.15", "2.19"),
                support_note="Поддержка до 4.0.",
            ),
            VersionLineConfig(
                line="3",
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
        lines=(
            VersionLineConfig(
                line="2",
                initial_latest="2.18.0",
                used_versions=("2.19",),
            ),
            VersionLineConfig(
                line="3",
                initial_latest="3.0.0",
                used_versions=("3.10",),
            ),
        ),
    )
    return (opensearch, dashboards)


class FakeTranslator(Translator):
    """Переводчик-заглушка, добавляющий префикс ``RU:`` к каждому тексту."""

    def __init__(self, mapping: dict[str, str] | None = None) -> None:
        """Инициализирует переводчик-заглушку.

        Args:
            mapping: Необязательное подготовленное отображение переводов.
        """
        super().__init__(enabled=True, request_delay=0, workers=1)
        self.calls: list[str] = []
        self.mapping = mapping or {}

    def translate_many(self, texts: Sequence[str]) -> dict[str, str]:
        """Переводит тексты добавлением префикса и запоминает вызовы.

        Args:
            texts: Последовательность исходных текстов.

        Returns:
            Словарь переводов непустых текстов.
        """
        self.calls.extend(texts)
        return {text: f"RU:{text}" for text in texts if text}


def make_item(
    *,
    id: str = "#1",
    component: str = "OpenSearch",
    type: str = "Bug",
    severity: str = "Medium",
    date: str = "2026-12-01",
    versions: str = "3.0",
    title: str = "Bug title",
    url: str = "https://example.com/1",
) -> IssueItem:
    """Создаёт запись IssueItem со значениями по умолчанию для тестов.

    Args:
        id: Идентификатор issue или CVE.
        component: Компонент продукта.
        type: Тип записи.
        severity: Критичность.
        date: Дата записи.
        versions: Затронутые или целевые версии.
        title: Описание записи.
        url: Ссылка на источник.

    Returns:
        Заполненная запись IssueItem.
    """
    return IssueItem(
        id=id,
        component=component,
        type=type,
        severity=severity,
        date=date,
        versions=versions,
        title=title,
        url=url,
    )


def test_parse_version_compares_numerically() -> None:
    assert parse_version("3.10.1") > parse_version("3.9.9")
    assert parse_version("3.10") == (3, 10)
    assert parse_version("3.x") == (3, 0)


def test_normalize_version_strips_v_prefix() -> None:
    assert normalize_version("v3.5.37") == "3.5.37"
    assert normalize_version("V3.6.18") == "3.6.18"
    assert normalize_version("3.6.18") == "3.6.18"


def test_detect_type_and_severity_by_labels() -> None:
    assert detect_type_and_severity(["security", "P0"]) == ("Security / CVE", "Critical")
    assert detect_type_and_severity(["enhancement"]) == ("Enhancement", "Medium")
    assert detect_type_and_severity(["priority:p3"]) == ("Bug", "Low")


def test_in_period_handles_boundaries() -> None:
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)
    assert in_period("2026-12-01T00:00:00Z", start, end) is True
    assert in_period("2026-12-31T23:59:59.500Z", start, end) is True
    assert in_period("2027-01-01T00:00:00Z", start, end) is False
    assert in_period("2026-11-30T23:59:59Z", start, end) is False
    assert in_period("", start, end) is False
    assert in_period("not-a-date", start, end) is False


def test_sanitize_url_allows_only_http() -> None:
    assert sanitize_url("https://github.com/a/b") == "https://github.com/a/b"
    assert sanitize_url("javascript:alert(1)") == ""
    assert sanitize_url("") == ""


def test_extract_release_notes_limits_bullets() -> None:
    body = "- one\n* two\ntext\n- three\n- four\n- five\n- six\n- seven"
    assert extract_release_notes(body) == ["one", "two", "three", "four", "five", "six"]


def test_finalize_items_deduplicates_sorts_and_limits() -> None:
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
def test_resolve_max_severity(
    severities: list[str],
    expected: tuple[str, str],
) -> None:
    items = [make_item(severity=severity) for severity in severities]
    assert resolve_max_severity(items) == expected


def test_format_line_labels_sorts_numeric_and_other() -> None:
    assert format_line_labels({"3", "2", "Other"}) == "2, 3, Other"
    assert format_line_labels({"Other"}) == "Other"


def test_build_summary_items_deduplicates_joins_lines_and_limits() -> None:
    shared = make_item(id="#1", url="u1", date="2026-12-05")
    second = make_item(id="#2", url="u2", date="2026-12-06")
    other = make_item(id="#3", url="u3", date="2026-12-04")
    summary = build_summary_items(
        {"2": [shared, second], "3": [shared]},
        [other],
        limit=2,
    )
    assert [(entry.line, entry.item.id) for entry in summary] == [
        ("2", "#2"),
        ("2, 3", "#1"),
    ]
    assert build_summary_items({}, [other], limit=5)[0].line == "Other"


def test_build_support_matrix_handles_supported_eol_and_missing() -> None:
    matrix = build_support_matrix(["2.15", "2.19"], "2.19.9", "Поддержка до 4.0.")
    statuses = {row.version: row.status for row in matrix}
    assert statuses == {
        "2.15": "Не поддерживается",
        "2.19": "На поддержке",
    }
    assert "4.0" in matrix[1].note
    with_date = build_support_matrix(
        ["3.10"],
        "3.10.1",
        latest_release_date="2026-12-17",
    )
    assert "3.10.1 (2026-12-17)" in with_date[0].note
    missing = build_support_matrix(["3.0"], "")
    assert missing[0].status == "Нет данных"
    assert "3.x" in missing[0].note


def test_localize_report_translates_final_texts_and_fills_release_fallback() -> None:
    major = LineReport(
        line="3",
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
        lines=[major],
        unassigned_open=[make_item(title="Other title", url="https://example.com/other")],
    )
    translator = FakeTranslator()
    localize_report([product], translator)
    assert major.releases[0].notes == ["RU:Change"]
    assert "Плановый выпуск" in major.releases[1].notes[0]
    assert major.open_items[0].title == "RU:Bug title"
    assert product.unassigned_open[0].title == "RU:Other title"


class FakeClient:
    """Клиент GitHub-заглушка с заранее подготовленными данными."""

    def __init__(self) -> None:
        """Инициализирует заглушку с данными по продуктам OpenSearch."""
        self.calls: list[tuple[str, str]] = []
        self.releases: dict[str, list[RawRelease]] = {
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
        self.advisories: dict[str, list[RawAdvisory]] = {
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
        self.issues: dict[tuple[str, str], list[RawIssue]] = {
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

    def list_releases(
        self,
        repo: str,
        stop_before: datetime | None = None,
    ) -> list[RawRelease]:
        """Возвращает заранее подготовленные релизы репозитория.

        Args:
            repo: Репозиторий в формате ``owner/repo``.
            stop_before: Неиспользуемая дата среза пагинации.

        Returns:
            Список релизов репозитория.
        """
        self.calls.append(("releases", repo))
        return self.releases[repo]

    def list_security_advisories(self, repo: str) -> list[RawAdvisory]:
        """Возвращает заранее подготовленные advisories репозитория.

        Args:
            repo: Репозиторий в формате ``owner/repo``.

        Returns:
            Список advisories репозитория.
        """
        self.calls.append(("advisories", repo))
        return self.advisories[repo]

    def list_issues(self, repo: str, state: str, since: str) -> list[RawIssue]:
        """Возвращает заранее подготовленные issues репозитория.

        Args:
            repo: Репозиторий в формате ``owner/repo``.
            state: Состояние issues.
            since: Неиспользуемая дата фильтра.

        Returns:
            Список issues репозитория.
        """
        self.calls.append((f"issues-{state}", repo))
        return self.issues[(repo, state)]


def test_report_service_collects_products_lines_and_other() -> None:
    settings = load_test_settings()
    translator = FakeTranslator()
    data = ReportService(settings, make_products(), FakeClient(), translator).collect()

    assert [product.key for product in data.products] == ["opensearch", "dashboards"]
    opensearch, dashboards = data.products

    major2 = opensearch.lines[0]
    major3 = opensearch.lines[1]
    assert major2.latest_version == "2.19.9"
    assert major3.latest_version == "3.10.1"
    assert major2.latest_release_date == "2026-12-16"
    assert major3.latest_release_date == "2026-12-17"
    assert major2.latest_version_label == "2.19.9 (2026-12-16)"
    assert [release.version for release in major2.releases] == ["2.19.9"]
    assert [release.version for release in major3.releases] == ["3.10.1"]
    assert major2.releases[0].notes == ["RU:fix bug"]
    assert major2.releases[0].product_key == "opensearch"
    assert major2.releases[0].line == "2"

    assert [item.id for item in major2.open_items] == ["CVE-2", "#12"]
    assert [item.id for item in major2.closed_items] == ["#20", "CVE-1"]
    assert [item.id for item in major3.open_items] == ["#12", "#10"]
    assert [item.id for item in major3.closed_items] == ["#22", "CVE-3"]
    assert [item.id for item in opensearch.unassigned_open] == ["CVE-5", "#13", "#14"]
    assert [item.id for item in opensearch.unassigned_closed] == ["CVE-4"]

    open3 = {item.id: item for item in major3.open_items}
    assert open3["#10"].lines == ("3",)
    assert open3["#10"].title == "RU:Issue 10"
    assert major2.open_items[0].severity == "Medium"
    assert opensearch.unassigned_open[0].versions == "see advisory (патч ожидается)"

    assert [(entry.line, entry.item.id) for entry in opensearch.summary_open] == [
        ("Other", "CVE-5"),
        ("2", "CVE-2"),
        ("2, 3", "#12"),
        ("3", "#10"),
        ("Other", "#13"),
        ("Other", "#14"),
    ]
    assert [(entry.line, entry.item.id) for entry in opensearch.summary_closed] == [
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

    dash_major2, dash_major3 = dashboards.lines
    assert dash_major2.latest_version == "2.19.9"
    assert dash_major3.latest_version == "3.10.1"
    assert dash_major2.latest_release_date == "2026-12-16"
    assert dash_major3.latest_release_date == "2026-12-17"
    assert [item.id for item in dash_major3.open_items] == ["#30"]
    assert [item.id for item in dashboards.unassigned_open] == ["#31"]
    assert dashboards.unassigned_closed == []
    assert [release.version for release in dashboards.releases] == ["2.19.9", "3.10.1"]
    assert [(entry.line, entry.item.id) for entry in dashboards.summary_open] == [
        ("Other", "#31"),
        ("3", "#30"),
    ]
    assert dashboards.summary_closed == []
    assert len(data.all_releases()) == 4


def test_summary_splits_mixed_advisory_status_by_line() -> None:
    repo = "owner/repo"
    products = (
        ProductConfig(
            key="custom",
            title="Custom",
            sheet_prefix="Custom",
            release_repos=(repo,),
            tracking_repo=repo,
            lines=(
                VersionLineConfig("2", "2.19.9", ("2.19",)),
                VersionLineConfig("3", "3.10.1", ("3.10",)),
            ),
        ),
    )

    class MixedClient(FakeClient):
        """Клиент с advisory, различающимся по статусу между линиями."""

        def __init__(self) -> None:
            """Инициализирует клиент с одним mixed-status advisory."""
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

    settings = load_test_settings()
    data = ReportService(settings, products, MixedClient(), FakeTranslator()).collect()
    product = data.products[0]
    assert [(entry.line, entry.item.id) for entry in product.summary_open] == [("3", "CVE-9")]
    assert [(entry.line, entry.item.id) for entry in product.summary_closed] == [("2", "CVE-9")]


def test_repository_data_provider_caches_shared_repositories() -> None:
    shared_repo = "owner/shared"
    products = (
        ProductConfig(
            key="first",
            title="First",
            sheet_prefix="First",
            release_repos=(shared_repo,),
            tracking_repo=shared_repo,
            lines=(VersionLineConfig("1", "1.0.0", ("1.0",)),),
        ),
        ProductConfig(
            key="second",
            title="Second",
            sheet_prefix="Second",
            release_repos=(shared_repo,),
            tracking_repo=shared_repo,
            lines=(VersionLineConfig("1", "1.0.0", ("1.0",)),),
        ),
    )

    class CountingClient(FakeClient):
        """Клиент для проверки однократной загрузки общего репозитория."""

        def __init__(self) -> None:
            """Инициализирует клиент с пустыми данными общего репозитория."""
            super().__init__()
            self.releases[shared_repo] = []
            self.advisories[shared_repo] = []
            self.issues[(shared_repo, "open")] = []
            self.issues[(shared_repo, "closed")] = []

    client = CountingClient()
    settings = load_test_settings()
    data = ReportService(settings, products, client, FakeTranslator()).collect()
    assert [product.key for product in data.products] == ["first", "second"]
    assert client.calls.count(("releases", shared_repo)) == 1
    assert client.calls.count(("advisories", shared_repo)) == 1
    assert client.calls.count(("issues-open", shared_repo)) == 1
    assert client.calls.count(("issues-closed", shared_repo)) == 1


def test_report_service_handles_api_errors_gracefully() -> None:
    class FailingClient(FakeClient):
        """Клиент, имитирующий ошибки GitHub API во всех методах."""

        def list_releases(
            self,
            repo: str,
            stop_before: datetime | None = None,
        ) -> list[RawRelease]:
            """Имитирует ошибку загрузки релизов.

            Args:
                repo: Репозиторий в формате ``owner/repo``.
                stop_before: Неиспользуемая дата среза пагинации.

            Raises:
                GitHubApiError: Всегда выбрасывается для проверки fallback.
            """
            raise GitHubApiError("boom")

        def list_security_advisories(self, repo: str) -> list[RawAdvisory]:
            """Имитирует ошибку загрузки advisories.

            Args:
                repo: Репозиторий в формате ``owner/repo``.

            Raises:
                GitHubApiError: Всегда выбрасывается для проверки fallback.
            """
            raise GitHubApiError("boom")

        def list_issues(self, repo: str, state: str, since: str) -> list[RawIssue]:
            """Имитирует ошибку загрузки issues.

            Args:
                repo: Репозиторий в формате ``owner/repo``.
                state: Состояние issues.
                since: Неиспользуемая дата фильтра.

            Raises:
                GitHubApiError: Всегда выбрасывается для проверки fallback.
            """
            raise GitHubApiError("boom")

    settings = load_test_settings()
    data = ReportService(settings, make_products(), FailingClient(), FakeTranslator()).collect()
    assert data.all_releases() == []
    assert data.all_items() == []
    opensearch = data.products[0]
    assert opensearch.lines[0].latest_version == "2.19.9"
    assert opensearch.lines[1].latest_version == "3.10.1"
    assert opensearch.lines[0].latest_release_date == ""
    assert opensearch.lines[0].latest_version_label == "2.19.9"


def test_report_service_splits_minor_lines_for_etcd() -> None:
    repo = "etcd-io/etcd"
    products = (
        ProductConfig(
            key="etcd",
            title="ETCD",
            sheet_prefix="ETCD",
            release_repos=(repo,),
            tracking_repo=repo,
            lines=(
                VersionLineConfig("3.5", "3.5.1", ("3.5",)),
                VersionLineConfig("3.6", "3.6.1", ("3.6",)),
            ),
        ),
    )

    class EtcdClient(FakeClient):
        """Клиент с данными ETCD для проверки минорных линий."""

        def __init__(self) -> None:
            """Инициализирует данные релизов, advisories и issues ETCD."""
            super().__init__()
            self.releases[repo] = [
                RawRelease("v3.5.37", "2026-12-10T10:00:00Z", "https://example/35", "- fix 3.5"),
                RawRelease("v3.6.18", "2026-12-11T10:00:00Z", "https://example/36", "- fix 3.6"),
            ]
            self.advisories[repo] = [
                RawAdvisory(
                    "2026-12-05T00:00:00Z",
                    "https://example/cve-35",
                    "CVE-35",
                    "ETCD 3.5 advisory",
                    "high",
                    (RawVulnerability(">= 3.5.0, < 3.5.37", "3.5.37"),),
                ),
                RawAdvisory(
                    "2026-12-06T00:00:00Z",
                    "https://example/cve-36",
                    "CVE-36",
                    "ETCD 3.6 advisory",
                    "medium",
                    (RawVulnerability(">= 3.6.0, < 3.6.18", None),),
                ),
                RawAdvisory(
                    "2026-12-07T00:00:00Z",
                    "https://example/cve-38",
                    "CVE-38",
                    "ETCD mixed advisory",
                    "critical",
                    (
                        RawVulnerability(">= 3.5.0, < 3.5.37", "3.5.37"),
                        RawVulnerability(">= 3.6.0, < 3.6.18", None),
                    ),
                ),
            ]
            self.issues[(repo, "open")] = [
                RawIssue(
                    101,
                    "https://example/issue101",
                    "ETCD 3.5 bug",
                    "2026-12-10T00:00:00Z",
                    "",
                    "3.5.12",
                    ("bug",),
                    False,
                ),
                RawIssue(
                    102,
                    "https://example/issue102",
                    "ETCD backport",
                    "2026-12-11T00:00:00Z",
                    "",
                    "",
                    ("backport/3.5", "backport/3.6"),
                    False,
                ),
                RawIssue(
                    103,
                    "https://example/issue103",
                    "ETCD old bug",
                    "2026-12-12T00:00:00Z",
                    "",
                    "3.4.0",
                    ("bug",),
                    False,
                ),
            ]
            self.issues[(repo, "closed")] = []

    settings = load_test_settings()
    data = ReportService(settings, products, EtcdClient(), FakeTranslator()).collect()
    product = data.products[0]
    line35, line36 = product.lines

    assert line35.latest_version == "3.5.37"
    assert line36.latest_version == "3.6.18"
    assert line35.latest_release_date == "2026-12-10"
    assert line36.latest_release_date == "2026-12-11"
    assert [release.version for release in line35.releases] == ["v3.5.37"]
    assert [release.version for release in line36.releases] == ["v3.6.18"]
    assert line35.releases[0].line == "3.5"
    assert line35.support_matrix[0].status == "На поддержке"
    assert "3.5.x" in line35.support_matrix[0].note
    assert "3.6.x" in line36.support_matrix[0].note

    assert [item.id for item in line35.closed_items] == ["CVE-38", "CVE-35"]
    assert [item.id for item in line35.open_items] == ["#102", "#101"]
    assert [item.id for item in line36.open_items] == ["#102", "CVE-38", "CVE-36"]
    assert line36.closed_items == []
    assert [item.id for item in product.unassigned_open] == ["#103"]
    assert ("3.5, 3.6", "#102") in [
        (entry.line, entry.item.id) for entry in product.summary_open
    ]
    assert any(
        entry.line == "Other" and entry.item.id == "#103"
        for entry in product.summary_open
    )
