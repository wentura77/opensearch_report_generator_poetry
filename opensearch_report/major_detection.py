"""Определение мажорных версий для релизов, issues и security advisories."""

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


def major_of_version(version: str) -> str:
    """Возвращает номер мажорной версии из строки версии.

    Args:
        version: Строка версии, например ``v3.10.1``.

    Returns:
        Номер мажорной версии или пустая строка при ошибке разбора.
    """
    match = re.match(r"^[vV]?(\d+)", (version or "").strip())
    return match.group(1) if match else ""


def extract_issue_majors(
    milestone: str,
    labels: Sequence[str],
    configured_majors: Sequence[str],
) -> tuple[str, ...]:
    """Определяет мажорные линии issue по milestone, затем по labels.

    Milestone имеет приоритет. Если milestone содержит версию, labels не
    рассматриваются. Если в labels найдено несколько мажорных линий, issue
    относится ко всем ним (например, backport в 2.x и 3.x).

    Args:
        milestone: Название milestone issue.
        labels: Имена labels issue.
        configured_majors: Настроенные мажорные линии продукта.

    Returns:
        Кортеж настроенных мажорных линий; пустой кортеж означает ``Other``.
    """
    configured = {str(major) for major in configured_majors}
    milestone_match = MILESTONE_VERSION_PATTERN.search(milestone or "")
    if milestone_match:
        major = milestone_match.group(1)
        return (major,) if major in configured else ()

    found: set[str] = set()
    for label in labels:
        for match in LABEL_VERSION_PATTERN.finditer(label or ""):
            major = match.group(1)
            if major in configured:
                found.add(major)
    return tuple(sorted(found, key=int))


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


def _constraints_intersect_major(comparators: Sequence[tuple[str, Version]], major: str) -> bool:
    """Проверяет пересечение набора компараторов с диапазоном мажорной линии.

    Args:
        comparators: Разобранные компараторы диапазона.
        major: Номер мажорной линии.

    Returns:
        ``True``, если существует версия в диапазоне, принадлежащая major.
    """
    if not major.isdigit():
        return False
    major_number = int(major)
    try:
        major_low = Version(f"{major_number}.0.0")
        major_high = Version(f"{major_number + 1}.0.0")
    except InvalidVersion:
        return False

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
        in_major = major_low <= exact < major_high
        lower_ok = lower is None or exact > lower[0] or (exact == lower[0] and lower[1])
        upper_ok = upper is None or exact < upper[0] or (exact == upper[0] and upper[1])
        return in_major and lower_ok and upper_ok

    low = major_low
    low_inclusive = True
    if lower is not None:
        if lower[0] > major_low:
            low, low_inclusive = lower[0], lower[1]
        elif lower[0] == major_low:
            low_inclusive = lower[1]

    high = major_high
    high_inclusive = False
    if upper is not None:
        if upper[0] < major_high:
            high, high_inclusive = upper[0], upper[1]
        elif upper[0] == major_high:
            high_inclusive = False

    return low < high or (low == high and low_inclusive and high_inclusive)


def affected_majors_for_range(
    vulnerable_range: str,
    configured_majors: Sequence[str],
) -> tuple[str, ...] | None:
    """Возвращает настроенные major, пересекающиеся с диапазоном уязвимости.

    Args:
        vulnerable_range: Диапазон уязвимых версий.
        configured_majors: Настроенные мажорные линии продукта.

    Returns:
        Кортеж подходящих major или ``None``, если диапазон не распознан.
    """
    comparators = _parse_comparators(vulnerable_range)
    if comparators is None:
        return None
    return tuple(
        major for major in configured_majors if _constraints_intersect_major(comparators, major)
    )


def range_intersects_major(vulnerable_range: str, major: str) -> bool | None:
    """Проверяет пересечение диапазона уязвимости с одной мажорной линией.

    Args:
        vulnerable_range: Диапазон уязвимых версий.
        major: Номер мажорной линии.

    Returns:
        ``True`` или ``False``, либо ``None`` при неразбираемом диапазоне.
    """
    comparators = _parse_comparators(vulnerable_range)
    if comparators is None:
        return None
    return _constraints_intersect_major(comparators, major)


def advisory_major_states(
    vulnerabilities: Sequence[RawVulnerability],
    configured_majors: Sequence[str],
) -> dict[str, bool]:
    """Возвращает статус advisory для каждой затронутой мажорной линии.

    Advisory считается закрытым для линии, только если все затрагивающие её
    уязвимости имеют исправленную версию. Если диапазон не парсится,
    используется major из ``first_patched_version``.

    Args:
        vulnerabilities: Уязвимости внутри advisory.
        configured_majors: Настроенные мажорные линии продукта.

    Returns:
        Словарь ``major -> is_closed`` в порядке настроенных линий.
    """
    configured = set(configured_majors)
    flags_by_major: dict[str, list[bool]] = {}
    for vulnerability in vulnerabilities:
        majors = affected_majors_for_range(vulnerability.vulnerable_range, configured_majors)
        if majors is None:
            fallback_major = major_of_version(vulnerability.first_patched_version or "")
            majors = (fallback_major,) if fallback_major in configured else ()
        is_patched = bool(vulnerability.first_patched_version)
        for major in majors:
            flags_by_major.setdefault(major, []).append(is_patched)

    return {
        major: all(flags_by_major[major])
        for major in configured_majors
        if flags_by_major.get(major)
    }


def advisory_is_closed(vulnerabilities: Sequence[RawVulnerability]) -> bool:
    """Определяет общий статус закрытия advisory вне привязки к major.

    Args:
        vulnerabilities: Уязвимости внутри advisory.

    Returns:
        ``True``, если уязвимости есть и у всех указана исправленная версия.
    """
    return bool(vulnerabilities) and all(
        bool(vulnerability.first_patched_version) for vulnerability in vulnerabilities
    )
