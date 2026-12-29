"""Доменные модели и DTO отчёта."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class RawRelease:
    """Сырые данные релиза, извлечённые из ответа GitHub API."""

    tag: str
    published_at: str
    html_url: str
    body: str


@dataclass(frozen=True, slots=True)
class RawAdvisory:
    """Сырые данные security advisory из GitHub API."""

    published_at: str
    html_url: str
    cve_id: str
    summary: str
    severity: str
    vulnerable_range: str
    first_patched_version: str | None


@dataclass(frozen=True, slots=True)
class RawIssue:
    """Сырые данные issue из GitHub API."""

    number: int
    html_url: str
    title: str
    created_at: str
    closed_at: str
    milestone: str
    labels: tuple[str, ...]
    is_pull_request: bool


@dataclass(slots=True)
class Release:
    """Релиз, включаемый в отчёт."""

    repo: str
    version: str
    date: str
    url: str
    notes: list[str]


@dataclass(slots=True)
class IssueItem:
    """Запись вкладки отчёта (issue или security advisory)."""

    id: str
    component: str
    type: str
    severity: str
    date: str
    versions: str
    title: str
    url: str


@dataclass(slots=True)
class SupportStatus:
    """Строка матрицы поддержки версий."""

    version: str
    status: str
    badge_cls: str
    note: str


@dataclass(slots=True)
class ReportData:
    """Полный набор данных, необходимый для рендера Excel и PDF."""

    releases: list[Release] = field(default_factory=list)
    os_open: list[IssueItem] = field(default_factory=list)
    os_closed: list[IssueItem] = field(default_factory=list)
    dash_open: list[IssueItem] = field(default_factory=list)
    dash_closed: list[IssueItem] = field(default_factory=list)
    latest_by_branch: dict[str, str] = field(default_factory=dict)
    support_matrix: list[SupportStatus] = field(default_factory=list)

    def all_items(self) -> list[IssueItem]:
        """Возвращает все записи всех вкладок."""
        return [*self.os_open, *self.os_closed, *self.dash_open, *self.dash_closed]
