from dataclasses import replace
from pathlib import Path
from typing import TypedDict

import pytest

import config
from report_generator.errors import ConfigError
from report_generator.product_config import (
    ProductConfig,
    VersionLineConfig,
    load_products,
    load_products_directory,
    parse_product_document,
    validate_products,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class LineRaw(TypedDict, total=False):
    """Сырое описание линии версий в тестовом продукте."""

    initial_latest: str
    used_versions: list[str]
    support_note: str


class ProductRaw(TypedDict, total=False):
    """Сырое описание продукта в тестовом YAML-файле."""

    key: str
    title: str
    group: str
    owner: str
    sheet_prefix: str
    release_repos: list[str]
    tracking_repo: str
    lines: dict[str, LineRaw]


def make_product_raw(
    *,
    key: str = "alpha",
    title: str = "Alpha",
    sheet_prefix: str = "Alpha",
    release_repos: list[str] | None = None,
    tracking_repo: str = "owner/alpha",
    lines: dict[str, LineRaw] | None = None,
) -> ProductRaw:
    """Создаёт сырую структуру продукта для тестов разбора и валидации.

    Args:
        key: Ключ продукта.
        title: Название продукта.
        sheet_prefix: Префикс листов Excel.
        release_repos: Список репозиториев продукта.
        tracking_repo: Репозиторий отслеживания версий.
        lines: Словарь линий версий.

    Returns:
        Структура одного продукта.
    """
    return {
        "key": key,
        "title": title,
        "sheet_prefix": sheet_prefix,
        "release_repos": (
            release_repos if release_repos is not None else ["owner/alpha"]
        ),
        "tracking_repo": tracking_repo,
        "lines": (
            lines
            if lines is not None
            else {
                "1": {
                    "initial_latest": "1.2.3",
                    "used_versions": ["1.1", "1.2"],
                },
                "2": {
                    "initial_latest": "2.1.0",
                    "used_versions": ["2.1"],
                    "support_note": "Получает патчи.",
                },
            }
        ),
    }


def test_load_products_reads_repo_catalog_products_d() -> None:
    """Проверяет рекурсивную загрузку и валидацию реального каталога products.d."""
    settings = config.load_settings({})
    products = load_products(settings)
    by_key = {product.key: product for product in products}
    catalog_dir = PROJECT_ROOT / "products.d"
    catalog_files = [
        path
        for path in catalog_dir.rglob("*")
        if path.is_file()
        and path.suffix.lower() in {".yaml", ".yml"}
        and not path.name.startswith(".")
    ]
    assert settings.products_file == "products.d"
    assert products
    assert len(by_key) == len(products)
    assert len(products) == len(catalog_files)
    assert {
        "opensearch",
        "dashboards",
        "etcd",
        "redis",
        "scylla",
        "arangodb",
    } <= set(by_key)
    assert by_key["opensearch"].group == "search"
    assert by_key["dashboards"].owner == "search-team"
    assert by_key["dashboards"].line_map()["3"].initial_latest == "3.10.0"
    assert by_key["etcd"].group == "infrastructure"
    assert by_key["etcd"].owner == "platform-team"
    assert [line.line for line in by_key["etcd"].lines] == ["3.5", "3.6"]
    assert by_key["etcd"].line_map()["3.6"].initial_latest == "3.6.18"
    for key in ("redis", "scylla", "arangodb"):
        assert by_key[key].group == "databases"
        assert by_key[key].owner == "platform-team"
    assert by_key["redis"].line_map()["8.12"].initial_latest == "8.12.2"
    assert by_key["scylla"].line_map()["2026.4"].initial_latest == "2026.4.2"
    assert by_key["arangodb"].line_map()["4.0"].initial_latest == "4.0.0"


def test_parse_product_document_supports_defaults_and_minor_lines() -> None:
    """Проверяет значения по умолчанию и конфигурацию минорных линий."""
    raw: ProductRaw = {
        "key": "beta",
        "title": "Beta",
        "release_repos": ["owner/beta"],
        "tracking_repo": "owner/beta",
        "lines": {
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
    }
    product = parse_product_document(raw)
    validate_products((product,))
    assert product.sheet_prefix == "Beta"
    assert product.group == ""
    assert product.owner == ""
    assert product.lines[0].support_note
    assert product.lines[1].support_note == "Актуальная ветка."
    assert [line.line for line in product.lines] == ["3.5", "3.6"]


def test_parse_product_document_supports_optional_group_and_owner() -> None:
    """Проверяет разбор необязательных полей group и owner."""
    raw = make_product_raw()
    raw["group"] = " core "
    raw["owner"] = " team-a "
    product = parse_product_document(raw)
    assert product.group == "core"
    assert product.owner == "team-a"


def test_parse_product_document_rejects_legacy_products_wrapper() -> None:
    """Проверяет отказ от прежнего списка products в одном файле."""
    raw = {"products": [make_product_raw()]}
    with pytest.raises(ConfigError, match="не поддерживается"):
        parse_product_document(raw)


def test_parse_product_document_rejects_non_object_and_invalid_fields() -> None:
    """Проверяет ошибки структуры и обязательных полей продукта."""
    with pytest.raises(ConfigError, match="ожидается объект"):
        parse_product_document([])

    with pytest.raises(ConfigError) as exc_info:
        parse_product_document(
            {
                "key": " ",
                "title": "",
                "sheet_prefix": "Bad/Name",
                "release_repos": [" "],
                "tracking_repo": "",
                "lines": {"1": {"initial_latest": "", "used_versions": []}},
            }
        )
    message = str(exc_info.value)
    assert "key: ожидается непустая строка" in message
    assert "title: ожидается непустая строка" in message
    assert "release_repos: все репозитории должны быть строками" in message
    assert "initial_latest: ожидается непустая строка" in message
    assert "used_versions: ожидается непустой список строк" in message


def test_parse_product_document_collects_line_errors() -> None:
    """Проверяет ошибки строковых и объектных линий версий."""
    raw: dict[str, object] = {
        "key": "gamma",
        "title": "Gamma",
        "release_repos": ["owner/gamma"],
        "tracking_repo": "owner/gamma",
        "lines": {
            "1": "bad",
            "2": {
                "initial_latest": "2.1.0",
                "used_versions": ["ok", " "],
                "support_note": " ",
            },
        },
    }
    with pytest.raises(ConfigError) as exc_info:
        parse_product_document(raw)
    message = str(exc_info.value)
    assert "lines[1]: ожидается объект" in message
    assert "used_versions: все версии должны быть строками" in message
    assert "support_note: ожидается непустая строка" in message


def test_parse_product_document_rejects_invalid_release_repos() -> None:
    """Проверяет ошибки несписочного и пустого release_repos."""
    raw = make_product_raw()
    raw["release_repos"] = []
    with pytest.raises(ConfigError, match="ожидается непустой список строк"):
        parse_product_document(raw)

    raw["release_repos"] = ["owner/alpha", ""]
    with pytest.raises(ConfigError, match="все репозитории должны быть строками"):
        parse_product_document(raw)


def test_load_products_reads_top_level_product_files_without_wrapper(
    tmp_path: Path,
) -> None:
    """Проверяет один продукт на файл, включая вложенные каталоги, .yml и фильтры."""
    family = tmp_path / "products.d"
    nested = family / "search"
    nested.mkdir(parents=True)
    (family / "alpha.yaml").write_text(
        """
key: alpha
title: Alpha
group: core
owner: team-a
release_repos: [owner/alpha]
tracking_repo: owner/alpha
lines:
  "1.0":
    initial_latest: "1.0.1"
    used_versions: ["1.0"]
""",
        encoding="utf-8",
    )
    (nested / "beta.yml").write_text(
        """
key: beta
title: Beta
group: search
release_repos: [owner/beta]
tracking_repo: owner/beta
lines:
  "2":
    initial_latest: "2.1.0"
    used_versions: ["2.0"]
""",
        encoding="utf-8",
    )
    (family / ".hidden.yaml").write_text("not: [valid", encoding="utf-8")
    (family / "notes.txt").write_text("ignored", encoding="utf-8")
    settings = replace(config.load_settings({}), products_file=str(family))
    products = load_products(settings)
    assert [product.key for product in products] == ["alpha", "beta"]
    assert products[0].owner == "team-a"
    assert products[1].owner == ""


def test_load_products_reads_single_product_file(tmp_path: Path) -> None:
    """Проверяет одиночный YAML-файл продукта."""
    path = tmp_path / "single.yaml"
    path.write_text(
        """
key: single
title: Single
release_repos: [owner/single]
tracking_repo: owner/single
lines:
  "1":
    initial_latest: "1.2.3"
    used_versions: ["1.2"]
""",
        encoding="utf-8",
    )
    settings = replace(config.load_settings({}), products_file=str(path))
    products = load_products(settings)
    assert [product.key for product in products] == ["single"]
    assert products[0].sheet_prefix == "Single"


def test_load_products_rejects_broken_yaml(tmp_path: Path) -> None:
    """Проверяет ошибку синтаксиса YAML при загрузке файла."""
    path = tmp_path / "broken.yaml"
    path.write_text("key: [", encoding="utf-8")
    settings = replace(config.load_settings({}), products_file=str(path))
    with pytest.raises(ConfigError, match="Некорректный YAML"):
        load_products(settings)


def test_load_products_missing_path_raises(tmp_path: Path) -> None:
    """Проверяет ошибку при отсутствии каталога или файла продуктов."""
    settings = replace(
        config.load_settings({}),
        products_file=str(tmp_path / "missing"),
    )
    with pytest.raises(ConfigError, match="Не найден путь к продуктам"):
        load_products(settings)


def test_catalog_rejects_multiple_products_in_one_file(tmp_path: Path) -> None:
    """Проверяет отказ от старого списка products в файле каталога."""
    family = tmp_path / "products.d"
    family.mkdir()
    (family / "many.yaml").write_text(
        "products:\n  - key: one\n    title: One\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="не поддерживается"):
        load_products_directory(family)


def test_catalog_rejects_empty_directory(tmp_path: Path) -> None:
    """Проверяет ошибку для каталога без YAML-файлов."""
    family = tmp_path / "products.d"
    family.mkdir()
    with pytest.raises(ConfigError, match="не содержит YAML-файлов"):
        load_products_directory(family)


def test_validate_products_collects_relationship_errors() -> None:
    """Проверяет сбор ошибок репозиториев, линий и версий."""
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
        validate_products((parse_product_document(raw),))
    message = str(exc_info.value)
    assert "некорректный формат репозитория" in message
    assert "указан повторно" in message
    assert "tracking_repo должен входить" in message
    assert "линия должна иметь формат major или major.minor" in message
    assert "initial_latest не относится к линии 3" in message
    assert "версия '2.0' не относится к линии 3" in message
    assert "версия '3.5.1' не относится к линии 3.5" in message


def test_validate_products_rejects_bad_repository_and_empty_lines() -> None:
    """Проверяет ошибки отсутствия репозиториев и линий после разбора."""
    product = ProductConfig(
        key="alpha",
        title="Alpha",
        sheet_prefix="Alpha",
        release_repos=(),
        tracking_repo="bad",
        lines=(),
    )
    with pytest.raises(ConfigError) as exc_info:
        validate_products((product,))
    message = str(exc_info.value)
    assert "не задан release_repos" in message
    assert "некорректный формат tracking_repo" in message
    assert "не задано ни одной линии версий" in message


def test_validate_products_rejects_overlapping_and_duplicate_lines() -> None:
    """Проверяет запрет пересекающихся и повторяющихся линий."""
    raw = make_product_raw(
        lines={
            "3": {"initial_latest": "3.10.1", "used_versions": ["3.10"]},
            "3.5": {"initial_latest": "3.5.37", "used_versions": ["3.5"]},
        }
    )
    with pytest.raises(ConfigError, match="пересекается с линией '3'"):
        validate_products((parse_product_document(raw),))

    duplicate = ProductConfig(
        key="alpha",
        title="Alpha",
        sheet_prefix="Alpha",
        release_repos=("owner/alpha",),
        tracking_repo="owner/alpha",
        lines=(
            parse_product_document(make_product_raw()).lines[0],
            parse_product_document(make_product_raw()).lines[0],
        ),
    )
    with pytest.raises(ConfigError, match="линия версий повторяется"):
        validate_products((duplicate,))


def test_validate_products_checks_duplicates_prefixes_and_sheet_names() -> None:
    """Проверяет обнаружение дублирующихся ключей, префиксов и имён листов."""
    raw = make_product_raw()
    second = make_product_raw(
        key="alpha",
        title="Другой",
        release_repos=["owner/other"],
        tracking_repo="owner/other",
    )
    with pytest.raises(ConfigError) as exc_info:
        validate_products(
            (parse_product_document(raw), parse_product_document(second))
        )
    message = str(exc_info.value)
    assert "ключ продукта повторяется" in message
    assert "sheet_prefix 'Alpha' повторяется" in message
    assert "имя листа Excel 'Alpha-Open' повторяется" in message


def test_validate_products_rejects_bad_sheet_prefix_and_sheet_length() -> None:
    """Проверяет запрещённые символы и длину имён листов Excel."""
    bad_chars = make_product_raw(sheet_prefix="Bad/Name")
    with pytest.raises(ConfigError, match="запрещённые символы Excel"):
        validate_products((parse_product_document(bad_chars),))

    too_long = make_product_raw(sheet_prefix="VeryLongProductPrefixName")
    with pytest.raises(ConfigError, match="длиннее 31"):
        validate_products((parse_product_document(too_long),))


def test_validate_products_requires_products() -> None:
    """Проверяет требование наличия хотя бы одного продукта."""
    with pytest.raises(ConfigError, match="не задан ни один продукт"):
        validate_products(())


def test_validate_products_rejects_invalid_group() -> None:
    """Проверяет формат необязательного поля group."""
    raw = make_product_raw()
    raw["group"] = "Bad Group"
    with pytest.raises(ConfigError, match="group должен соответствовать"):
        validate_products((parse_product_document(raw),))


def test_parse_product_rejects_empty_owner() -> None:
    """Проверяет непустоту необязательного поля owner."""
    raw = make_product_raw()
    raw["owner"] = " "
    with pytest.raises(ConfigError, match="owner: ожидается непустая строка"):
        parse_product_document(raw)


def test_validate_products_rejects_bad_initial_latest_and_empty_support_note() -> None:
    """Проверяет формат initial_latest и пустой support_note после разбора."""
    product = ProductConfig(
        key="alpha",
        title="Alpha",
        sheet_prefix="Alpha",
        release_repos=("owner/alpha",),
        tracking_repo="owner/alpha",
        lines=(
            VersionLineConfig(
                line="1",
                initial_latest="bad",
                used_versions=("bad",),
                support_note="",
            ),
        ),
    )
    with pytest.raises(ConfigError) as exc_info:
        validate_products((product,))
    message = str(exc_info.value)
    assert "initial_latest должен быть версией" in message
    assert "support_note не может быть пустым" in message
