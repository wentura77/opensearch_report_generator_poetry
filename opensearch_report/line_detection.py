"""Определение линий версий для релизов, issues и security advisories."""

import re
from collections.abc import Sequence

from packaging.version import InvalidVersion, Version

from opensearch_report.models import RawVulnerability

MILESTONE_VERSION_PATTERN = re.compile(r"(?<![\d.])[vV]?(\d+)\.(\d+|[xX])(?:\.(\d+|[xX]))?")
LABEL_VERSION_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])[vV]?(\d+)\.(\d+|[xX])(?:\.(\d+|[xX]))?(?![A-Za-z0-9])"
)
COMPARATOR_PATTERN = re.compile(r"^(<=|>=|==|=|<|>)?\s*[vV]?(\d+(?:\.\d+)*)$")
RANGE_SPLIT_PATTERN = re.compile(r",|\s+(?=[<>]=?)")
VERSION_PREFIX_PATTERN = re.compile(r"^[vV]?(\d+(?:\.\d+)*)")


def _line_parts(line: str) -> tuple[int, ...] | None:
    """Разбирает идентификатор линии версий на числовые компоненты.

    Args:
        line: Идентификатор линии ``3`` или ``3.5``.

    Returns:
        Кортеж чисел или ``None`` для некорректного формата.
    """
    parts = line.strip().split(".")
    if len(parts) not in (1, 2) or not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def version_parts(version: str) -> tuple[int, ...]:
    """Извлекает начальные числовые компоненты версии.

    Args:
        version: Строка версии, например ``v3.10.1``.

    Returns:
        Кортеж чисел или пустой кортеж при ошибке разбора.
    """
    match = VERSION_PREFIX_PATTERN.match((version or "").strip())
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def version_in_line(version: str, line: str) -> bool:
    """Проверяет принадлежность версии заданной линии.

    Args:
        version: Строка версии, например ``v3.5.12``.
        line: Идентификатор линии ``3`` или ``3.5``.

    Returns:
        ``True``, если версия попадает в линию.
    """
    line_parts = _line_parts(line)
    parts = version_parts(version)
    if line_parts is None or len(parts) < len(line_parts):
        return False
    return parts[: len(line_parts)] == line_parts


def line_of_version(version: str, configured_lines: Sequence[str]) -> str:
    """Возвращает наиболее специфичную настроенную линию для версии.

    Args:
        version: Строка версии, например ``3.5.12``.
        configured_lines: Настроенные линии версий продукта.

    Returns:
        Идентификатор подходящей линии или пустая строка.
    """
    matches = [line for line in configured_lines if version_in_line(version, line)]
    if not matches:
        return ""
    return max(matches, key=lambda line: len(_line_parts(line) or ()))


def _sort_lines(lines: set[str]) -> tuple[str, ...]:
    """Сортирует идентификаторы линий по числовым компонентам.

    Args:
        lines: Множество идентификаторов линий.

    Returns:
        Отсортированный кортеж линий.
    """
    return tuple(sorted(lines, key=lambda line: _line_parts(line) or (10**9,)))


def _matching_lines(
    major: int,
    minor: str,
    configured_lines: Sequence[str],
) -> list[str]:
    """Находит настроенные линии, соответствующие версии из milestone/label.

    Args:
        major: Мажорный номер из текста.
        minor: Минорный номер или символ ``x``.
        configured_lines: Настроенные линии версий продукта.

    Returns:
        Список подходящих идентификаторов линий.
    """
    matched: list[str] = []
    for line in configured_lines:
        parts = _line_parts(line)
        if parts is None or parts[0] != major:
            continue
        if (
            len(parts) == 1
            or minor.lower() == "x"
            or (minor.isdigit() and int(minor) == parts[1])
        ):
            matched.append(line)
    return matched


def _collect_lines_from_pattern(
    text: str,
    pattern: re.Pattern[str],
    configured_lines: Sequence[str],
) -> set[str]:
    """Собирает совпавшие настроенные линии по всем версиям в тексте.

    Args:
        text: Проверяемый текст milestone или label.
        pattern: Регулярное выражение для извлечения версий.
        configured_lines: Настроенные линии версий продукта.

    Returns:
        Множество подходящих идентификаторов линий.
    """
    found: set[str] = set()
    for match in pattern.finditer(text or ""):
        major = int(match.group(1))
        minor = match.group(2)
        found.update(_matching_lines(major, minor, configured_lines))
    return found


def extract_issue_lines(
    milestone: str,
    labels: Sequence[str],
    configured_lines: Sequence[str],
) -> tuple[str, ...]:
    """Определяет линии issue по milestone, затем по labels.

    Milestone имеет приоритет: если он содержит версию, labels не
    рассматриваются. Несколько подходящих label добавляют issue ко всем
    соответствующим линиям (например, backport в 3.5 и 3.6).

    Args:
        milestone: Название milestone issue.
        labels: Имена labels issue.
        configured_lines: Настроенные линии версий продукта.

    Returns:
        Кортеж идентификаторов линий; пустой кортеж означает ``Other``.
    """
    milestone_text = milestone or ""
    if MILESTONE_VERSION_PATTERN.search(milestone_text):
        found = _collect_lines_from_pattern(
            milestone_text,
            MILESTONE_VERSION_PATTERN,
            configured_lines,
        )
        return _sort_lines(found)

    label_lines: set[str] = set()
    for label in labels:
        label_lines.update(
            _collect_lines_from_pattern(label or "", LABEL_VERSION_PATTERN, configured_lines)
        )
    return _sort_lines(label_lines)


def _parse_comparators(vulnerable_range: str) -> list[tuple[str, Version]] | None:
    """Разбирает строку диапазона уязвимых версий на компараторы.

    Args:
        vulnerable_range: Диапазон вида ``>= 2.0.0, < 2.19.1``.

    Returns:
        Список пар «оператор, версия» или ``None`` при ошибке разбора.
    """
    text = (vulnerable_range or "").strip()
    if not text:
        return None
    parts = [part.strip() for part in RANGE_SPLIT_PATTERN.split(text) if part.strip()]
    if not parts:
        return None
    comparators: list[tuple[str, Version]] = []
    for part in parts:
        match = COMPARATOR_PATTERN.match(part)
        if not match:
            return None
        operator = match.group(1) or "=="
        try:
            version = Version(match.group(2))
        except InvalidVersion:
            return None
        comparators.append((operator, version))
    return comparators


def _line_bounds(line: str) -> tuple[Version, Version] | None:
    """Возвращает полуинтервал версий, покрываемый линией.

    Args:
        line: Идентификатор линии ``3`` или ``3.5``.

    Returns:
        Пару «нижняя граница включительно, верхняя граница исключительно»
        или ``None`` при некорректной линии.
    """
    parts = _line_parts(line)
    if parts is None:
        return None
    try:
        if len(parts) == 1:
            return Version(f"{parts[0]}.0.0"), Version(f"{parts[0] + 1}.0.0")
        return (
            Version(f"{parts[0]}.{parts[1]}.0"),
            Version(f"{parts[0]}.{parts[1] + 1}.0"),
        )
    except InvalidVersion:
        return None


def _constraints_intersect_line(
    comparators: Sequence[tuple[str, Version]],
    line: str,
) -> bool:
    """Проверяет пересечение компараторов с диапазоном линии версий.

    Args:
        comparators: Разобранные компараторы диапазона.
        line: Идентификатор линии ``3`` или ``3.5``.

    Returns:
        ``True``, если существует версия из диапазона, принадлежащая линии.
    """
    bounds = _line_bounds(line)
    if bounds is None:
        return False
    line_low, line_high = bounds

    lower: tuple[Version, bool] | None = None
    upper: tuple[Version, bool] | None = None
    exact: Version | None = None

    def update_lower(version: Version, inclusive: bool) -> None:
        """Обновляет самую строгую нижнюю границу диапазона.

        Args:
            version: Версия границы.
            inclusive: Включается ли граница в диапазон.
        """
        nonlocal lower
        if lower is None or version > lower[0]:
            lower = (version, inclusive)
        elif version == lower[0]:
            lower = (version, lower[1] and inclusive)

    def update_upper(version: Version, inclusive: bool) -> None:
        """Обновляет самую строгую верхнюю границу диапазона.

        Args:
            version: Версия границы.
            inclusive: Включается ли граница в диапазон.
        """
        nonlocal upper
        if upper is None or version < upper[0]:
            upper = (version, inclusive)
        elif version == upper[0]:
            upper = (version, upper[1] and inclusive)

    for operator, version in comparators:
        if operator == ">=":
            update_lower(version, True)
        elif operator == ">":
            update_lower(version, False)
        elif operator == "<=":
            update_upper(version, True)
        elif operator == "<":
            update_upper(version, False)
        elif operator in {"==", "="}:
            if exact is not None and exact != version:
                return False
            exact = version

    if exact is not None:
        in_line = line_low <= exact < line_high
        lower_ok = lower is None or exact > lower[0] or (exact == lower[0] and lower[1])
        upper_ok = upper is None or exact < upper[0] or (exact == upper[0] and upper[1])
        return in_line and lower_ok and upper_ok

    low = line_low
    low_inclusive = True
    if lower is not None:
        if lower[0] > line_low:
            low, low_inclusive = lower[0], lower[1]
        elif lower[0] == line_low:
            low_inclusive = lower[1]

    high = line_high
    high_inclusive = False
    if upper is not None:
        if upper[0] < line_high:
            high, high_inclusive = upper[0], upper[1]
        elif upper[0] == line_high:
            high_inclusive = False

    return low < high or (low == high and low_inclusive and high_inclusive)


def affected_lines_for_range(
    vulnerable_range: str,
    configured_lines: Sequence[str],
) -> tuple[str, ...] | None:
    """Возвращает линии, пересекающиеся с диапазоном уязвимости.

    Args:
        vulnerable_range: Диапазон уязвимых версий.
        configured_lines: Настроенные линии версий продукта.

    Returns:
        Кортеж подходящих линий или ``None``, если диапазон не распознан.
    """
    comparators = _parse_comparators(vulnerable_range)
    if comparators is None:
        return None
    return tuple(
        line
        for line in configured_lines
        if _constraints_intersect_line(comparators, line)
    )


def range_intersects_line(vulnerable_range: str, line: str) -> bool | None:
    """Проверяет пересечение диапазона уязвимости с одной линией версий.

    Args:
        vulnerable_range: Диапазон уязвимых версий.
        line: Идентификатор линии ``3`` или ``3.5``.

    Returns:
        ``True`` или ``False``, либо ``None`` при неразбираемом диапазоне.
    """
    comparators = _parse_comparators(vulnerable_range)
    if comparators is None:
        return None
    return _constraints_intersect_line(comparators, line)


def advisory_line_states(
    vulnerabilities: Sequence[RawVulnerability],
    configured_lines: Sequence[str],
) -> dict[str, bool]:
    """Возвращает статус advisory для каждой затронутой линии версий.

    Advisory считается закрытым для линии, только если все затрагивающие её
    уязвимости имеют исправленную версию. Если диапазон не парсится,
    используется линия из ``first_patched_version``.

    Args:
        vulnerabilities: Уязвимости внутри advisory.
        configured_lines: Настроенные линии версий продукта.

    Returns:
        Словарь ``line -> is_closed`` в порядке настроенных линий.
    """
    configured = tuple(configured_lines)
    configured_set = set(configured)
    flags_by_line: dict[str, list[bool]] = {}
    for vulnerability in vulnerabilities:
        lines = affected_lines_for_range(vulnerability.vulnerable_range, configured)
        if lines is None:
            fallback_line = line_of_version(
                vulnerability.first_patched_version or "",
                configured,
            )
            lines = (fallback_line,) if fallback_line in configured_set else ()
        is_patched = bool(vulnerability.first_patched_version)
        for line in lines:
            flags_by_line.setdefault(line, []).append(is_patched)

    return {
        line: all(flags_by_line[line])
        for line in configured
        if flags_by_line.get(line)
    }


def advisory_is_closed(vulnerabilities: Sequence[RawVulnerability]) -> bool:
    """Определяет общий статус закрытия advisory вне привязки к линии.

    Args:
        vulnerabilities: Уязвимости внутри advisory.

    Returns:
        ``True``, если уязвимости есть и у всех указана исправленная версия.
    """
    return bool(vulnerabilities) and all(
        bool(vulnerability.first_patched_version) for vulnerability in vulnerabilities
    )
