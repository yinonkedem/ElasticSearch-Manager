"""Hebrew and English for every sentence the server writes.

Sentences are written in English in the code, and the English text is the key of its Hebrew translation in
`he.json` (a missing one stays English; a test keeps the catalog complete). Placeholders are `{name}` fields,
as in `str.format`.

- `t("...", **params)` renders now, in the language of the current request: the UI sends its own language as
  Accept-Language (or `?lang=` on a download link). The worker writes English, or the language chosen for
  notifications.
- `T("...", **params)` keeps a sentence to render later, in the language of whoever reads it: stored findings
  and change events keep it as JSON (`as_json()`), and `render()` turns it back into text.
- `N_("...")` marks a constant written at import time (rule titles, phrase tables): `t(CONSTANT)`
  translates it when it is shown.

In Hebrew, every text parameter is wrapped in Unicode isolates, so index names, sizes and patterns keep
their left-to-right order inside right-to-left sentences ("logs-*" never shows as "*-logs"), and each sentence
starts with a right-to-left mark, so a sentence that opens with an English term ("Data stream ...") is still
laid out right to left. English words written in a translation that start or end with a symbol ("_source",
"@timestamp", "orders-*") are isolated the same way. Code (Dev Tools requests) is never translated or wrapped.
"""

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from typing import Any

LANGUAGES = ("en", "he")
DEFAULT = "en"
RTL = frozenset({"he"})
FSI, PDI, RLM = "\u2068", "\u2069", "\u200f"  # first-strong isolate, pop isolate, right-to-left mark
LRI = "\u2066"  # left-to-right isolate
# Every bidirectional control character: removed where text leaves the portal for other programs (CSV).
BIDI_CONTROLS = dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"))

_language: ContextVar[str] = ContextVar("esm_language", default=DEFAULT)


@cache
def catalog(lang: str) -> dict[str, str]:
    """English sentence -> its translation (empty for English)."""
    if lang == DEFAULT or lang not in LANGUAGES:
        return {}
    text = (resources.files("esm.i18n") / f"{lang}.json").read_text("utf-8")
    loaded: dict[str, str] = json.loads(text)
    return loaded


# A run of words without Hebrew letters (and without {placeholders}), and the brackets that pair in it.
_RUN = re.compile(r"[^\s\u0590-\u05ff{}]+(?: [^\s\u0590-\u05ff{}]+)*")
_CLOSERS, _OPENERS = {")": "(", "]": "[", ">": "<"}, {"(": ")", "[": "]", "<": ">"}
_STRONG = re.compile(r"[A-Za-z0-9]")


def isolate_latin(text: str) -> str:
    """English words in a right-to-left translation that start or end with a symbol ("_source", "@timestamp",
    "orders-*", "ldaps://") kept left to right: the bidi algorithm would show "orders-*" as "*-orders". Words
    that start and end with letters or digits need nothing; a Hebrew prefix ("ה-index"), sentence
    punctuation and brackets that open or close around Hebrew stay outside."""

    def wrap(match: re.Match[str]) -> str:
        run, start = match[0], match.start()
        lead = head = tail = ""
        if run.startswith("-") and start and "\u0590" <= text[start - 1] <= "\u05ff":
            lead, run = "-", run[1:]
        while run and (run[-1] in ".,:;!?" or (run[-1] in _CLOSERS and _CLOSERS[run[-1]] not in run[:-1])):
            tail, run = run[-1] + tail, run[:-1]
        while run and run[0] in _OPENERS and _OPENERS[run[0]] not in run[1:]:
            head, run = head + run[0], run[1:]
        if not _STRONG.search(run):
            return match[0]
        ends_well = _STRONG.match(run[-1]) or (run[-1] == "%" and run[-2:-1].isdigit())
        if _STRONG.match(run[0]) and ends_well:
            return match[0]
        return f"{lead}{head}{LRI}{run}{PDI}{tail}"

    return _RUN.sub(wrap, text)


@cache
def _laid_out(lang: str) -> dict[str, str]:
    """The catalog as shown on screen: English words with symbols at their ends isolated in Hebrew."""
    known = catalog(lang)
    return {key: isolate_latin(value) for key, value in known.items()} if lang in RTL else known


def language() -> str:
    return _language.get()


def set_language(lang: str) -> Token[str]:
    return _language.set(lang if lang in LANGUAGES else DEFAULT)


def reset_language(token: Token[str]) -> None:
    _language.reset(token)


@contextmanager
def using(lang: str) -> Iterator[None]:
    """Render in `lang` inside this block (the worker's notifications, tests)."""
    token = set_language(lang)
    try:
        yield
    finally:
        _language.reset(token)


def supported(tag: str | None) -> str | None:
    """ "he-IL" -> "he"; the old code "iw" is Hebrew too; None for languages the portal does not speak."""
    primary = (tag or "").strip().lower().replace("_", "-").split("-")[0]
    primary = "he" if primary == "iw" else primary
    return primary if primary in LANGUAGES else None


def negotiate(query: str | None, header: str | None) -> str:
    """`?lang=` first, then the best Accept-Language ("he-IL,he;q=0.9,en;q=0.8"), else English."""
    if lang := supported(query):
        return lang
    best: tuple[float, int, str] | None = None
    for position, part in enumerate((header or "").split(",")):
        tag, _, rest = part.partition(";")
        quality = 1.0
        for param in rest.split(";"):
            key, _, value = param.strip().partition("=")
            if key == "q":
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0.0
        lang = supported(tag)
        if lang and quality > 0 and (best is None or (quality, -position) > best[:2]):
            best = (quality, -position, lang)
    return best[2] if best else DEFAULT


class _Fields(dict[str, Any]):
    """A placeholder without a value stays as it is: "The user filter must contain {username}"."""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _param(value: Any, lang: str, isolate: bool) -> Any:
    if isinstance(value, Msg | Join):
        return value.render(lang, isolate=isolate, mark=False)
    if isinstance(value, str) and isolate and lang in RTL:
        return f"{FSI}{value}{PDI}"
    return value


@dataclass(frozen=True)
class Msg:
    """A sentence to render later: its English text (the catalog key) and its parameters."""

    text: str
    params: Mapping[str, Any] = field(default_factory=dict)

    def render(self, lang: str | None = None, *, isolate: bool = True, mark: bool = True) -> str:
        lang = lang or language()
        values = _Fields({key: _param(value, lang, isolate) for key, value in self.params.items()})
        known = _laid_out(lang) if isolate else catalog(lang)
        template = known.get(self.text, self.text)
        try:
            out = template.format_map(values)
        except (KeyError, IndexError, ValueError):  # a broken translation must not hide the message
            out = self.text.format_map(values)
        # Translated: right to left from its first character, even when its words stay English ("3 shards").
        return f"{RLM}{out}" if mark and isolate and lang in RTL and self.text in known else out

    def __str__(self) -> str:
        return self.render()

    def as_json(self) -> dict[str, Any]:
        return {"m": self.text, "p": {key: to_json(value) for key, value in self.params.items()}}


@dataclass(frozen=True)
class Join:
    """Parts rendered one after another: sentences (Msg) and verbatim text, such as Dev Tools requests."""

    sep: str
    parts: Sequence["Msg | Join | str"]

    def render(self, lang: str | None = None, *, isolate: bool = True, mark: bool = True) -> str:
        lang = lang or language()
        return self.sep.join(
            part if isinstance(part, str) else part.render(lang, isolate=isolate, mark=mark)
            for part in self.parts
            if part
        )

    def __str__(self) -> str:
        return self.render()

    def as_json(self) -> dict[str, Any]:
        return {"j": self.sep, "parts": [to_json(part) for part in self.parts if part]}


Text = Msg | Join | str


def t(text: str, /, **params: Any) -> str:
    """The sentence in the current request's language."""
    return Msg(text, params).render()


def T(text: str, /, **params: Any) -> Msg:
    """The sentence, kept to render later in the reader's language."""
    return Msg(text, params)


def raw(text: str) -> str:
    """The translation of a text with no {placeholders} of its own (automation titles hold {{field}})."""
    lang = language()
    known = _laid_out(lang)
    return f"{RLM}{known[text]}" if lang in RTL and text in known else text


def N_(text: str) -> str:
    """Marks a constant for translation; `t(constant)` translates it where it is shown."""
    return text


def to_json(value: Any) -> Any:
    return value.as_json() if isinstance(value, Msg | Join) else value


def _decode(value: Any) -> Any:
    if isinstance(value, dict) and "m" in value:
        return Msg(str(value["m"]), {k: _decode(v) for k, v in (value.get("p") or {}).items()})
    if isinstance(value, dict) and "j" in value:
        return Join(str(value["j"]), [_decode(part) for part in value.get("parts") or [] if part])
    return value  # text, numbers


def from_json(value: Any) -> Text | None:
    """What `as_json()` stored, back as a message (plain strings stay as they are)."""
    decoded = _decode(value)
    return decoded if decoded is None or isinstance(decoded, Msg | Join | str) else str(decoded)


def render(value: Any, *, fallback: str | None = None, isolate: bool = True) -> str | None:
    """Stored text in the reader's language: a stored message, else the stored English (`fallback`)."""
    message = from_json(value)
    if isinstance(message, Msg | Join):
        return message.render(isolate=isolate)
    if message is not None:
        return t(message) if message in catalog(language()) else message
    return fallback


def plain(text: str) -> str:
    """Without bidirectional marks: for files other programs read (CSV)."""
    return text.translate(BIDI_CONTROLS)


def items(names: Sequence[str], limit: int = 5) -> Msg | str:
    """ "a, b, c and 2 more" in the reader's language (the names stay as they are)."""
    shown = ", ".join(str(n) for n in names[:limit])
    return (
        T("{names} and {count} more", names=shown, count=len(names) - limit) if len(names) > limit else shown
    )
