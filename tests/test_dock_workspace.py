"""Tests fuer DockWorkspace: Menue, Namensdialog und Speichern, mit simulierter Bedienung."""

from __future__ import annotations

from typing import Any

import pytest
from textual.app import App, ComposeResult
from textual.pilot import Pilot
from textual.widgets import Button, Input, Static

from textual_widgets import (
    DROP_LABELS,
    ContextMenuScreen,
    DockArea,
    DockLayouts,
    DockPane,
    DockSplit,
    DockWorkspace,
    pane_ids,
)
from textual_widgets.dock_workspace import _TEXT, LayoutNameScreen

STANDARD = DockSplit.column(DockSplit.row("files", "list", 0.3), "player", second_size=3)
LAYOUTS = DockLayouts({"standard": STANDARD, "compact": DockSplit.row("files", "list")})


class WorkspaceApp(App[None]):
    def __init__(self, settings: dict[str, Any] | None = None, lang: str = "de") -> None:
        super().__init__()
        self.settings: dict[str, Any] = settings or {"theme": "x"}
        self.lang = lang
        self.told: list[bool] = []

    def compose(self) -> ComposeResult:
        yield Input(id="search")
        with DockWorkspace(
            layouts=LAYOUTS,
            load=lambda: self.settings,
            save=self.store,
            preset_labels={"standard": "Standard"},
            lang=self.lang,
            menu_key="Shift+L",
        ):
            yield DockPane(Input(id="input"), Input(id="second"), title="Dateien", id="files")
            yield DockPane(Static("Liste"), title="[Liste]", id="list")
            yield DockPane(Static("Player"), title="Player", id="player", preferred_height=3)

    def store(self, settings: dict[str, Any]) -> None:
        self.settings = settings

    def on_dock_area_editing_changed(self, event: DockArea.EditingChanged) -> None:
        self.told.append(event.editing)

    @property
    def dock(self) -> DockWorkspace:
        return self.query_one(DockWorkspace)

    def messages(self) -> list[str]:
        return [note.message for note in self._notifications]


async def _choose(pilot: Pilot[None], *entries: str) -> None:
    """Oeffnet das Menue und geht die Eintraege nacheinander durch."""
    app = pilot.app
    assert isinstance(app, WorkspaceApp)
    app.dock.show_layout_menu()
    for entry in entries:
        await pilot.pause()
        menu = app.screen
        assert isinstance(menu, ContextMenuScreen)
        assert entry in [item.id for item in menu._items if item.enabled]
        menu.dismiss(entry)
    await pilot.pause()


async def test_ziehen_speichern_umbenennen_loeschen() -> None:
    app = WorkspaceApp()
    async with app.run_test(size=(100, 40), notifications=True) as pilot:
        await _choose(pilot, "edit")
        assert app.dock.editing and app.told == [True]
        grip, target = app.query_one("#files DockTitle").region, app.query_one("#list").region
        spot = (target.right - 3, target.y + target.height // 2)
        await pilot.mouse_down(offset=(grip.x + 3, grip.y))
        await pilot.hover(offset=spot)
        await pilot.mouse_up(offset=spot)
        await pilot.pause()
        assert pane_ids(app.dock.dock_layout) == ["list", "files", "player"]
        assert (app.settings["layout"], app.settings["theme"]) == ("draft", "x")
        assert "Shift+L" in app.messages()[-1]

        # Der Name enthaelt Markup, das nirgends wirken darf
        await _choose(pilot, "save_as")
        assert isinstance(app.screen, LayoutNameScreen)
        app.screen.query_one("#layout-name", Input).value = "a [/b]"
        await pilot.press("enter")
        await pilot.pause()
        assert list(app.settings["own_layouts"]) == ["a [/b]"]
        assert not app.dock.editing and app.told == [True, False]

        await _choose(pilot, "use:standard")
        assert app.dock.dock_layout == STANDARD
        await _choose(pilot, "own", "use:own:a [/b]")
        assert pane_ids(app.dock.dock_layout) == ["list", "files", "player"]
        await _choose(pilot, "own", "rename")
        app.screen.query_one("#layout-name", Input).value = "Arbeit"
        await pilot.press("enter")
        await pilot.pause()
        assert app.settings["layout"] == "own:Arbeit"

        await _choose(pilot, "own", "delete", "no")
        assert LAYOUTS.own_names(app.settings) == ["Arbeit"]
        await _choose(pilot, "own", "delete", "yes")
        assert LAYOUTS.own_names(app.settings) == []
        assert app.dock.dock_layout == STANDARD


async def test_umbau_eines_eigenen_layouts_ueberschreiben_oder_verwerfen() -> None:
    app = WorkspaceApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.dock.save_layout("Arbeit")
        for entry, expected in (("reset", ["files", "list", "player"]), ("save", ["list", "player", "files"])):
            await _choose(pilot, "panes", "files", "to:right")
            assert app.settings["layout"] == "draft"
            await _choose(pilot, entry)
            assert (app.settings["layout"], pane_ids(app.dock.dock_layout)) == ("own:Arbeit", expected)


async def test_alles_geht_auch_ueber_das_menue() -> None:
    app = WorkspaceApp()
    async with app.run_test(size=(100, 40)) as pilot:
        await _choose(pilot, "panes", "files", "swap", "list")
        assert pane_ids(app.dock.dock_layout) == ["list", "files", "player"]
        width = app.query_one("#files").region.width
        await _choose(pilot, "panes", "files", "grow", "grow")
        await pilot.press("escape")
        await pilot.pause()
        assert app.query_one("#files").region.width == width + 4
        await _choose(pilot, "panes", "player", "hide")
        assert not app.query_one("#player").display
        await _choose(pilot, "panes", "player")
        assert app.query_one("#player").display


@pytest.mark.parametrize("by_layout", [False, True])
async def test_ausgeblendeter_bereich_gibt_den_fokus_ab(by_layout: bool) -> None:
    app = WorkspaceApp()
    async with app.run_test(size=(100, 40)) as pilot:
        if by_layout:
            app.dock.hide_pane("files")
            app.dock.save_layout("Ohne")
            app.dock.use_layout("standard")
            await pilot.pause()
        app.query_one("#input").focus()
        await pilot.pause()
        if by_layout:
            app.dock.use_layout("own:Ohne")
        else:
            app.dock.hide_pane("files")
        await pilot.pause()
        # Textual allein gaebe ihn an das zweite Feld im selben Bereich weiter
        assert app.focused is None


async def test_esc_beendet_das_anpassen_nur_bei_fokus_in_der_flaeche() -> None:
    app = WorkspaceApp()
    async with app.run_test(size=(100, 40)) as pilot:
        app.dock.editing = True
        app.query_one("#search").focus()
        await pilot.press("escape")
        assert app.dock.editing
        app.query_one("#input").focus()
        await pilot.press("escape")
        assert not app.dock.editing
        app.dock.editing = True
        app.dock.leave_editing()
        assert not app.dock.editing


async def test_start_mit_gespeichertem_layout_und_geaenderte_einstellungen() -> None:
    app = WorkspaceApp({"layout": "compact"})
    async with app.run_test(size=(100, 40)) as pilot:
        assert not app.query_one("#player").display
        app.settings = {"layout": "standard"}
        app.dock.apply_settings()
        await pilot.pause()
        assert app.query_one("#player").display


@pytest.mark.parametrize("may_replace", [True, False])
async def test_vergebener_name_wird_beim_tippen_gemeldet(may_replace: bool) -> None:
    app = WorkspaceApp()
    async with app.run_test(size=(100, 40)) as pilot:
        result: list[str | None] = []
        app.push_screen(LayoutNameScreen("Titel", "", ["Arbeit"], may_replace=may_replace), result.append)
        await pilot.pause()
        save, hint = (
            app.screen.query_one("#layout-name-save", Button),
            app.screen.query_one("#layout-name-hint", Static),
        )
        assert save.disabled
        await pilot.press("enter", *"arbeit")
        await pilot.pause()
        assert str(hint.content)
        assert save.disabled is not may_replace
        await pilot.press("enter")
        await pilot.pause()
        assert result == (["arbeit"] if may_replace else [])


def test_texte_sind_in_beiden_sprachen_vollstaendig() -> None:
    drop = {f"drop_{key}" for key in DROP_LABELS}
    assert set(_TEXT["de"]) - drop == set(_TEXT["en"])
    assert drop <= set(_TEXT["de"])


async def test_storybook_zeigt_das_layout_menue() -> None:
    from textual_widgets.storybook.stories import DockAreaStory

    class Story(App[None]):
        def compose(self) -> ComposeResult:
            yield DockAreaStory()

    app = Story()
    async with app.run_test(size=(120, 50)) as pilot:
        await pilot.pause()
        await pilot.click("#dock-menu")
        await pilot.pause()
        assert isinstance(app.screen, ContextMenuScreen)
        app.screen.dismiss("use:compact")
        await pilot.pause()
        assert "Compact" in str(app.query_one("#dock-status", Static).content)
