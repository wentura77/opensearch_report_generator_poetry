from pathlib import Path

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


def make_product_raw(**overrides):
    product = {
        "key": "opensearch",
        "title": "OpenSearch",
        "sheet_prefix": "OpenSearch",
        "release_repos": ["opensearch-project/OpenSearch"],
        "tracking_repo": "opensearch-project/OpenSearch",
        "majors": {
            "2": {
                "initial_latest": "2.19.9",
                "used_versions": ["2.15", "2.19"],
            },
            "3": {
                "initial_latest": "3.10.1",
                "used_versions": ["3.0", "3.10"],
                "support_note": "Получает патчи.",
            },
        },
    }
    product.update(overrides)
    return {"products": [product]}


def test_load_products_reads_repo_products_yaml():
    settings = config.load_settings({"PRODUCTS_FILE": "products.yaml"})
    products = load_products(settings, env={})
    assert [product.key for product in products] == ["opensearch", "dashboards"]
    assert products[0].sheet_prefix == "OpenSearch"
    assert [line.major for line in products[0].majors] == ["2", "3"]
    assert products[0].major_map()["2"].initial_latest == "2.19.9"
    assert "4.0" in products[0].major_map()["2"].support_note
    assert products[1].major_map()["3"].used_versions == ("3.0", "3.3", "3.10")


def test_parse_products_data_supports_missing_sheet_prefix_and_support_note():
    raw = make_product_raw()
    del raw["products"][0]["sheet_prefix"]
    raw["products"][0]["majors"]["2"].pop("support_note", None)
    products = parse_products_data(raw)
    validate_products(products)
    assert products[0].sheet_prefix == "OpenSearch"
    assert products[0].majors[0].support_note


def test_load_products_from_explicit_yaml_file(tmp_path):
    products_file = tmp_path / "custom_products.yaml"
    products_file.write_text(
        """
products:
  - key: custom
    title: Custom Product
    sheet_prefix: Custom
    release_repos: [owner/repo]
    tracking_repo: owner/repo
    majors:
      "1":
        initial_latest: "1.2.3"
        used_versions: ["1.1", "1.2"]
""",
        encoding="utf-8",
    )
    settings = config.load_settings({"PRODUCTS_FILE": str(products_file)})
    products = load_products(settings, env={})
    assert len(products) == 1
    assert products[0].key == "custom"
    assert products[0].majors[0].major == "1"


def test_load_products_falls_back_to_legacy_env_when_file_missing(tmp_path):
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
    assert products[0].major_map()["3"].used_versions == ("3.0", "3.10")
    assert products[1].release_repos == ("opensearch-project/OpenSearch-Dashboards",)


def test_load_products_missing_file_and_no_legacy_env_raises(tmp_path):
    settings = config.load_settings({"PRODUCTS_FILE": str(tmp_path / "missing.yaml")})
    with pytest.raises(ConfigError, match="Не найден файл продуктов"):
        load_products(settings, env={})


def test_parse_products_data_rejects_bad_top_level():
    with pytest.raises(ConfigError):
        parse_products_data([])
    with pytest.raises(ConfigError):
        parse_products_data({"products": []})


def test_validate_products_collects_relationship_errors():
    raw = make_product_raw(
        release_repos=["bad repo", "owner/repo", "owner/repo"],
        tracking_repo="missing/repo",
        majors={
            "2x": {"initial_latest": "2.19.9", "used_versions": ["2.19"]},
            "3": {"initial_latest": "2.10.1", "used_versions": ["2.0"]},
        },
    )
    with pytest.raises(ConfigError) as exc_info:
        validate_products(parse_products_data(raw))
    message = str(exc_info.value)
    assert "некорректный формат репозитория" in message
    assert "указан повторно" in message
    assert "tracking_repo должен входить" in message
    assert "major должен быть целым числом" in message
    assert "initial_latest не относится к major 3" in message
    assert "не относится к major 3" in message


def test_validate_products_checks_duplicates_and_sheet_names():
    raw = make_product_raw()
    product = raw["products"][0]
    second = dict(product, key="opensearch2", title="Другой")
    raw["products"].append(second)
    with pytest.raises(ConfigError) as exc_info:
        validate_products(parse_products_data(raw))
    message = str(exc_info.value)
    assert "sheet_prefix 'OpenSearch' повторяется" in message
    assert "повторяется" in message


def test_validate_products_limits_excel_sheet_length():
    raw = make_product_raw(sheet_prefix="VeryLongProductPrefixName")
    with pytest.raises(ConfigError, match="длиннее 31"):
        validate_products(parse_products_data(raw))


def test_validate_products_requires_products():
    with pytest.raises(ConfigError, match="не задан ни один продукт"):
        validate_products(())


def test_legacy_products_validation_passes():
    settings = config.load_settings({"PRODUCTS_FILE": "/nonexistent/products.yaml"})
    env = {
        "RELEASE_REPOS": "opensearch-project/OpenSearch",
        "DASHBOARDS_REPOS": "",
        "VERSION_TRACKING_REPO": "opensearch-project/OpenSearch",
    }
    products: tuple[ProductConfig, ...] = load_products(settings, env=env)
    assert len(products) == 1
    assert products[0].majors
