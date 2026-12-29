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
    assert advisories[0].first_patched_version == "2.19.1"
    assert advisories[0].vulnerable_range == ">=2.0.0"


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
