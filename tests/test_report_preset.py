from pathlib import Path

import pytest

import config
from report_generator.errors import ConfigError
from report_generator.product_config import ProductConfig, load_products
from report_generator.report_preset import (
    ReportPreset,
    apply_report_preset,
    load_report_preset,
    load_report_presets,
    parse_report_preset,
    select_preset_products,
)


def load_catalog_products() -> tuple[ProductConfig, ...]:
    """Загружает продукты репозиторного каталога products.d.

    Returns:
        Кортеж продуктов из каталога.
    """
    settings = config.load_settings({"PRODUCTS_FILE": "products.d"})
    return load_products(settings)


def make_test_product(key: str, group: str = "") -> ProductConfig:
    """Создаёт минимальный продукт для проверки выбора preset.

    Args:
        key: Уникальный ключ продукта.
        group: Необязательная группа продукта.

    Returns:
        Конфигурация продукта с одной тестовой линией версий.
    """
    return ProductConfig(
        key=key,
        title=key,
        sheet_prefix=key,
        release_repos=(f"owner/{key}",),
        tracking_repo=f"owner/{key}",
        lines=(),
        group=group,
    )


def make_selectable_products() -> tuple[ProductConfig, ...]:
    """Создаёт фиксированный набор продуктов для тестов выбора preset.

    Returns:
        Кортеж продуктов с разными группами.
    """
    return (
        make_test_product("alpha", "core"),
        make_test_product("beta", "search"),
        make_test_product("gamma", "search"),
    )


def test_load_report_preset_reads_repo_presets() -> None:
    """Проверяет загрузку реальных presets каталога config/reports."""
    default = load_report_preset("default")
    assert default.products_dir == "products.d"
    assert default.product_keys == ()
    assert default.groups == ()
    assert default.title is None
    assert default.output_dir is None

    etcd = load_report_preset("etcd")
    assert etcd.title == "Отчёт по ETCD"
    assert etcd.output_dir == "output/etcd"
    assert etcd.product_keys == ("etcd",)

    infrastructure = load_report_preset("infrastructure")
    assert infrastructure.groups == ("infrastructure",)
    assert infrastructure.product_keys == ()

    redis = load_report_preset("redis")
    assert redis.title == "Отчёт по Redis"
    assert redis.output_dir == "output/redis"
    assert redis.product_keys == ("redis",)

    scylla = load_report_preset("scylla")
    assert scylla.title == "Отчёт по ScyllaDB"
    assert scylla.output_dir == "output/scylla"
    assert scylla.product_keys == ("scylla",)

    arangodb = load_report_preset("arangodb")
    assert arangodb.title == "Отчёт по ArangoDB"
    assert arangodb.output_dir == "output/arangodb"
    assert arangodb.product_keys == ("arangodb",)

    opensearch = load_report_preset("opensearch")
    assert opensearch.title == "Отчёт по OpenSearch"
    assert opensearch.output_dir == "output/opensearch"
    assert opensearch.groups == ("search",)
    assert opensearch.product_keys == ()

    with pytest.raises(ConfigError, match="Не найден preset"):
        load_report_preset("search")


def test_repo_presets_load_and_select_products() -> None:
    """Проверяет загрузку всех presets репозитория и выбор продуктов."""
    products = load_catalog_products()
    presets = load_report_presets()
    assert presets
    assert [preset.name for preset in presets] == sorted(
        preset.name for preset in presets
    )
    for preset in presets:
        selected = select_preset_products(products, preset)
        assert selected, f"Preset {preset.name} не выбрал ни одного продукта"


def test_load_report_presets_reads_directory_in_sorted_order(
    tmp_path: Path,
) -> None:
    """Проверяет загрузку всех presets временного каталога по алфавиту."""
    (tmp_path / "beta.yaml").write_text(
        "title: Beta\nproducts: [beta]\n",
        encoding="utf-8",
    )
    (tmp_path / "alpha.yaml").write_text(
        "title: Alpha\ngroups: [core]\n",
        encoding="utf-8",
    )
    (tmp_path / "ignored.txt").write_text("not a preset", encoding="utf-8")

    presets = load_report_presets(tmp_path)

    assert [preset.name for preset in presets] == ["alpha", "beta"]
    assert presets[0].title == "Alpha"
    assert presets[0].groups == ("core",)
    assert presets[1].product_keys == ("beta",)


def test_load_report_presets_rejects_missing_directory_and_bad_preset(
    tmp_path: Path,
) -> None:
    """Проверяет ошибки для отсутствующего каталога и битого preset."""
    with pytest.raises(ConfigError, match="Не найден каталог presets"):
        load_report_presets(tmp_path / "missing")

    (tmp_path / "broken.yaml").write_text("products: [", encoding="utf-8")
    with pytest.raises(ConfigError, match="Некорректный YAML"):
        load_report_presets(tmp_path)


def test_parse_report_preset_supports_optional_fields() -> None:
    """Проверяет значения по умолчанию и пользовательский products_dir."""
    preset = parse_report_preset(
        {
            "products": ["etcd"],
            "products_dir": "custom/products",
            "output_dir": "custom/out",
        },
        name="custom",
        source="preset 'custom'",
    )
    assert preset == ReportPreset(
        name="custom",
        products_dir="custom/products",
        title=None,
        output_dir="custom/out",
        product_keys=("etcd",),
        groups=(),
    )


def test_select_preset_products_by_keys_keeps_explicit_order() -> None:
    """Проверяет порядок продуктов из явного списка ключей preset."""
    products = make_selectable_products()
    preset = ReportPreset(
        name="order",
        products_dir="products.d",
        title=None,
        output_dir=None,
        product_keys=("gamma", "alpha"),
        groups=(),
    )
    selected = select_preset_products(products, preset)
    assert [product.key for product in selected] == ["gamma", "alpha"]


def test_select_preset_products_by_group_and_without_filters() -> None:
    """Проверяет выбор по группе и возврат всех продуктов без фильтров."""
    products = make_selectable_products()
    search = ReportPreset(
        name="search",
        products_dir="products.d",
        title=None,
        output_dir=None,
        product_keys=(),
        groups=("search",),
    )
    assert [product.key for product in select_preset_products(products, search)] == [
        "beta",
        "gamma",
    ]
    all_products = ReportPreset(
        name="all",
        products_dir="products.d",
        title=None,
        output_dir=None,
        product_keys=(),
        groups=(),
    )
    assert [product.key for product in select_preset_products(products, all_products)] == [
        product.key for product in products
    ]


def test_select_preset_products_combines_keys_and_groups() -> None:
    """Проверяет объединение явных ключей и продуктов из групп без дублей."""
    products = make_selectable_products()
    preset = ReportPreset(
        name="mixed",
        products_dir="products.d",
        title=None,
        output_dir=None,
        product_keys=("gamma",),
        groups=("search",),
    )
    selected = select_preset_products(products, preset)
    assert [product.key for product in selected] == ["gamma", "beta"]


def test_select_preset_products_rejects_unknown_keys_and_groups() -> None:
    """Проверяет ошибки для неизвестных ключей продуктов и групп."""
    products = make_selectable_products()
    bad_key = ReportPreset(
        name="bad-key",
        products_dir="products.d",
        title=None,
        output_dir=None,
        product_keys=("missing",),
        groups=(),
    )
    with pytest.raises(ConfigError, match="неизвестные продукты: missing"):
        select_preset_products(products, bad_key)

    bad_group = ReportPreset(
        name="bad-group",
        products_dir="products.d",
        title=None,
        output_dir=None,
        product_keys=(),
        groups=("missing",),
    )
    with pytest.raises(ConfigError, match="неизвестные группы: missing"):
        select_preset_products(products, bad_group)


def test_select_preset_products_supports_custom_group() -> None:
    """Проверяет выбор единственного продукта из пользовательской группы."""
    product = ProductConfig(
        key="alpha",
        title="Alpha",
        sheet_prefix="Alpha",
        release_repos=("owner/alpha",),
        tracking_repo="owner/alpha",
        lines=(),
        group="core",
    )
    preset = ReportPreset(
        name="core",
        products_dir="products.d",
        title=None,
        output_dir=None,
        product_keys=(),
        groups=("core",),
    )
    assert select_preset_products((product,), preset)[0].key == "alpha"


def test_load_report_preset_rejects_bad_name_and_missing_file(tmp_path: Path) -> None:
    """Проверяет защиту от path traversal и отсутствующий preset."""
    with pytest.raises(ConfigError, match="Некорректное имя отчёта"):
        load_report_preset("../secret")
    with pytest.raises(ConfigError, match="Некорректное имя отчёта"):
        load_report_preset("etcd/other")
    with pytest.raises(ConfigError, match="Не найден preset"):
        load_report_preset("missing", reports_dir=tmp_path)


def test_load_report_preset_handles_custom_directory_and_bad_yaml(tmp_path: Path) -> None:
    """Проверяет загрузку из произвольного каталога и ошибки YAML."""
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "custom.yaml").write_text(
        "products: [opensearch]\n",
        encoding="utf-8",
    )
    preset = load_report_preset("custom", reports_dir=reports)
    assert preset.name == "custom"
    assert preset.product_keys == ("opensearch",)

    (reports / "broken.yaml").write_text("products: [", encoding="utf-8")
    with pytest.raises(ConfigError, match="Некорректный YAML"):
        load_report_preset("broken", reports_dir=reports)


def test_parse_report_preset_collects_validation_errors() -> None:
    """Проверяет сбор ошибок типов, пустых списков и недопустимых имён."""
    with pytest.raises(ConfigError, match="ожидается объект"):
        parse_report_preset([])

    with pytest.raises(ConfigError) as exc_info:
        parse_report_preset(
            {
                "title": " ",
                "output_dir": 123,
                "products_dir": "",
                "products": [],
                "groups": ["Bad Group"],
            }
        )
    message = str(exc_info.value)
    assert "title: ожидается непустая строка" in message
    assert "output_dir: ожидается непустая строка" in message
    assert "products_dir: ожидается непустая строка" in message
    assert "products: ожидается непустой список строк" in message
    assert "недопустимые символы" in message

    with pytest.raises(ConfigError) as item_errors:
        parse_report_preset({"products": ["etcd", " "]})
    assert "products[1]: ожидается непустая строка" in str(item_errors.value)


def test_apply_report_preset_overrides_title_output_and_catalog() -> None:
    """Проверяет применение полей preset и сохранение исходных значений."""
    settings = config.load_settings(
        {
            "PRODUCTS_FILE": "products.d",
            "REPORT_TITLE": "Исходный заголовок",
            "OUTPUT_DIR": "original",
        }
    )
    preset = load_report_preset("etcd")
    updated = apply_report_preset(settings, preset)
    assert updated.products_file == "products.d"
    assert updated.report_title == "Отчёт по ETCD"
    assert updated.output_dir == "output/etcd"

    minimal = parse_report_preset({"products": ["etcd"]}, name="minimal")
    unchanged = apply_report_preset(settings, minimal)
    assert unchanged.report_title == "Исходный заголовок"
    assert unchanged.output_dir == "original"
