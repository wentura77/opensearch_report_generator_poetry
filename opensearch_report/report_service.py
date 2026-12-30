"""Бизнес-логика сбора и подготовки данных многопродуктового отчёта OpenSearch."""

import logging
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone

from config import Settings
from opensearch_report.errors import GitHubApiError
from opensearch_report.github_client import GitHubClient
from opensearch_report.major_detection import (
    advisory_is_closed,
    advisory_major_states,
    extract_issue_majors,
    major_of_version,
)
from opensearch_report.models import (
    IssueItem,
    MajorReport,
    ProductReport,
    RawAdvisory,
    RawIssue,
    RawRelease,
    RawVulnerability,
    Release,
    ReportData,
    SummaryItem,
    SupportStatus,
)
from opensearch_report.product_config import DEFAULT_SUPPORT_NOTE, ProductConfig
from opensearch_report.translator import Translator

logger = logging.getLogger(__name__)

MAX_RELEASE_NOTES = 6
FALLBACK_RELEASE_NOTE = "Плановый выпуск исправлений и обновлений безопасности."
DEFAULT_ADVISORY_TITLE = "Бюллетень безопасности OpenSearch"
DEFAULT_MILESTONE = "В работе / Без вехи"
SUPPORTED_STATUS = "На поддержке"
EOL_STATUS = "Не поддерживается"
NO_DATA_STATUS = "Нет данных"
SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}
SEVERITY_LABELS = {
    "critical": ("CRITICAL / КРИТИЧЕСКИЙ", "badge-high"),
    "high": ("HIGH / ВЫСОКИЙ", "badge-high"),
    "medium": ("MEDIUM / СРЕДНИЙ", "badge-medium"),
    "low": ("LOW / НИЗКИЙ", "badge-low"),
}


def parse_version(version_str: str) -> tuple[int, ...]:
    """Преобразует строку версии ('3.10.1') в кортеж чисел для корректного сравнения."""
    parts = []
    for part in version_str.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def parse_github_dt(value: str) -> datetime | None:
    """Парсит ISO 8601 дату GitHub в timezone-aware UTC datetime или возвращает None."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def in_period(value: str, start_dt: datetime, end_dt: datetime) -> bool:
    """Проверяет, попадает ли временная метка в период включительно."""
    dt = parse_github_dt(value)
    return dt is not None and start_dt <= dt <= end_dt


def sanitize_url(url: str) -> str:
    """Пропускает только абсолютные http(s)-ссылки."""
    if url.startswith(("http://", "https://")):
        return url
    return ""


def detect_type_and_severity(labels: Sequence[str]) -> tuple[str, str]:
    """Определяет тип и критичность issue по именам labels."""
    names = [label.lower() for label in labels]
    item_type = "Bug"
    if any("security" in n or "cve" in n or "vulnerability" in n for n in names):
        item_type = "Security / CVE"
    elif any("enhancement" in n or "feature" in n for n in names):
        item_type = "Enhancement"

    severity = "Medium"
    if any("critical" in n or "sevr:1" in n or "p0" in n for n in names):
        severity = "Critical"
    elif any("high" in n or "sevr:2" in n or "p1" in n for n in names):
        severity = "High"
    elif any("low" in n or "sevr:4" in n or "p3" in n for n in names):
        severity = "Low"
    return item_type, severity


def extract_release_notes(body: str) -> list[str]:
    """Извлекает маркированные пункты changelog из тела релиза."""
    return [
        line.strip("-* ").strip()
        for line in body.splitlines()
        if line.strip().startswith(("-", "*"))
    ][:MAX_RELEASE_NOTES]


def finalize_items(items: Sequence[IssueItem], limit: int) -> list[IssueItem]:
    """Дедуплицирует записи, сортирует по дате (новые сначала) и ограничивает количество."""
    seen_keys: set[str] = set()
    unique: list[IssueItem] = []
    for item in items:
        key = item.url or item.id
        if key in seen_keys:
            continue
        seen_keys.add(key)
        unique.append(item)
    unique.sort(key=lambda item: item.date, reverse=True)
    return unique[:limit]


def format_major_labels(labels: set[str]) -> str:
    """Сортирует подписи мажорных линий: числовые по возрастанию, затем Other."""
    numeric = sorted((label for label in labels if label.isdigit()), key=int)
    others = sorted(label for label in labels if not label.isdigit())
    return ", ".join([*numeric, *others])


def build_summary_items(
    items_by_major: Mapping[str, Sequence[IssueItem]],
    unassigned: Sequence[IssueItem],
    limit: int,
) -> list[SummaryItem]:
    """Строит дедуплицированную сводную таблицу Open/Closed по продукту."""
    grouped: dict[str, tuple[IssueItem, set[str]]] = {}

    def register(item: IssueItem, label: str) -> None:
        key = item.url or item.id
        if key not in grouped:
            grouped[key] = (item, set())
        grouped[key][1].add(label)

    for major, items in items_by_major.items():
        for item in items:
            register(item, major)
    for item in unassigned:
        register(item, "Other")

    summary = [
        SummaryItem(major=format_major_labels(labels), item=item)
        for item, labels in grouped.values()
    ]
    summary.sort(key=lambda entry: entry.item.date, reverse=True)
    return summary[:limit]


def build_support_matrix(
    versions: Sequence[str],
    latest_version: str,
    support_note: str = DEFAULT_SUPPORT_NOTE,
) -> list[SupportStatus]:
    """Строит матрицу статуса поддержки версий одной мажорной линии продукта."""
    matrix: list[SupportStatus] = []
    for version in versions:
        major = version.split(".")[0]
        latest = latest_version
        latest_minor = ".".join(latest.split(".")[:2]) if latest else ""
        if not latest:
            status = NO_DATA_STATUS
            badge_cls = "badge-eol"
            note = f"Не удалось определить актуальный релиз серии {major}.x."
        elif version == latest_minor:
            status = SUPPORTED_STATUS
            badge_cls = "badge-ok"
            note = f"Актуальная минорная ветка серии {major}.x (текущий релиз — {latest})."
            if support_note:
                note = f"{note} {support_note}"
        else:
            status = EOL_STATUS
            badge_cls = "badge-eol"
            note = (
                "Устаревший минорный релиз. В Upstream бэкпорты не выпускаются; "
                f"требуется обновление до {latest}."
            )
        matrix.append(SupportStatus(version=version, status=status, badge_cls=badge_cls, note=note))
    return matrix


def resolve_max_severity(items: Sequence[IssueItem]) -> tuple[str, str]:
    """Возвращает подпись и CSS-класс максимальной критичности по переданным записям."""
    if not items:
        return "НЕТ ДАННЫХ", "badge-eol"
    best = "low"
    for item in items:
        key = (item.severity or "medium").lower()
        if SEVERITY_RANK.get(key, 2) > SEVERITY_RANK[best]:
            best = key
    return SEVERITY_LABELS[best]


def describe_vulnerabilities(vulnerabilities: Sequence[RawVulnerability]) -> str:
    """Формирует читаемое описание всех уязвимостей advisory."""
    if not vulnerabilities:
        return "см. бюллетень (патч ожидается)"
    parts: list[str] = []
    for vulnerability in vulnerabilities:
        text = vulnerability.vulnerable_range or "см. бюллетень"
        if vulnerability.first_patched_version:
            text = f"{text} (фикс: {vulnerability.first_patched_version})"
        else:
            text = f"{text} (патч ожидается)"
        parts.append(text)
    return "; ".join(parts)


def localize_report(products: Sequence[ProductReport], translator: Translator) -> None:
    """Переводит итоговые релизы и записи всех продуктов, модифицируя модели на месте."""
    releases = [
        release
        for product in products
        for major in product.majors
        for release in major.releases
    ]
    item_lists: list[list[IssueItem]] = []
    for product in products:
        for major in product.majors:
            item_lists.append(major.open_items)
            item_lists.append(major.closed_items)
        item_lists.append(product.unassigned_open)
        item_lists.append(product.unassigned_closed)

    texts: list[str] = []
    for release in releases:
        texts.extend(release.notes)
    for items in item_lists:
        texts.extend(item.title for item in items)
    mapping = translator.translate_many(texts)

    for release in releases:
        if release.notes:
            release.notes = [mapping.get(note, note) for note in release.notes]
        else:
            release.notes = [FALLBACK_RELEASE_NOTE]
    for items in item_lists:
        for item in items:
            item.title = mapping.get(item.title, item.title)


@dataclass(slots=True)
class RepoSnapshot:
    """Сырые данные одного репозитория, полученные один раз для всех продуктов."""

    releases: list[RawRelease] = field(default_factory=list)
    advisories: list[RawAdvisory] = field(default_factory=list)
    issues_open: list[RawIssue] = field(default_factory=list)
    issues_closed: list[RawIssue] = field(default_factory=list)


class RepositoryDataProvider:
    """Параллельно загружает данные по уникальным репозиториям с кэшированием."""

    def __init__(self, settings: Settings, client: GitHubClient) -> None:
        self._settings = settings
        self._client = client

    def collect(self, repos: Sequence[str]) -> dict[str, RepoSnapshot]:
        """Возвращает снимки данных для каждого уникального репозитория."""
        unique_repos = list(dict.fromkeys(repos))
        snapshots = {repo: RepoSnapshot() for repo in unique_repos}
        if not unique_repos:
            return snapshots

        workers = min(self._settings.max_workers, len(unique_repos) * 4)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            release_futures = {
                repo: pool.submit(self._fetch_releases, repo) for repo in unique_repos
            }
            advisory_futures = {
                repo: pool.submit(self._fetch_advisories, repo) for repo in unique_repos
            }
            open_futures = {
                repo: pool.submit(self._fetch_issues, repo, "open") for repo in unique_repos
            }
            closed_futures = {
                repo: pool.submit(self._fetch_issues, repo, "closed") for repo in unique_repos
            }
            for repo in unique_repos:
                snapshots[repo].releases = release_futures[repo].result()
                snapshots[repo].advisories = advisory_futures[repo].result()
                snapshots[repo].issues_open = open_futures[repo].result()
                snapshots[repo].issues_closed = closed_futures[repo].result()
        return snapshots

    def _fetch_releases(self, repo: str) -> list[RawRelease]:
        try:
            return self._client.list_releases(repo, stop_before=self._settings.start_dt)
        except GitHubApiError as exc:
            logger.warning("Не удалось получить релизы %s: %s", repo, exc)
            return []

    def _fetch_advisories(self, repo: str) -> list[RawAdvisory]:
        try:
            return self._client.list_security_advisories(repo)
        except GitHubApiError as exc:
            logger.warning("Не удалось получить advisories %s: %s", repo, exc)
            return []

    def _fetch_issues(self, repo: str, state: str) -> list[RawIssue]:
        try:
            return self._client.list_issues(repo, state, self._settings.start_date)
        except GitHubApiError as exc:
            logger.warning("Не удалось получить issues %s (%s): %s", repo, state, exc)
            return []


class ReportService:
    """Собирает ReportData по всем продуктам через внедрённые клиент и переводчик."""

    def __init__(
        self,
        settings: Settings,
        products: Sequence[ProductConfig],
        client: GitHubClient,
        translator: Translator,
    ) -> None:
        self._settings = settings
        self._products = tuple(products)
        self._client = client
        self._translator = translator

    def collect(self) -> ReportData:
        """Выполняет полный цикл сбора, классификации, фильтрации и локализации данных."""
        repos = [
            repo
            for product in self._products
            for repo in product.release_repos
        ]
        snapshots = RepositoryDataProvider(self._settings, self._client).collect(repos)
        product_reports = [
            self._build_product_report(product, snapshots)
            for product in self._products
        ]
        localize_report(product_reports, self._translator)
        return ReportData(products=product_reports)

    def _build_product_report(
        self,
        product: ProductConfig,
        snapshots: dict[str, RepoSnapshot],
    ) -> ProductReport:
        settings = self._settings
        major_reports = {
            line.major: MajorReport(
                major=line.major,
                latest_version=line.initial_latest,
            )
            for line in product.majors
        }

        tracking_snapshot = snapshots.get(product.tracking_repo)
        if tracking_snapshot is not None:
            for raw in tracking_snapshot.releases:
                major = major_of_version(raw.tag)
                if major not in major_reports:
                    continue
                published = parse_github_dt(raw.published_at)
                if published is not None and published > settings.end_dt:
                    continue
                current = major_reports[major].latest_version
                if parse_version(raw.tag) > parse_version(current):
                    major_reports[major].latest_version = raw.tag

        for line in product.majors:
            report = major_reports[line.major]
            report.support_matrix = build_support_matrix(
                line.used_versions,
                report.latest_version,
                line.support_note,
            )

        open_by_major: dict[str, list[IssueItem]] = {major: [] for major in major_reports}
        closed_by_major: dict[str, list[IssueItem]] = {major: [] for major in major_reports}
        unassigned_open: list[IssueItem] = []
        unassigned_closed: list[IssueItem] = []

        configured_majors = tuple(major_reports)
        seen_advisory_urls: set[str] = set()
        seen_issue_urls: set[str] = set()

        for repo in product.release_repos:
            snapshot = snapshots.get(repo)
            if snapshot is None:
                continue
            self._collect_releases(product, repo, snapshot, major_reports)
            self._collect_advisories(
                product,
                repo,
                snapshot,
                configured_majors,
                open_by_major,
                closed_by_major,
                unassigned_open,
                unassigned_closed,
                seen_advisory_urls,
            )
            self._collect_issues(
                product,
                repo,
                snapshot,
                configured_majors,
                "open",
                snapshot.issues_open,
                open_by_major,
                unassigned_open,
                seen_issue_urls,
            )
            self._collect_issues(
                product,
                repo,
                snapshot,
                configured_majors,
                "closed",
                snapshot.issues_closed,
                closed_by_major,
                unassigned_closed,
                seen_issue_urls,
            )

        limit = settings.max_issues_per_tab
        summary_open = build_summary_items(open_by_major, unassigned_open, limit)
        summary_closed = build_summary_items(closed_by_major, unassigned_closed, limit)
        for major_report in major_reports.values():
            major_report.releases.sort(key=lambda release: release.date, reverse=True)
            major_report.open_items = finalize_items(open_by_major[major_report.major], limit)
            major_report.closed_items = finalize_items(closed_by_major[major_report.major], limit)

        return ProductReport(
            key=product.key,
            title=product.title,
            sheet_prefix=product.sheet_prefix,
            majors=[major_reports[line.major] for line in product.majors],
            unassigned_open=finalize_items(unassigned_open, limit),
            unassigned_closed=finalize_items(unassigned_closed, limit),
            summary_open=summary_open,
            summary_closed=summary_closed,
        )

    def _collect_releases(
        self,
        product: ProductConfig,
        repo: str,
        snapshot: RepoSnapshot,
        major_reports: dict[str, MajorReport],
    ) -> None:
        settings = self._settings
        for raw in snapshot.releases:
            if not in_period(raw.published_at, settings.start_dt, settings.end_dt):
                continue
            major = major_of_version(raw.tag)
            if major not in major_reports:
                continue
            major_reports[major].releases.append(
                Release(
                    repo=repo.split("/")[1],
                    version=raw.tag,
                    date=raw.published_at[:10],
                    url=sanitize_url(raw.html_url),
                    notes=extract_release_notes(raw.body),
                    product_key=product.key,
                    major=major,
                )
            )

    def _collect_advisories(
        self,
        product: ProductConfig,
        repo: str,
        snapshot: RepoSnapshot,
        configured_majors: tuple[str, ...],
        open_by_major: dict[str, list[IssueItem]],
        closed_by_major: dict[str, list[IssueItem]],
        unassigned_open: list[IssueItem],
        unassigned_closed: list[IssueItem],
        seen_urls: set[str],
    ) -> None:
        settings = self._settings
        for raw in snapshot.advisories:
            if not in_period(raw.published_at, settings.start_dt, settings.end_dt):
                continue
            url = sanitize_url(raw.html_url)
            key = url or raw.cve_id
            if key in seen_urls:
                continue
            seen_urls.add(key)

            states = advisory_major_states(raw.vulnerabilities, configured_majors)
            item = self._advisory_to_item(product, repo, raw, url, tuple(states))
            if not states:
                if advisory_is_closed(raw.vulnerabilities):
                    unassigned_closed.append(item)
                else:
                    unassigned_open.append(item)
                continue
            for major, is_closed in states.items():
                if is_closed:
                    closed_by_major[major].append(item)
                else:
                    open_by_major[major].append(item)

    @staticmethod
    def _advisory_to_item(
        product: ProductConfig,
        repo: str,
        raw: RawAdvisory,
        url: str,
        majors: tuple[str, ...],
    ) -> IssueItem:
        return IssueItem(
            id=raw.cve_id,
            component=repo.split("/")[1],
            type="Security / CVE",
            severity=raw.severity.capitalize(),
            date=raw.published_at[:10],
            versions=describe_vulnerabilities(raw.vulnerabilities),
            title=raw.summary or DEFAULT_ADVISORY_TITLE,
            url=url,
            product_key=product.key,
            majors=majors,
        )

    def _collect_issues(
        self,
        product: ProductConfig,
        repo: str,
        snapshot: RepoSnapshot,
        configured_majors: tuple[str, ...],
        state: str,
        raw_issues: Sequence[RawIssue],
        items_by_major: dict[str, list[IssueItem]],
        unassigned: list[IssueItem],
        seen_urls: set[str],
    ) -> None:
        settings = self._settings
        for raw in raw_issues:
            if raw.is_pull_request:
                continue
            target_date = raw.created_at if state == "open" else raw.closed_at
            if not in_period(target_date, settings.start_dt, settings.end_dt):
                continue
            url = sanitize_url(raw.html_url)
            key = url or f"#{raw.number}"
            if key in seen_urls:
                continue
            seen_urls.add(key)

            majors = extract_issue_majors(raw.milestone, raw.labels, configured_majors)
            item = self._issue_to_item(product, repo, raw, target_date, url, majors)
            if not majors:
                unassigned.append(item)
                continue
            for major in majors:
                items_by_major[major].append(item)

    @staticmethod
    def _issue_to_item(
        product: ProductConfig,
        repo: str,
        raw: RawIssue,
        target_date: str,
        url: str,
        majors: tuple[str, ...],
    ) -> IssueItem:
        item_type, severity = detect_type_and_severity(raw.labels)
        return IssueItem(
            id=f"#{raw.number}",
            component=repo.split("/")[1],
            type=item_type,
            severity=severity,
            date=target_date[:10],
            versions=raw.milestone or DEFAULT_MILESTONE,
            title=raw.title,
            url=url,
            product_key=product.key,
            majors=majors,
        )
