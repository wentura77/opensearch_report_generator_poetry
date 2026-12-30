from opensearch_report.major_detection import (
    advisory_is_closed,
    advisory_major_states,
    affected_majors_for_range,
    extract_issue_majors,
    major_of_version,
    range_intersects_major,
)
from opensearch_report.models import RawVulnerability


def test_major_of_version():
    assert major_of_version("v3.10.1") == "3"
    assert major_of_version("2.19.9") == "2"
    assert major_of_version("") == ""
    assert major_of_version("not-version") == ""


def test_extract_issue_majors_uses_milestone_first():
    assert extract_issue_majors("3.0.0", ["backport/2.x"], ("2", "3")) == ("3",)
    assert extract_issue_majors("Release 2.x", ("backport/3.x",), ("2", "3")) == ("2",)
    assert extract_issue_majors("4.0.0", ("backport/2.x",), ("2", "3")) == ()


def test_extract_issue_majors_falls_back_to_labels_and_supports_multiple():
    labels = ["backport/2.x", "backport/3.0", "priority:p3", "v2.19.0"]
    assert extract_issue_majors("", labels, ("2", "3")) == ("2", "3")
    assert extract_issue_majors("", labels, ("3",)) == ("3",)
    assert extract_issue_majors("", ("priority:p3",), ("2", "3")) == ()


def test_range_intersects_major_common_cases():
    assert range_intersects_major(">= 2.0.0, < 2.19.1", "2") is True
    assert range_intersects_major(">= 2.0.0, < 2.19.1", "3") is False
    assert range_intersects_major(">=3.0.0,<3.10.1", "3") is True
    assert range_intersects_major("< 2.0.0", "2") is False
    assert range_intersects_major("<= 2.0.0", "2") is True
    assert range_intersects_major(">= 3.0.0", "3") is True
    assert range_intersects_major("not-a-range", "2") is None


def test_affected_majors_for_range_returns_configured_matches():
    vulns_range = ">= 2.0.0, < 4.0.0"
    assert affected_majors_for_range(vulns_range, ("2", "3")) == ("2", "3")
    assert affected_majors_for_range(vulns_range, ("3", "4")) == ("3",)
    assert affected_majors_for_range("garbage", ("2", "3")) is None


def test_advisory_major_states_splits_closed_and_open_per_major():
    vulnerabilities = (
        RawVulnerability(">= 2.0.0, < 2.19.1", "2.19.1"),
        RawVulnerability(">= 3.0.0, < 3.10.1", None),
    )
    assert advisory_major_states(vulnerabilities, ("2", "3")) == {"2": True, "3": False}


def test_advisory_major_states_requires_all_patches_for_major():
    vulnerabilities = (
        RawVulnerability(">= 2.0.0, < 2.19.1", "2.19.1"),
        RawVulnerability(">= 2.5.0, < 2.20.0", None),
    )
    assert advisory_major_states(vulnerabilities, ("2",)) == {"2": False}


def test_advisory_major_states_falls_back_to_patched_version_for_unparsed_range():
    vulnerabilities = (RawVulnerability("see advisory", "3.10.1"),)
    assert advisory_major_states(vulnerabilities, ("2", "3")) == {"3": True}


def test_advisory_major_states_returns_empty_for_unassigned():
    assert advisory_major_states((), ("2", "3")) == {}
    vulnerabilities = (RawVulnerability("see advisory", None),)
    assert advisory_major_states(vulnerabilities, ("2", "3")) == {}
    assert advisory_is_closed(vulnerabilities) is False
