"""HTML flattening and pattern helpers used by every adapter and the classifier."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

_BLOCK_TAGS = {
    "p", "div", "br", "li", "ul", "ol", "tr", "td", "th", "table", "section",
    "article", "header", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote",
    "pre", "hr", "dl", "dt", "dd", "figure", "figcaption", "main", "aside", "nav",
}
_DROP_TAGS = {"script", "style", "noscript", "template", "svg"}

_WS_RUN = re.compile(r"[ \t\u00a0\u2007\u202f]+")
_NL_RUN = re.compile(r"\n{3,}")
_DASHES = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-",
                         "\u2014": "-", "\u2015": "-", "\u2018": "'", "\u2019": "'",
                         "\u201c": '"', "\u201d": '"', "\u00a0": " "})


class _Stripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._suppress = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _DROP_TAGS:
            self._suppress += 1
            return
        if tag == "li":
            self.parts.append("\n- ")
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _DROP_TAGS:
            self._suppress = max(0, self._suppress - 1)
            return
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._suppress:
            self.parts.append(data)

    def text(self) -> str:
        return "".join(self.parts)


def strip_html(raw: str | None) -> str:
    """Unescape, drop markup, and normalize whitespace.

    Greenhouse serves the requisition body HTML-escaped inside a JSON string, so
    the first unescape yields real markup and the second cleans up entities that
    were double-encoded upstream (``&amp;nbsp;``).
    """
    if not raw:
        return ""
    text = html.unescape(raw)
    if "<" in text and ">" in text:
        parser = _Stripper()
        try:
            parser.feed(text)
            parser.close()
        except Exception:  # malformed markup should never kill a run
            text = re.sub(r"<[^>]+>", " ", text)
        else:
            text = parser.text()
    text = html.unescape(text)
    return normalize_text(text)


def normalize_text(text: str) -> str:
    text = text.translate(_DASHES)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _WS_RUN.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = _NL_RUN.sub("\n\n", text)
    return text.strip()


def normalize_title(title: str | None) -> str:
    """Lowercase, de-punctuate for matching. Keeps '.' so 'sr.' still matches."""
    if not title:
        return ""
    t = title.translate(_DASHES).lower()
    t = t.replace("(", " ").replace(")", " ").replace("/", " / ")
    return _WS_RUN.sub(" ", t).strip()


def phrase_to_regex(phrase: str, flags: int = re.IGNORECASE) -> re.Pattern[str]:
    """Compile a config entry into a regex.

    Entries are literal phrases by default so the YAML stays editable by someone
    who does not write regex. Prefix with ``re:`` to pass a raw pattern through.
    Boundaries are only applied on word-character edges, so ``sr.`` still matches
    "Sr. Engineer" (a trailing ``\\b`` there would require a word char after the
    period and never fire).
    """
    phrase = phrase.strip()
    if phrase.lower().startswith("re:"):
        return re.compile(phrase[3:].strip(), flags)
    body = re.escape(phrase)
    body = body.replace(r"\ ", r"\s+")
    prefix = r"(?<!\w)" if phrase[:1].isalnum() or phrase[:1] == "_" else ""
    suffix = r"(?!\w)" if phrase[-1:].isalnum() or phrase[-1:] == "_" else ""
    return re.compile(prefix + body + suffix, flags)


def compile_patterns(phrases, flags: int = re.IGNORECASE) -> list[re.Pattern[str]]:
    return [phrase_to_regex(p, flags) for p in phrases or []]


def snippet_around(text: str, start: int, end: int, width: int = 200) -> str:
    """~`width` characters of context around a match, trimmed to word edges."""
    half = max(0, (width - (end - start)) // 2)
    lo = max(0, start - half)
    hi = min(len(text), end + half)
    if lo > 0:
        space = text.find(" ", lo, start)
        if space != -1:
            lo = space + 1
    if hi < len(text):
        space = text.rfind(" ", end, hi)
        if space != -1:
            hi = space
    out = text[lo:hi].replace("\n", " ")
    out = _WS_RUN.sub(" ", out).strip()
    if lo > 0:
        out = "..." + out
    if hi < len(text):
        out = out + "..."
    return out
