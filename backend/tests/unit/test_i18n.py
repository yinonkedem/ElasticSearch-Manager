"""Hebrew for the server's sentences: the catalog is complete, keeps every placeholder, has nothing left over,
and sentences render in the reader's language with names kept left to right."""

import ast
import json
import string
from pathlib import Path

from esm import i18n
from esm.i18n import FSI, PDI, RLM, T, t

ROOT = Path(__file__).parents[2] / "esm"
CATALOG = json.loads((ROOT / "i18n" / "he.json").read_text("utf-8"))


def keys_in_code() -> dict[str, str]:
    """Every literal given to t(), T() or N_() in the server code, and where."""
    found: dict[str, str] = {}
    for path in sorted(ROOT.rglob("*.py")):
        if "migrations" in path.parts or "builtin_runbooks" in path.parts:  # the runbooks' own scripts
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ("t", "T", "N_")
                and node.args
            ):
                first = node.args[0]
                assert not isinstance(first, ast.JoinedStr), (
                    f"{path}:{node.lineno}: an f-string cannot be translated"
                )
                if isinstance(first, ast.Constant) and isinstance(first.value, str):  # else a marked constant
                    found.setdefault(first.value, f"{path.relative_to(ROOT)}:{node.lineno}")
    return found


def fields(text: str) -> list[str]:
    return sorted(f"{name}:{spec}" for _, name, spec, _ in string.Formatter().parse(text) if name is not None)


def test_every_sentence_has_hebrew() -> None:
    missing = [f"{where}: {key}" for key, where in keys_in_code().items() if key not in CATALOG]
    assert missing == []


def test_translations_keep_the_placeholders() -> None:
    assert [key for key, value in CATALOG.items() if fields(key) != fields(value)] == []


def test_no_translation_is_left_over() -> None:
    used = keys_in_code()
    assert [key for key in CATALOG if key not in used] == []


def test_the_request_language_comes_from_the_page() -> None:
    assert i18n.negotiate(None, "he-IL,he;q=0.9,en;q=0.8") == "he"
    assert i18n.negotiate(None, "en-US,en;q=0.9,he;q=0.5") == "en"
    assert i18n.negotiate("he", "en") == "he"  # ?lang= on a download link wins
    assert i18n.negotiate(None, "iw") == "he"  # the old code of Hebrew
    assert i18n.negotiate(None, "fr-FR") == "en"


def test_sentences_render_for_each_reader() -> None:
    message = T("Index {index} deleted", index="logs-*")
    assert message.render("en") == "Index logs-* deleted"
    hebrew = message.render("he")
    assert hebrew.startswith(RLM) and f"{FSI}logs-*{PDI}" in hebrew  # right to left, the name kept whole
    assert i18n.from_json(message.as_json()) == message  # stored, then shown later
    with i18n.using("he"):
        assert t("Index {index} deleted", index="x") == CATALOG["Index {index} deleted"].replace(
            "{index}", f"{FSI}x{PDI}"
        ).join([RLM, ""])
    assert i18n.plain(hebrew) == hebrew.translate(i18n.BIDI_CONTROLS)


def test_code_is_never_wrapped() -> None:
    fix = i18n.Join("\n", [T("# Keep 30 days (data stream lifecycle)"), "PUT _data_stream/logs-x/_lifecycle"])
    shown = fix.render("he", isolate=False)
    assert FSI not in shown and RLM not in shown and shown.endswith("PUT _data_stream/logs-x/_lifecycle")


def test_a_placeholder_without_a_value_stays() -> None:
    assert t("The user filter must contain {username}") == "The user filter must contain {username}"


def test_english_words_with_symbols_stay_left_to_right() -> None:
    def shown(text: str) -> str:
        return i18n.isolate_latin(text).replace(i18n.LRI, "<").replace(PDI, ">")

    assert shown("יש לתת pattern, למשל orders-*") == "יש לתת pattern, למשל <orders-*>"
    assert (
        shown("שורות לוג (שדות @timestamp ו-message או log.*)")
        == "שורות לוג (שדות <@timestamp> ו-message או <log.*>)"
    )
    assert shown("כתובת ldaps:// אחת") == "כתובת <ldaps://> אחת"
    assert shown("שמתחיל ב------BEGIN CERTIFICATE-----") == "שמתחיל ב-<-----BEGIN CERTIFICATE----->"
    # Plain words, Hebrew prefixes, placeholders, percentages and brackets around Hebrew are left alone.
    for text in (
        "ה-data stream {name} עבר rollover (generation {generation})",
        "מעל 85% Elasticsearch",
        "<ה-index template>",
    ):
        assert i18n.isolate_latin(text) == text
    # Code keeps the catalog's text as it is: nothing invisible in a Dev Tools comment.
    key = next(k for k, v in CATALOG.items() if "logsdb" in v and v.lstrip().startswith("#"))
    assert i18n.LRI not in i18n.Msg(key, {"template": "x"}).render("he", isolate=False)
