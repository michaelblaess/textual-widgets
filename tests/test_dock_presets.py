"""Tests fuer DockLayouts: Vorlagen, ungespeicherter Stand, benannte Layouts."""

from __future__ import annotations

from typing import Any

import pytest

from textual_widgets import DockLayouts, DockSplit

STANDARD = DockSplit.column(DockSplit.row("files", "list", 0.3), "player", second_size=3)
COMPACT = DockSplit.row("files", "list")
OWN = DockSplit.row("list", "files")
LAYOUTS = DockLayouts({"standard": STANDARD, "compact": COMPACT}, panes=["extra"])


def test_verstellte_groessen_bleiben_in_der_vorlage() -> None:
    wider = DockSplit.row("files", "list", 0.6)
    before = {"layout": "compact", "theme": "x"}
    values = LAYOUTS.with_change(before, wider)
    assert before == {"layout": "compact", "theme": "x"}
    assert (LAYOUTS.active(values), LAYOUTS.load(values), values["theme"]) == ("compact", wider, "x")
    assert LAYOUTS.is_changed(values, "compact")
    assert LAYOUTS.load(LAYOUTS.with_reset(values)) == COMPACT


def test_umbau_bleibt_ungespeichert_bis_er_einen_namen_bekommt() -> None:
    values = LAYOUTS.with_change({"layout": "compact"}, OWN)
    assert (LAYOUTS.active(values), LAYOUTS.load(values)) == (DockLayouts.DRAFT, OWN)
    assert LAYOUTS.draft_of(values) == "compact"
    assert LAYOUTS.load(LAYOUTS.with_active(values, "compact")) == COMPACT
    assert LAYOUTS.load(LAYOUTS.with_active(values, DockLayouts.DRAFT)) == OWN
    assert LAYOUTS.active(LAYOUTS.with_reset(values)) == "compact"

    values = LAYOUTS.with_saved(values, "Arbeit")
    assert LAYOUTS.names(values) == ["standard", "compact", "own:Arbeit"]
    assert (LAYOUTS.active(values), LAYOUTS.load(values)) == ("own:Arbeit", OWN)


def test_mehrere_layouts_aendern_umbenennen_loeschen() -> None:
    values: dict[str, Any] = {}
    for name in ("Party", "arbeit", "Nacht"):
        values = LAYOUTS.with_saved(LAYOUTS.with_change(LAYOUTS.with_active(values, "standard"), OWN), name)
    assert LAYOUTS.own_names(values) == ["arbeit", "Nacht", "Party"]

    # Ein Umbau laesst das gespeicherte Layout in Ruhe, bis es ueberschrieben wird
    rebuilt = LAYOUTS.with_change(values, "extra")
    assert LAYOUTS.draft_of(rebuilt) == "own:Nacht"
    assert LAYOUTS.load(LAYOUTS.with_active(rebuilt, "own:Nacht")) == OWN
    assert LAYOUTS.load(LAYOUTS.with_saved(rebuilt, "Nacht")) == "extra"

    # Neue Groessen gehoeren dagegen gleich dazu
    wider = DockSplit.row("list", "files", 0.7)
    resized = LAYOUTS.with_change(values, wider)
    assert (LAYOUTS.active(resized), LAYOUTS.load(resized)) == ("own:Nacht", wider)

    assert LAYOUTS.own_names(LAYOUTS.with_saved(values, "ARBEIT")) == ["ARBEIT", "Nacht", "Party"]
    renamed = LAYOUTS.with_renamed(values, "Abend")
    assert (LAYOUTS.own_names(renamed), LAYOUTS.load(renamed)) == (["Abend", "arbeit", "Party"], OWN)
    left = LAYOUTS.with_deleted(renamed)
    assert (LAYOUTS.own_names(left), LAYOUTS.active(left)) == (["arbeit", "Party"], "standard")
    # Bei einer Vorlage gibt es nichts umzubenennen oder zu loeschen
    assert LAYOUTS.with_renamed(left, "x") == LAYOUTS.with_deleted(left) == left


def test_entwurf_folgt_dem_umbenannten_layout() -> None:
    values = LAYOUTS.with_change(LAYOUTS.with_saved({}, "Alt"), OWN)
    values = LAYOUTS.with_renamed(LAYOUTS.with_active(values, "own:Alt"), "Neu")
    assert LAYOUTS.draft_of(values) == "own:Neu"


@pytest.mark.parametrize(
    ("text", "name"), [("  Mein \t Layout ", "Mein Layout"), ("a\x1b[31m", "a [31m"), ("x" * 90, "x" * 40)]
)
def test_namen_werden_bereinigt(text: str, name: str) -> None:
    assert DockLayouts.clean_name(text) == name


@pytest.mark.parametrize(
    "values",
    [
        {"layout": "gibt-es-nicht"},
        {"layout": 7, "layouts": [1]},
        {"layouts": {"standard": {"split": "row"}}},
        {"layouts": {"standard": "fremd"}},
        {"layouts": {"standard": "list"}},
        {"layout": "own:a", "own_layouts": {"a": "fremd", "": "list", 3: "list"}},
        {"layout": "own:a", "own_layouts": [1]},
        {"layout": "draft", "layout_draft_of": "draft"},
    ],
)
def test_kaputte_einstellungen_ergeben_das_standardlayout(values: dict[str, Any]) -> None:
    assert LAYOUTS.load(values) == STANDARD
    assert LAYOUTS.names(values) == ["standard", "compact"]


@pytest.mark.parametrize("presets", [{}, {"draft": COMPACT}, {"own:x": COMPACT}])
def test_unbrauchbare_vorlagen_sind_ein_fehler(presets: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        DockLayouts(presets)
