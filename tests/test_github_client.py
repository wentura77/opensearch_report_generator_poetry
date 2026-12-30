from datetime import datetime, timezone

import pytest

from opensearch_report.errors import GitHubApiError
from opensearch_report.github_client import GitHubClient


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None, invalid_json=False):
        self.status_code = status_code
        self._payload = payload if payload is not None else []
        self.headers = headers or {}
        self._invalid_json = invalid_json

    def json(self):
        if self._invalid_json:
            raise ValueError("bad json")
        return self._payload


class FakeSession:
    def __init__(self, handler):
        self.headers = {}
        self.handler = handler
        self.calls = []
        self.mounted = []

    def mount(self, prefix, adapter):
        self.mounted.append(prefix)

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params or {}), timeout))
        return self.handler(url, params or {})


def make_client(handler, **kwargs):
    sessions = []

    def factory():
        session = FakeSession(handler)
        sessions.append(session)
        return session

    client = GitHubClient(token="secret-token", timeout=5, session_factory=factory, **kwargs)
    return client, sessions


def test_list_releases_parses_and_skips_prerelease_and_draft():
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


def test_list_releases_paginates_and_stops_before_date():
    pages = {
        1: [{"tag_name": "3.2.0", "published_at": "2026-12-20T00:00:00Z"}],
        2: [{"tag_name": "3.1.0", "published_at": "2026-12-10T00:00:00Z"}],
    }
    client, sessions = make_client(
        lambda url, params: FakeResponse(payload=pages.get(params["page"], []))
    )
    releases = client.list_releases(
        "owner/repo",
        per_page=1,
        stop_before=datetime(2026, 12, 15, tzinfo=timezone.utc),
    )
    assert [release.tag for release in releases] == ["3.2.0", "3.1.0"]
    assert [call[1]["page"] for call in sessions[0].calls] == [1, 2]


def test_list_releases_paginates_without_stop_before():
    pages = {
        1: [{"tag_name": "3.2.0", "published_at": "2026-12-20T00:00:00Z"}],
        2: [{"tag_name": "3.1.0", "published_at": "2026-12-10T00:00:00Z"}],
        3: [],
    }
    client, sessions = make_client(
        lambda url, params: FakeResponse(payload=pages.get(params["page"], []))
    )
    releases = client.list_releases("owner/repo", per_page=1)
    assert [release.tag for release in releases] == ["3.2.0", "3.1.0"]
    assert [call[1]["page"] for call in sessions[0].calls] == [1, 2, 3]


def test_pagination_fetches_all_pages():
    pages = {
        1: [{"id": 1}, {"id": 2}],
        2: [{"id": 3}],
    }
    client, sessions = make_client(lambda url, params: FakeResponse(payload=pages[params["page"]]))
    data = client._get_list("https://api.github.com/items", per_page=2)
    assert [item["id"] for item in data] == [1, 2, 3]
    assert [call[1]["page"] for call in sessions[0].calls] == [1, 2]


def test_list_security_advisories_parses_vulnerabilities():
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


def test_list_issues_parses_labels_and_milestone():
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


def test_non_200_response_raises_github_api_error():
    client, _ = make_client(lambda url, params: FakeResponse(status_code=404))
    with pytest.raises(GitHubApiError):
        client.list_releases("owner/repo")


def test_invalid_json_raises_github_api_error():
    client, _ = make_client(lambda url, params: FakeResponse(invalid_json=True))
    with pytest.raises(GitHubApiError):
        client.list_releases("owner/repo")


def test_rate_limit_403_waits_and_retries():
    responses = [
        FakeResponse(status_code=403, headers={"Retry-After": "3", "X-RateLimit-Remaining": "0"}),
        FakeResponse(payload=[{"tag_name": "3.0.0"}]),
    ]
    sleeps = []
    client, _ = make_client(lambda url, params: responses.pop(0), sleep_func=sleeps.append)
    releases = client.list_releases("owner/repo")
    assert len(releases) == 1
    assert sleeps == [3.0]


def test_rate_limit_by_reset_header_without_retry_after(monkeypatch):
    responses = [
        FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1005"}),
        FakeResponse(payload=[{"tag_name": "3.0.0"}]),
    ]
    sleeps = []
    monkeypatch.setattr("opensearch_report.github_client.time.time", lambda: 1000.0)
    client, _ = make_client(lambda url, params: responses.pop(0), sleep_func=sleeps.append)
    releases = client.list_releases("owner/repo")
    assert len(releases) == 1
    assert sleeps == [5.0]


def test_rate_limit_without_reset_headers_uses_default_pause():
    responses = [
        FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0"}),
        FakeResponse(payload=[{"tag_name": "3.0.0"}]),
    ]
    sleeps = []
    client, _ = make_client(lambda url, params: responses.pop(0), sleep_func=sleeps.append)
    client.list_releases("owner/repo")
    assert sleeps == [1.0]


def test_error_on_second_page_raises_github_api_error():
    def handler(url, params):
        if params["page"] == 1:
            return FakeResponse(payload=[{"id": 1}, {"id": 2}])
        return FakeResponse(status_code=500)

    client, _ = make_client(handler)
    with pytest.raises(GitHubApiError, match="HTTP 500"):
        client._get_list("https://api.github.com/items", per_page=2)


def test_empty_page_stops_pagination():
    client, sessions = make_client(lambda url, params: FakeResponse(payload=[]))
    assert client._get_list("https://api.github.com/items", per_page=2) == []
    assert len(sessions[0].calls) == 1


def test_non_list_json_raises_github_api_error():
    client, _ = make_client(lambda url, params: FakeResponse(payload={"message": "error"}))
    with pytest.raises(GitHubApiError, match="JSON-массив"):
        client.list_releases("owner/repo")


def test_malformed_fields_use_defaults():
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


def test_low_rate_limit_warning_is_logged_once(caplog):
    payload = [{"tag_name": "3.0.0"}]
    headers = {"X-RateLimit-Remaining": "1", "X-RateLimit-Reset": "123"}
    client, _ = make_client(lambda url, params: FakeResponse(payload=payload, headers=headers))
    with caplog.at_level("WARNING"):
        client.list_releases("owner/repo")
        client.list_releases("owner/repo")
    low_limit_logs = [record for record in caplog.records if "Лимит GitHub API почти исчерпан" in record.message]
    assert len(low_limit_logs) == 1
