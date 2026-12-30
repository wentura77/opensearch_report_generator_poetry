class GoogleTranslator:
    """Минимальный тип-стаб переводчика Google Translate."""

    def __init__(
        self,
        source: str = ...,
        target: str = ...,
        **kwargs: object,
    ) -> None: ...

    def translate(self, text: str, **kwargs: object) -> str: ...
