"""Клиент GitHub REST API: сетевые вызовы, ретраи и разбор ответов в DTO."""

import logging
import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import cast

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from opensearch_report.errors import GitHubApiError
from opensearch_report.models import RawAdvisory, RawIssue, RawRelease, RawVulnerability

logger = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com"
DEFAULT_PER_PAGE = 100
DEFAULT_MAX_PAGES = 10
RATE_LIMIT_MAX_WAIT_SECONDS = 60.0


def _as_mapping(value: object) -> Mapping[str, object]:
    """Приводит значение к словарю, возвращая пустой словарь для иных типов.

    Args:
        value: Проверяемое значение из JSON.

    Returns:
        Исходный словарь или пустой словарь.
    """
    return cast(Mapping[str, object], value) if isinstance(value, dict) else {}


def _as_list(value: object) -> list[object]:
    """Приводит значение к списку, возвращая пустой список для иных типов.

    Args:
        value: Проверяемое значение из JSON.

    Returns:
        Исходный список или пустой список.
    """
    return value if isinstance(value, list) else []


def _as_str(data: Mapping[str, object], key: str, default: str = "") -> str:
    """Извлекает строковое поле из словаря с значением по умолчанию.

    Args:
        data: Словарь с данными.
        key: Имя поля.
        default: Значение, если поле отсутствует или не является строкой.

    Returns:
        Строковое значение поля или значение по умолчанию.
    """
    value = data.get(key)
    return value if isinstance(value, str) else default


def _as_int(data: Mapping[str, object], key: str, default: int = 0) -> int:
    """Извлекает целочисленное поле из словаря с значением по умолчанию.

    Args:
        data: Словарь с данными.
        key: Имя поля.
        default: Значение, если поле отсутствует или не является целым.

    Returns:
        Целочисленное значение поля или значение по умолчанию.
    """
    value = data.get(key)
    return value if isinstance(value, int) else default


def _as_bool(data: Mapping[str, object], key: str) -> bool:
    """Преобразует поле словаря к булеву значению.

    Args:
        data: Словарь с данными.
        key: Имя поля.

    Returns:
        Истинность значения поля.
    """
    return bool(data.get(key))


def _parse_json_list(response: requests.Response) -> list[Mapping[str, object]]:
    """Разбирает JSON-массив из HTTP-ответа GitHub.

    Args:
        response: HTTP-ответ requests.

    Returns:
        Список словарей; не-словарные элементы пропускаются.

    Raises:
        GitHubApiError: Если тело ответа не является корректным JSON-массивом.
    """
    try:
        data = response.json()
    except ValueError as exc:
        raise GitHubApiError(f"Некорректный JSON от GitHub API: {exc}") from exc
    if not isinstance(data, list):
        raise GitHubApiError("Ожидался JSON-массив от GitHub API")
    return [_as_mapping(item) for item in data if isinstance(item, dict)]


def _is_before(value: str, boundary: datetime) -> bool:
    """Проверяет, что ISO 8601 дата строго раньше заданной границы.

    Args:
        value: Строка даты и времени.
        boundary: Граница сравнения в timezone-aware datetime.

    Returns:
        ``True``, если дата разобрана и раньше границы, иначе ``False``.
    """
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc) < boundary


class GitHubClient:
    """Потокобезопасный клиент GitHub REST API.

    Использует отдельные HTTP-сессии на поток, повторные попытки при
    временных сбоях и паузу при исчерпании rate limit.

    Attributes:
        _token: Токен GitHub для заголовка Authorization.
        _timeout: Таймаут HTTP-запроса в секундах.
        _session_factory: Фабрика объектов ``requests.Session``.
        _sleep: Функция ожидания для пауз rate limit.
        _session_local: Thread-local хранилище HTTP-сессий.
        _warn_lock: Блокировка для однократного предупреждения о лимите.
        _is_low_limit_warned: Флаг уже выданного предупреждения.
    """

    def __init__(
        self,
        token: str,
        timeout: int = 15,
        session_factory: Callable[[], requests.Session] | None = None,
        sleep_func: Callable[[float], None] = time.sleep,
    ) -> None:
        """Инициализирует клиент GitHub API.

        Args:
            token: Токен GitHub; пустая строка означает анонимные запросы.
            timeout: Таймаут HTTP-запроса в секундах.
            session_factory: Фабрика HTTP-сессии для тестирования.
            sleep_func: Функция паузы для тестирования rate limit.
        """
        self._token = token
        self._timeout = timeout
        self._session_factory = session_factory or requests.Session
        self._sleep = sleep_func
        self._session_local = threading.local()
        self._warn_lock = threading.Lock()
        self._is_low_limit_warned = False

    def _get_session(self) -> requests.Session:
        """Возвращает thread-local HTTP-сессию, создавая её при необходимости.

        Returns:
            Настроенная сессия ``requests.Session`` с ретраями.
        """
        session = getattr(self._session_local, "session", None)
        if session is None:
            session = self._session_factory()
            headers = {"Accept": "application/vnd.github+json"}
            if self._token:
                headers["Authorization"] = f"Bearer {self._token}"
            session.headers.update(headers)
            retry = Retry(
                total=3,
                backoff_factor=1,
                status_forcelist=(429, 500, 502, 503, 504),
                allowed_methods=frozenset(["GET"]),
                respect_retry_after_header=True,
            )
            adapter = HTTPAdapter(max_retries=retry)
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            self._session_local.session = session
        return session

    @staticmethod
    def _is_rate_limited(response: requests.Response) -> bool:
        """Определяет, что ответ GitHub сигнализирует об исчерпании лимита.

        Args:
            response: HTTP-ответ GitHub.

        Returns:
            ``True`` при наличии ``Retry-After`` или нулевом остатке лимита.
        """
        if "Retry-After" in response.headers:
            return True
        return response.headers.get("X-RateLimit-Remaining") == "0"

    def _rate_limit_wait(self, response: requests.Response) -> float:
        """Вычисляет длительность паузы перед повтором после rate limit.

        Args:
            response: HTTP-ответ GitHub с заголовками лимита.

        Returns:
            Пауза в секундах в пределах допустимого максимума.
        """
        retry_after = response.headers.get("Retry-After")
        if retry_after is not None:
            try:
                return max(1.0, min(float(retry_after), RATE_LIMIT_MAX_WAIT_SECONDS))
            except ValueError:
                pass
        reset = response.headers.get("X-RateLimit-Reset")
        if reset is not None:
            try:
                wait = float(reset) - time.time()
                return max(1.0, min(wait, RATE_LIMIT_MAX_WAIT_SECONDS))
            except ValueError:
                pass
        return 1.0

    def _warn_if_low_limit(self, response: requests.Response) -> None:
        """Однократно предупреждает о почти исчерпанном лимите GitHub API.

        Args:
            response: HTTP-ответ GitHub.
        """
        remaining = response.headers.get("X-RateLimit-Remaining")
        if remaining is None or not remaining.isdigit() or int(remaining) > 1:
            return
        with self._warn_lock:
            if self._is_low_limit_warned:
                return
            self._is_low_limit_warned = True
        logger.warning(
            "Лимит GitHub API почти исчерпан (осталось %s, reset=%s). Задайте GITHUB_TOKEN.",
            remaining,
            response.headers.get("X-RateLimit-Reset", "?"),
        )

    def _request(
        self,
        url: str,
        params: Mapping[str, str | int] | None = None,
    ) -> requests.Response:
        """Выполняет GET-запрос с обработкой rate limit.

        Args:
            url: Абсолютный URL запроса.
            params: Необязательные query-параметры.

        Returns:
            HTTP-ответ GitHub.
        """
        session = self._get_session()
        query = dict(params) if params else None
        response = session.get(url, params=query, timeout=self._timeout)
        if response.status_code == 403 and self._is_rate_limited(response):
            wait_seconds = self._rate_limit_wait(response)
            logger.warning("GitHub API rate limit: пауза %.1f с перед повтором", wait_seconds)
            self._sleep(wait_seconds)
            response = session.get(url, params=query, timeout=self._timeout)
        self._warn_if_low_limit(response)
        return response

    def _get_list(
        self,
        url: str,
        params: Mapping[str, str | int] | None = None,
        per_page: int = DEFAULT_PER_PAGE,
        max_pages: int = DEFAULT_MAX_PAGES,
    ) -> list[Mapping[str, object]]:
        """Загружает все страницы списочного ответа GitHub API.

        Args:
            url: Абсолютный URL ресурса.
            params: Базовые query-параметры запроса.
            per_page: Размер страницы.
            max_pages: Максимальное количество загружаемых страниц.

        Returns:
            Объединённый список JSON-объектов со всех страниц.

        Raises:
            GitHubApiError: При неожиданном HTTP-статусе или некорректном JSON.
        """
        results: list[Mapping[str, object]] = []
        base_params = dict(params or {})
        for page in range(1, max_pages + 1):
            query = {**base_params, "per_page": per_page, "page": page}
            response = self._request(url, query)
            if response.status_code != 200:
                raise GitHubApiError(f"GitHub API вернул HTTP {response.status_code} для {url}")
            data = _parse_json_list(response)
            if not data:
                break
            results.extend(data)
            if len(data) < per_page:
                break
        return results

    def list_releases(
        self,
        repo: str,
        per_page: int = 100,
        max_pages: int = 3,
        stop_before: datetime | None = None,
    ) -> list[RawRelease]:
        """Возвращает релизы репозитория постранично с ранней остановкой.

        Args:
            repo: Репозиторий в формате ``owner/repo``.
            per_page: Размер страницы GitHub API.
            max_pages: Максимальное количество страниц.
            stop_before: Дата, при встрече более старого релиза загрузка прекращается.

        Returns:
            Список релизов без prerelease и draft.

        Raises:
            GitHubApiError: При ошибке HTTP-запроса или разбора ответа.
        """
        url = f"{GITHUB_API}/repos/{repo}/releases"
        releases: list[RawRelease] = []
        for page in range(1, max_pages + 1):
            response = self._request(url, {"per_page": per_page, "page": page})
            if response.status_code != 200:
                raise GitHubApiError(f"GitHub API вернул HTTP {response.status_code} для {url}")
            raw_items = _parse_json_list(response)
            if not raw_items:
                break
            has_older_release = False
            for item in raw_items:
                if _as_bool(item, "prerelease") or _as_bool(item, "draft"):
                    continue
                published_at = _as_str(item, "published_at")
                if stop_before is not None and _is_before(published_at, stop_before):
                    has_older_release = True
                releases.append(
                    RawRelease(
                        tag=_as_str(item, "tag_name").lstrip("v"),
                        published_at=published_at,
                        html_url=_as_str(item, "html_url"),
                        body=_as_str(item, "body"),
                    )
                )
            if has_older_release or len(raw_items) < per_page:
                break
        return releases

    def list_security_advisories(self, repo: str) -> list[RawAdvisory]:
        """Возвращает все security advisories репозитория с пагинацией.

        Args:
            repo: Репозиторий в формате ``owner/repo``.

        Returns:
            Список advisory вместе со всеми уязвимостями.

        Raises:
            GitHubApiError: При ошибке HTTP-запроса или разбора ответа.
        """
        url = f"{GITHUB_API}/repos/{repo}/security-advisories"
        advisories = []
        for item in self._get_list(url):
            parsed_vulnerabilities = []
            for raw_vuln in _as_list(item.get("vulnerabilities")):
                vuln = _as_mapping(raw_vuln)
                parsed_vulnerabilities.append(
                    RawVulnerability(
                        vulnerable_range=_as_str(vuln, "vulnerable_version_range", "см. бюллетень"),
                        first_patched_version=_as_str(vuln, "first_patched_version") or None,
                    )
                )
            advisories.append(
                RawAdvisory(
                    published_at=_as_str(item, "published_at"),
                    html_url=_as_str(item, "html_url"),
                    cve_id=_as_str(item, "cve_id") or _as_str(item, "ghsa_id"),
                    summary=_as_str(item, "summary"),
                    severity=_as_str(item, "severity", "medium"),
                    vulnerabilities=tuple(parsed_vulnerabilities),
                )
            )
        return advisories

    def list_issues(self, repo: str, state: str, since: str) -> list[RawIssue]:
        """Возвращает issues репозитория в заданном состоянии.

        Args:
            repo: Репозиторий в формате ``owner/repo``.
            state: Состояние issues (``open`` или ``closed``).
            since: Начальная дата фильтра обновлений в ISO 8601.

        Returns:
            Список issues, включая pull request для последующей фильтрации.

        Raises:
            GitHubApiError: При ошибке HTTP-запроса или разбора ответа.
        """
        url = f"{GITHUB_API}/repos/{repo}/issues"
        params = {"state": state, "since": since, "sort": "updated", "direction": "desc"}
        issues = []
        for item in self._get_list(url, params=params):
            labels = []
            for label in _as_list(item.get("labels")):
                label_name = _as_str(_as_mapping(label), "name")
                if label_name:
                    labels.append(label_name)
            milestone = _as_mapping(item.get("milestone"))
            issues.append(
                RawIssue(
                    number=_as_int(item, "number"),
                    html_url=_as_str(item, "html_url"),
                    title=_as_str(item, "title"),
                    created_at=_as_str(item, "created_at"),
                    closed_at=_as_str(item, "closed_at"),
                    milestone=_as_str(milestone, "title"),
                    labels=tuple(labels),
                    is_pull_request="pull_request" in item,
                )
            )
        return issues
