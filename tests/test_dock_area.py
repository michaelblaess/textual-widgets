"""Tests fuer DockArea, bedient mit simulierter Maus."""

from __future__ import annotations

import pytest
from textual.app import App, ComposeResult
from textual.pilot import Pilot
from textual.widgets import DataTable, Input, Static

from textual_widgets import ContextMenuItem, ContextMenuScreen, DockArea, DockPane, DockSplit, layout_to_dict, pane_ids

STANDARD = DockSplit.column(
    DockSplit.row("files", DockSplit.column("list", "text"), 0.3), DockSplit.row("vis", "player"), second_size=3
)


class DockApp(App[None]):
    def __init__(self) -> None:
        super().__init__()
        self.changes: list[bool] = []
        self.menus: list[str] = []

    def compose(self) -> ComposeResult:
        yield DockArea(
            DockPane(Static("Baum"), title="Dateien", id="files", min_width=12),
            DockPane(DataTable(id="table"), title="Liste", id="list"),
            DockPane(Input(id="input"), title="[Texte]", id="text"),
            DockPane(Static("Balken"), title="Visualizer", id="vis"),
            DockPane(Static("Knoepfe"), title="Player", id="player", preferred_height=3, preferred_width=20),
            DockPane(Static("weg"), title="Versteckt", id="extra"),
            layout=STANDARD,
        )

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("Titel")
        for number in range(40):
            table.add_row(f"Titel {number}")

    def on_dock_area_layout_changed(self, event: DockArea.LayoutChanged) -> None:
        self.changes.append(event.resized)

    def on_dock_area_pane_menu_requested(self, event: DockArea.PaneMenuRequested) -> None:
        self.menus.append(str(event.pane.id))

    @property
    def area(self) -> DockArea:
        return self.query_one(DockArea)

    def ids(self) -> list[str]:
        return pane_ids(self.area.dock_layout)


async def _ziehen(
    pilot: Pilot[None], pane: str, ziel: str, anteil: tuple[float, float], loslassen: bool = True
) -> None:
    """Greift einen Bereich am Titel und laesst ihn ueber einer Stelle des Ziels los."""
    app = pilot.app
    griff = app.query_one(f"#{pane} DockTitle").region
    flaeche = app.query_one(f"#{ziel}").region
    stelle = (flaeche.x + int(flaeche.width * anteil[0]), flaeche.y + int(flaeche.height * anteil[1]))
    await pilot.mouse_down(offset=(griff.x + 2, griff.y))
    await pilot.hover(offset=stelle)
    if loslassen:
        await pilot.mouse_up(offset=stelle)
    await pilot.pause()


async def test_ausgangslage_und_versteckter_bereich() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)):
        assert app.query_one("#player").region.height == 3
        assert app.query_one("#files").region.width == 30
        assert [pane.id for pane in app.area.hidden_panes] == ["extra"]
        assert not app.query_one("#extra").display
        assert not app.query_one("#files DockTitle").display


@pytest.mark.parametrize(
    ("anteil", "erwartet"),
    [
        ((0.1, 0.5), ["list", "files", "text", "vis", "player"]),
        ((0.9, 0.5), ["list", "text", "files", "vis", "player"]),
        ((0.5, 0.1), ["list", "files", "text", "vis", "player"]),
        ((0.5, 0.9), ["list", "text", "files", "vis", "player"]),
        ((0.5, 0.5), ["text", "list", "files", "vis", "player"]),
    ],
)
async def test_ablegen_neben_und_auf_einem_bereich(anteil: tuple[float, float], erwartet: list[str]) -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.editing = True
        await pilot.pause()
        await _ziehen(pilot, "files", "text", anteil)
        assert app.ids() == erwartet
        assert app.changes == [False]


async def test_rand_des_ganzen_geht_ueber_die_volle_laenge() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.editing = True
        await pilot.pause()
        griff = app.query_one("#vis DockTitle").region
        await pilot.mouse_down(offset=(griff.x + 2, griff.y))
        await pilot.hover(offset=(99, 12))
        await pilot.mouse_up(offset=(99, 12))
        await pilot.pause()
        assert app.query_one("#vis").region.height == 40


@pytest.mark.parametrize(("pane", "stelle"), [("files", (99, 12)), ("player", (40, 0)), ("player", (0, 20))])
async def test_vorschau_am_rand_zeigt_was_kommt(pane: str, stelle: tuple[int, int]) -> None:
    app = DockApp()
    async with app.run_test(size=(140, 40)) as pilot:
        stelle = (139, stelle[1]) if stelle[0] == 99 else stelle
        app.area.editing = True
        await pilot.pause()
        griff = app.query_one(f"#{pane} DockTitle").region
        await pilot.mouse_down(offset=(griff.x + 2, griff.y))
        await pilot.hover(offset=stelle)
        await pilot.pause()
        vorschau = app.area._preview.region
        await pilot.mouse_up(offset=stelle)
        await pilot.pause()
        ergebnis = app.query_one(f"#{pane}").region
        assert abs(vorschau.x - ergebnis.x) <= 1 and abs(vorschau.y - ergebnis.y) <= 1
        assert abs(vorschau.width - ergebnis.width) <= 1 and abs(vorschau.height - ergebnis.height) <= 1


async def test_bevorzugte_groesse_beim_ablegen() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.move_pane("player", "top")
        await pilot.pause()
        assert app.query_one("#player").region.size == (100, 3)
        app.area.move_pane("player", "left", "list")
        await pilot.pause()
        assert app.query_one("#player").region.width == 20


async def test_zustand_ueberlebt_den_umbau() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        table = app.query_one(DataTable)
        table.move_cursor(row=30)
        app.query_one(Input).value = "getippt"
        app.query_one(Input).focus()
        await pilot.pause()
        scroll = table.scroll_y
        assert scroll > 0
        app.area.swap_panes("list", "text")
        await pilot.pause()
        assert (table.cursor_row, table.scroll_y) == (30, scroll)
        assert app.query_one(Input).value == "getippt"
        assert app.focused is app.query_one(Input)


async def test_vorschau_waehrend_des_ziehens_und_esc() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.editing = True
        await pilot.pause()
        text = app.query_one("#text").region
        await _ziehen(pilot, "files", "text", (0.95, 0.5), loslassen=False)
        vorschau = app.area._preview
        assert vorschau.display
        assert vorschau.region.right == text.right and vorschau.region.width == text.width // 2
        await pilot.press("escape")
        await pilot.pause()
        assert not vorschau.display
        await pilot.mouse_up(offset=(text.right - 3, text.y + 5))
        assert app.area.dock_layout == STANDARD
        assert app.changes == []


async def test_esc_bleibt_sonst_bei_der_app() -> None:
    gedrueckt: list[bool] = []

    class MitEsc(DockApp):
        BINDINGS = [("escape", "merken", "")]

        def action_merken(self) -> None:
            gedrueckt.append(True)

    app = MitEsc()
    async with app.run_test(size=(100, 40)) as pilot:
        app.query_one(Input).focus()
        await pilot.press("escape")
        assert gedrueckt == [True]


async def test_klick_auf_den_titel_aendert_nichts() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.editing = True
        await pilot.pause()
        await pilot.click("#files DockTitle", offset=(3, 0))
        assert app.area.dock_layout == STANDARD
        assert app.changes == []


@pytest.mark.parametrize("bearbeiten", [False, True])
async def test_trennlinie_ziehen(bearbeiten: bool) -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.editing = bearbeiten
        await pilot.pause()
        await pilot.mouse_down(offset=(30, 8))
        await pilot.hover(offset=(50, 8))
        await pilot.mouse_up(offset=(50, 8))
        await pilot.pause()
        assert app.query_one("#files").region.width == 50
        assert app.changes == [True]


async def test_trennlinie_achtet_die_mindestbreite() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        await pilot.mouse_down(offset=(30, 8))
        await pilot.hover(offset=(2, 8))
        await pilot.mouse_up(offset=(2, 8))
        await pilot.pause()
        assert app.query_one("#files").region.width == 12


async def test_groesser_kleiner_ohne_maus() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.grow_pane("files", 4)
        await pilot.pause()
        assert app.query_one("#files").region.width == 34
        vorher = app.query_one("#text").region.height
        app.area.grow_pane("text", 2)
        await pilot.pause()
        assert app.query_one("#text").region.height == vorher + 2
        assert app.changes == [True, True]


async def test_ausblenden_einblenden_und_der_letzte_bleibt() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        for name in ("files", "list", "vis", "player"):
            assert app.area.hide_pane(name)
        assert not app.area.hide_pane("text")
        await pilot.pause()
        assert app.query_one("#text").region.size == (100, 40)
        app.area.show_pane("extra", "right")
        await pilot.pause()
        assert app.query_one("#extra").region.right == 100


async def test_rechtsklick_auf_den_titel() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.editing = True
        await pilot.pause()
        await pilot.click("#text DockTitle", offset=(3, 0), button=3)
        assert app.menus == ["text"]
        assert app.area.dock_layout == STANDARD


async def test_linien_treffen_sich_mit_passenden_zeichen() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)):
        area = app.area
        # Unten endet die senkrechte Linie an der waagerechten, dort beginnt keine neue
        assert area.render_line(36).text[30] == "┴"
        assert area.render_line(5).text[30] == "│"
        linie = next(teil for teil in area._dividers if teil.path == (0, 1))
        assert area.render_line(linie.region.y).text[30] == "├"


async def test_griff_in_der_mitte_jeder_trennlinie() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)):
        area = app.area
        assert len(area._dividers) == 4
        for divider in area._dividers:
            region = divider.region
            if divider.horizontal:
                line = "".join(area.render_line(y).text[region.x] for y in range(region.y, region.bottom))
            else:
                line = area.render_line(region.y).text[region.x : region.right]
            mark = "┊" if divider.horizontal else "┄"
            start = max(0, len(line) - 4) // 2
            middle = line[start : start + 4]
            # Eine Kreuzung in der Mitte behaelt ihr Zeichen
            assert middle.count(mark) >= len(middle) - 1
            assert set(middle) <= {mark, *"├┤┬┴┼"}
            assert mark not in line[:start] + line[start + 4 :]


def test_unbekannte_bereiche_im_layout_sind_ein_fehler() -> None:
    with pytest.raises(ValueError, match="fremd"):
        DockArea(DockPane(title="A", id="a"), layout=DockSplit.row("a", "fremd"))


async def test_aufbau_mit_with() -> None:
    class MitWith(App[None]):
        def compose(self) -> ComposeResult:
            with DockArea(layout=DockSplit.row("a", "b")):
                with DockPane(title="A", id="a"):
                    yield Static("Inhalt", id="inhalt")
                yield DockPane(title="B", id="b")

    app = MitWith()
    async with app.run_test(size=(81, 20)):
        assert app.query_one("#inhalt").region.x == 0
        assert app.query_one("#b").region.x == 41
        assert app.query_one("#a").children[0].region.height == 0


async def test_setzen_meldet_nichts_aendern_schon() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.dock_layout = DockSplit.row("files", "list")
        await pilot.pause()
        assert app.changes == []
        assert layout_to_dict(app.area.dock_layout) == {
            "split": "row",
            "first": "files",
            "second": "list",
            "ratio": 0.5,
        }


async def test_keine_reste_alter_linien_auf_dem_schirm() -> None:
    """Aus einem Menue heraus wird der Schirm gezeichnet, bevor die Linien neu berechnet sind."""
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:

        def zeilen() -> list[str]:
            return ["".join(segment.text for segment in strip) for strip in app.screen._compositor.render_strips()]

        def wechseln(_ergebnis: object) -> None:
            app.area.dock_layout = DockSplit.row(
                DockSplit.column("files", "list"), DockSplit.column("vis", "text", 0.3), 0.6
            )

        app.push_screen(ContextMenuScreen([ContextMenuItem("a", "A")], at=(5, 5)), callback=wechseln)
        await pilot.pause()
        app.screen.dismiss("a")
        for _ in range(4):
            await pilot.pause()
        ist = zeilen()
        app.area.refresh()
        await pilot.pause()
        assert ist == zeilen()


async def test_beim_ziehen_haengt_der_bereich_an_der_maus() -> None:
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.editing = True
        await pilot.pause()
        geist = app.area._ghost
        griff = app.query_one("#files DockTitle").region
        await pilot.mouse_down(offset=(griff.x + 2, griff.y))
        assert not geist.display
        for x, y in ((40, 6), (60, 25)):
            await pilot.hover(offset=(x, y))
            await pilot.pause(0.1)
            assert geist.region.contains(x, y) and geist.region.y == y
        zeilen = [strip.text for strip in app.screen._compositor.render_strips()]
        assert "Dateien: swap with [Texte]" in zeilen[25]
        assert "Baum" in zeilen[26]
        assert app.query_one("#files").has_class("-dragging")
        await pilot.press("escape")
        await pilot.pause()
        assert not geist.display and not app.query_one("#files").has_class("-dragging")


async def test_ablage_zaehlt_die_stelle_des_loslassens() -> None:
    """Zwischen dem letzten Bild und dem Loslassen kann die Maus weit gekommen sein."""
    app = DockApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.editing = True
        await pilot.pause()
        griff = app.query_one("#files DockTitle").region
        await pilot.mouse_down(offset=(griff.x + 2, griff.y))
        await pilot.hover(offset=(60, 25))
        ziel = app.query_one("#list").region
        await pilot.mouse_up(offset=(ziel.x + ziel.width // 2, ziel.y + ziel.height // 2))
        await pilot.pause()
        assert app.ids() == ["list", "files", "text", "vis", "player"]


async def test_ueber_die_flaeche_hinaus_heisst_ganz_nach_aussen() -> None:
    class MitKopf(DockApp):
        def compose(self) -> ComposeResult:
            yield Static("Kopf\nzeile\nn")
            yield from super().compose()

    app = MitKopf()
    async with app.run_test(size=(100, 40)) as pilot:
        app.area.editing = True
        await pilot.pause()
        griff = app.query_one("#files DockTitle").region
        await pilot.mouse_down(offset=(griff.x + 2, griff.y))
        # Auf der eigenen Titelzeile entlang ist noch nicht "ganz nach oben"
        await pilot.hover(offset=(griff.x + 9, griff.y))
        await pilot.pause(0.1)
        assert app.area._drop is None
        await pilot.hover(offset=(50, 1))
        await pilot.mouse_up(offset=(50, 1))
        await pilot.pause()
        assert app.query_one("#files").region.width == 100
