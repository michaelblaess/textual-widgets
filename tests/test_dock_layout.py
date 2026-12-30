"""Tests fuer den Teilungsbaum hinter DockArea."""

from __future__ import annotations

import json
import random

import pytest
from textual.geometry import Region

from textual_widgets.dock_layout import (
    DockNode,
    DockSplit,
    arrange_tree,
    insert_pane,
    layout_from_dict,
    layout_to_dict,
    pane_ids,
    path_to,
    remove_pane,
    resize_split,
    swap_panes,
)

SCHIRM = Region(0, 0, 101, 41)
NAMEN = ["a", "b", "c", "d", "e"]


def _min(_name: str) -> tuple[int, int]:
    return 10, 3


def _zufall(zufall: random.Random, namen: list[str]) -> DockNode:
    if len(namen) == 1:
        return namen[0]
    schnitt = zufall.randrange(1, len(namen))
    fest = {"first_size": zufall.randrange(1, 60)} if zufall.random() < 0.3 else {}
    if not fest and zufall.random() < 0.3:
        fest = {"second_size": zufall.randrange(1, 60)}
    return DockSplit(
        zufall.random() < 0.5,
        _zufall(zufall, namen[:schnitt]),
        _zufall(zufall, namen[schnitt:]),
        zufall.uniform(0.05, 0.95),
        **fest,
    )


class TestAnordnen:
    def test_verhaeltnis_mit_trennlinie(self) -> None:
        flaechen, linien = arrange_tree(DockSplit.row("a", "b", 0.3), SCHIRM, _min)
        assert flaechen == {"a": Region(0, 0, 30, 41), "b": Region(31, 0, 70, 41)}
        assert [linie.region for linie in linien] == [Region(30, 0, 1, 41)]

    def test_feste_groesse_bleibt_bei_jeder_hoehe(self) -> None:
        baum = DockSplit.column("a", "b", second_size=3)
        for hoehe in (20, 41, 90):
            assert arrange_tree(baum, Region(0, 0, 80, hoehe), _min)[0]["b"].height == 3

    def test_feste_hoehe_waechst_um_die_titelzeilen(self) -> None:
        baum = DockSplit.column("a", DockSplit.row("b", "c"), second_size=3)
        assert arrange_tree(baum, SCHIRM, _min, title_rows=1)[0]["b"].height == 4

    def test_mindestgroesse_geht_vor_verhaeltnis(self) -> None:
        assert arrange_tree(DockSplit.row("a", "b", 0.02), SCHIRM, _min)[0]["a"].width == 10

    @pytest.mark.parametrize("saat", range(60))
    def test_nichts_ueberlappt_und_nichts_bleibt_frei(self, saat: int) -> None:
        zufall = random.Random(saat)
        baum = _zufall(zufall, NAMEN)
        for schirm in (SCHIRM, Region(0, 0, 25, 9), Region(0, 0, 3, 2), Region(0, 0, 0, 0)):
            flaechen, linien = arrange_tree(baum, schirm, _min, title_rows=saat % 2)
            teile = [*flaechen.values(), *(linie.region for linie in linien)]
            assert all(teil.width >= 0 and teil.height >= 0 for teil in teile)
            if schirm is SCHIRM:
                zellen = [(x, y) for t in teile for x in range(t.x, t.right) for y in range(t.y, t.bottom)]
                assert len(zellen) == len(set(zellen)) == schirm.area


class TestUmbauen:
    BAUM = DockSplit.column(DockSplit.row("a", "b", 0.3), "c", second_size=3)

    def test_entfernen_gibt_dem_nachbarn_den_platz(self) -> None:
        assert remove_pane(self.BAUM, "a") == DockSplit.column("b", "c", second_size=3)
        assert remove_pane("a", "a") is None

    def test_neben_ein_ziel_legen(self) -> None:
        assert insert_pane(DockSplit.row("a", "b"), "x", "top", "b", 4) == DockSplit.row(
            "a", DockSplit.column("x", "b", first_size=4)
        )

    def test_an_den_rand_des_ganzen_legen(self) -> None:
        baum = DockSplit.row("a", "b")
        assert insert_pane(baum, "x", "bottom") == DockSplit.column(baum, "x", 0.75)
        assert insert_pane(None, "x", "left") == "x"

    def test_tauschen_laesst_die_aufteilung(self) -> None:
        assert swap_panes(self.BAUM, "a", "c") == DockSplit.column(DockSplit.row("c", "b", 0.3), "a", second_size=3)

    def test_weg_zum_bereich(self) -> None:
        assert path_to(self.BAUM, "b") == (0, 1)
        assert path_to(self.BAUM, "x") is None

    def test_groesse_aendern_trifft_nur_den_knoten(self) -> None:
        neu = resize_split(self.BAUM, (0,), 60, 100, _min)
        assert isinstance(neu, DockSplit) and isinstance(neu.first, DockSplit)
        assert neu.first.ratio == 0.6
        assert neu.second_size == 3

    def test_feste_groesse_bleibt_beim_ziehen_fest(self) -> None:
        neu = resize_split(self.BAUM, (), 30, 40, _min)
        assert isinstance(neu, DockSplit)
        assert neu.second_size == 10

    def test_ziehen_im_bearbeitungsmodus_zaehlt_die_titelzeile_nicht_mit(self) -> None:
        for titel in (0, 1):
            neu = resize_split(self.BAUM, (), 30, 40, _min, title_rows=titel)
            assert isinstance(neu, DockSplit)
            assert arrange_tree(neu, SCHIRM, _min, title_rows=titel)[0]["c"].height == 10


class TestSpeichern:
    @pytest.mark.parametrize("saat", range(20))
    def test_hin_und_zurueck(self, saat: int) -> None:
        baum = _zufall(random.Random(saat), NAMEN)
        gelesen = layout_from_dict(json.loads(json.dumps(layout_to_dict(baum))), NAMEN)
        assert arrange_tree(gelesen or "", SCHIRM, _min) == arrange_tree(baum, SCHIRM, _min)

    def test_unbekannte_und_doppelte_bereiche_entfallen(self) -> None:
        daten = layout_to_dict(DockSplit.row(DockSplit.row("a", "fremd"), DockSplit.row("a", "b")))
        gelesen = layout_from_dict(daten, NAMEN)
        assert gelesen is not None and pane_ids(gelesen) == ["a", "b"]

    @pytest.mark.parametrize(
        "daten",
        [None, 5, [], {}, "fremd", {"split": "row"}, {"split": "schraeg", "first": "a", "second": "b"}],
    )
    def test_unbrauchbares_ergibt_none(self, daten: object) -> None:
        assert layout_from_dict(daten, NAMEN) is None

    @pytest.mark.parametrize("wert", [float("nan"), float("inf"), -1, 0, 1, "x", None, True])
    def test_unsinniges_verhaeltnis_wird_zur_haelfte(self, wert: object) -> None:
        gelesen = layout_from_dict({"split": "row", "first": "a", "second": "b", "ratio": wert}, NAMEN)
        assert gelesen == DockSplit.row("a", "b")

    def test_endlose_verschachtelung_endet(self) -> None:
        daten: object = "a"
        for _ in range(500):
            daten = {"split": "row", "first": daten, "second": "b"}
        assert layout_from_dict(daten, NAMEN) == "b"
