from dataclasses import replace
from pathlib import Path

import pytest

import config
from opensearch_report import cli
from opensearch_report.errors import ConfigError
from opensearch_report.models import ReportData
from opensearch_report.product_config import ProductConfig, VersionLineConfig

BASE_ENV = {
    "PRODUCTS_FILE": str(Path(__file__).resolve().parent.parent / "products.yaml"),
}


def make_products() -> tuple[ProductConfig, ...]:
    """Создаёт минимальную конфигурацию продукта для тестов CLI."""
    return (
        ProductConfig(
            key="opensearch",
            title="OpenSearch",
            sheet_prefix="OpenSearch",
            release_repos=("opensearch-project/OpenSearch",),
            tracking_repo="opensearch-project/OpenSearch",
            lines=(VersionLineConfig("3", "3.10.1", ("3.10",)),),
        ),
    )


def test_resolve_output_dir_anchors_relative_path_to_project_root() -> None:
    """Проверяет разрешение относительного пути к результатам от корня проекта."""
    settings = config.load_settings({**BASE_ENV, "OUTPUT_DIR": "custom/output"})
    assert cli.resolve_output_dir(settings) == cli.BASE_DIR / "custom/output"


def test_resolve_output_dir_keeps_absolute_path(tmp_path: Path) -> None:
    """Проверяет сохранение абсолютного пути к результатам."""
    absolute = tmp_path / "abs"
    settings = config.load_settings({**BASE_ENV, "OUTPUT_DIR": str(absolute)})
    assert cli.resolve_output_dir(settings) == absolute


def test_run_creates_outputs_and_calls_exporters(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Проверяет полный цикл run с подменёнными клиентом, сервисом и экспортёрами."""
    settings = replace(config.load_settings(BASE_ENV), output_dir=str(tmp_path / "out"))
    products = make_products()
    events: list[tuple[object, ...]] = []
    data = ReportData()

    class FakeClient:
        """Заглушка клиента GitHub для проверки внедрения зависимостей."""

        def __init__(self, token: str, timeout: int) -> None:
            """Фиксирует параметры инициализации клиента.

            Args:
                token: Токен GitHub.
                timeout: Таймаут запроса в секундах.
            """
            events.append(("client", token, timeout))

    class FakeTranslator:
        """Заглушка переводчика для проверки внедрения зависимостей."""

        def __init__(self, enabled: bool, request_delay: float, workers: int) -> None:
            """Фиксирует параметры инициализации переводчика.

            Args:
                enabled: Флаг включения перевода.
                request_delay: Пауза между запросами.
                workers: Число потоков перевода.
            """
            events.append(("translator", enabled, request_delay, workers))

    class FakeService:
        """Заглушка сервиса отчёта для проверки внедрения зависимостей."""

        def __init__(
            self,
            service_settings: config.Settings,
            service_products: tuple[ProductConfig, ...],
            client: object,
            translator: object,
        ) -> None:
            """Фиксирует зависимости, переданные сервису.

            Args:
                service_settings: Настройки отчёта.
                service_products: Конфигурации продуктов.
                client: Клиент GitHub.
                translator: Переводчик.
            """
            events.append(
                (
                    "service",
                    service_settings is settings,
                    service_products is products,
                    isinstance(client, FakeClient),
                )
            )

        def collect(self) -> ReportData:
            """Возвращает заранее подготовленные данные отчёта."""
            return data

    def fake_excel(path: Path, report_data: ReportData, export_settings: config.Settings) -> None:
        """Имитирует экспорт Excel и фиксирует аргументы вызова.

        Args:
            path: Путь итогового файла.
            report_data: Данные отчёта.
            export_settings: Настройки отчёта.
        """
        events.append(("excel", path.name, report_data is data, export_settings is settings))
        path.write_bytes(b"xlsx")

    def fake_pdf(
        html_path: Path,
        pdf_path: Path,
        report_data: ReportData,
        export_settings: config.Settings,
        templates_dir: Path,
    ) -> None:
        """Имитирует экспорт PDF и фиксирует аргументы вызова.

        Args:
            html_path: Путь HTML-файла.
            pdf_path: Путь PDF-файла.
            report_data: Данные отчёта.
            export_settings: Настройки отчёта.
            templates_dir: Каталог шаблонов.
        """
        events.append(
            (
                "pdf",
                html_path.name,
                pdf_path.name,
                report_data is data,
                export_settings is settings,
            )
        )
        html_path.write_text("<html></html>", encoding="utf-8")
        pdf_path.write_bytes(b"%PDF")

    monkeypatch.setattr(cli, "GitHubClient", FakeClient)
    monkeypatch.setattr(cli, "Translator", FakeTranslator)
    monkeypatch.setattr(cli, "ReportService", FakeService)
    monkeypatch.setattr(cli, "export_excel", fake_excel)
    monkeypatch.setattr(cli, "export_pdf", fake_pdf)

    cli.run(settings, products)

    output_dir = tmp_path / "out"
    assert output_dir.is_dir()
    assert len(list(output_dir.glob("*.xlsx"))) == 1
    assert len(list(output_dir.glob("*.html"))) == 1
    assert len(list(output_dir.glob("*.pdf"))) == 1
    assert events[0] == ("client", "", 15)
    assert events[1][0] == "translator"
    assert events[2] == ("service", True, True, True)
    assert events[3][0] == "excel"
    assert events[4][0] == "pdf"


def test_main_handles_config_error_with_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """Проверяет завершение main с кодом 1 при ошибке конфигурации."""

    def fake_load_settings() -> config.Settings:
        """Имитирует ошибку загрузки настроек.

        Raises:
            ConfigError: Всегда выбрасывается для проверки обработки.
        """
        raise ConfigError("bad config")

    monkeypatch.setattr(cli, "load_settings", fake_load_settings)
    with pytest.raises(SystemExit) as exc_info:
        cli.main()
    assert exc_info.value.code == 1


def test_main_runs_with_valid_settings_and_products(monkeypatch: pytest.MonkeyPatch) -> None:
    """Проверяет успешный запуск main с валидными настройками и продуктами."""
    settings = config.load_settings(BASE_ENV)
    products = make_products()
    run_calls: list[tuple[config.Settings, tuple[ProductConfig, ...]]] = []
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(cli, "load_products", lambda loaded: products)
    monkeypatch.setattr(
        cli,
        "run",
        lambda loaded_settings, loaded_products: run_calls.append(
            (loaded_settings, loaded_products)
        ),
    )

    cli.main()

    assert run_calls == [(settings, products)]
