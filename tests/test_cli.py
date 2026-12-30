from dataclasses import replace

import pytest

import config
from opensearch_report import cli
from opensearch_report.errors import ConfigError
from opensearch_report.models import ReportData

BASE_ENV = {
    "RELEASE_REPOS": "opensearch-project/OpenSearch,opensearch-project/OpenSearch-Dashboards",
    "DASHBOARDS_REPOS": "opensearch-project/OpenSearch-Dashboards",
    "VERSION_TRACKING_REPO": "opensearch-project/OpenSearch",
}


def test_resolve_output_dir_anchors_relative_path_to_project_root():
    settings = config.load_settings({**BASE_ENV, "OUTPUT_DIR": "custom/output"})
    assert cli.resolve_output_dir(settings) == cli.BASE_DIR / "custom/output"


def test_resolve_output_dir_keeps_absolute_path(tmp_path):
    absolute = tmp_path / "abs"
    settings = config.load_settings({**BASE_ENV, "OUTPUT_DIR": str(absolute)})
    assert cli.resolve_output_dir(settings) == absolute


def test_run_creates_outputs_and_calls_exporters(monkeypatch, tmp_path):
    settings = replace(config.load_settings(BASE_ENV), output_dir=str(tmp_path / "out"))
    events = []
    data = ReportData()

    class FakeClient:
        def __init__(self, token, timeout):
            events.append(("client", token, timeout))

    class FakeTranslator:
        def __init__(self, enabled, request_delay, workers):
            events.append(("translator", enabled, request_delay, workers))

    class FakeService:
        def __init__(self, service_settings, client, translator):
            events.append(("service", service_settings is settings, isinstance(client, FakeClient)))

        def collect(self):
            return data

    def fake_excel(path, report_data, export_settings):
        events.append(("excel", path.name, report_data is data, export_settings is settings))
        path.write_bytes(b"xlsx")

    def fake_pdf(html_path, pdf_path, report_data, export_settings, templates_dir):
        events.append(("pdf", html_path.name, pdf_path.name, report_data is data, export_settings is settings))
        html_path.write_text("<html></html>", encoding="utf-8")
        pdf_path.write_bytes(b"%PDF")

    monkeypatch.setattr(cli, "GitHubClient", FakeClient)
    monkeypatch.setattr(cli, "Translator", FakeTranslator)
    monkeypatch.setattr(cli, "ReportService", FakeService)
    monkeypatch.setattr(cli, "export_excel", fake_excel)
    monkeypatch.setattr(cli, "export_pdf", fake_pdf)

    cli.run(settings)

    output_dir = tmp_path / "out"
    assert output_dir.is_dir()
    assert len(list(output_dir.glob("*.xlsx"))) == 1
    assert len(list(output_dir.glob("*.html"))) == 1
    assert len(list(output_dir.glob("*.pdf"))) == 1
    assert events[0] == ("client", "", 15)
    assert events[1][0] == "translator"
    assert events[2] == ("service", True, True)
    assert events[3][0] == "excel"
    assert events[4][0] == "pdf"


def test_main_handles_config_error_with_exit_code(monkeypatch):
    def fake_load_settings():
        raise ConfigError("bad config")

    monkeypatch.setattr(cli, "load_settings", fake_load_settings)
    with pytest.raises(SystemExit) as exc_info:
        cli.main()
    assert exc_info.value.code == 1


def test_main_runs_with_valid_settings(monkeypatch):
    settings = config.load_settings(BASE_ENV)
    run_calls = []
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(cli, "run", lambda s: run_calls.append(s))

    cli.main()

    assert run_calls == [settings]
