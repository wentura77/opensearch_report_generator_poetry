"""Потокобезопасный переводчик с троттлингом, кэшем и ретраями."""

import logging
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor

try:
    from deep_translator import GoogleTranslator

    HAS_TRANSLATOR = True
except ImportError:  # pragma: no cover - зависит от окружения
    HAS_TRANSLATOR = False

logger = logging.getLogger(__name__)

MAX_TEXT_LENGTH = 4500
CACHE_MAX_ENTRIES = 2048
MAX_RETRIES = 3


def _default_translator_factory():
    return GoogleTranslator(source="en", target="ru")


class Translator:
    """Переводит тексты с ограничением частоты запросов к Google Translate.

    Экземпляр можно безопасно использовать из нескольких потоков: каждый поток
    получает свой объект переводчика, а слоты запросов резервируются под lock.
    """

    def __init__(
        self,
        enabled: bool,
        request_delay: float = 0.3,
        workers: int = 4,
        translator_factory: Callable[[], object] | None = None,
    ) -> None:
        self._enabled = enabled and (translator_factory is not None or HAS_TRANSLATOR)
        self._request_delay = max(request_delay, 0.0)
        self._workers = max(workers, 1)
        self._factory = translator_factory or _default_translator_factory
        self._translator_local = threading.local()
        self._rate_lock = threading.Lock()
        self._last_request_ts = 0.0
        self._cache: dict[str, str] = {}
        self._cache_lock = threading.Lock()
        self._warn_lock = threading.Lock()
        self._is_unavailable_warned = False

    def _get_translator(self):
        translator = getattr(self._translator_local, "translator", None)
        if translator is None:
            translator = self._factory()
            self._translator_local.translator = translator
        return translator

    def _wait_slot(self) -> None:
        with self._rate_lock:
            now = time.monotonic()
            scheduled = max(now, self._last_request_ts + self._request_delay)
            self._last_request_ts = scheduled
            wait_seconds = scheduled - now
        if wait_seconds > 0:
            time.sleep(wait_seconds)

    def _warn_unavailable(self, error: Exception) -> None:
        with self._warn_lock:
            if self._is_unavailable_warned:
                return
            self._is_unavailable_warned = True
        logger.warning(
            "Автоперевод недоступен, используется оригинальный текст: %s",
            error,
        )

    def _translate_with_retries(self, text: str) -> str:
        translator = self._get_translator()
        last_error: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            self._wait_slot()
            try:
                return translator.translate(text[:MAX_TEXT_LENGTH]) or text
            except Exception as exc:  # noqa: BLE001 - библиотека перевода бросает разные типы ошибок
                last_error = exc
                if attempt < MAX_RETRIES:
                    time.sleep(min(2**attempt, 10))
        if last_error is not None:
            self._warn_unavailable(last_error)
        return text

    def translate_text(self, text: str) -> str:
        """Переводит строку, возвращает исходный текст при отключённом/недоступном переводе."""
        if not self._enabled or not text:
            return text
        with self._cache_lock:
            cached = self._cache.get(text)
        if cached is not None:
            return cached
        translated = self._translate_with_retries(text)
        with self._cache_lock:
            if len(self._cache) >= CACHE_MAX_ENTRIES:
                self._cache.clear()
            self._cache[text] = translated
        return translated

    def translate_many(self, texts: Sequence[str]) -> dict[str, str]:
        """Переводит уникальные тексты параллельно; возвращает словарь оригинал -> перевод."""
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
