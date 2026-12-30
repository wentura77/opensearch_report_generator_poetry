import time

from opensearch_report.translator import TranslationBackend, Translator


class FakeTranslatorBackend:
    """Тестовый backend перевода с управляемым числом сбоев."""

    def __init__(self, fail_times: int = 0) -> None:
        """Инициализирует backend.

        Args:
            fail_times: Количество первых вызовов, завершающихся ошибкой.
        """
        self.calls: list[str] = []
        self.fail_times = fail_times

    def translate(self, text: str) -> str:
        """Возвращает переведённый текст или имитирует ошибку.

        Args:
            text: Исходный текст.

        Returns:
            Строка с префиксом ``RU:``.

        Raises:
            RuntimeError: Пока не исчерпан лимит ``fail_times``.
        """
        self.calls.append(text)
        if len(self.calls) <= self.fail_times:
            raise RuntimeError("429 too many requests")
        return f"RU:{text}"


class TrackingBackend:
    """Backend, фиксирующий переведённые строки в общем списке."""

    def __init__(self, calls: list[str]) -> None:
        """Инициализирует backend.

        Args:
            calls: Общий список вызовов перевода.
        """
        self.calls = calls
        self._inner = FakeTranslatorBackend()

    def translate(self, text: str) -> str:
        """Записывает вызов и делегирует перевод внутреннему backend.

        Args:
            text: Исходный текст.

        Returns:
            Переведённый текст.
        """
        self.calls.append(text)
        return self._inner.translate(text)


def test_translate_text_uses_cache_and_retries() -> None:
    """Проверяет кэширование и повторные попытки перевода."""
    backends: list[FakeTranslatorBackend] = []

    def factory() -> TranslationBackend:
        backend = FakeTranslatorBackend(fail_times=2)
        backends.append(backend)
        return backend

    translator = Translator(enabled=True, request_delay=0, workers=1, translator_factory=factory)
    assert translator.translate_text("hello") == "RU:hello"
    assert translator.translate_text("hello") == "RU:hello"
    assert len(backends[0].calls) == 3


def test_translate_many_deduplicates_and_handles_disabled() -> None:
    """Проверяет дедупликацию, параллельный перевод и отключённый режим."""
    calls: list[str] = []

    def factory() -> TranslationBackend:
        return TrackingBackend(calls)

    translator = Translator(enabled=True, request_delay=0, workers=2, translator_factory=factory)
    result = translator.translate_many(["a", "b", "a", ""])
    assert result == {"a": "RU:a", "b": "RU:b"}
    assert sorted(calls) == ["a", "b"]

    disabled = Translator(enabled=False)
    assert disabled.translate_text("hello") == "hello"
    assert disabled.translate_many(["hello"]) == {}


def test_translate_rate_limit_spaces_requests() -> None:
    """Проверяет соблюдение паузы между запросами перевода."""
    translator = Translator(
        enabled=True,
        request_delay=0.05,
        workers=1,
        translator_factory=lambda: FakeTranslatorBackend(),
    )
    started = time.monotonic()
    translator.translate_many(["one", "two"])
    assert time.monotonic() - started >= 0.04
