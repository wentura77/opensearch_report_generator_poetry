import time

from opensearch_report.translator import Translator


class FakeTranslatorBackend:
    def __init__(self, fail_times=0):
        self.calls = []
        self.fail_times = fail_times

    def translate(self, text):
        self.calls.append(text)
        if len(self.calls) <= self.fail_times:
            raise RuntimeError("429 too many requests")
        return f"RU:{text}"


def test_translate_text_uses_cache_and_retries():
    backends = []
    factory = lambda: backends.append(FakeTranslatorBackend(fail_times=2)) or backends[-1]
    translator = Translator(enabled=True, request_delay=0, workers=1, translator_factory=factory)
    assert translator.translate_text("hello") == "RU:hello"
    assert translator.translate_text("hello") == "RU:hello"
    assert len(backends[0].calls) == 3


def test_translate_many_deduplicates_and_handles_disabled():
    calls = []

    def factory():
        backend = FakeTranslatorBackend()
        original = backend.translate

        def track(text):
            calls.append(text)
            return original(text)

        backend.translate = track
        return backend

    translator = Translator(enabled=True, request_delay=0, workers=2, translator_factory=factory)
    result = translator.translate_many(["a", "b", "a", ""])
    assert result == {"a": "RU:a", "b": "RU:b"}
    assert sorted(calls) == ["a", "b"]

    disabled = Translator(enabled=False)
    assert disabled.translate_text("hello") == "hello"
    assert disabled.translate_many(["hello"]) == {}


def test_translate_rate_limit_spaces_requests():
    translator = Translator(
        enabled=True,
        request_delay=0.05,
        workers=1,
        translator_factory=lambda: FakeTranslatorBackend(),
    )
    started = time.monotonic()
    translator.translate_many(["one", "two"])
    assert time.monotonic() - started >= 0.04
