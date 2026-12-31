from pathlib import Path

class Page:
    """Минимальный тип-стаб отрендеренной страницы документа."""

    width: float
    height: float


class Document:
    """Минимальный тип-стаб отрендеренного документа."""

    pages: list[Page]


class HTML:
    """Минимальный тип-стаб HTML-документа WeasyPrint."""

    def __init__(
        self,
        *,
        filename: str | Path | None = ...,
        base_url: str | Path | None = ...,
        **kwargs: object,
    ) -> None: ...

    def render(self, **kwargs: object) -> Document: ...

    def write_pdf(self, target: str | Path | None = ..., **kwargs: object) -> bytes | None: ...
