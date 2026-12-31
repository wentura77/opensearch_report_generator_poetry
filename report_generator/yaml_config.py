"""Общие помощники загрузки и валидации YAML-конфигураций отчёта."""

from collections.abc import Iterator, Mapping
from pathlib import Path

import yaml

from report_generator.errors import ConfigError


def _ensure_string_keys(data: Mapping[object, object], path: str) -> dict[str, object]:
    """Копирует словарь, проверяя, что все ключи являются строками.

    Args:
        data: Исходный словарь из YAML.
        path: Путь узла для сообщения об ошибке.

    Returns:
        Словарь с гарантированно строковыми ключами.

    Raises:
        ConfigError: Если хотя бы один ключ не является строкой.
    """
    result: dict[str, object] = {}
    for key, value in data.items():
        if not isinstance(key, str):
            raise ConfigError(f"{path}: ключи должны быть строками")
        result[key] = value
    return result


class YamlNode:
    """Типизированный узел YAML-конфигурации с путём для сообщений об ошибках.

    Attributes:
        _data: Словарь полей узла.
        _path: Полный путь узла в файле (например, ``report_rules.yaml.support``).
    """

    def __init__(self, data: Mapping[str, object], path: str) -> None:
        """Инициализирует узел конфигурации.

        Args:
            data: Проверенный словарь со строковыми ключами.
            path: Путь узла для сообщений об ошибках.
        """
        self._data = dict(data)
        self._path = path

    @property
    def path(self) -> str:
        """Возвращает путь узла для формирования сообщений об ошибках.

        Returns:
            Строковый путь узла.
        """
        return self._path

    def __iter__(self) -> Iterator[str]:
        """Итерирует по именам полей узла в порядке YAML-файла.

        Returns:
            Итератор ключей узла.
        """
        return iter(self._data)

    def require_keys(self, required: tuple[str, ...]) -> None:
        """Проверяет наличие обязательных полей в узле.

        Args:
            required: Обязательные ключи.

        Raises:
            ConfigError: Если отсутствует хотя бы один обязательный ключ.
        """
        missing = [key for key in required if key not in self._data]
        if missing:
            raise ConfigError(f"{self._path}: отсутствуют ключи {', '.join(missing)}")

    def _child_path(self, field: str) -> str:
        """Формирует путь дочернего поля.

        Args:
            field: Имя поля.

        Returns:
            Путь вида ``<родитель>.<поле>``.
        """
        return f"{self._path}.{field}"

    def mapping(self, field: str) -> "YamlNode":
        """Извлекает обязательный вложенный объект.

        Args:
            field: Имя поля.

        Returns:
            Вложенный узел.

        Raises:
            ConfigError: Если поле отсутствует или не является объектом.
        """
        value = self._data.get(field)
        if not isinstance(value, dict):
            raise ConfigError(f"{self._child_path(field)}: ожидается объект")
        keys = _ensure_string_keys(value, self._child_path(field))
        return YamlNode(keys, self._child_path(field))

    def string(self, field: str, *, allow_empty: bool = False) -> str:
        """Извлекает строковое поле.

        Args:
            field: Имя поля.
            allow_empty: Разрешать ли пустую строку.

        Returns:
            Обрезанное строковое значение.

        Raises:
            ConfigError: Если поле отсутствует, не строка или пустое.
        """
        value = self._data.get(field)
        if not isinstance(value, str):
            raise ConfigError(f"{self._child_path(field)}: ожидается строка")
        normalized = value.strip()
        if not allow_empty and not normalized:
            raise ConfigError(f"{self._child_path(field)}: ожидается непустая строка")
        return normalized

    def optional_string(self, field: str) -> str | None:
        """Извлекает необязательную строку или ``None``.

        Args:
            field: Имя поля.

        Returns:
            Обрезанная строка или ``None`` для отсутствующего/null значения.

        Raises:
            ConfigError: Если значение задано, но не является непустой строкой.
        """
        value = self._data.get(field)
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(
                f"{self._child_path(field)}: ожидается непустая строка или null"
            )
        return value.strip()

    def integer(self, field: str) -> int:
        """Извлекает целое число.

        Args:
            field: Имя поля.

        Returns:
            Целое число.

        Raises:
            ConfigError: Если значение не является целым числом.
        """
        value = self._data.get(field)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{self._child_path(field)}: ожидается целое число")
        return value

    def number(self, field: str) -> float:
        """Извлекает число с плавающей точкой.

        Args:
            field: Имя поля.

        Returns:
            Число с плавающей точкой.

        Raises:
            ConfigError: Если значение не является числом.
        """
        value = self._data.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{self._child_path(field)}: ожидается число")
        return float(value)

    def boolean(self, field: str) -> bool:
        """Извлекает булево значение.

        Args:
            field: Имя поля.

        Returns:
            Булево значение.

        Raises:
            ConfigError: Если значение не является ``true``/``false``.
        """
        value = self._data.get(field)
        if not isinstance(value, bool):
            raise ConfigError(f"{self._child_path(field)}: ожидается true или false")
        return value

    def string_tuple(self, field: str) -> tuple[str, ...]:
        """Извлекает непустой список непустых строк.

        Args:
            field: Имя поля.

        Returns:
            Кортеж строк.

        Raises:
            ConfigError: Если значение не является непустым списком строк.
        """
        value = self._data.get(field)
        if not isinstance(value, list) or not value:
            raise ConfigError(
                f"{self._child_path(field)}: ожидается непустой список строк"
            )
        result: list[str] = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ConfigError(
                    f"{self._child_path(field)}: ожидается список непустых строк"
                )
            result.append(item.strip())
        return tuple(result)

    def integer_tuple(self, field: str) -> tuple[int, ...]:
        """Извлекает непустой список целых чисел.

        Args:
            field: Имя поля.

        Returns:
            Кортеж целых чисел.

        Raises:
            ConfigError: Если значение не является непустым списком целых чисел.
        """
        value = self._data.get(field)
        if not isinstance(value, list) or not value:
            raise ConfigError(
                f"{self._child_path(field)}: ожидается непустой список целых чисел"
            )
        result: list[int] = []
        for item in value:
            if isinstance(item, bool) or not isinstance(item, int):
                raise ConfigError(
                    f"{self._child_path(field)}: ожидается список целых чисел"
                )
            result.append(item)
        return tuple(result)


def load_yaml_node(path: Path) -> YamlNode:
    """Читает YAML-файл и возвращает корневой типизированный узел.

    Args:
        path: Путь к YAML-файлу.

    Returns:
        Корневой узел конфигурации.

    Raises:
        ConfigError: При ошибке чтения, синтаксиса или структуры YAML.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Не удалось прочитать {path}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Некорректный YAML в {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: ожидается объект верхнего уровня")
    source = path.name
    keys = _ensure_string_keys(data, source)
    return YamlNode(keys, source)
