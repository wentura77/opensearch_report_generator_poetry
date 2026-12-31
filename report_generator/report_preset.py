"""Загрузка presets отчётов и выбор продуктов по ключам или группам."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import yaml

from config import Settings, get_default_settings, resolve_project_path
from report_generator.errors import ConfigError
from report_generator.product_config import (
    GROUP_KEY_PATTERN,
    PRODUCT_KEY_PATTERN,
    ProductConfig,
)

REPORT_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def _default_reports_dir() -> Path:
    """Возвращает каталог presets из настроек по умолчанию.

    Returns:
        Абсолютный путь к каталогу presets.
    """
    return resolve_project_path(get_default_settings().reports_dir)


def _default_products_dir() -> str:
    """Возвращает путь к каталогу продуктов из настроек по умолчанию.

    Returns:
        Относительный или абсолютный путь к продуктам.
    """
    return get_default_settings().products_file


@dataclass(frozen=True, slots=True)
class ReportPreset:
    """Параметры preset отчёта.

    Attributes:
        name: Имя preset (имя файла без расширения).
        products_dir: Каталог продуктов, из которого выбираются продукты.
        title: Необязательный заголовок отчёта; ``None`` сохраняет текущий.
        output_dir: Необязательный каталог результатов; ``None`` сохраняет текущий.
        product_keys: Явно выбранные ключи продуктов.
        groups: Группы продуктов для включения в отчёт.
    """

    name: str
    products_dir: str
    title: str | None
    output_dir: str | None
    product_keys: tuple[str, ...]
    groups: tuple[str, ...]


def _load_yaml(path: Path) -> object:
    """Читает и разбирает YAML-файл preset.

    Args:
        path: Путь к файлу preset.

    Returns:
        Разобранная структура YAML.

    Raises:
        ConfigError: При ошибке чтения или синтаксиса YAML.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Не удалось прочитать {path}: {exc}") from exc
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Некорректный YAML в {path}: {exc}") from exc


def _optional_text(
    raw: dict[object, object],
    field: str,
    source: str,
    errors: list[str],
) -> str | None:
    """Разбирает необязательное непустое строковое поле preset.

    Args:
        raw: Разобранный объект YAML.
        field: Имя поля.
        source: Подпись файла для сообщений об ошибках.
        errors: Список ошибок для пополнения.

    Returns:
        Обрезанная строка или ``None``, если поле отсутствует.
    """
    value = raw.get(field)
    if value is None:
        return None
    if isinstance(value, str) and value.strip():
        return value.strip()
    errors.append(f"{source}.{field}: ожидается непустая строка")
    return None


def _string_list(
    raw: dict[object, object],
    field: str,
    source: str,
    pattern: re.Pattern[str],
    errors: list[str],
) -> tuple[str, ...]:
    """Разбирает необязательный список строковых идентификаторов.

    Args:
        raw: Разобранный объект YAML.
        field: Имя поля со списком.
        source: Подпись файла для сообщений об ошибках.
        pattern: Регулярное выражение допустимого идентификатора.
        errors: Список ошибок для пополнения.

    Returns:
        Кортеж уникальных идентификаторов в порядке объявления.
    """
    if field not in raw or raw.get(field) is None:
        return ()
    value = raw.get(field)
    if not isinstance(value, list) or not value:
        errors.append(f"{source}.{field}: ожидается непустой список строк")
        return ()
    items: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            errors.append(f"{source}.{field}[{index}]: ожидается непустая строка")
            continue
        normalized = item.strip()
        if not pattern.match(normalized):
            errors.append(
                f"{source}.{field}[{index}]: '{normalized}' содержит недопустимые символы"
            )
            continue
        items.append(normalized)
    return tuple(dict.fromkeys(items))


def parse_report_preset(
    data: object,
    name: str = "<preset>",
    source: str = "preset",
    *,
    default_products_dir: str | None = None,
) -> ReportPreset:
    """Разбирает и валидирует структуру preset отчёта.

    Args:
        data: Разобранное содержимое YAML.
        name: Имя preset.
        source: Подпись источника для сообщений об ошибках.
        default_products_dir: Каталог продуктов, если он не задан в preset.

    Returns:
        Провалидированный preset.

    Raises:
        ConfigError: Если структура или поля preset некорректны.
    """
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: ожидается объект с параметрами отчёта")
    raw: dict[object, object] = data
    errors: list[str] = []
    title = _optional_text(raw, "title", source, errors)
    output_dir = _optional_text(raw, "output_dir", source, errors)
    fallback_products_dir = default_products_dir or _default_products_dir()
    products_dir = (
        _optional_text(raw, "products_dir", source, errors) or fallback_products_dir
    )
    product_keys = _string_list(
        raw,
        "products",
        source,
        PRODUCT_KEY_PATTERN,
        errors,
    )
    groups = _string_list(raw, "groups", source, GROUP_KEY_PATTERN, errors)
    if errors:
        raise ConfigError("; ".join(errors))
    return ReportPreset(
        name=name,
        products_dir=products_dir,
        title=title,
        output_dir=output_dir,
        product_keys=product_keys,
        groups=groups,
    )


def load_report_preset(
    name: str,
    reports_dir: Path | None = None,
    *,
    default_products_dir: str | None = None,
) -> ReportPreset:
    """Загружает preset отчёта из ``config/reports/<name>.yaml``.

    Args:
        name: Имя preset без расширения.
        reports_dir: Каталог preset; по умолчанию из настроек.
        default_products_dir: Каталог продуктов, если он не задан в preset.

    Returns:
        Провалидированный preset.

    Raises:
        ConfigError: Если имя недопустимо, файл отсутствует или некорректен.
    """
    normalized = name.strip()
    if not REPORT_NAME_PATTERN.match(normalized):
        raise ConfigError(
            f"Некорректное имя отчёта '{name}': допустимы латиница, цифры, '_' и '-'"
        )
    directory = reports_dir or _default_reports_dir()
    path = directory / f"{normalized}.yaml"
    if not path.exists():
        raise ConfigError(f"Не найден preset отчёта {path}")
    data = _load_yaml(path)
    return parse_report_preset(
        data,
        name=normalized,
        source=f"preset '{normalized}'",
        default_products_dir=default_products_dir,
    )


def load_report_presets(
    reports_dir: Path | None = None,
    *,
    default_products_dir: str | None = None,
) -> tuple[ReportPreset, ...]:
    """Загружает все presets отчётов из каталога в алфавитном порядке.

    Args:
        reports_dir: Каталог preset; по умолчанию из настроек.
        default_products_dir: Каталог продуктов, если он не задан в preset.

    Returns:
        Кортеж провалидированных preset в порядке имён файлов.

    Raises:
        ConfigError: Если каталог отсутствует или содержит некорректный preset.
    """
    directory = reports_dir or _default_reports_dir()
    if not directory.is_dir():
        raise ConfigError(f"Не найден каталог presets отчётов {directory}")
    paths = sorted(
        (
            path
            for path in directory.glob("*.yaml")
            if path.is_file() and not path.name.startswith(".")
        ),
        key=lambda path: path.stem,
    )
    return tuple(
        load_report_preset(
            path.stem,
            reports_dir=directory,
            default_products_dir=default_products_dir,
        )
        for path in paths
    )


def select_preset_products(
    products: Sequence[ProductConfig],
    preset: ReportPreset,
) -> tuple[ProductConfig, ...]:
    """Выбирает продукты отчёта по ключам и группам preset.

    Явно перечисленные ключи идут в порядке списка, затем добавляются продукты
    из выбранных групп в порядке каталога. Если фильтры не заданы, возвращаются
    все продукты.

    Args:
        products: Все продукты из каталога.
        preset: Preset отчёта с фильтрами.

    Returns:
        Кортеж выбранных продуктов.

    Raises:
        ConfigError: Если preset ссылается на неизвестный продукт или группу.
    """
    if not preset.product_keys and not preset.groups:
        return tuple(products)

    by_key = {product.key: product for product in products}
    missing_keys = [key for key in preset.product_keys if key not in by_key]
    if missing_keys:
        raise ConfigError(
            f"Отчёт '{preset.name}': неизвестные продукты: {', '.join(missing_keys)}"
        )
    known_groups = {product.group for product in products if product.group}
    missing_groups = [group for group in preset.groups if group not in known_groups]
    if missing_groups:
        raise ConfigError(
            f"Отчёт '{preset.name}': неизвестные группы: {', '.join(missing_groups)}"
        )

    selected: list[ProductConfig] = []
    seen: set[str] = set()
    for key in preset.product_keys:
        product = by_key[key]
        if product.key not in seen:
            selected.append(product)
            seen.add(product.key)
    for product in products:
        if product.group in preset.groups and product.key not in seen:
            selected.append(product)
            seen.add(product.key)
    return tuple(selected)


def apply_report_preset(settings: Settings, preset: ReportPreset) -> Settings:
    """Применяет preset к глобальным настройкам.

    Args:
        settings: Исходные настройки запуска.
        preset: Preset отчёта.

    Returns:
        Новые настройки с учётом каталога продуктов, заголовка и каталога вывода.
    """
    return replace(
        settings,
        products_file=preset.products_dir,
        report_title=preset.title if preset.title is not None else settings.report_title,
        output_dir=preset.output_dir if preset.output_dir is not None else settings.output_dir,
    )
