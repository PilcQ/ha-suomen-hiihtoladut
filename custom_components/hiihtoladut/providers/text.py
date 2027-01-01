"""Plain text from the free-text fields of the sources, which can hold HTML."""

from __future__ import annotations

from html.parser import HTMLParser
import re

_BREAKS = {"br", "div", "h1", "h2", "h3", "h4", "li", "ol", "p", "table", "tr", "ul"}
_HIDDEN = {"script", "style"}


class _TextParser(HTMLParser):
    """Collect the text. A link becomes "text (address)", which the card can open."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._hidden = 0
        self._link: tuple[str, int] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _HIDDEN:
            self._hidden += 1
        elif tag in _BREAKS:
            self.parts.append("\n")
        elif tag == "a":
            self._end_link()
            self._link = (dict(attrs).get("href") or "").strip(), len(self.parts)

    def handle_endtag(self, tag: str) -> None:
        if tag in _HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        elif tag in _BREAKS:  # also the common mistake </br>
            self.parts.append("\n")
        elif tag == "a":
            self._end_link()

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)

    def _end_link(self) -> None:
        if self._link is None:
            return
        (address, start), self._link = self._link, None
        text = "".join(self.parts[start:]).strip()
        if re.match(r"https?://", address, re.IGNORECASE) and address not in text:
            self.parts.append(f" ({address})" if text else address)

    def result(self) -> str:
        self.close()
        self._end_link()
        return "".join(self.parts)


def plain_text(value: str | None) -> str | None:
    """Return the text without HTML tags and entities, or None when nothing is left."""
    if not isinstance(value, str):
        return value
    if "<" in value or "&" in value:
        parser = _TextParser()
        parser.feed(value)
        value = parser.result()
    lines = (re.sub(r"[^\S\n]+", " ", line).strip() for line in value.splitlines())
    return "\n".join(line for line in lines if line) or None
