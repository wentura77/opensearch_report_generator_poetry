"""Бизнес-логика сбора и подготовки данных многопродуктового отчёта."""

import logging
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol

from config import Settings
from report_generator.errors import GitHubApiError
from report_generator.line_detection import (
    advisory_is_closed,
    advisory_line_states,
    extract_issue_lines,
    line_of_version,
)
from report_generator.models import (
    IssueItem,
    LineReport,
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
from report_generator.product_config import ProductConfig
from report_generator.report_rules import ReportRules, get_report_rules

logger = logging.getLogger(__name__)

_DEFAULT_RULES = get_report_rules()
MAX_RELEASE_NOTES = _DEFAULT_RULES.releases.max_notes
FALLBACK_RELEASE_NOTE = _DEFAULT_RULES.releases.fallback_note
DEFAULT_ADVISORY_TITLE = _DEFAULT_RULES.issues.default_advisory_title
DEFAULT_MILESTONE = _DEFAULT_RULES.issues.default_milestone
SUPPORTED_STATUS = _DEFAULT_RULES.support.supported_status
EOL_STATUS = _DEFAULT_RULES.support.eol_status
NO_DATA_STATUS = _DEFAULT_RULES.support.no_data_status
SEVERITY_RANK = dict(_DEFAULT_RULES.severity.ranks)
SEVERITY_LABELS = {
    key: (label.text, label.badge)
    for key, label in _DEFAULT_RULES.severity.labels.items()
}


class GitHubClientProtocol(Protocol):
    """Контракт клиента GitHub API, необходимый сервису отчёта."""

    def list_releases(
        self,
        repo: str,
        *,
        stop_before: datetime | None = ...,
    ) -> list[RawRelease]:
        """Загружает релизы репозитория.

        Args:
            repo: Репозиторий в формате ``owner/repo``.
            stop_before: Дата остановки пагинации.

        Returns:
            Список релизов репозитория.
        """
        ...

    def list_security_advisories(self, repo: str) -> list[RawAdvisory]:
        """Загружает security advisories репозитория.

        Args:
            repo: Репозиторий в формате ``owner/repo``.

        Returns:
            Список advisory репозитория.
        """
        ...

    def list_issues(self, repo: str, state: str, since: str) -> list[RawIssue]:
        """Загружает issues репозитория в заданном состоянии.

        Args:
            repo: Репозиторий в формате ``owner/repo``.
            state: Состояние issues (``open`` или ``closed``).
            since: Начальная дата фильтра обновлений.

        Returns:
            Список issues репозитория.
        """
        ...


class TranslatorProtocol(Protocol):
    """Контракт переводчика, используемый при локализации отчёта."""

    def translate_many(self, texts: Sequence[str]) -> dict[str, str]:
        """Переводит набор текстов.

        Args:
            texts: Последовательность исходных текстов.

        Returns:
            Словарь ``оригинал -> перевод``.
        """
        ...


def parse_version(version_str: str) -> tuple[int, ...]:
    """Преобразует строку версии в кортеж чисел для сравнения.

    Args:
        version_str: Строка версии, например ``3.10.1``.

    Returns:
        Кортеж целых чисел; нецифровые части заменяются нулём.
    """
    parts = []
    for part in version_str.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def normalize_version(version: str) -> str:
    """Удаляет префикс ``v`` из тега версии для отображения и сравнения.

    Args:
        version: Строка версии или тег релиза.

    Returns:
        Версия без ведущей буквы ``v``/``V``.
    """
    normalized = version.strip()
    if normalized[:1] in {"v", "V"}:
        return normalized[1:]
    return normalized


def parse_github_dt(value: str) -> datetime | None:
    """Парсит ISO 8601 дату GitHub в timezone-aware UTC datetime.

    Args:
        value: Строка даты GitHub.

    Returns:
        Дата в UTC или ``None`` для пустой или некорректной строки.
    """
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
    """Проверяет попадание временной метки в период включительно.

    Args:
        value: Строка даты в ISO 8601.
        start_dt: Начало периода.
        end_dt: Конец периода.

    Returns:
        ``True``, если дата разобрана и лежит в границах периода.
    """
    dt = parse_github_dt(value)
    return dt is not None and start_dt <= dt <= end_dt


def sanitize_url(url: str) -> str:
    """Пропускает только абсолютные HTTP(S)-ссылки.

    Args:
        url: Проверяемая ссылка.

    Returns:
        Исходная ссылка или пустая строка для небезопасных схем.
    """
    if url.startswith(("http://", "https://")):
        return url
    return ""


def _contains_keyword(names: Sequence[str], keywords: Sequence[str]) -> bool:
    """Проверяет вхождение хотя бы одного ключевого слова в labels.

    Args:
        names: Имена labels в нижнем регистре.
        keywords: Ключевые слова в нижнем регистре.

    Returns:
        ``True``, если найдено хотя бы одно вхождение.
    """
    return any(keyword in name for keyword in keywords for name in names)


def detect_type_and_severity(
    labels: Sequence[str],
    *,
    rules: ReportRules | None = None,
) -> tuple[str, str]:
    """Определяет тип и критичность issue по именам labels.

    Args:
        labels: Имена labels GitHub issue.
        rules: Бизнес-правила; по умолчанию загружаются из YAML.

    Returns:
        Пару «тип записи, критичность».
    """
    active_rules = rules or get_report_rules()
    issue_rules = active_rules.issues
    names = [label.lower() for label in labels]
    item_type = issue_rules.default_type
    if _contains_keyword(names, issue_rules.security_type_keywords):
        item_type = issue_rules.security_type
    elif _contains_keyword(names, issue_rules.enhancement_type_keywords):
        item_type = issue_rules.enhancement_type

    severity = issue_rules.default_severity
    if _contains_keyword(names, issue_rules.critical_severity_keywords):
        severity = issue_rules.critical_severity
    elif _contains_keyword(names, issue_rules.high_severity_keywords):
        severity = issue_rules.high_severity
    elif _contains_keyword(names, issue_rules.low_severity_keywords):
        severity = issue_rules.low_severity
    return item_type, severity


def extract_release_notes(
    body: str,
    *,
    rules: ReportRules | None = None,
) -> list[str]:
    """Извлекает маркированные пункты changelog из тела релиза.

    Args:
        body: Текст описания релиза.
        rules: Бизнес-правила; по умолчанию загружаются из YAML.

    Returns:
        Список пунктов changelog без маркеров, не более лимита.
    """
    active_rules = rules or get_report_rules()
    return [
        line.strip("-* ").strip()
        for line in body.splitlines()
        if line.strip().startswith(("-", "*"))
    ][: active_rules.releases.max_notes]


def finalize_items(items: Sequence[IssueItem], limit: int) -> list[IssueItem]:
    """Дедуплицирует, сортирует и ограничивает список записей.

    Args:
        items: Записи issues/advisories.
        limit: Максимальное количество записей.

    Returns:
        Уникальные записи, отсортированные от новых к старым.
    """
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


def _line_label_sort_key(label: str) -> tuple[int, tuple[int, ...], str]:
    """Формирует ключ сортировки подписей линий и ``Other``.

    Args:
        label: Подпись линии версий или ``Other``.

    Returns:
        Ключ, в котором числовые линии идут по возрастанию, затем ``Other``.
    """
    if label == "Other":
        return (1, (), label)
    parts = tuple(int(part) for part in label.split(".") if part.isdigit())
    return (0, parts, label)


def format_line_labels(labels: set[str]) -> str:
    """Форматирует набор подписей линий версий.

    Args:
        labels: Множество подписей линий и/или ``Other``.

    Returns:
        Строка с числовыми линиями по возрастанию, затем ``Other``.
    """
    ordered = sorted(labels, key=_line_label_sort_key)
    return ", ".join(ordered)


def build_summary_items(
    items_by_line: Mapping[str, Sequence[IssueItem]],
    unassigned: Sequence[IssueItem],
    limit: int,
) -> list[SummaryItem]:
    """Строит дедуплицированную сводную таблицу Open/Closed продукта.

    Args:
        items_by_line: Записи, сгруппированные по линиям версий.
        unassigned: Записи без определённой линии.
        limit: Максимальное количество строк сводной таблицы.

    Returns:
        Отсортированные строки сводной таблицы с подписями линий.
    """
    grouped: dict[str, tuple[IssueItem, set[str]]] = {}

    def register(item: IssueItem, label: str) -> None:
        """Регистрирует запись в сводной таблице и добавляет подпись линии.

        Args:
            item: Запись issue или advisory.
            label: Подпись линии версий или ``Other``.
        """
        key = item.url or item.id
        if key not in grouped:
            grouped[key] = (item, set())
        grouped[key][1].add(label)

    for line, items in items_by_line.items():
        for item in items:
            register(item, line)
    for item in unassigned:
        register(item, "Other")

    summary = [
        SummaryItem(line=format_line_labels(labels), item=item)
        for item, labels in grouped.values()
    ]
    summary.sort(key=lambda entry: entry.item.date, reverse=True)
    return summary[:limit]


def build_support_matrix(
    versions: Sequence[str],
    latest_version: str,
    support_note: str | None = None,
    *,
    latest_release_date: str = "",
    line: str = "",
    rules: ReportRules | None = None,
) -> list[SupportStatus]:
    """Строит матрицу статуса поддержки версий линии.

    Args:
        versions: Используемые минорные версии.
        latest_version: Последняя известная версия линии.
        support_note: Текст политики поддержки; ``None`` использует значение из правил.
        latest_release_date: Дата релиза последней версии в формате YYYY-MM-DD.
        line: Идентификатор линии для подписи в примечаниях.
        rules: Бизнес-правила; по умолчанию загружаются из YAML.

    Returns:
        Список строк матрицы поддержки.
    """
    active_rules = rules or get_report_rules()
    support_rules = active_rules.support
    note_text = (
        support_rules.default_support_note if support_note is None else support_note
    )
    matrix: list[SupportStatus] = []
    latest_label = (
        f"{latest_version} ({latest_release_date})"
        if latest_release_date
        else latest_version
    )
    for version in versions:
        series = line or version.split(".")[0]
        latest = latest_version
        latest_minor = ".".join(latest.split(".")[:2]) if latest else ""
        if not latest:
            status = support_rules.no_data_status
            badge_cls = "badge-eol"
            note = support_rules.missing_latest_note.format(series=series)
        elif version == latest_minor:
            status = support_rules.supported_status
            badge_cls = "badge-ok"
            note = support_rules.supported_note.format(
                series=series,
                latest=latest_label,
            )
            if note_text:
                note = f"{note} {note_text}"
        else:
            status = support_rules.eol_status
            badge_cls = "badge-eol"
            note = support_rules.eol_note.format(latest=latest)
        matrix.append(SupportStatus(version=version, status=status, badge_cls=badge_cls, note=note))
    return matrix


def resolve_max_severity(
    items: Sequence[IssueItem],
    *,
    rules: ReportRules | None = None,
) -> tuple[str, str]:
    """Определяет максимальную критичность среди записей.

    Args:
        items: Записи issues/advisories.
        rules: Бизнес-правила; по умолчанию загружаются из YAML.

    Returns:
        Пару «подпись критичности, CSS-класс бейджа».
    """
    active_rules = rules or get_report_rules()
    severity_rules = active_rules.severity
    if not items:
        return severity_rules.no_data_label, severity_rules.no_data_badge
    default_key = severity_rules.default_key
    best = min(severity_rules.ranks, key=lambda key: severity_rules.ranks[key])
    best_rank = severity_rules.ranks[best]
    for item in items:
        key = (item.severity or default_key).lower()
        rank = severity_rules.ranks.get(key)
        if rank is not None and rank > best_rank:
            best = key
            best_rank = rank
    label = severity_rules.labels.get(best) or severity_rules.labels[default_key]
    return label.text, label.badge


def describe_vulnerabilities(
    vulnerabilities: Sequence[RawVulnerability],
    *,
    rules: ReportRules | None = None,
) -> str:
    """Формирует читаемое описание всех уязвимостей advisory.

    Args:
        vulnerabilities: Список уязвимостей advisory.
        rules: Бизнес-правила; по умолчанию загружаются из YAML.

    Returns:
        Строка с диапазонами и исправленными версиями.
    """
    active_rules = rules or get_report_rules()
    issue_rules = active_rules.issues
    if not vulnerabilities:
        return issue_rules.no_vulnerabilities_note
    parts: list[str] = []
    for vulnerability in vulnerabilities:
        text = vulnerability.vulnerable_range or issue_rules.vulnerability_range_fallback
        if vulnerability.first_patched_version:
            text = issue_rules.vulnerability_patched_template.format(
                range=text,
                version=vulnerability.first_patched_version,
            )
        else:
            text = issue_rules.vulnerability_pending_template.format(range=text)
        parts.append(text)
    return "; ".join(parts)


def localize_report(
    products: Sequence[ProductReport],
    translator: TranslatorProtocol,
    *,
    rules: ReportRules | None = None,
) -> None:
    """Переводит релизы и записи всех продуктов на месте.

    Args:
        products: Отчёты продуктов, модифицируемые in-place.
        translator: Переводчик текстов.
        rules: Бизнес-правила; по умолчанию загружаются из YAML.
    """
    active_rules = rules or get_report_rules()
    releases = [
        release
        for product in products
        for line in product.lines
        for release in line.releases
    ]
    item_lists: list[list[IssueItem]] = []
    for product in products:
        for line in product.lines:
            item_lists.append(line.open_items)
            item_lists.append(line.closed_items)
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
            release.notes = [active_rules.releases.fallback_note]
    for items in item_lists:
        for item in items:
            item.title = mapping.get(item.title, item.title)


@dataclass(slots=True)
class RepoSnapshot:
    """Сырые данные одного репозитория, загруженные один раз для всех продуктов.

    Attributes:
        releases: Релизы репозитория.
        advisories: Security advisories репозитория.
        issues_open: Открытые issues репозитория.
        issues_closed: Закрытые issues репозитория.
    """

    releases: list[RawRelease] = field(default_factory=list)
    advisories: list[RawAdvisory] = field(default_factory=list)
    issues_open: list[RawIssue] = field(default_factory=list)
    issues_closed: list[RawIssue] = field(default_factory=list)


class RepositoryDataProvider:
    """Параллельно загружает данные по уникальным репозиториям.

    Attributes:
        _settings: Глобальные настройки периода и параллельности.
        _client: Клиент GitHub API.
    """

    def __init__(self, settings: Settings, client: GitHubClientProtocol) -> None:
        """Инициализирует провайдер данных репозиториев.

        Args:
            settings: Глобальные настройки отчёта.
            client: Клиент GitHub API.
        """
        self._settings = settings
        self._client = client

    def collect(self, repos: Sequence[str]) -> dict[str, RepoSnapshot]:
        """Загружает снимки данных для уникальных репозиториев.

        Args:
            repos: Список репозиториев, возможно с повторами.

        Returns:
            Словарь ``repo -> RepoSnapshot``; каждый репозиторий загружается один раз.
        """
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
        """Загружает релизы репозитория, перехватывая ошибки GitHub API.

        Args:
            repo: Репозиторий в формате ``owner/repo``.

        Returns:
            Список релизов или пустой список при ошибке.
        """
        try:
            return self._client.list_releases(repo, stop_before=self._settings.start_dt)
        except GitHubApiError as exc:
            logger.warning("Не удалось получить релизы %s: %s", repo, exc)
            return []

    def _fetch_advisories(self, repo: str) -> list[RawAdvisory]:
        """Загружает advisories репозитория, перехватывая ошибки GitHub API.

        Args:
            repo: Репозиторий в формате ``owner/repo``.

        Returns:
            Список advisories или пустой список при ошибке.
        """
        try:
            return self._client.list_security_advisories(repo)
        except GitHubApiError as exc:
            logger.warning("Не удалось получить advisories %s: %s", repo, exc)
            return []

    def _fetch_issues(self, repo: str, state: str) -> list[RawIssue]:
        """Загружает issues репозитория, перехватывая ошибки GitHub API.

        Args:
            repo: Репозиторий в формате ``owner/repo``.
            state: Состояние issues (``open`` или ``closed``).

        Returns:
            Список issues или пустой список при ошибке.
        """
        try:
            return self._client.list_issues(repo, state, self._settings.start_date)
        except GitHubApiError as exc:
            logger.warning("Не удалось получить issues %s (%s): %s", repo, state, exc)
            return []


class ReportService:
    """Собирает многопродуктовый отчёт через внедрённые зависимости.

    Attributes:
        _settings: Глобальные настройки отчёта.
        _products: Конфигурации продуктов.
        _client: Клиент GitHub API.
        _translator: Переводчик текстов.
        _rules: Бизнес-правила и текстовые шаблоны отчёта.
    """

    def __init__(
        self,
        settings: Settings,
        products: Sequence[ProductConfig],
        client: GitHubClientProtocol,
        translator: TranslatorProtocol,
        rules: ReportRules | None = None,
    ) -> None:
        """Инициализирует сервис сбора отчёта.

        Args:
            settings: Глобальные настройки отчёта.
            products: Конфигурации продуктов.
            client: Клиент GitHub API.
            translator: Переводчик текстов.
            rules: Бизнес-правила; по умолчанию загружаются из YAML.
        """
        self._settings = settings
        self._products = tuple(products)
        self._client = client
        self._translator = translator
        self._rules = rules or get_report_rules()

    def collect(self) -> ReportData:
        """Выполняет полный цикл сбора, классификации и локализации данных.

        Returns:
            Полный набор данных отчёта по всем продуктам.
        """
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
        localize_report(product_reports, self._translator, rules=self._rules)
        return ReportData(products=product_reports)

    def _build_product_report(
        self,
        product: ProductConfig,
        snapshots: dict[str, RepoSnapshot],
    ) -> ProductReport:
        """Формирует отчёт одного продукта из снимков репозиториев.

        Args:
            product: Конфигурация продукта.
            snapshots: Снимки данных по репозиториям.

        Returns:
            Отчёт продукта с линиями версий, релизами и сводками.
        """
        settings = self._settings
        line_reports = {
            line.line: LineReport(
                line=line.line,
                latest_version=line.initial_latest,
            )
            for line in product.lines
        }
        configured_lines = tuple(line_reports)

        tracking_snapshot = snapshots.get(product.tracking_repo)
        if tracking_snapshot is not None:
            for raw in tracking_snapshot.releases:
                line = line_of_version(raw.tag, configured_lines)
                if not line:
                    continue
                published = parse_github_dt(raw.published_at)
                if published is not None and published > settings.end_dt:
                    continue
                current = line_reports[line]
                normalized = normalize_version(raw.tag)
                published_date = raw.published_at[:10]
                if parse_version(normalized) > parse_version(current.latest_version):
                    current.latest_version = normalized
                    current.latest_release_date = published_date
                elif (
                    parse_version(normalized) == parse_version(current.latest_version)
                    and not current.latest_release_date
                ):
                    current.latest_release_date = published_date

        for line_config in product.lines:
            report = line_reports[line_config.line]
            report.support_matrix = build_support_matrix(
                line_config.used_versions,
                report.latest_version,
                line_config.support_note,
                latest_release_date=report.latest_release_date,
                line=line_config.line,
                rules=self._rules,
            )

        open_by_line: dict[str, list[IssueItem]] = {line: [] for line in line_reports}
        closed_by_line: dict[str, list[IssueItem]] = {line: [] for line in line_reports}
        unassigned_open: list[IssueItem] = []
        unassigned_closed: list[IssueItem] = []
        seen_advisory_urls: set[str] = set()
        seen_issue_urls: set[str] = set()

        for repo in product.release_repos:
            snapshot = snapshots.get(repo)
            if snapshot is None:
                continue
            self._collect_releases(product, repo, snapshot, line_reports)
            self._collect_advisories(
                product,
                repo,
                snapshot,
                configured_lines,
                open_by_line,
                closed_by_line,
                unassigned_open,
                unassigned_closed,
                seen_advisory_urls,
            )
            self._collect_issues(
                product,
                repo,
                configured_lines,
                "open",
                snapshot.issues_open,
                open_by_line,
                unassigned_open,
                seen_issue_urls,
            )
            self._collect_issues(
                product,
                repo,
                configured_lines,
                "closed",
                snapshot.issues_closed,
                closed_by_line,
                unassigned_closed,
                seen_issue_urls,
            )

        limit = settings.max_issues_per_tab
        summary_open = build_summary_items(open_by_line, unassigned_open, limit)
        summary_closed = build_summary_items(closed_by_line, unassigned_closed, limit)
        for line_report in line_reports.values():
            line_report.releases.sort(key=lambda release: release.date, reverse=True)
            line_report.open_items = finalize_items(open_by_line[line_report.line], limit)
            line_report.closed_items = finalize_items(closed_by_line[line_report.line], limit)

        return ProductReport(
            key=product.key,
            title=product.title,
            sheet_prefix=product.sheet_prefix,
            lines=[line_reports[line.line] for line in product.lines],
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
        line_reports: dict[str, LineReport],
    ) -> None:
        """Добавляет релизы репозитория в соответствующие линии версий.

        Args:
            product: Конфигурация продукта.
            repo: Репозиторий-источник релизов.
            snapshot: Снимок данных репозитория.
            line_reports: Отчёты линий версий продукта.
        """
        settings = self._settings
        configured_lines = tuple(line_reports)
        for raw in snapshot.releases:
            if not in_period(raw.published_at, settings.start_dt, settings.end_dt):
                continue
            line = line_of_version(raw.tag, configured_lines)
            if not line:
                continue
            line_reports[line].releases.append(
                Release(
                    repo=repo.split("/")[1],
                    version=raw.tag,
                    date=raw.published_at[:10],
                    url=sanitize_url(raw.html_url),
                    notes=extract_release_notes(raw.body, rules=self._rules),
                    product_key=product.key,
                    line=line,
                )
            )

    def _collect_advisories(
        self,
        product: ProductConfig,
        repo: str,
        snapshot: RepoSnapshot,
        configured_lines: tuple[str, ...],
        open_by_line: dict[str, list[IssueItem]],
        closed_by_line: dict[str, list[IssueItem]],
        unassigned_open: list[IssueItem],
        unassigned_closed: list[IssueItem],
        seen_urls: set[str],
    ) -> None:
        """Классифицирует advisories по линиям версий и статусам Open/Closed.

        Args:
            product: Конфигурация продукта.
            repo: Репозиторий-источник advisories.
            snapshot: Снимок данных репозитория.
            configured_lines: Настроенные линии версий продукта.
            open_by_line: Списки открытых записей по линиям.
            closed_by_line: Списки закрытых записей по линиям.
            unassigned_open: Открытые записи без линии.
            unassigned_closed: Закрытые записи без линии.
            seen_urls: Множество уже обработанных URL/CVE.
        """
        settings = self._settings
        for raw in snapshot.advisories:
            if not in_period(raw.published_at, settings.start_dt, settings.end_dt):
                continue
            url = sanitize_url(raw.html_url)
            key = url or raw.cve_id
            if key in seen_urls:
                continue
            seen_urls.add(key)

            states = advisory_line_states(raw.vulnerabilities, configured_lines)
            item = self._advisory_to_item(product, repo, raw, url, tuple(states))
            if not states:
                if advisory_is_closed(raw.vulnerabilities):
                    unassigned_closed.append(item)
                else:
                    unassigned_open.append(item)
                continue
            for line, is_closed in states.items():
                if is_closed:
                    closed_by_line[line].append(item)
                else:
                    open_by_line[line].append(item)

    def _advisory_to_item(
        self,
        product: ProductConfig,
        repo: str,
        raw: RawAdvisory,
        url: str,
        lines: tuple[str, ...],
    ) -> IssueItem:
        """Преобразует advisory в доменную запись отчёта.

        Args:
            product: Конфигурация продукта.
            repo: Репозиторий-источник.
            raw: Сырые данные advisory.
            url: Проверенная ссылка на advisory.
            lines: Линии версий, затронутые advisory.

        Returns:
            Запись issue/advisory для отчёта.
        """
        return IssueItem(
            id=raw.cve_id,
            component=repo.split("/")[1],
            type=self._rules.issues.security_type,
            severity=raw.severity.capitalize(),
            date=raw.published_at[:10],
            versions=describe_vulnerabilities(raw.vulnerabilities, rules=self._rules),
            title=raw.summary or self._rules.issues.default_advisory_title,
            url=url,
            product_key=product.key,
            lines=lines,
        )

    def _collect_issues(
        self,
        product: ProductConfig,
        repo: str,
        configured_lines: tuple[str, ...],
        state: str,
        raw_issues: Sequence[RawIssue],
        items_by_line: dict[str, list[IssueItem]],
        unassigned: list[IssueItem],
        seen_urls: set[str],
    ) -> None:
        """Классифицирует issues репозитория по линиям версий.

        Args:
            product: Конфигурация продукта.
            repo: Репозиторий-источник issues.
            configured_lines: Настроенные линии версий продукта.
            state: Состояние issues (``open`` или ``closed``).
            raw_issues: Сырые issues репозитория.
            items_by_line: Списки записей по линиям.
            unassigned: Список записей без линии.
            seen_urls: Множество уже обработанных URL/issues.
        """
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

            lines = extract_issue_lines(raw.milestone, raw.labels, configured_lines)
            item = self._issue_to_item(product, repo, raw, target_date, url, lines)
            if not lines:
                unassigned.append(item)
                continue
            for line in lines:
                items_by_line[line].append(item)

    def _issue_to_item(
        self,
        product: ProductConfig,
        repo: str,
        raw: RawIssue,
        target_date: str,
        url: str,
        lines: tuple[str, ...],
    ) -> IssueItem:
        """Преобразует issue в доменную запись отчёта.

        Args:
            product: Конфигурация продукта.
            repo: Репозиторий-источник.
            raw: Сырые данные issue.
            target_date: Дата создания или закрытия для отчёта.
            url: Проверенная ссылка на issue.
            lines: Линии версий issue.

        Returns:
            Запись issue для отчёта.
        """
        item_type, severity = detect_type_and_severity(raw.labels, rules=self._rules)
        return IssueItem(
            id=f"#{raw.number}",
            component=repo.split("/")[1],
            type=item_type,
            severity=severity,
            date=target_date[:10],
            versions=raw.milestone or self._rules.issues.default_milestone,
            title=raw.title,
            url=url,
            product_key=product.key,
            lines=lines,
        )
