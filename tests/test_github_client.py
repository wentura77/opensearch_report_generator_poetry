import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import cast

import pytest
import requests

from opensearch_report.errors import GitHubApiError
from opensearch_report.github_client import GitHubClient

Params = dict[str, str | int]


class FakeResponse:
    """Тестовый HTTP-ответ GitHub с настраиваемыми телом и заголовками."""

    def __init__(
        self,
        status_code: int = 200,
        payload: object | None = None,
        headers: dict[str, str] | None = None,
        invalid_json: bool = False,
    ) -> None:
        """Инициализирует тестовый ответ.

        Args:
            status_code: HTTP-статус ответа.
            payload: Тело ответа для ``json()``.
            headers: HTTP-заголовки.
            invalid_json: Имитировать ошибку разбора JSON.
        """
        self.status_code = status_code
        self._payload: object = payload if payload is not None else []
        self.headers: dict[str, str] = headers or {}
        self._invalid_json = invalid_json

    def json(self) -> object:
        """Возвращает тело ответа или имитирует ошибку парсинга.

        Returns:
            Разобранное тело ответа.

        Raises:
            ValueError: Если задан режим некорректного JSON.
        """
        if self._invalid_json:
            raise ValueError("bad json")
        return self._payload


Handler = Callable[[str, Params], FakeResponse]


class FakeSession:
    """Тестовая HTTP-сессия, перенаправляющая запросы в handler."""

    def __init__(self, handler: Handler) -> None:
        """Инициализирует тестовую сессию.

        Args:
            handler: Функция, возвращающая ответ на запрос.
        """
        self.headers: dict[str, str] = {}
        self.handler = handler
        self.calls: list[tuple[str, Params, int | None]] = []
        self.mounted: list[str] = []

    def mount(self, prefix: str, adapter: object) -> None:
        """Запоминает префикс смонтированного адаптера.

        Args:
            prefix: Префикс URL.
            adapter: HTTP-адаптер.
        """
        self.mounted.append(prefix)

    def get(
        self,
        url: str,
        params: Mapping[str, str | int] | None = None,
        timeout: int | None = None,
    ) -> FakeResponse:
        """Выполняет GET-запрос через handler.

        Args:
            url: URL запроса.
            params: Query-параметры запроса.
            timeout: Таймаут запроса в секундах.

        Returns:
            Тестовый HTTP-ответ.
        """
        query = dict(params or {})
        self.calls.append((url, query, timeout))
        return self.handler(url, query)


def make_client(
    handler: Handler,
    sleep_func: Callable[[float], None] = time.sleep,
) -> tuple[GitHubClient, list[FakeSession]]:
    """Создаёт клиент GitHub API с тестовой сессией.

    Args:
        handler: Функция, возвращающая ответ на запрос.
        sleep_func: Функция паузы при rate limit.

    Returns:
        Пару «клиент, список созданных тестовых сессий».
    """
    sessions: list[FakeSession] = []

    def factory() -> requests.Session:
        session = FakeSession(handler)
        sessions.append(session)
        return cast(requests.Session, session)

    client = GitHubClient(
        token="secret-token",
        timeout=5,
        session_factory=factory,
        sleep_func=sleep_func,
    )
    return client, sessions


def test_list_releases_parses_and_skips_prerelease_and_draft() -> None:
    """Проверяет разбор релизов и пропуск prerelease/draft."""
    payload = [
        {"tag_name": "v3.0.0", "published_at": "2026-12-01T00:00:00Z", "html_url": "https://x", "body": "- fix"},
        {"tag_name": "3.1.0", "prerelease": True},
        {"tag_name": "3.2.0", "draft": True},
    ]
    client, sessions = make_client(lambda url, params: FakeResponse(payload=payload))
    releases = client.list_releases("owner/repo")
    assert len(releases) == 1
    assert releases[0].tag == "3.0.0"
    assert releases[0].body == "- fix"
    assert sessions[0].headers["Authorization"] == "Bearer secret-token"


def test_list_releases_paginates_and_stops_before_date() -> None:
    """Проверяет пагинацию с остановкой при достижении даты среза."""
    pages: dict[int, list[dict[str, object]]] = {
        1: [{"tag_name": "3.2.0", "published_at": "2026-12-20T00:00:00Z"}],
        2: [{"tag_name": "3.1.0", "published_at": "2026-12-10T00:00:00Z"}],
    }
    client, sessions = make_client(
        lambda url, params: FakeResponse(payload=pages.get(int(params["page"]), []))
    )
    releases = client.list_releases(
        "owner/repo",
        per_page=1,
        stop_before=datetime(2026, 12, 15, tzinfo=timezone.utc),
    )
    assert [release.tag for release in releases] == ["3.2.0", "3.1.0"]
    assert [call[1]["page"] for call in sessions[0].calls] == [1, 2]


def test_list_releases_paginates_without_stop_before() -> None:
    """Проверяет пагинацию до неполной страницы без stop_before."""
    pages: dict[int, list[dict[str, object]]] = {
        1: [{"tag_name": "3.2.0", "published_at": "2026-12-20T00:00:00Z"}],
        2: [{"tag_name": "3.1.0", "published_at": "2026-12-10T00:00:00Z"}],
        3: [],
    }
    client, sessions = make_client(
        lambda url, params: FakeResponse(payload=pages.get(int(params["page"]), []))
    )
    releases = client.list_releases("owner/repo", per_page=1)
    assert [release.tag for release in releases] == ["3.2.0", "3.1.0"]
    assert [call[1]["page"] for call in sessions[0].calls] == [1, 2, 3]


def test_pagination_fetches_all_pages() -> None:
    """Проверяет объединение данных нескольких страниц."""
    pages: dict[int, list[dict[str, object]]] = {
        1: [{"id": 1}, {"id": 2}],
        2: [{"id": 3}],
    }
    client, sessions = make_client(
        lambda url, params: FakeResponse(payload=pages[int(params["page"])])
    )
    data = client._get_list("https://api.github.com/items", per_page=2)
    assert [item["id"] for item in data] == [1, 2, 3]
    assert [call[1]["page"] for call in sessions[0].calls] == [1, 2]


def test_list_security_advisories_parses_vulnerabilities() -> None:
    """Проверяет разбор advisories и вложенных уязвимостей."""
    payload = [
        {
            "published_at": "2026-12-05T00:00:00Z",
            "html_url": "https://adv",
            "cve_id": "CVE-1",
            "summary": "Summary",
            "severity": "high",
            "vulnerabilities": [
                {
                    "vulnerable_version_range": ">=2.0.0",
                    "first_patched_version": "2.19.1",
                }
            ],
        }
    ]
    client, _ = make_client(lambda url, params: FakeResponse(payload=payload))
    advisories = client.list_security_advisories("owner/repo")
    assert len(advisories) == 1
    assert advisories[0].cve_id == "CVE-1"
    assert len(advisories[0].vulnerabilities) == 1
    assert advisories[0].vulnerabilities[0].first_patched_version == "2.19.1"
    assert advisories[0].vulnerabilities[0].vulnerable_range == ">=2.0.0"


def test_list_issues_parses_labels_and_milestone() -> None:
    """Проверяет разбор issues, labels, milestone и признака pull request."""
    payload = [
        {
            "number": 5,
            "html_url": "https://issue",
            "title": "Issue title",
            "created_at": "2026-12-01T00:00:00Z",
            "closed_at": None,
            "milestone": {"title": "3.3"},
            "labels": [{"name": "bug"}, {"name": "high"}],
            "pull_request": {"url": "https://pr"},
        }
    ]
    client, _ = make_client(lambda url, params: FakeResponse(payload=payload))
    issues = client.list_issues("owner/repo", "open", "2026-12-01T00:00:00Z")
    assert len(issues) == 1
    assert issues[0].number == 5
    assert issues[0].labels == ("bug", "high")
    assert issues[0].milestone == "3.3"
    assert issues[0].is_pull_request is True


def test_non_200_response_raises_github_api_error() -> None:
    """Проверяет исключение при неожиданном HTTP-статусе."""
    client, _ = make_client(lambda url, params: FakeResponse(status_code=404))
    with pytest.raises(GitHubApiError):
        client.list_releases("owner/repo")


def test_invalid_json_raises_github_api_error() -> None:
    """Проверяет исключение при некорректном JSON от API."""
    client, _ = make_client(lambda url, params: FakeResponse(invalid_json=True))
    with pytest.raises(GitHubApiError):
        client.list_releases("owner/repo")


def test_rate_limit_403_waits_and_retries() -> None:
    """Проверяет паузу и повтор после 403 с Retry-After."""
    responses = [
        FakeResponse(status_code=403, headers={"Retry-After": "3", "X-RateLimit-Remaining": "0"}),
        FakeResponse(payload=[{"tag_name": "3.0.0"}]),
    ]
    sleeps: list[float] = []
    client, _ = make_client(lambda url, params: responses.pop(0), sleep_func=sleeps.append)
    releases = client.list_releases("owner/repo")
    assert len(releases) == 1
    assert sleeps == [3.0]


def test_rate_limit_by_reset_header_without_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проверяет расчёт паузы по заголовку X-RateLimit-Reset."""
    responses = [
        FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1005"}),
        FakeResponse(payload=[{"tag_name": "3.0.0"}]),
    ]
    sleeps: list[float] = []
    monkeypatch.setattr("opensearch_report.github_client.time.time", lambda: 1000.0)
    client, _ = make_client(lambda url, params: responses.pop(0), sleep_func=sleeps.append)
    releases = client.list_releases("owner/repo")
    assert len(releases) == 1
    assert sleeps == [5.0]


def test_rate_limit_without_reset_headers_uses_default_pause() -> None:
    """Проверяет паузу по умолчанию при отсутствии заголовков сброса."""
    responses = [
        FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0"}),
        FakeResponse(payload=[{"tag_name": "3.0.0"}]),
    ]
    sleeps: list[float] = []
    client, _ = make_client(lambda url, params: responses.pop(0), sleep_func=sleeps.append)
    client.list_releases("owner/repo")
    assert sleeps == [1.0]


def test_error_on_second_page_raises_github_api_error() -> None:
    """Проверяет исключение при ошибке на второй странице пагинации."""

    def handler(url: str, params: Params) -> FakeResponse:
        """Возвращает успешную первую страницу и ошибочную вторую.

        Args:
            url: URL запроса.
            params: Query-параметры запроса.

        Returns:
            Тестовый HTTP-ответ.
        """
        if params["page"] == 1:
            return FakeResponse(payload=[{"id": 1}, {"id": 2}])
        return FakeResponse(status_code=500)

    client, _ = make_client(handler)
    with pytest.raises(GitHubApiError, match="HTTP 500"):
        client._get_list("https://api.github.com/items", per_page=2)


def test_empty_page_stops_pagination() -> None:
    """Проверяет остановку пагинации на пустой странице."""
    client, sessions = make_client(lambda url, params: FakeResponse(payload=[]))
    assert client._get_list("https://api.github.com/items", per_page=2) == []
    assert len(sessions[0].calls) == 1


def test_non_list_json_raises_github_api_error() -> None:
    """Проверяет исключение, если JSON-ответ не является массивом."""
    client, _ = make_client(lambda url, params: FakeResponse(payload={"message": "error"}))
    with pytest.raises(GitHubApiError, match="JSON-массив"):
        client.list_releases("owner/repo")


def test_malformed_fields_use_defaults() -> None:
    """Проверяет значения по умолчанию для некорректных полей advisory."""
    payload = [
        {
            "published_at": "2026-12-05T00:00:00Z",
            "html_url": "https://adv",
            "ghsa_id": "GHSA-1",
            "vulnerabilities": "not-a-list",
            "severity": 123,
        }
    ]
    client, _ = make_client(lambda url, params: FakeResponse(payload=payload))
    advisories = client.list_security_advisories("owner/repo")
    assert len(advisories) == 1
    assert advisories[0].cve_id == "GHSA-1"
    assert advisories[0].severity == "medium"
    assert advisories[0].vulnerabilities == ()


def test_low_rate_limit_warning_is_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    """Проверяет однократное логирование предупреждения о низком лимите."""
    payload = [{"tag_name": "3.0.0"}]
    headers = {"X-RateLimit-Remaining": "1", "X-RateLimit-Reset": "123"}
    client, _ = make_client(lambda url, params: FakeResponse(payload=payload, headers=headers))
    with caplog.at_level("WARNING"):
        client.list_releases("owner/repo")
        client.list_releases("owner/repo")
    low_limit_logs = [
        record for record in caplog.records if "Лимит GitHub API почти исчерпан" in record.message
    ]
    assert len(low_limit_logs) == 1
