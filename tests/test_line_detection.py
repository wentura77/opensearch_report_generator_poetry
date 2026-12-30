from opensearch_report.line_detection import (
    advisory_is_closed,
    advisory_line_states,
    affected_lines_for_range,
    extract_issue_lines,
    line_of_version,
    range_intersects_line,
    version_in_line,
)
from opensearch_report.models import RawVulnerability


def test_version_in_line_supports_major_and_minor_lines() -> None:
    assert version_in_line("v3.5.12", "3.5") is True
    assert version_in_line("v3.5.12", "3.6") is False
    assert version_in_line("v3.5.12", "3") is True
    assert version_in_line("3.5", "3.5") is True
    assert version_in_line("not-version", "3.5") is False


def test_line_of_version_returns_most_specific_configured_line() -> None:
    assert line_of_version("v3.5.12", ("3.5", "3.6")) == "3.5"
    assert line_of_version("v3.6.0", ("3.5", "3.6")) == "3.6"
    assert line_of_version("v3.4.1", ("3.5", "3.6")) == ""
    assert line_of_version("v3.5.12", ("3", "3.5")) == "3.5"
    assert line_of_version("v3.5.12", ("3",)) == "3"


def test_extract_issue_lines_uses_milestone_first() -> None:
    assert extract_issue_lines("3.5.0", ("backport/3.6",), ("3.5", "3.6")) == ("3.5",)
    assert extract_issue_lines("Release 3.6", ("backport/3.5",), ("3.5", "3.6")) == ("3.6",)
    assert extract_issue_lines("4.0.0", ("backport/3.5",), ("3.5", "3.6")) == ()
    assert extract_issue_lines("3.x", (), ("3.5", "3.6")) == ("3.5", "3.6")


def test_extract_issue_lines_falls_back_to_labels_and_multiple_lines() -> None:
    labels = ("backport/3.5", "release-3.6", "priority:p3", "v3.5.2")
    assert extract_issue_lines("", labels, ("3.5", "3.6")) == ("3.5", "3.6")
    assert extract_issue_lines("", labels, ("3",)) == ("3",)
    assert extract_issue_lines("", ("priority:p3",), ("3.5", "3.6")) == ()


def test_extract_issue_lines_keeps_major_line_behavior() -> None:
    assert extract_issue_lines("3.0.0", ("backport/2.x",), ("2", "3")) == ("3",)
    assert extract_issue_lines("Release 2.x", ("backport/3.x",), ("2", "3")) == ("2",)
    labels = ("backport/2.x", "backport/3.0", "priority:p3", "v2.19.0")
    assert extract_issue_lines("", labels, ("2", "3")) == ("2", "3")


def test_range_intersects_line_for_major_and_minor_lines() -> None:
    assert range_intersects_line(">= 2.0.0, < 2.19.1", "2") is True
    assert range_intersects_line(">= 2.0.0, < 2.19.1", "3") is False
    assert range_intersects_line(">= 3.5.0, < 3.5.12", "3.5") is True
    assert range_intersects_line(">= 3.6.0, < 3.7.0", "3.5") is False
    assert range_intersects_line(">= 3.0.0, < 4.0.0", "3.5") is True
    assert range_intersects_line("<= 2.0.0", "2") is True
    assert range_intersects_line("not-a-range", "2") is None


def test_affected_lines_for_range_returns_configured_matches() -> None:
    assert affected_lines_for_range(">= 3.5.0, < 3.6.0", ("3.5", "3.6")) == ("3.5",)
    assert affected_lines_for_range(">= 3.5.0, < 4.0.0", ("3.5", "3.6")) == ("3.5", "3.6")
    assert affected_lines_for_range(">= 2.0.0, < 4.0.0", ("2", "3")) == ("2", "3")
    assert affected_lines_for_range("garbage", ("2", "3")) is None


def test_advisory_line_states_splits_closed_and_open_per_line() -> None:
    vulnerabilities = (
        RawVulnerability(">= 3.5.0, < 3.5.12", "3.5.12"),
        RawVulnerability(">= 3.6.0, < 3.6.18", None),
    )
    assert advisory_line_states(vulnerabilities, ("3.5", "3.6")) == {
        "3.5": True,
        "3.6": False,
    }


def test_advisory_line_states_requires_all_patches_for_line() -> None:
    vulnerabilities = (
        RawVulnerability(">= 3.5.0, < 3.5.12", "3.5.12"),
        RawVulnerability(">= 3.5.10, < 3.5.20", None),
    )
    assert advisory_line_states(vulnerabilities, ("3.5",)) == {"3.5": False}


def test_advisory_line_states_falls_back_to_patched_version_for_unparsed_range() -> None:
    vulnerabilities = (RawVulnerability("see advisory", "3.6.18"),)
    assert advisory_line_states(vulnerabilities, ("3.5", "3.6")) == {"3.6": True}
    assert advisory_line_states(vulnerabilities, ("2", "3")) == {"3": True}


def test_advisory_line_states_returns_empty_for_unassigned() -> None:
    assert advisory_line_states((), ("3.5", "3.6")) == {}
    vulnerabilities = (RawVulnerability("see advisory", None),)
    assert advisory_line_states(vulnerabilities, ("3.5", "3.6")) == {}
    assert advisory_is_closed(vulnerabilities) is False
