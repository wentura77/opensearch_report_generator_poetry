from datetime import datetime, timezone

import pytest

import generate_report as gr


def test_parse_version_compares_numerically():
    assert gr.parse_version("3.10.1") > gr.parse_version("3.9.9")
    assert gr.parse_version("3.10") == (3, 10)
    assert gr.parse_version("3.x") == (3, 0)


def test_detect_type_and_severity_by_labels():
    assert gr.detect_type_and_severity([{"name": "security"}, {"name": "P0"}]) == (
        "Security / CVE",
        "Critical",
    )
    assert gr.detect_type_and_severity([{"name": "enhancement"}]) == ("Enhancement", "Medium")
    assert gr.detect_type_and_severity([{"name": "priority:p3"}]) == ("Bug", "Low")


def test_in_period_handles_boundaries(monkeypatch):
    monkeypatch.setattr(gr.config, "START_DT", datetime(2026, 12, 1, tzinfo=timezone.utc))
    monkeypatch.setattr(
        gr.config,
        "END_DT",
        datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc),
    )
    assert gr.in_period("2026-12-01T00:00:00Z") is True
    assert gr.in_period("2026-12-31T23:59:59.500Z") is True
    assert gr.in_period("2027-01-01T00:00:00Z") is False
    assert gr.in_period("2026-11-30T23:59:59Z") is False
    assert gr.in_period("") is False
    assert gr.in_period("not-a-date") is False


def test_finalize_items_deduplicates_sorts_and_limits(monkeypatch):
    monkeypatch.setattr(gr.config, "MAX_ISSUES_PER_TAB", 2)
    items = [
        {"date": "2026-12-01", "url": "u1"},
        {"date": "2026-12-03", "url": "u2"},
        {"date": "2026-12-02", "url": "u3"},
        {"date": "2026-12-04", "url": "u1"},
    ]
    assert [item["url"] for item in gr._finalize_items(items)] == ["u2", "u3"]


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        ([], ("НЕТ ДАННЫХ", "badge-eol")),
        ([{"severity": "Low"}], ("LOW / НИЗКИЙ", "badge-low")),
        ([{"severity": "Low"}, {"severity": "Medium"}], ("MEDIUM / СРЕДНИЙ", "badge-medium")),
        ([{"severity": "High"}, {"severity": "Critical"}], ("CRITICAL / КРИТИЧЕСКИЙ", "badge-high")),
    ],
)
def test_resolve_max_severity(items, expected):
    assert gr.resolve_max_severity(items) == expected


def test_build_support_matrix_handles_supported_eol_and_missing():
    matrix = gr.build_support_matrix(["2.15", "2.19", "3.0"], {"2": "2.19.9", "3": ""})
    statuses = {row["version"]: row["status"] for row in matrix}
    assert statuses == {
        "2.15": "Не поддерживается",
        "2.19": "На поддержке",
        "3.0": "Нет данных",
    }
    missing_note = matrix[2]["note"]
    assert "3.x" in missing_note


def test_fetch_all_issues_groups_and_finalizes(monkeypatch):
    monkeypatch.setattr(gr.config, "MAX_ISSUES_PER_TAB", 10)

    def fake_advisories(repo):
        item = {
            "date": "2026-12-01",
            "url": f"https://example/{repo}/adv",
            "title": f"adv-{repo}",
            "severity": "High",
        }
        return ([item], [dict(item, url=item["url"] + "-closed")])

    def fake_issues(repo, state):
        return [
            {
                "date": "2026-12-02",
                "url": f"https://example/{repo}/issue-{state}",
                "title": f"issue-{repo}-{state}",
                "severity": "Medium",
            }
        ]

    monkeypatch.setattr(gr, "_fetch_repo_advisories", fake_advisories)
    monkeypatch.setattr(gr, "_fetch_repo_issues", fake_issues)

    core_open, core_closed, dash_open, dash_closed = gr.fetch_all_issues(["core"], ["dash"])
    assert {item["title"] for item in core_open} == {"adv-core", "issue-core-open"}
    assert {item["title"] for item in core_closed} == {"adv-core", "issue-core-closed"}
    assert {item["title"] for item in dash_open} == {"adv-dash", "issue-dash-open"}
    assert {item["title"] for item in dash_closed} == {"adv-dash", "issue-dash-closed"}


def test_localize_report_translates_final_texts_and_fills_release_fallback(monkeypatch):
    calls = []

    def fake_translate_many(texts):
        calls.extend(texts)
        return {text: f"RU:{text}" for text in texts}

    monkeypatch.setattr(gr, "translate_many", fake_translate_many)
    releases = [{"notes": ["Change"]}, {"notes": []}]
    items = [{"title": "Bug title"}]
    gr.localize_report(releases, items)

    assert releases[0]["notes"] == ["RU:Change"]
    assert "Плановый выпуск" in releases[1]["notes"][0]
    assert items[0]["title"] == "RU:Bug title"
    assert calls == ["Change", "Bug title"]


def test_translate_many_deduplicates_without_network(monkeypatch):
    calls = []

    class FakeTranslator:
        def translate(self, text):
            calls.append(text)
            return f"RU:{text}"

    fake = FakeTranslator()
    monkeypatch.setattr(gr, "_get_translator", lambda: fake)
    monkeypatch.setattr(gr.config, "ENABLE_AUTO_TRANSLATE", True)
    monkeypatch.setattr(gr.config, "TRANSLATE_REQUEST_DELAY", 0.0)
    gr._translate_cached.cache_clear()
    try:
        result = gr.translate_many(["a", "b", "a"])
        assert result == {"a": "RU:a", "b": "RU:b"}
        assert sorted(calls) == ["a", "b"]
    finally:
        gr._translate_cached.cache_clear()
