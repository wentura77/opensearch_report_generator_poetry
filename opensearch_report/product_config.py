"""Загрузка и валидация products.yaml: продукты, репозитории и линии версий."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from config import Settings
from opensearch_report.errors import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PRODUCT_KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
REPO_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
VERSION_PATTERN = re.compile(r"^\d+(?:\.\d+)+$")
LINE_PATTERN = re.compile(r"^\d+(?:\.\d+)?$")
INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")
MAX_SHEET_TITLE_LENGTH = 31
DEFAULT_SUPPORT_NOTE = "Получает все актуальные патчи."
DEFAULT_IN_USE_VERSIONS = ("2.15", "2.19", "3.0", "3.3", "3.10")


@dataclass(frozen=True, slots=True)
class VersionLineConfig:
    """Конфигурация одной линии версий продукта.

    Attributes:
        line: Идентификатор линии: major (``3``) или minor (``3.5``).
        initial_latest: Начальная последняя версия линии.
        used_versions: Используемые минорные версии для матрицы поддержки.
        support_note: Текст политики поддержки линии.
    """

    line: str
    initial_latest: str
    used_versions: tuple[str, ...]
    support_note: str = DEFAULT_SUPPORT_NOTE


@dataclass(frozen=True, slots=True)
class ProductConfig:
    """Конфигурация продукта, его репозиториев и линий версий.

    Attributes:
        key: Уникальный ключ продукта.
        title: Отображаемое название продукта.
        sheet_prefix: Префикс листов Excel.
        release_repos: Репозитории для сбора данных.
        tracking_repo: Репозиторий для отслеживания последних версий.
        lines: Конфигурации мажорных и минорных линий версий.
    """

    key: str
    title: str
    sheet_prefix: str
    release_repos: tuple[str, ...]
    tracking_repo: str
    lines: tuple[VersionLineConfig, ...]

    def line_map(self) -> dict[str, VersionLineConfig]:
        """Возвращает отображение идентификатора линии в её конфигурацию.

        Returns:
            Словарь ``line -> VersionLineConfig``.
        """
        return {line.line: line for line in self.lines}


def _split_list(value: str) -> tuple[str, ...]:
    """Разбирает строку со списком значений через запятую.

    Args:
        value: Строка списка, например ``a, b, c``.

    Returns:
        Кортеж непустых обрезанных значений.
    """
    return tuple(item.strip() for item in value.split(",") if item.strip())


def _parse_pairs(value: str) -> dict[str, str]:
    """Разбирает строку пар ``ключ:значение`` или ``ключ=значение``.

    Args:
        value: Строка пар через запятую.

    Returns:
        Словарь разобранных пар.
    """
    result: dict[str, str] = {}
    for item in value.split(","):
        item = item.strip()
        if not item:
            continue
        key, sep, val = item.partition(":")
        if not sep:
            key, sep, val = item.partition("=")
        if sep and key.strip() and val.strip():
            result[key.strip()] = val.strip()
    return result


def _load_yaml(path: Path) -> object:
    """Читает и разбирает YAML-файл.

    Args:
        path: Путь к YAML-файлу.

    Returns:
        Разобранная структура YAML.

    Raises:
        ConfigError: При ошибке чтения файла или синтаксиса YAML.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Не удалось прочитать {path}: {exc}") from exc
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Некорректный YAML в {path}: {exc}") from exc


def _as_str(value: object, label: str, errors: list[str]) -> str:
    """Проверяет, что значение является непустой строкой.

    Args:
        value: Проверяемое значение.
        label: Путь поля для сообщения об ошибке.
        errors: Список ошибок валидации для пополнения.

    Returns:
        Обрезанная строка или пустая строка при ошибке.
    """
    if isinstance(value, str) and value.strip():
        return value.strip()
    errors.append(f"{label}: ожидается непустая строка")
    return ""


def _parse_line(
    line_key: object,
    raw_line: object,
    product_key: str,
    errors: list[str],
) -> VersionLineConfig:
    """Разбирает и валидирует конфигурацию одной линии версий.

    Args:
        line_key: Ключ линии из YAML (``3`` или ``3.5``).
        raw_line: Сырое значение линии из YAML.
        product_key: Ключ продукта для сообщений об ошибках.
        errors: Список ошибок валидации для пополнения.

    Returns:
        Конфигурация линии версий; при ошибках содержит пустые поля.
    """
    line = str(line_key).strip()
    prefix = f"products[{product_key}].lines[{line}]"
    if not isinstance(raw_line, dict):
        errors.append(f"{prefix}: ожидается объект")
        return VersionLineConfig(line=line, initial_latest="", used_versions=(), support_note="")

    initial_latest = _as_str(raw_line.get("initial_latest"), f"{prefix}.initial_latest", errors)
    raw_used = raw_line.get("used_versions")
    used_versions: tuple[str, ...] = ()
    if isinstance(raw_used, list) and raw_used:
        bad_items = [item for item in raw_used if not isinstance(item, str) or not item.strip()]
        if bad_items:
            errors.append(f"{prefix}.used_versions: все версии должны быть строками")
        else:
            used_versions = tuple(item.strip() for item in raw_used)
    else:
        errors.append(f"{prefix}.used_versions: ожидается непустой список строк")

    raw_note = raw_line.get("support_note")
    if raw_note is None:
        support_note = DEFAULT_SUPPORT_NOTE
    elif isinstance(raw_note, str) and raw_note.strip():
        support_note = raw_note.strip()
    else:
        errors.append(f"{prefix}.support_note: ожидается непустая строка")
        support_note = DEFAULT_SUPPORT_NOTE

    return VersionLineConfig(
        line=line,
        initial_latest=initial_latest,
        used_versions=used_versions,
        support_note=support_note,
    )


def _parse_product(index: int, raw_product: object, errors: list[str]) -> ProductConfig | None:
    """Разбирает и валидирует конфигурацию одного продукта.

    Args:
        index: Индекс продукта в списке YAML.
        raw_product: Сырое значение продукта из YAML.
        errors: Список ошибок валидации для пополнения.

    Returns:
        Конфигурация продукта или ``None``, если элемент не является объектом.
    """
    if not isinstance(raw_product, dict):
        errors.append(f"products[{index}]: ожидается объект")
        return None

    key = _as_str(raw_product.get("key"), f"products[{index}].key", errors)
    label = key or f"#{index}"
    title = _as_str(raw_product.get("title"), f"products[{label}].title", errors)
    raw_prefix = raw_product.get("sheet_prefix")
    sheet_prefix = (
        _as_str(raw_prefix, f"products[{label}].sheet_prefix", errors)
        if raw_prefix is not None
        else (title or key)
    )

    raw_repos = raw_product.get("release_repos")
    release_repos: tuple[str, ...] = ()
    if isinstance(raw_repos, list) and raw_repos:
        if any(not isinstance(repo, str) or not repo.strip() for repo in raw_repos):
            errors.append(f"products[{label}].release_repos: все репозитории должны быть строками")
        else:
            release_repos = tuple(repo.strip() for repo in raw_repos)
    else:
        errors.append(f"products[{label}].release_repos: ожидается непустой список строк")

    tracking_repo = _as_str(
        raw_product.get("tracking_repo"),
        f"products[{label}].tracking_repo",
        errors,
    )

    raw_lines = raw_product.get("lines")
    if raw_lines is None:
        raw_lines = raw_product.get("majors")
    lines: list[VersionLineConfig] = []
    if isinstance(raw_lines, dict) and raw_lines:
        for line_key, raw_line in raw_lines.items():
            lines.append(_parse_line(line_key, raw_line, label, errors))
    else:
        errors.append(f"products[{label}].lines: ожидается непустой объект линий версий")

    return ProductConfig(
        key=key,
        title=title,
        sheet_prefix=sheet_prefix,
        release_repos=release_repos,
        tracking_repo=tracking_repo,
        lines=tuple(lines),
    )


def parse_products_data(data: object) -> tuple[ProductConfig, ...]:
    """Разбирает загруженную YAML-структуру в список конфигураций продуктов.

    Args:
        data: Разобранное содержимое ``products.yaml``.

    Returns:
        Кортеж конфигураций продуктов.

    Raises:
        ConfigError: Если структура верхнего уровня или поля некорректны.
    """
    errors: list[str] = []
    if not isinstance(data, dict):
        raise ConfigError("products.yaml: ожидается объект верхнего уровня с ключом products")
    raw_products = data.get("products")
    if not isinstance(raw_products, list) or not raw_products:
        raise ConfigError("products.yaml: список products должен быть непустым")

    products: list[ProductConfig] = []
    for index, raw_product in enumerate(raw_products):
        product = _parse_product(index, raw_product, errors)
        if product is not None:
            products.append(product)
    if errors:
        raise ConfigError("; ".join(errors))
    return tuple(products)


def _line_parts(line: str) -> tuple[str, ...]:
    """Разбивает идентификатор линии версий на числовые компоненты.

    Args:
        line: Идентификатор линии, например ``3`` или ``3.5``.

    Returns:
        Кортеж компонентов линии.
    """
    return tuple(part for part in line.split(".") if part)


def _lines_overlap(first: str, second: str) -> bool:
    """Проверяет пересечение двух линий версий.

    Args:
        first: Первый идентификатор линии.
        second: Второй идентификатор линии.

    Returns:
        ``True``, если одна линия включает другую или они совпадают.
    """
    first_parts = _line_parts(first)
    second_parts = _line_parts(second)
    shorter, longer = sorted((first_parts, second_parts), key=len)
    return bool(shorter) and longer[: len(shorter)] == shorter


def _version_belongs_to_line(version: str, line: str, *, allow_patch: bool) -> bool:
    """Проверяет принадлежность версии заданной линии.

    Args:
        version: Строка версии, например ``3.5.17``.
        line: Идентификатор линии ``3`` или ``3.5``.
        allow_patch: Разрешать ли дополнительные компоненты после линии.

    Returns:
        ``True``, если версия относится к линии.
    """
    line_parts = _line_parts(line)
    version_parts = tuple(version.split("."))
    if not line_parts or version_parts[: len(line_parts)] != line_parts:
        return False
    if len(line_parts) == 1 or allow_patch:
        return True
    return len(version_parts) == len(line_parts)


def validate_products(products: tuple[ProductConfig, ...]) -> None:
    """Проверяет согласованность продуктов, репозиториев, линий и имён листов.

    Args:
        products: Конфигурации продуктов для проверки.

    Raises:
        ConfigError: Если найдена хотя бы одна ошибка валидации.
    """
    errors: list[str] = []
    if not products:
        errors.append("не задан ни один продукт")

    seen_keys: set[str] = set()
    seen_prefixes: set[str] = set()
    seen_sheet_titles: set[str] = set()

    for product in products:
        prefix = f"продукт '{product.key or '?'}'"
        if not product.key or not PRODUCT_KEY_PATTERN.match(product.key):
            errors.append(f"{prefix}: key должен соответствовать ^[a-z0-9][a-z0-9_-]*$")
        elif product.key in seen_keys:
            errors.append(f"{prefix}: ключ продукта повторяется")
        else:
            seen_keys.add(product.key)

        if not product.title:
            errors.append(f"{prefix}: не задан title")

        if not product.sheet_prefix:
            errors.append(f"{prefix}: не задан sheet_prefix")
        else:
            if INVALID_SHEET_CHARS.search(product.sheet_prefix):
                errors.append(f"{prefix}: sheet_prefix содержит запрещённые символы Excel")
            prefix_key = product.sheet_prefix.lower()
            if prefix_key in seen_prefixes:
                errors.append(f"{prefix}: sheet_prefix '{product.sheet_prefix}' повторяется")
            seen_prefixes.add(prefix_key)

        if not product.release_repos:
            errors.append(f"{prefix}: не задан release_repos")
        seen_repos: set[str] = set()
        for repo in product.release_repos:
            if not REPO_NAME_PATTERN.match(repo):
                errors.append(f"{prefix}: некорректный формат репозитория '{repo}' (ожидается owner/repo)")
            if repo in seen_repos:
                errors.append(f"{prefix}: репозиторий '{repo}' указан повторно")
            seen_repos.add(repo)

        if not product.tracking_repo:
            errors.append(f"{prefix}: не задан tracking_repo")
        elif not REPO_NAME_PATTERN.match(product.tracking_repo):
            errors.append(
                f"{prefix}: некорректный формат tracking_repo '{product.tracking_repo}'"
            )
        elif product.tracking_repo not in product.release_repos:
            errors.append(f"{prefix}: tracking_repo должен входить в release_repos")

        if not product.lines:
            errors.append(f"{prefix}: не задано ни одной линии версий")

        seen_lines: list[str] = []
        for line in product.lines:
            line_label = f"{prefix}, линия '{line.line}'"
            if not LINE_PATTERN.match(line.line):
                errors.append(
                    f"{line_label}: линия должна иметь формат major или major.minor "
                    "(например, 3 или 3.5)"
                )
            overlapping = [known for known in seen_lines if _lines_overlap(line.line, known)]
            if overlapping:
                if line.line in overlapping:
                    errors.append(f"{line_label}: линия версий повторяется")
                else:
                    errors.append(
                        f"{line_label}: линия пересекается с линией '{overlapping[0]}'"
                    )
            seen_lines.append(line.line)

            if not line.initial_latest or not VERSION_PATTERN.match(line.initial_latest):
                errors.append(
                    f"{line_label}: initial_latest должен быть версией вида 3.10.1"
                )
            elif not _version_belongs_to_line(
                line.initial_latest,
                line.line,
                allow_patch=True,
            ):
                errors.append(
                    f"{line_label}: initial_latest не относится к линии {line.line}"
                )

            if not line.used_versions:
                errors.append(f"{line_label}: used_versions не может быть пустым")
            for version in line.used_versions:
                if not VERSION_PATTERN.match(version):
                    errors.append(f"{line_label}: некорректная версия '{version}'")
                elif not _version_belongs_to_line(
                    version,
                    line.line,
                    allow_patch=len(_line_parts(line.line)) == 1,
                ):
                    errors.append(
                        f"{line_label}: версия '{version}' не относится к линии {line.line}"
                    )

            if not line.support_note:
                errors.append(f"{line_label}: support_note не может быть пустым")

        if product.sheet_prefix:
            for state in ("Open", "Closed"):
                _validate_sheet_title(
                    f"{product.sheet_prefix}-{state}",
                    prefix,
                    seen_sheet_titles,
                    errors,
                )

    if errors:
        raise ConfigError("; ".join(errors))


def _validate_sheet_title(
    title: str,
    product_label: str,
    seen_titles: set[str],
    errors: list[str],
) -> None:
    """Проверяет длину и уникальность имени листа Excel.

    Args:
        title: Имя листа.
        product_label: Подпись продукта для сообщения об ошибке.
        seen_titles: Множество уже встреченных имён в нижнем регистре.
        errors: Список ошибок валидации для пополнения.
    """
    if len(title) > MAX_SHEET_TITLE_LENGTH:
        errors.append(
            f"{product_label}: имя листа Excel '{title}' длиннее {MAX_SHEET_TITLE_LENGTH} символов"
        )
    lowered = title.lower()
    if lowered in seen_titles:
        errors.append(f"{product_label}: имя листа Excel '{title}' повторяется")
    seen_titles.add(lowered)


def _legacy_products(source: Mapping[str, str]) -> tuple[ProductConfig, ...] | None:
    """Строит конфигурацию продуктов из устаревших переменных окружения.

    Args:
        source: Отображение переменных окружения.

    Returns:
        Кортеж конфигураций продуктов или ``None``, если ``RELEASE_REPOS`` не задан.
    """
    release_repos = _split_list(source.get("RELEASE_REPOS", ""))
    if not release_repos:
        return None
    dashboards_repos = _split_list(source.get("DASHBOARDS_REPOS", ""))
    tracking_repo = source.get("VERSION_TRACKING_REPO", "").strip()
    initial = _parse_pairs(source.get("INITIAL_BRANCH_VERSIONS", "")) or {
        "2": "2.19.9",
        "3": "3.10.1",
    }
    in_use = _split_list(source.get("IN_USE_VERSIONS", "")) or DEFAULT_IN_USE_VERSIONS

    lines: list[VersionLineConfig] = []
    major_keys = sorted(
        {*initial.keys(), *(version.split(".")[0] for version in in_use)},
        key=lambda value: int(value) if value.isdigit() else value,
    )
    for major in major_keys:
        initial_latest = initial.get(major, f"{major}.0.0")
        used = tuple(version for version in in_use if version.split(".")[0] == major)
        if not used:
            initial_minor = ".".join(initial_latest.split(".")[:2])
            used = (initial_minor,)
        note = (
            "Поддержка продлится до выхода OpenSearch 4.0."
            if major == "2"
            else DEFAULT_SUPPORT_NOTE
        )
        lines.append(
            VersionLineConfig(
                line=major,
                initial_latest=initial_latest,
                used_versions=used,
                support_note=note,
            )
        )

    core_repos = [repo for repo in release_repos if repo not in dashboards_repos] or list(release_repos)
    core_tracking = tracking_repo if tracking_repo in core_repos else core_repos[0]
    products = [
        ProductConfig(
            key="opensearch",
            title="OpenSearch",
            sheet_prefix="OpenSearch",
            release_repos=tuple(core_repos),
            tracking_repo=core_tracking,
            lines=tuple(lines),
        )
    ]
    if dashboards_repos:
        products.append(
            ProductConfig(
                key="dashboards",
                title="OpenSearch Dashboards",
                sheet_prefix="Dashboards",
                release_repos=dashboards_repos,
                tracking_repo=dashboards_repos[0],
                lines=tuple(lines),
            )
        )
    return tuple(products)


def load_products(
    settings: Settings,
    env: Mapping[str, str] | None = None,
) -> tuple[ProductConfig, ...]:
    """Загружает продукты из файла ``PRODUCTS_FILE`` или legacy-окружения.

    Args:
        settings: Глобальные настройки с путём к файлу продуктов.
        env: Отображение переменных окружения; по умолчанию ``os.environ``.

    Returns:
        Кортеж валидированных конфигураций продуктов.

    Raises:
        ConfigError: Если файл не найден и legacy-настройки отсутствуют,
            либо конфигурация не прошла валидацию.
    """
    source = os.environ if env is None else env
    path = Path(settings.products_file)
    if not path.is_absolute():
        path = PROJECT_ROOT / path

    if path.exists():
        products = parse_products_data(_load_yaml(path))
    else:
        legacy = _legacy_products(source)
        if legacy is None:
            raise ConfigError(
                f"Не найден файл продуктов {path}. Создайте products.yaml (см. пример в репозитории)."
            )
        products = legacy

    validate_products(products)
    return products
