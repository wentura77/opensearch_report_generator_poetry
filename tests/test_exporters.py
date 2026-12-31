from pathlib import Path

import openpyxl
import weasyprint

import config
from report_generator.excel_exporter import export_excel
from report_generator.models import (
    IssueItem,
    LineReport,
    ProductReport,
    Release,
    ReportData,
    SummaryItem,
    SupportStatus,
)
from report_generator.pdf_exporter import export_pdf, render_report_html

BASE_ENV = {
    "PRODUCTS_FILE": "products.d",
}
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def make_data() -> ReportData:
    open_item = IssueItem(
        "#1",
        "OpenSearch",
        "Bug",
        "High",
        "2026-12-01",
        "3.3",
        "<script>alert(1)</script> & bug",
        "https://example.com/?a=1&b=2",
        product_key="opensearch",
        lines=("3",),
    )
    other_item = IssueItem(
        "#2",
        "OpenSearch",
        "Bug",
        "Low",
        "2026-12-02",
        "",
        "Unassigned issue",
        "https://example.com/other",
        product_key="opensearch",
    )
    closed_item = IssueItem(
        "#3",
        "OpenSearch",
        "Enhancement",
        "Medium",
        "2026-12-03",
        "2.19",
        "Closed issue",
        "https://example.com/closed",
        product_key="opensearch",
        lines=("2",),
    )
    return ReportData(
        products=[
            ProductReport(
                key="opensearch",
                title="OpenSearch",
                sheet_prefix="OpenSearch",
                lines=[
                    LineReport(
                        line="2",
                        latest_version="2.19.9",
                        latest_release_date="2026-12-16",
                        support_matrix=[
                            SupportStatus("2.19", "На поддержке", "badge-ok", "Актуальная ветка")
                        ],
                        releases=[
                            Release(
                                repo="OpenSearch",
                                version="2.19.9",
                                date="2026-12-16",
                                url="https://example/release",
                                notes=["Пункт changelog"],
                                product_key="opensearch",
                                line="2",
                            )
                        ],
                        closed_items=[closed_item],
                    ),
                    LineReport(
                        line="3",
                        latest_version="3.10.1",
                        latest_release_date="2026-12-17",
                        support_matrix=[
                            SupportStatus("3.10", "На поддержке", "badge-ok", "Актуальная ветка")
                        ],
                        open_items=[open_item],
                    ),
                ],
                unassigned_open=[other_item],
                summary_open=[
                    SummaryItem("3", open_item),
                    SummaryItem("Other", other_item),
                ],
                summary_closed=[SummaryItem("2", closed_item)],
            ),
            ProductReport(
                key="dashboards",
                title="OpenSearch Dashboards",
                sheet_prefix="Dashboards",
                lines=[
                    LineReport(
                        line="3",
                        latest_version="3.10.1",
                        latest_release_date="2026-12-17",
                    ),
                ],
            ),
        ]
    )


def test_render_html_escapes_untrusted_titles_and_urls() -> None:
    settings = config.load_settings(BASE_ENV)
    html = render_report_html(make_data(), settings, TEMPLATES_DIR, generated_at="2026-12-29 00:00 UTC")
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; bug" in html
    assert "<script>alert(1)</script>" not in html
    assert "https://example.com/?a=1&amp;b=2" in html
    assert "OpenSearch 3.x" in html
    assert "OpenSearch Dashboards 3.x" in html
    assert "2.19.9 (2026-12-16)" in html
    assert "3.10.1 (2026-12-17)" in html
    assert "Other" in html
    assert "сводно" in html


def test_render_html_uses_landscape_page_for_category_summary() -> None:
    settings = config.load_settings(BASE_ENV)
    html = render_report_html(make_data(), settings, TEMPLATES_DIR, generated_at="2026-12-29 00:00 UTC")
    assert "@page landscape" in html
    assert 'class="landscape-section"' in html
    assert "Сводка по категориям" in html
    assert "OpenSearch 3.x" in html


def test_render_html_groups_support_tables_in_landscape_section() -> None:
    settings = config.load_settings(BASE_ENV)
    html = render_report_html(make_data(), settings, TEMPLATES_DIR, generated_at="2026-12-29 00:00 UTC")
    start = html.index('class="landscape-section support-section"')
    end = html.index("</section>", start)
    support_section = html[start:end]
    assert "OpenSearch 2.x — статус поддержки" in support_section
    assert "OpenSearch 3.x — статус поддержки" in support_section
    assert "OpenSearch Dashboards 3.x — статус поддержки" in support_section
    assert support_section.count("статус поддержки") == 3
    assert ".support-section h2" in html
    assert "break-before: auto;" in html


def test_export_excel_creates_summary_sheets_and_rows(tmp_path: Path) -> None:
    settings = config.load_settings(BASE_ENV)
    xlsx_path = tmp_path / "report.xlsx"
    export_excel(xlsx_path, make_data(), settings)

    workbook = openpyxl.load_workbook(xlsx_path)
    assert workbook.sheetnames == [
        "Overview",
        "Releases",
        "OpenSearch-Open",
        "OpenSearch-Closed",
        "Dashboards-Open",
        "Dashboards-Closed",
    ]
    issue_sheet = workbook["OpenSearch-Open"]
    assert issue_sheet["A1"].value == "Линия"
    assert issue_sheet["B1"].value == "ID / CVE"
    assert issue_sheet["A2"].value == "3"
    assert issue_sheet["B2"].value == "#1"
    assert issue_sheet["H2"].value == "<script>alert(1)</script> & bug"
    assert issue_sheet["A3"].value == "Other"
    assert issue_sheet["B3"].value == "#2"
    assert issue_sheet["I2"].hyperlink.target == "https://example.com/?a=1&b=2"

    closed_sheet = workbook["OpenSearch-Closed"]
    assert closed_sheet["A2"].value == "2"
    assert closed_sheet["B2"].value == "#3"

    releases_sheet = workbook["Releases"]
    assert releases_sheet["A2"].value == "OpenSearch"
    assert releases_sheet["B2"].value == "2.x"
    assert releases_sheet["D2"].value == "2.19.9"

    overview = workbook["Overview"]
    assert "Декабрь 2026" in overview["A1"].value
    values = [cell.value for row in overview.iter_rows() for cell in row]
    assert "OpenSearch Dashboards" in values
    assert "2.19.9 (2026-12-16)" in values
    assert "3.10.1 (2026-12-17)" in values
    assert "Other" in values
    assert "На поддержке" in values


def test_export_excel_handles_empty_releases(tmp_path: Path) -> None:
    settings = config.load_settings(BASE_ENV)
    empty = ReportData(
        products=[
            ProductReport(
                key="opensearch",
                title="OpenSearch",
                sheet_prefix="OpenSearch",
                lines=[LineReport(line="3", latest_version="3.10.1")],
            )
        ]
    )
    xlsx_path = tmp_path / "empty.xlsx"
    export_excel(xlsx_path, empty, settings)
    workbook = openpyxl.load_workbook(xlsx_path)
    assert workbook["Releases"]["A2"].value == "—"
    assert workbook["OpenSearch-Open"].max_row == 1
    assert workbook["OpenSearch-Closed"].max_row == 1


def test_export_pdf_creates_non_empty_pdf(tmp_path: Path) -> None:
    settings = config.load_settings(BASE_ENV)
    html_path = tmp_path / "report.html"
    pdf_path = tmp_path / "report.pdf"
    export_pdf(html_path, pdf_path, make_data(), settings, TEMPLATES_DIR)

    assert html_path.exists()
    assert pdf_path.exists()
    assert pdf_path.stat().st_size > 1000
    assert pdf_path.read_bytes().startswith(b"%PDF")
    document = weasyprint.HTML(filename=str(html_path)).render()
    page_sizes = [(page.width, page.height) for page in document.pages]
    assert any(width > height for width, height in page_sizes)
    assert any(width < height for width, height in page_sizes)


def test_render_html_displays_minor_line_labels() -> None:
    settings = config.load_settings(BASE_ENV)
    item = IssueItem(
        "#10",
        "etcd",
        "Bug",
        "High",
        "2026-12-01",
        "3.5.37",
        "ETCD issue",
        "https://example.com/etcd/10",
        product_key="etcd",
        lines=("3.5",),
    )
    data = ReportData(
        products=[
            ProductReport(
                key="etcd",
                title="ETCD",
                sheet_prefix="ETCD",
                lines=[LineReport(line="3.5", latest_version="3.5.37", open_items=[item])],
                summary_open=[SummaryItem("3.5", item)],
            )
        ]
    )
    html = render_report_html(data, settings, TEMPLATES_DIR, generated_at="2026-12-29 00:00 UTC")
    assert "ETCD 3.5.x" in html
    assert "<strong>3.5</strong>" in html
