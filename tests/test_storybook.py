"""Startet das ganze Storybook und besucht jede Seite."""

from __future__ import annotations

import pytest
from textual.widgets import ContentSwitcher

from textual_widgets import ContextMenuScreen, CrashGuard, DockWorkspace
from textual_widgets.storybook.app import _STORIES, StorybookApp


@pytest.fixture(autouse=True)
def _ohne_absturzdialog(monkeypatch: pytest.MonkeyPatch) -> None:
    # Der CrashGuard finge den Fehler sonst ab, und der Test bliebe gruen
    monkeypatch.delattr(CrashGuard, "_handle_exception")


async def test_jede_seite_laesst_sich_oeffnen() -> None:
    app = StorybookApp()
    async with app.run_test(size=(120, 50)) as pilot:
        switcher = app.query_one(ContentSwitcher)
        seen = set()
        for _ in _STORIES:
            await pilot.pause()
            seen.add(switcher.current)
            await pilot.press("n")
        assert seen == {story_id for story_id, _, _ in _STORIES}


async def test_layout_menue_auf_der_dockarea_seite() -> None:
    app = StorybookApp()
    async with app.run_test(size=(120, 50)) as pilot:
        app.query_one(ContentSwitcher).current = "story-dockarea"
        await pilot.pause()
        await pilot.click("#dock-menu")
        await pilot.pause()
        assert isinstance(app.screen, ContextMenuScreen)
        app.screen.dismiss("use:compact")
        await pilot.pause()
        assert not app.query_one("#dock-text").display
        app.query_one(DockWorkspace).save_layout("Work")
        await pilot.pause()
        assert app.query_one(DockWorkspace).layout_label("own:Work") == "Work"
