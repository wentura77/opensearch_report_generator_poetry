from pathlib import Path

class HTML:
    """Минимальный тип-стаб HTML-документа WeasyPrint."""

    def __init__(
        self,
        *,
        filename: str | Path | None = ...,
        base_url: str | Path | None = ...,
        **kwargs: object,
    ) -> None: ...

    def write_pdf(self, target: str | Path | None = ..., **kwargs: object) -> bytes | None: ...
