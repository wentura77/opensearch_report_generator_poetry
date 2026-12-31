"""Потокобезопасный переводчик с троттлингом, кэшем и ретраями."""

import logging
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol, cast

from config import get_default_settings

try:
    from deep_translator import GoogleTranslator

    HAS_TRANSLATOR = True
except ImportError:  # pragma: no cover - зависит от окружения
    HAS_TRANSLATOR = False

logger = logging.getLogger(__name__)


class TranslationBackend(Protocol):
    """Контракт объекта переводчика, используемого Translator."""

    def translate(self, text: str) -> str:
        """Переводит одну строку текста.

        Args:
            text: Исходный текст.

        Returns:
            Переведённый текст.
        """
        ...


def _make_default_translator_factory(
    source_language: str,
    target_language: str,
) -> Callable[[], TranslationBackend]:
    """Создаёт фабрику Google Translate с заданной парой языков.

    Args:
        source_language: Исходный язык перевода.
        target_language: Целевой язык перевода.

    Returns:
        Фабрика экземпляров ``GoogleTranslator``.
    """

    def factory() -> TranslationBackend:
        """Создаёт переводчик с настроенными языками.

        Returns:
            Экземпляр ``GoogleTranslator``.
        """
        return GoogleTranslator(source=source_language, target=target_language)

    return factory


class Translator:
    """Потокобезопасный переводчик с троттлингом, кэшем и ретраями.

    Каждый поток получает собственный объект переводчика, а слоты запросов
    резервируются под блокировкой.

    Attributes:
        _enabled: Флаг активности перевода.
        _request_delay: Минимальная пауза между запросами в секундах.
        _workers: Максимальное число потоков перевода.
        _max_text_length: Максимальная длина переводимого текста.
        _cache_max_entries: Максимум записей в кэше переводов.
        _max_retries: Количество попыток перевода.
        _retry_backoff_base: Основание экспоненциальной паузы повтора.
        _retry_backoff_max: Максимальная пауза между попытками.
        _factory: Фабрика объекта переводчика.
        _translator_local: Thread-local хранилище переводчиков.
        _rate_lock: Блокировка резервирования слота запроса.
        _last_request_ts: Время последнего запланированного запроса.
        _cache: Кэш переводов.
        _cache_lock: Блокировка кэша.
        _warn_lock: Блокировка предупреждения о недоступности.
        _is_unavailable_warned: Флаг уже выданного предупреждения.
    """

    def __init__(
        self,
        enabled: bool,
        request_delay: float | None = None,
        workers: int | None = None,
        translator_factory: Callable[[], TranslationBackend] | None = None,
        *,
        source_language: str | None = None,
        target_language: str | None = None,
        max_text_length: int | None = None,
        cache_max_entries: int | None = None,
        max_retries: int | None = None,
        retry_backoff_base: int | None = None,
        retry_backoff_max: int | None = None,
    ) -> None:
        """Инициализирует переводчик.

        Args:
            enabled: Включать ли перевод.
            request_delay: Минимальная пауза между запросами в секундах.
            workers: Максимальное число потоков перевода.
            translator_factory: Необязательная фабрика переводчика для тестов.
            source_language: Исходный язык перевода.
            target_language: Целевой язык перевода.
            max_text_length: Максимальная длина переводимого текста.
            cache_max_entries: Максимум записей в кэше переводов.
            max_retries: Количество попыток перевода.
            retry_backoff_base: Основание экспоненциальной паузы повтора.
            retry_backoff_max: Максимальная пауза между попытками.
        """
        defaults = get_default_settings()
        delay = (
            defaults.translate_request_delay
            if request_delay is None
            else request_delay
        )
        worker_count = defaults.translate_workers if workers is None else workers
        source = (
            defaults.translate_source_language
            if source_language is None
            else source_language
        )
        target = (
            defaults.translate_target_language
            if target_language is None
            else target_language
        )
        self._enabled = enabled and (translator_factory is not None or HAS_TRANSLATOR)
        self._request_delay = max(delay, 0.0)
        self._workers = max(worker_count, 1)
        self._max_text_length = (
            defaults.translate_max_text_length
            if max_text_length is None
            else max_text_length
        )
        self._cache_max_entries = (
            defaults.translate_cache_max_entries
            if cache_max_entries is None
            else cache_max_entries
        )
        self._max_retries = (
            defaults.translate_max_retries if max_retries is None else max_retries
        )
        self._retry_backoff_base = (
            defaults.translate_retry_backoff_base
            if retry_backoff_base is None
            else retry_backoff_base
        )
        self._retry_backoff_max = (
            defaults.translate_retry_backoff_max
            if retry_backoff_max is None
            else retry_backoff_max
        )
        self._factory: Callable[[], TranslationBackend] = (
            translator_factory or _make_default_translator_factory(source, target)
        )
        self._translator_local = threading.local()
        self._rate_lock = threading.Lock()
        self._last_request_ts = 0.0
        self._cache: dict[str, str] = {}
        self._cache_lock = threading.Lock()
        self._warn_lock = threading.Lock()
        self._is_unavailable_warned = False

    def _get_translator(self) -> TranslationBackend:
        """Возвращает thread-local объект переводчика, создавая его при необходимости.

        Returns:
            Объект переводчика текущего потока.
        """
        translator = cast(
            TranslationBackend | None,
            getattr(self._translator_local, "translator", None),
        )
        if translator is None:
            translator = self._factory()
            self._translator_local.translator = translator
        return translator

    def _wait_slot(self) -> None:
        """Ожидает разрешённый слот для следующего запроса перевода."""
        with self._rate_lock:
            now = time.monotonic()
            scheduled = max(now, self._last_request_ts + self._request_delay)
            self._last_request_ts = scheduled
            wait_seconds = scheduled - now
        if wait_seconds > 0:
            time.sleep(wait_seconds)

    def _warn_unavailable(self, error: Exception) -> None:
        """Однократно логирует недоступность сервиса перевода.

        Args:
            error: Исключение, вызвавшее недоступность перевода.
        """
        with self._warn_lock:
            if self._is_unavailable_warned:
                return
            self._is_unavailable_warned = True
        logger.warning(
            "Автоперевод недоступен, используется оригинальный текст: %s",
            error,
        )

    def _translate_with_retries(self, text: str) -> str:
        """Переводит текст с повторными попытками.

        Args:
            text: Исходный текст.

        Returns:
            Переведённый текст или исходный текст при исчерпании попыток.
        """
        translator = self._get_translator()
        last_error: Exception | None = None
        for attempt in range(1, self._max_retries + 1):
            self._wait_slot()
            try:
                return translator.translate(text[: self._max_text_length]) or text
            except Exception as exc:  # noqa: BLE001 - библиотека перевода бросает разные типы ошибок
                last_error = exc
                if attempt < self._max_retries:
                    backoff = self._retry_backoff_base**attempt
                    time.sleep(min(backoff, self._retry_backoff_max))
        if last_error is not None:
            self._warn_unavailable(last_error)
        return text

    def translate_text(self, text: str) -> str:
        """Переводит строку с использованием кэша.

        Args:
            text: Исходный текст.

        Returns:
            Переведённый текст или исходный при отключённом/недоступном переводе.
        """
        if not self._enabled or not text:
            return text
        with self._cache_lock:
            cached = self._cache.get(text)
        if cached is not None:
            return cached
        translated = self._translate_with_retries(text)
        with self._cache_lock:
            if len(self._cache) >= self._cache_max_entries:
                self._cache.clear()
            self._cache[text] = translated
        return translated

    def translate_many(self, texts: Sequence[str]) -> dict[str, str]:
        """Переводит уникальные непустые тексты параллельно.

        Args:
            texts: Последовательность текстов для перевода.

        Returns:
            Словарь ``оригинал -> перевод``; пустой словарь при отключённом переводе.
        """
        if not self._enabled:
            return {}
        unique = list(dict.fromkeys(text for text in texts if text))
        if not unique:
            return {}
        if len(unique) == 1:
            return {unique[0]: self.translate_text(unique[0])}
        workers = min(self._workers, len(unique))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            translated = list(pool.map(self.translate_text, unique))
        return dict(zip(unique, translated))
