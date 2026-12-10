# ruff: noqa: F811  (the fixtures are imported from test_themes and used by name)
"""Names that pass for Gary (gary/themes/schema.py, "Names that pass for Gary"): which names and
authors the schema refuses and which it still takes, an installed theme the new rule refuses
(shown with a problem, never worn), the marketplace list, and an install."""

from __future__ import annotations

import json

import pytest

from gary.themes import market as market_module
from gary.themes import schema
from gary.themes.ids import parse_id
from gary.themes.store import MARKET_DIR, ThemeStore, _market_file, active_id
from tests.test_themes import (  # noqa: F401  (fixtures and shared data)
    DUSK,
    SHA1,
    github,
    listing,
    provider,
    site,
    themed,
)

COLORS = {"bg": "#101820", "accent": "#4fd1c5", "text": "#e8f0f2"}


def theme(**over) -> dict:
    return {"gary_theme": 1, "name": "Dusk", "author": "someone", "colors": COLORS, **over}


def errors_of(**over) -> list[str]:
    return schema.validate(theme(**over))[1]


# Each of these says "Gary" or "the built-in look" once folded: refused as a name and as an author.
GARY = [
    "Gary",
    "gary",
    "GARY",
    "Gary's own look",
    "Gary Dark",
    "Dark Gary",
    "Gary's",
    "Gäry",  # an accent
    "Gàrý",
    "Ġary",  # a dot above, and every other combining mark
    "G a r y",  # spacing
    "G  A\tR\nY",
    "G.A.R.Y",  # punctuation
    "Ga-ry",
    "G_a_r_y",
    "'Gary'",
    "Ｇａｒｙ",  # fullwidth
    "𝐆𝐚𝐫𝐲",  # mathematical bold
    "𝓖𝓪𝓻𝔂",  # mathematical script
    "ⓖⓐⓡⓨ",  # circled
    "ᵍᵃʳʸ",  # superscript
    "Gаry",  # a Cyrillic а
    "Gаrу",  # Cyrillic а and у
    "GАRY",  # Cyrillic capital А
    "Gαry",  # a Greek alpha
    "GARΥ",  # a Greek capital upsilon
    "Gaгy",  # Cyrillic ghe, which looks like a small r
    "ɡɑry",  # script g and alpha
    "ɢᴀʀʏ",  # small capitals
    "Ǥary",  # a G with a stroke
    "Ꮐary",  # Cherokee
    "Ga​ry",  # a zero-width space
    "Ga‍ry",  # a zero-width joiner
    "Ga‌ry",  # a zero-width non-joiner
    "Ga⁠ry",  # a word joiner
    "Ga﻿ry",  # a byte-order mark
    "Ga­ry",  # a soft hyphen
    "Ga‮ry",  # a right-to-left override (also refused as a character)
    "Garㅤy",  # a Hangul filler: a letter that draws nothing
    "Ga͏ry",  # a combining grapheme joiner
    "G4ry",  # a digit for a letter
    "G@ry",
    "G4RY",
    "9ary",
    "Mega Ryan",  # contains gary once the space is folded
    "Margaryta",  # contains gary: a real name, refused on purpose (see the docstring)
    "Margary",
    "Bigary",
    "gary-agent",
    "GaryAgent",
    "Garyz",
    "Gar y",  # spacing folds away
]
BUILT_IN = [
    "Default",
    "default",
    "DEFAULT",
    "Built-in",
    "Builtin",
    "Built in",
    "Original",
    "Official",
    "Standard",
    "System",
    "Stock",
    "Factory",
    "Own look",
    "Own",
    "The Original",
    "The Official Theme",
    "Default Theme",
    "Default Look",
    "Original Look",
    "System Default",
    "Standard Theme",
    "Official Original Standard",
    "Built-in Default",
    "Built",  # "built" is the first half of built-in: a word of the built-in look
    "D e f a u l t",
    "D.E.F.A.U.L.T",
    "Dеfault",  # a Cyrillic е
    "Dеfаult",  # and an а
    "Ｄｅｆａｕｌｔ",
    "D3fault",
    "0fficial",
    "5tandard",
    "Orig1nal",
    "Orıginal",  # a dotless i
    "Def​ault",
    "Syѕtem",  # a Cyrillic ѕ
]
# Each of these has a word that is not Gary's or the built-in look's, or says nothing of either:
# still allowed.
FINE = [
    "Dusk",
    "Garden",  # gar-den, not gary
    "Gray Day",  # g-r-a-y
    "Gravy",
    "Gar",
    "Garrison",
    "Garry",  # a typo-squat, not the word (the apps show every theme as a theme all the same)
    "Gaary",
    "Gerry",
    "Gory",
    "Default Dark",
    "Original Sin",
    "Standard Deviation",
    "Official Secrets",
    "System Shock",
    "Stock Ticker",
    "Factory Floor",
    "Own Voice",
    "Look",
    "Theme",
    "The Theme",
    "A Look",
    "In",
    "Builtwell",
    "Dark",
    "Éclair",
    "Dämmerung",
    "Тёмная",
    "Ночь",
    "夜の街",
    "Café 1920",
    "Nord & Ice",
    "R2-D2",
    "Folio",
    "Blueprint",
    "Paper",
    "TheSolyboy",
    "someone",
    "red",
    "e2e",
    "G Ray",  # g-r-a-y
    "Garbage",
]


def test_every_name_that_passes_for_gary_is_refused_as_a_name_and_as_an_author():
    for text in GARY:
        for key in ("name", "author"):
            errors = errors_of(**{key: text})
            assert any(e.startswith(f"{key}: a theme may not pass for Gary") for e in errors), (
                key,
                text,
            )
            assert any('"Gary"' in e for e in errors if e.startswith(key)), (key, text)


def test_every_name_of_the_built_in_look_is_refused_as_a_name_and_as_an_author():
    for text in BUILT_IN:
        for key in ("name", "author"):
            errors = errors_of(**{key: text})
            assert any(e.startswith(f"{key}: a theme may not pass for Gary") for e in errors), (
                key,
                text,
            )
            assert any("built-in look" in e for e in errors if e.startswith(key)), (key, text)


def test_ordinary_names_are_still_taken_as_a_name_and_as_an_author():
    for text in FINE:
        assert errors_of(name=text) == [], text
        assert errors_of(author=text) == [], text


@pytest.mark.parametrize(
    ("text", "refused", "why"),
    [
        ("Garden", False, "gar-den: the letters g a r then d"),
        ("Gray Day", False, "g r a y: the letters are the other way round"),
        ("Gravy", False, "no gary in it"),
        (
            "Margaryta",
            True,
            "mar-gary-ta: a real name, but it contains gary, and a theme named "
            "that is indistinguishable from one that hides Gary in a longer word",
        ),
        ("Mega Ryan", True, "folding spacing makes it megaryan: contains gary"),
        ("Garry", False, "not the word; shown as a theme in quotes all the same"),
        ("Default Dark", False, "has a word of its own"),
        ("Default", True, "only a built-in word"),
        ("Theme", False, "a filler word alone says nothing about Gary's look"),
        ("Own look", True, "Gary's own look by another name"),
    ],
)
def test_the_judgments_on_ordinary_names(text, refused, why):
    assert bool(schema.passes_for_gary(text)) is refused, why
    assert bool(errors_of(name=text)) is refused, why


def test_the_refusal_says_what_is_refused_and_why():
    (error,) = errors_of(name="Gary's own look")
    assert error.startswith("name: a theme may not pass for Gary or his own look")
    assert 'contains "Gary"' in error and "look-alike" in error
    (error,) = errors_of(author="Official")
    assert error.startswith("author: ") and "built-in look" in error
    both = errors_of(name="Gary", author="Default")
    assert [e.split(":")[0] for e in both] == ["name", "author"]


def test_the_one_digit_may_stand_for_an_i_or_an_l():
    assert schema.passes_for_gary("Orig1nal")  # a 1 read as an i: original
    assert schema.passes_for_gary("1ook Own")  # a 1 read as an l: look own
    assert not schema.passes_for_gary("Route 1")


def test_the_description_and_the_other_texts_are_not_judged():
    assert errors_of(description="By Gary, for Gary. The default look.") == []


def test_gary_own_theme_is_the_one_that_may_be_named_gary():
    own = schema.default_theme()
    assert (own["name"], own["author"]) == ("Gary", "Gary")
    again, errors = schema.validate({k: v for k, v in own.items() if k != "scheme"})
    assert again is None and len(errors) == 2  # a file saying the same is not Gary's own


def test_the_fold_is_what_the_docstring_says():
    assert schema._fold("Gäry") == "gary"
    assert schema._fold("G​a r-Y") == "gary"
    assert schema._fold("Ｄｅｆａｕｌｔ") == "default"
    assert schema._fold("") == ""
    assert schema._fold("日本語") == "日本語"  # nothing else is changed


def test_a_name_made_of_characters_the_fold_drops_is_not_gary():
    assert schema.passes_for_gary("...") == ""
    assert schema.passes_for_gary("​​") == ""


# the website's copy checks the same: both files must say the same -------------------------------


def test_the_schema_uses_only_the_standard_library():
    import ast
    import sys
    from pathlib import Path

    tree = ast.parse(Path(schema.__file__).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.add((node.module or "").split(".")[0])
    assert names <= set(sys.stdlib_module_names) | {"__future__"}, names


# an installed theme an older schema took --------------------------------------------------------


def test_an_installed_theme_the_new_rule_refuses_is_a_theme_with_a_problem_and_never_worn(tmp_path):
    store = ThemeStore(tmp_path / "home")
    store.dir.mkdir(parents=True)
    (store.dir / "good.json").write_text(json.dumps(DUSK))
    (store.dir / "impostor.json").write_text(json.dumps({**DUSK, "name": "Gary's own look"}))
    (store.dir / "lookalike.json").write_text(json.dumps({**DUSK, "name": "Gаry"}))
    (store.dir / "author.json").write_text(json.dumps({**DUSK, "author": "Gary​"}))
    (store.dir / "default.json").write_text(json.dumps({**DUSK, "name": "Default"}))
    by_id = {e["id"]: e for e in store.list()}
    assert "problem" not in by_id["file/good"]
    for name in ("impostor", "lookalike", "author", "default"):
        entry = by_id[f"file/{name}"]
        assert entry["theme"] is None, name
        assert "may not pass for Gary" in entry["problem"], name
        # the owner chose it before the rule: Gary falls back to his own look
        assert active_id(f"file/{name}", store.list()) == "gary", name
    assert active_id("file/good", store.list()) == "file/good"
    assert [e["id"] for e in store.list()][0] == "gary"  # Gary's own entry is still there, intact


def test_a_market_theme_installed_before_the_rule_is_a_problem_now(tmp_path):
    store = ThemeStore(tmp_path / "home")
    old = schema.validate(DUSK)[0]
    assert old is not None
    impostor = {k: v for k, v in old.items() if k != "scheme"} | {"name": "Gary's own look"}
    (store.dir / MARKET_DIR).mkdir(parents=True)
    # a market theme is a file of its own (the store's `_market_file`); write what it wrote
    (store.dir / MARKET_DIR / _market_file(parse_id("someone/dusk"))).write_text(
        json.dumps({"installed": {"sha": SHA1, "installed_at": "x", "path": ""}, "theme": impostor})
    )
    entry = {e["id"]: e for e in store.list()}["someone/dusk"]
    assert entry["theme"] is None and "may not pass for Gary" in entry["problem"]
    assert active_id("someone/dusk", store.list()) == "gary"


# the marketplace list and an install ------------------------------------------------------------


def test_the_market_list_drops_a_theme_that_passes_for_gary():
    for text in ("Gary's own look", "Gаry", "G a r y", "Ga​ry", "Official", "Ｄｅｆａｕｌｔ"):
        assert market_module.clean_listing(listing(theme={**DUSK, "name": text})) is None, text
        assert market_module.clean_listing(listing(theme={**DUSK, "author": text})) is None, text
    # the website's own fields beside the theme do not matter: the daemon reads the theme
    assert market_module.clean_listing(listing(name="Gary", author="Gary")) is not None
    # the same listing in a full form (with `scheme`) is judged the same
    full, _ = schema.validate(DUSK)
    assert full is not None
    assert market_module.clean_listing(listing(theme={**full, "name": "Gary"})) is None
    assert market_module.clean_listing(listing(theme={**full, "name": "Garden"})) is not None


def test_the_market_list_of_the_daemon_leaves_such_themes_out(themed, site):
    site.listing = [
        listing("someone/good"),
        listing("someone/own", theme={**DUSK, "name": "Gary's own look", "author": "Gary"}),
        listing("someone/cyr", theme={**DUSK, "name": "Gаry"}),
        listing("someone/zw", theme={**DUSK, "author": "Ga​ry"}),
        listing("someone/garden", theme={**DUSK, "name": "Garden"}),
    ]
    got = [t["id"] for t in themed.get("/v1/themes/market").json()["themes"]]
    assert got == ["someone/good", "someone/garden"]


def test_a_theme_that_passes_for_gary_cannot_be_installed(themed, github, home):
    for n, name in enumerate(("Gary's own look", "Gаry", "G a r y", "Ga​ry")):
        github.put(f"someone/imp{n}", SHA1, "gary-theme.json", {**DUSK, "name": name})
        answer = themed.post("/v1/themes/install", json={"id": f"someone/imp{n}"})
        assert answer.status_code == 422, name
        assert any("may not pass for Gary" in e for e in answer.json()["errors"]), name
    github.put("someone/auth", SHA1, "gary-theme.json", {**DUSK, "author": "Gary"})
    assert themed.post("/v1/themes/install", json={"id": "someone/auth"}).status_code == 422
    assert not (home / "themes").exists() or not list((home / "themes").rglob("*.json"))
    github.put("someone/garden", SHA1, "gary-theme.json", {**DUSK, "name": "Garden"})
    assert themed.post("/v1/themes/install", json={"id": "someone/garden"}).status_code == 200
