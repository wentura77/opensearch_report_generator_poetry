"""Бизнес-логика сбора и подготовки данных отчёта OpenSearch."""

import logging
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from config import Settings
from opensearch_report.errors import GitHubApiError
from opensearch_report.github_client import GitHubClient
from opensearch_report.models import (
    IssueItem,
    RawAdvisory,
    RawIssue,
    Release,
    ReportData,
    SupportStatus,
)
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


def build_support_matrix(versions: Sequence[str], latest_by_branch: dict[str, str]) -> list[SupportStatus]:
    """Строит матрицу статуса поддержки используемых версий."""
    matrix: list[SupportStatus] = []
    for version in versions:
        major = version.split(".")[0]
        latest = latest_by_branch.get(major, "")
        latest_minor = ".".join(latest.split(".")[:2]) if latest else ""
        if not latest:
            status = NO_DATA_STATUS
            badge_cls = "badge-eol"
            note = f"Не удалось определить актуальный релиз серии {major}.x."
        elif version == latest_minor:
            status = SUPPORTED_STATUS
            badge_cls = "badge-ok"
            if major == "2":
                support_note = "Поддержка продлится до выхода OpenSearch 4.0."
            else:
                support_note = "Получает все актуальные патчи."
            note = f"Актуальная минорная ветка серии {major}.x (текущий релиз — {latest}). {support_note}"
        else:
            status = EOL_STATUS
            badge_cls = "badge-eol"
            note = f"Устаревший минорный релиз. В Upstream бэкпорты не выпускаются; требуется обновление до {latest}."
        matrix.append(SupportStatus(version=version, status=status, badge_cls=badge_cls, note=note))
    return matrix


def resolve_max_severity(items: Sequence[IssueItem]) -> tuple[str, str]:
    """Возвращает подпись и CSS-класс максимальной критичности по всем записям отчёта."""
    if not items:
        return "НЕТ ДАННЫХ", "badge-eol"
    best = "low"
    for item in items:
        key = (item.severity or "medium").lower()
        if SEVERITY_RANK.get(key, 2) > SEVERITY_RANK[best]:
            best = key
    return SEVERITY_LABELS[best]


def localize_report(
    releases: list[Release],
    item_lists: Sequence[list[IssueItem]],
    translator: Translator,
) -> None:
    """Переводит итоговые релизы и записи на русский, модифицируя модели на месте."""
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


class ReportService:
    """Собирает ReportData из GitHub API через внедрённые клиент и переводчик."""

    def __init__(self, settings: Settings, client: GitHubClient, translator: Translator) -> None:
        self._settings = settings
        self._client = client
        self._translator = translator

    def collect(self) -> ReportData:
        """Выполняет полный цикл сбора, фильтрации и локализации данных."""
        releases, latest_by_branch = self._fetch_releases()
        core_repos = [
            repo for repo in self._settings.release_repos if repo not in self._settings.dashboards_repos
        ]
        os_open, os_closed, dash_open, dash_closed = self._fetch_all_issues(
            core_repos, list(self._settings.dashboards_repos)
        )
        localize_report(releases, [os_open, os_closed, dash_open, dash_closed], self._translator)
        support_matrix = build_support_matrix(self._settings.in_use_versions, latest_by_branch)
        return ReportData(
            releases=releases,
            os_open=os_open,
            os_closed=os_closed,
            dash_open=dash_open,
            dash_closed=dash_closed,
            latest_by_branch=latest_by_branch,
            support_matrix=support_matrix,
        )

    def _fetch_releases(self) -> tuple[list[Release], dict[str, str]]:
        repos = list(self._settings.release_repos)
        latest_by_branch = dict(self._settings.initial_branch_versions)
        if not repos:
            return [], latest_by_branch
        workers = min(self._settings.max_workers, len(repos))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(self._fetch_repo_releases, repos))
        releases: list[Release] = []
        for repo, (repo_releases, latest_major) in zip(repos, results):
            releases.extend(repo_releases)
            if repo == self._settings.version_tracking_repo:
                for major, tag in latest_major.items():
                    if major in latest_by_branch and parse_version(tag) > parse_version(latest_by_branch[major]):
                        latest_by_branch[major] = tag
        return releases, latest_by_branch

    def _fetch_repo_releases(self, repo: str) -> tuple[list[Release], dict[str, str]]:
        settings = self._settings
        try:
            raw_releases = self._client.list_releases(repo, stop_before=settings.start_dt)
        except GitHubApiError as exc:
            logger.warning("Не удалось получить релизы %s: %s", repo, exc)
            return [], {}

        releases: list[Release] = []
        latest_major: dict[str, str] = {}
        for raw in raw_releases:
            major = raw.tag.split(".")[0] if "." in raw.tag else ""
            if repo == settings.version_tracking_repo and major in settings.initial_branch_versions:
                current = latest_major.get(major)
                if current is None or parse_version(raw.tag) > parse_version(current):
                    latest_major[major] = raw.tag
            if not in_period(raw.published_at, settings.start_dt, settings.end_dt):
                continue
            releases.append(
                Release(
                    repo=repo.split("/")[1],
                    version=raw.tag,
                    date=raw.published_at[:10],
                    url=sanitize_url(raw.html_url),
                    notes=extract_release_notes(raw.body),
                )
            )
        return releases, latest_major

    def _fetch_repo_advisories(self, repo: str) -> tuple[list[IssueItem], list[IssueItem]]:
        settings = self._settings
        try:
            advisories = self._client.list_security_advisories(repo)
        except GitHubApiError as exc:
            logger.warning("Не удалось получить advisories %s: %s", repo, exc)
            return [], []

        open_items: list[IssueItem] = []
        closed_items: list[IssueItem] = []
        seen_urls: set[str] = set()
        for raw in advisories:
            if not in_period(raw.published_at, settings.start_dt, settings.end_dt):
                continue
            url = sanitize_url(raw.html_url)
            if url in seen_urls:
                continue
            seen_urls.add(url)
            item = self._advisory_to_item(repo, raw, url)
            if raw.first_patched_version:
                closed_items.append(item)
            else:
                open_items.append(item)
        return open_items, closed_items

    @staticmethod
    def _advisory_to_item(repo: str, raw: RawAdvisory, url: str) -> IssueItem:
        patched = raw.first_patched_version
        versions = raw.vulnerable_range + (f" (фикс: {patched})" if patched else " (патч ожидается)")
        return IssueItem(
            id=raw.cve_id,
            component=repo.split("/")[1],
            type="Security / CVE",
            severity=raw.severity.capitalize(),
            date=raw.published_at[:10],
            versions=versions,
            title=raw.summary or DEFAULT_ADVISORY_TITLE,
            url=url,
        )

    def _fetch_repo_issues(self, repo: str, state: str) -> list[IssueItem]:
        settings = self._settings
        try:
            issues = self._client.list_issues(repo, state, settings.start_date)
        except GitHubApiError as exc:
            logger.warning("Не удалось получить issues %s (%s): %s", repo, state, exc)
            return []

        items: list[IssueItem] = []
        for raw in issues:
            item = self._issue_to_item(repo, raw, state)
            if item is not None:
                items.append(item)
        return items

    def _issue_to_item(self, repo: str, raw: RawIssue, state: str) -> IssueItem | None:
        if raw.is_pull_request:
            return None
        settings = self._settings
        target_date = raw.created_at if state == "open" else raw.closed_at
        if not in_period(target_date, settings.start_dt, settings.end_dt):
            return None
        item_type, severity = detect_type_and_severity(raw.labels)
        return IssueItem(
            id=f"#{raw.number}",
            component=repo.split("/")[1],
            type=item_type,
            severity=severity,
            date=target_date[:10],
            versions=raw.milestone or DEFAULT_MILESTONE,
            title=raw.title,
            url=sanitize_url(raw.html_url),
        )

    def _fetch_all_issues(self, core_repos: list[str], dash_repos: list[str]):
        repo_is_dash = {repo: False for repo in core_repos}
        for repo in dash_repos:
            repo_is_dash[repo] = True
        repos = list(repo_is_dash)
        groups: dict[bool, tuple[list[IssueItem], list[IssueItem]]] = {False: ([], []), True: ([], [])}
        if not repos:
            return [], [], [], []

        workers = min(self._settings.max_workers, len(repos) * 3)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            adv_futures = {repo: pool.submit(self._fetch_repo_advisories, repo) for repo in repos}
            open_futures = {repo: pool.submit(self._fetch_repo_issues, repo, "open") for repo in repos}
            closed_futures = {repo: pool.submit(self._fetch_repo_issues, repo, "closed") for repo in repos}
            for repo in repos:
                adv_open, adv_closed = adv_futures[repo].result()
                open_bucket, closed_bucket = groups[repo_is_dash[repo]]
                open_bucket.extend(adv_open)
                open_bucket.extend(open_futures[repo].result())
                closed_bucket.extend(adv_closed)
                closed_bucket.extend(closed_futures[repo].result())

        core_open, core_closed = groups[False]
        dash_open, dash_closed = groups[True]
        limit = self._settings.max_issues_per_tab
        return (
            finalize_items(core_open, limit),
            finalize_items(core_closed, limit),
            finalize_items(dash_open, limit),
            finalize_items(dash_closed, limit),
        )
