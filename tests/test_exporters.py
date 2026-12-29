from pathlib import Path

import openpyxl

import config
from opensearch_report.excel_exporter import export_excel
from opensearch_report.models import IssueItem, Release, ReportData, SupportStatus
from opensearch_report.pdf_exporter import export_pdf, render_report_html

BASE_ENV = {
    "RELEASE_REPOS": "opensearch-project/OpenSearch,opensearch-project/OpenSearch-Dashboards",
    "DASHBOARDS_REPOS": "opensearch-project/OpenSearch-Dashboards",
    "VERSION_TRACKING_REPO": "opensearch-project/OpenSearch",
}
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def make_data():
    return ReportData(
        releases=[Release("OpenSearch", "2.19.9", "2026-12-16", "https://example/release", ["Пункт changelog"])],
        os_open=[
            IssueItem(
                "#1",
                "OpenSearch",
                "Bug",
                "High",
                "2026-12-01",
                "3.3",
                "<script>alert(1)</script> & bug",
                "https://example.com/?a=1&b=2",
            )
        ],
        os_closed=[],
        dash_open=[],
        dash_closed=[],
        latest_by_branch={"2": "2.19.9"},
        support_matrix=[SupportStatus("2.19", "На поддержке", "badge-ok", "Актуальная ветка")],
    )


def test_render_html_escapes_untrusted_titles_and_urls():
    settings = config.load_settings(BASE_ENV)
    html = render_report_html(make_data(), settings, TEMPLATES_DIR, generated_at="2026-12-29 00:00 UTC")
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; bug" in html
    assert "<script>alert(1)</script>" not in html
    assert "https://example.com/?a=1&amp;b=2" in html


def test_export_excel_creates_five_sheets_and_rows(tmp_path):
    settings = config.load_settings(BASE_ENV)
    xlsx_path = tmp_path / "report.xlsx"
    export_excel(xlsx_path, make_data(), settings)

    workbook = openpyxl.load_workbook(xlsx_path)
    assert workbook.sheetnames == [
        "Overview",
        "OpenSearch-Open",
        "OpenSearch-Closed",
        "OpenSearchDashboard-Open",
        "OpenSearchDashboard-Closed",
    ]
    issue_sheet = workbook["OpenSearch-Open"]
    assert issue_sheet["A1"].value == "ID / CVE"
    assert issue_sheet["A2"].value == "#1"
    assert issue_sheet["G2"].value == "<script>alert(1)</script> & bug"
    overview = workbook["Overview"]
    assert "Декабрь 2026" in overview["A1"].value


def test_export_pdf_creates_non_empty_pdf(tmp_path):
    settings = config.load_settings(BASE_ENV)
    html_path = tmp_path / "report.html"
    pdf_path = tmp_path / "report.pdf"
    export_pdf(html_path, pdf_path, make_data(), settings, TEMPLATES_DIR)

    assert html_path.exists()
    assert pdf_path.exists()
    assert pdf_path.stat().st_size > 1000
    assert pdf_path.read_bytes().startswith(b"%PDF")
