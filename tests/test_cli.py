from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

import config
from report_generator import cli
from report_generator.errors import ConfigError
from report_generator.models import ReportData
from report_generator.product_config import (
    ProductConfig,
    VersionLineConfig,
    load_products,
)
from report_generator.report_preset import ReportPreset

BASE_ENV = {
    "PRODUCTS_FILE": "products.d",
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

        def __init__(self, token: str, timeout: int, **options: object) -> None:
            """Фиксирует параметры инициализации клиента.

            Args:
                token: Токен GitHub.
                timeout: Таймаут запроса в секундах.
                options: Дополнительные параметры GitHub API.
            """
            events.append(("client", token, timeout, options))

    class FakeTranslator:
        """Заглушка переводчика для проверки внедрения зависимостей."""

        def __init__(
            self,
            enabled: bool,
            request_delay: float,
            workers: int,
            **options: object,
        ) -> None:
            """Фиксирует параметры инициализации переводчика.

            Args:
                enabled: Флаг включения перевода.
                request_delay: Пауза между запросами.
                workers: Число потоков перевода.
                options: Дополнительные параметры переводчика.
            """
            events.append(("translator", enabled, request_delay, workers, options))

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
    assert events[0][:3] == ("client", "", 15)
    client_options = cast(dict[str, object], events[0][3])
    assert client_options["base_url"] == "https://api.github.com"
    assert events[1][0] == "translator"
    translator_options = cast(dict[str, object], events[1][4])
    assert translator_options["source_language"] == "en"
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
        cli.main([])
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

    cli.main([])

    assert run_calls == [(settings, products)]


def test_parse_arguments_supports_report_and_overrides() -> None:
    """Проверяет разбор всех CLI-аргументов в типизированную структуру."""
    arguments = cli.parse_arguments(
        [
            "--report",
            "etcd",
            "--output-dir",
            "out/custom",
            "--start-date",
            "2026-01-01T00:00:00Z",
            "--end-date",
            "2026-01-31T23:59:59Z",
            "--period-label",
            "Январь 2026",
        ]
    )
    assert arguments == cli.CliArguments(
        report="etcd",
        output_dir="out/custom",
        start_date="2026-01-01T00:00:00Z",
        end_date="2026-01-31T23:59:59Z",
        period_label="Январь 2026",
    )


def test_main_applies_etcd_preset_and_selects_product(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проверяет запуск по preset etcd из каталога products.d."""
    settings = config.load_settings(BASE_ENV)
    calls: list[tuple[config.Settings, tuple[ProductConfig, ...]]] = []
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(
        cli,
        "run",
        lambda loaded_settings, loaded_products: calls.append(
            (loaded_settings, loaded_products)
        ),
    )

    cli.main(["--report", "etcd"])

    assert len(calls) == 1
    loaded_settings, loaded_products = calls[0]
    assert loaded_settings.report_title == "Отчёт по ETCD"
    assert loaded_settings.output_dir == "output/etcd"
    assert loaded_settings.products_file == "products.d"
    assert [product.key for product in loaded_products] == ["etcd"]


def test_main_applies_preset_from_env_and_cli_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проверяет preset из REPORT_PRESET и приоритет CLI-переопределений."""
    settings = config.load_settings({**BASE_ENV, "REPORT_PRESET": "infrastructure"})
    calls: list[tuple[config.Settings, tuple[ProductConfig, ...]]] = []
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(
        cli,
        "run",
        lambda loaded_settings, loaded_products: calls.append(
            (loaded_settings, loaded_products)
        ),
    )

    cli.main(
        [
            "--output-dir",
            "output/custom",
            "--start-date",
            "2026-01-01T00:00:00Z",
            "--end-date",
            "2026-01-31T23:59:59Z",
            "--period-label",
            "Январь 2026",
        ]
    )

    loaded_settings, loaded_products = calls[0]
    assert loaded_settings.output_dir == "output/custom"
    assert loaded_settings.start_date == "2026-01-01T00:00:00Z"
    assert loaded_settings.end_date == "2026-01-31T23:59:59Z"
    assert loaded_settings.report_period_label == "Январь 2026"
    assert [product.key for product in loaded_products] == ["etcd"]


def test_main_reports_unknown_preset_as_config_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проверяет централизованную обработку неизвестного preset."""
    settings = config.load_settings(BASE_ENV)
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--report", "missing"])
    assert exc_info.value.code == 1


def test_parse_arguments_supports_multiple_reports() -> None:
    """Проверяет разбор --reports через пробел, запятую и дедупликацию."""
    arguments = cli.parse_arguments(
        ["--reports", "etcd,infrastructure", "etcd"]
    )
    assert arguments.report is None
    assert arguments.reports == ("etcd", "infrastructure")
    assert cli._report_names("invalid") == ()
    assert cli._report_names(["etcd", 1]) == ("etcd",)
    assert cli._report_names(None) is None


def test_parse_arguments_rejects_report_conflicts_and_empty_reports() -> None:
    """Проверяет взаимоисключение --report/--reports и пустой список."""
    with pytest.raises(SystemExit) as conflict:
        cli.parse_arguments(["--report", "etcd", "--reports", "etcd"])
    assert conflict.value.code == 2

    with pytest.raises(SystemExit) as empty:
        cli.parse_arguments(["--reports", ","])
    assert empty.value.code == 2


def test_parse_arguments_supports_list_reports_and_rejects_conflicts() -> None:
    """Проверяет --list-reports и его взаимоисключение с выбором отчёта."""
    arguments = cli.parse_arguments(["--list-reports"])
    assert arguments.list_reports is True
    assert arguments.report is None
    assert arguments.reports is None

    for argv in (
        ["--list-reports", "--report", "etcd"],
        ["--list-reports", "--reports", "etcd"],
    ):
        with pytest.raises(SystemExit) as conflict:
            cli.parse_arguments(argv)
        assert conflict.value.code == 2


def test_format_report_presets_describes_products_groups_and_title() -> None:
    """Проверяет человекочитаемое описание presets для списка отчётов."""
    presets = (
        ReportPreset(
            name="all",
            products_dir="products.d",
            title=None,
            output_dir=None,
            product_keys=(),
            groups=(),
        ),
        ReportPreset(
            name="etcd",
            products_dir="products.d",
            title="Отчёт по ETCD",
            output_dir="output/etcd",
            product_keys=("etcd",),
            groups=(),
        ),
        ReportPreset(
            name="mixed",
            products_dir="products.d",
            title="Смешанный",
            output_dir=None,
            product_keys=("etcd",),
            groups=("infrastructure",),
        ),
    )

    assert cli.format_report_presets(presets) == (
        "all — все продукты",
        "etcd — Отчёт по ETCD (products: etcd)",
        "mixed — Смешанный (products: etcd; groups: infrastructure)",
    )


def test_main_list_reports_prints_presets_without_generation(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Проверяет список отчётов без загрузки настроек и запуска генерации."""
    presets = (
        ReportPreset(
            name="etcd",
            products_dir="products.d",
            title="Отчёт по ETCD",
            output_dir="output/etcd",
            product_keys=("etcd",),
            groups=(),
        ),
    )

    def fail_load_settings() -> config.Settings:
        """Запрещает вызов загрузки настроек при выводе списка."""
        raise AssertionError("load_settings не должен вызываться")

    def fail_run(
        settings: config.Settings,
        products: tuple[ProductConfig, ...],
    ) -> None:
        """Запрещает запуск генерации при выводе списка."""
        raise AssertionError("run не должен вызываться")

    monkeypatch.setattr(cli, "load_report_presets", lambda: presets)
    monkeypatch.setattr(cli, "load_settings", fail_load_settings)
    monkeypatch.setattr(cli, "run", fail_run)

    with caplog.at_level("INFO"):
        cli.main(["--list-reports"])

    messages = [record.message for record in caplog.records]
    assert "Доступные отчёты:" in messages
    assert any(
        "etcd — Отчёт по ETCD (products: etcd)" in message
        for message in messages
    )


def test_main_generates_multiple_reports_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проверяет генерацию нескольких отчётов по --reports за один запуск."""
    settings = config.load_settings(
        {**BASE_ENV, "REPORT_PRESET": "infrastructure"}
    )
    calls: list[tuple[config.Settings, tuple[ProductConfig, ...]]] = []
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(
        cli,
        "run",
        lambda loaded_settings, loaded_products: calls.append(
            (loaded_settings, loaded_products)
        ),
    )

    cli.main(["--reports", "default,etcd"])

    expected_general_keys = [product.key for product in load_products(settings)]
    assert len(calls) == 2
    general_settings, general_products = calls[0]
    assert general_settings.report_title == settings.report_title
    assert general_settings.output_dir == "output"
    assert [product.key for product in general_products] == expected_general_keys
    etcd_settings, etcd_products = calls[1]
    assert etcd_settings.report_title == "Отчёт по ETCD"
    assert etcd_settings.output_dir == "output/etcd"
    assert [product.key for product in etcd_products] == ["etcd"]
