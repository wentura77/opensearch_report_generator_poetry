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
class RawVulnerability:
    """Уязвимость внутри security advisory GitHub."""

    vulnerable_range: str
    first_patched_version: str | None


@dataclass(frozen=True, slots=True)
class RawAdvisory:
    """Сырые данные security advisory из GitHub API."""

    published_at: str
    html_url: str
    cve_id: str
    summary: str
    severity: str
    vulnerabilities: tuple[RawVulnerability, ...]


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
    product_key: str = ""
    line: str = ""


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
    product_key: str = ""
    lines: tuple[str, ...] = ()


@dataclass(slots=True)
class SummaryItem:
    """Строка сводной таблицы Open/Closed с подписью линий версий."""

    line: str
    item: IssueItem


@dataclass(slots=True)
class SupportStatus:
    """Строка матрицы поддержки версий."""

    version: str
    status: str
    badge_cls: str
    note: str


@dataclass(slots=True)
class LineReport:
    """Данные отчёта по одной линии версий продукта.

    Attributes:
        line: Идентификатор линии версий.
        latest_version: Последняя известная версия линии.
        latest_release_date: Дата релиза последней версии в формате YYYY-MM-DD.
        support_matrix: Матрица статуса поддержки версий.
        releases: Релизы линии за отчётный период.
        open_items: Открытые записи линии.
        closed_items: Закрытые записи линии.
    """

    line: str
    latest_version: str
    latest_release_date: str = ""
    support_matrix: list[SupportStatus] = field(default_factory=list)
    releases: list[Release] = field(default_factory=list)
    open_items: list[IssueItem] = field(default_factory=list)
    closed_items: list[IssueItem] = field(default_factory=list)

    @property
    def latest_version_label(self) -> str:
        """Возвращает последнюю версию с датой релиза для отображения.

        Returns:
            Строка вида ``3.10.1 (2026-12-17)`` или только версия без даты.
        """
        if self.latest_release_date:
            return f"{self.latest_version} ({self.latest_release_date})"
        return self.latest_version

    def all_items(self) -> list[IssueItem]:
        """Возвращает все записи линии версий."""
        return [*self.open_items, *self.closed_items]


@dataclass(slots=True)
class ProductReport:
    """Данные отчёта по одному продукту."""

    key: str
    title: str
    sheet_prefix: str
    lines: list[LineReport] = field(default_factory=list)
    unassigned_open: list[IssueItem] = field(default_factory=list)
    unassigned_closed: list[IssueItem] = field(default_factory=list)
    summary_open: list[SummaryItem] = field(default_factory=list)
    summary_closed: list[SummaryItem] = field(default_factory=list)

    @property
    def releases(self) -> list[Release]:
        """Все релизы продукта по всем линиям версий."""
        return [release for line in self.lines for release in line.releases]

    def all_items(self) -> list[IssueItem]:
        """Все записи продукта, включая нераспределённые по линиям."""
        items: list[IssueItem] = []
        for line in self.lines:
            items.extend(line.all_items())
        items.extend(self.unassigned_open)
        items.extend(self.unassigned_closed)
        return items


@dataclass(slots=True)
class ReportData:
    """Полный набор данных, необходимый для рендера Excel и PDF."""

    products: list[ProductReport] = field(default_factory=list)

    def all_items(self) -> list[IssueItem]:
        """Возвращает все записи всех продуктов."""
        return [item for product in self.products for item in product.all_items()]

    def all_releases(self) -> list[Release]:
        """Возвращает все релизы всех продуктов."""
        return [release for product in self.products for release in product.releases]
