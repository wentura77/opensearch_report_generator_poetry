from pathlib import Path
from typing import TypedDict

import pytest

import config
from opensearch_report.errors import ConfigError
from opensearch_report.product_config import (
    ProductConfig,
    load_products,
    parse_products_data,
    validate_products,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class LineRaw(TypedDict, total=False):
    """Сырое описание линии версий в тестовом products.yaml."""

    initial_latest: str
    used_versions: list[str]
    support_note: str


class ProductRaw(TypedDict, total=False):
    """Сырое описание продукта в тестовом products.yaml."""

    key: str
    title: str
    sheet_prefix: str
    release_repos: list[str]
    tracking_repo: str
    lines: dict[str, LineRaw]
    majors: dict[str, LineRaw]


class ProductsRaw(TypedDict):
    """Верхнеуровневая структура тестового products.yaml."""

    products: list[ProductRaw]


def make_product_raw(
    *,
    key: str = "opensearch",
    title: str = "OpenSearch",
    sheet_prefix: str = "OpenSearch",
    release_repos: list[str] | None = None,
    tracking_repo: str = "opensearch-project/OpenSearch",
    lines: dict[str, LineRaw] | None = None,
) -> ProductsRaw:
    """Создаёт сырую структуру products.yaml для тестов валидации.

    Args:
        key: Ключ продукта.
        title: Название продукта.
        sheet_prefix: Префикс листов Excel.
        release_repos: Список репозиториев продукта.
        tracking_repo: Репозиторий отслеживания версий.
        lines: Словарь линий версий.

    Returns:
        Структура с единственным продуктом.
    """
    product: ProductRaw = {
        "key": key,
        "title": title,
        "sheet_prefix": sheet_prefix,
        "release_repos": (
            release_repos
            if release_repos is not None
            else ["opensearch-project/OpenSearch"]
        ),
        "tracking_repo": tracking_repo,
        "lines": (
            lines
            if lines is not None
            else {
                "2": {
                    "initial_latest": "2.19.9",
                    "used_versions": ["2.15", "2.19"],
                },
                "3": {
                    "initial_latest": "3.10.1",
                    "used_versions": ["3.0", "3.10"],
                    "support_note": "Получает патчи.",
                },
            }
        ),
    }
    return {"products": [product]}


def test_load_products_reads_repo_products_yaml() -> None:
    """Проверяет чтение реального products.yaml из репозитория."""
    settings = config.load_settings({"PRODUCTS_FILE": "products.yaml"})
    products = load_products(settings, env={})
    assert [product.key for product in products] == ["opensearch", "dashboards"]
    assert products[0].sheet_prefix == "OpenSearch"
    assert [line.line for line in products[0].lines] == ["2", "3"]
    assert products[0].line_map()["2"].initial_latest == "2.19.9"
    assert "4.0" in products[0].line_map()["2"].support_note
    assert products[1].line_map()["3"].used_versions == ("3.0", "3.3", "3.10")


def test_load_products_reads_etcd_minor_lines_config() -> None:
    """Проверяет загрузку отдельной конфигурации ETCD с линиями 3.5 и 3.6."""
    settings = config.load_settings({"PRODUCTS_FILE": "products.etcd.yaml"})
    products = load_products(settings, env={})
    assert [product.key for product in products] == ["etcd"]
    assert [line.line for line in products[0].lines] == ["3.5", "3.6"]
    assert products[0].line_map()["3.5"].initial_latest == "3.5.37"


def test_parse_products_data_supports_missing_sheet_prefix_and_support_note() -> None:
    """Проверяет значения по умолчанию для sheet_prefix и support_note."""
    raw = make_product_raw()
    raw["products"][0].pop("sheet_prefix", None)
    raw["products"][0]["lines"]["2"].pop("support_note", None)
    products = parse_products_data(raw)
    validate_products(products)
    assert products[0].sheet_prefix == "OpenSearch"
    assert products[0].lines[0].support_note


def test_parse_products_data_supports_minor_lines() -> None:
    """Проверяет конфигурацию минорных линий 3.5 и 3.6."""
    raw = make_product_raw(
        key="etcd",
        title="ETCD",
        sheet_prefix="ETCD",
        release_repos=["etcd-io/etcd"],
        tracking_repo="etcd-io/etcd",
        lines={
            "3.5": {
                "initial_latest": "3.5.37",
                "used_versions": ["3.5"],
            },
            "3.6": {
                "initial_latest": "3.6.18",
                "used_versions": ["3.6"],
                "support_note": "Актуальная ветка.",
            },
        },
    )
    products = parse_products_data(raw)
    validate_products(products)
    assert products[0].key == "etcd"
    assert [line.line for line in products[0].lines] == ["3.5", "3.6"]
    assert products[0].line_map()["3.6"].initial_latest == "3.6.18"


def test_parse_products_data_accepts_legacy_majors_key() -> None:
    """Проверяет обратную совместимость ключа majors в YAML."""
    raw: ProductsRaw = {
        "products": [
            {
                "key": "legacy",
                "title": "Legacy",
                "sheet_prefix": "Legacy",
                "release_repos": ["owner/repo"],
                "tracking_repo": "owner/repo",
                "majors": {
                    "1": {
                        "initial_latest": "1.2.3",
                        "used_versions": ["1.1", "1.2"],
                    }
                },
            }
        ]
    }
    products = parse_products_data(raw)
    validate_products(products)
    assert products[0].lines[0].line == "1"


def test_load_products_from_explicit_yaml_file(tmp_path: Path) -> None:
    """Проверяет загрузку продуктов из произвольного YAML-файла."""
    products_file = tmp_path / "custom_products.yaml"
    products_file.write_text(
        """
products:
  - key: custom
    title: Custom Product
    sheet_prefix: Custom
    release_repos: [owner/repo]
    tracking_repo: owner/repo
    lines:
      "1.2":
        initial_latest: "1.2.3"
        used_versions: ["1.2"]
""",
        encoding="utf-8",
    )
    settings = config.load_settings({"PRODUCTS_FILE": str(products_file)})
    products = load_products(settings, env={})
    assert len(products) == 1
    assert products[0].key == "custom"
    assert products[0].lines[0].line == "1.2"


def test_load_products_falls_back_to_legacy_env_when_file_missing(tmp_path: Path) -> None:
    """Проверяет fallback на legacy-переменные окружения при отсутствии файла."""
    settings = config.load_settings({"PRODUCTS_FILE": str(tmp_path / "missing.yaml")})
    env = {
        "RELEASE_REPOS": "opensearch-project/OpenSearch,opensearch-project/OpenSearch-Dashboards",
        "DASHBOARDS_REPOS": "opensearch-project/OpenSearch-Dashboards",
        "VERSION_TRACKING_REPO": "opensearch-project/OpenSearch",
        "INITIAL_BRANCH_VERSIONS": "2:2.19.9,3:3.10.1",
        "IN_USE_VERSIONS": "2.19,3.0,3.10",
    }
    products = load_products(settings, env=env)
    assert [product.key for product in products] == ["opensearch", "dashboards"]
    assert products[0].release_repos == ("opensearch-project/OpenSearch",)
    assert products[0].line_map()["3"].used_versions == ("3.0", "3.10")
    assert products[1].release_repos == ("opensearch-project/OpenSearch-Dashboards",)


def test_load_products_missing_file_and_no_legacy_env_raises(tmp_path: Path) -> None:
    """Проверяет ошибку при отсутствии файла и legacy-настроек."""
    settings = config.load_settings({"PRODUCTS_FILE": str(tmp_path / "missing.yaml")})
    with pytest.raises(ConfigError, match="Не найден файл продуктов"):
        load_products(settings, env={})


def test_parse_products_data_rejects_bad_top_level() -> None:
    """Проверяет отклонение некорректной структуры верхнего уровня."""
    with pytest.raises(ConfigError):
        parse_products_data([])
    with pytest.raises(ConfigError):
        parse_products_data({"products": []})


def test_validate_products_collects_relationship_errors() -> None:
    """Проверяет сбор всех ошибок связей репозиториев, линий и версий."""
    raw = make_product_raw(
        release_repos=["bad repo", "owner/repo", "owner/repo"],
        tracking_repo="missing/repo",
        lines={
            "2x": {"initial_latest": "2.19.9", "used_versions": ["2.19"]},
            "3": {"initial_latest": "2.10.1", "used_versions": ["2.0"]},
            "3.5": {"initial_latest": "3.5.37", "used_versions": ["3.5.1"]},
        },
    )
    with pytest.raises(ConfigError) as exc_info:
        validate_products(parse_products_data(raw))
    message = str(exc_info.value)
    assert "некорректный формат репозитория" in message
    assert "указан повторно" in message
    assert "tracking_repo должен входить" in message
    assert "линия должна иметь формат major или major.minor" in message
    assert "initial_latest не относится к линии 3" in message
    assert "версия '2.0' не относится к линии 3" in message
    assert "версия '3.5.1' не относится к линии 3.5" in message


def test_validate_products_rejects_overlapping_lines() -> None:
    """Проверяет запрет одновременных мажорных и минорных линий."""
    raw = make_product_raw(
        lines={
            "3": {"initial_latest": "3.10.1", "used_versions": ["3.10"]},
            "3.5": {"initial_latest": "3.5.37", "used_versions": ["3.5"]},
        }
    )
    with pytest.raises(ConfigError, match="пересекается с линией '3'"):
        validate_products(parse_products_data(raw))


def test_validate_products_checks_duplicates_and_sheet_names() -> None:
    """Проверяет обнаружение дублирующихся ключей и префиксов листов."""
    raw = make_product_raw()
    product = raw["products"][0]
    second = product.copy()
    second["key"] = "opensearch2"
    second["title"] = "Другой"
    raw["products"].append(second)
    with pytest.raises(ConfigError) as exc_info:
        validate_products(parse_products_data(raw))
    message = str(exc_info.value)
    assert "sheet_prefix 'OpenSearch' повторяется" in message
    assert "повторяется" in message


def test_validate_products_limits_excel_sheet_length() -> None:
    """Проверяет ограничение длины имён листов Excel."""
    raw = make_product_raw(sheet_prefix="VeryLongProductPrefixName")
    with pytest.raises(ConfigError, match="длиннее 31"):
        validate_products(parse_products_data(raw))


def test_validate_products_requires_products() -> None:
    """Проверяет требование наличия хотя бы одного продукта."""
    with pytest.raises(ConfigError, match="не задан ни один продукт"):
        validate_products(())


def test_legacy_products_validation_passes() -> None:
    """Проверяет успешную валидацию legacy-конфигурации."""
    settings = config.load_settings({"PRODUCTS_FILE": "/nonexistent/products.yaml"})
    env = {
        "RELEASE_REPOS": "opensearch-project/OpenSearch",
        "DASHBOARDS_REPOS": "",
        "VERSION_TRACKING_REPO": "opensearch-project/OpenSearch",
    }
    products: tuple[ProductConfig, ...] = load_products(settings, env=env)
    assert len(products) == 1
    assert products[0].lines
