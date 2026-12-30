"""Fehler aus dem Review vom 30.12.2026."""

from __future__ import annotations

import asyncio
import io
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from rich.text import Text
from textual.app import App, ComposeResult
from textual.screen import Screen
from textual.widgets import Button, Input, Static

from textual_widgets import (
    AboutScreen,
    CrashGuard,
    DatePicker,
    DatePickerScreen,
    DisclaimerStore,
    ErrorScreen,
    HorizontalSplitter,
    KeyBinding,
    KeymapStyle,
    LogMessage,
    LogPanel,
    LogRouter,
    SearchInputWithHistory,
    TerminalImage,
    TextInputScreen,
    parse_overrides,
    resolve_keymap,
    terminal_image,
    terminal_title,
)
from textual_widgets.clickable_links import ClickableLinksMixin
from textual_widgets.url_input_screen import UrlInputScreen

# --- CrashGuard --------------------------------------------------------------


class KaputtesWidget(Button):
    def on_button_pressed(self) -> None:
        raise RuntimeError("widget")


class AbsturzApp(CrashGuard, App[None]):
    BINDINGS = [("b", "boom", "Boom"), ("c", "count", "Count")]
    zaehler = 0

    def compose(self) -> ComposeResult:
        yield Button("App", id="app")
        yield KaputtesWidget("Eins", id="eins")
        yield KaputtesWidget("Zwei", id="zwei")

    def on_button_pressed(self) -> None:
        raise RuntimeError("handler")

    def action_boom(self) -> None:
        raise RuntimeError("aktion")

    def action_count(self) -> None:
        self.zaehler += 1


class MountApp(AbsturzApp):
    def on_mount(self) -> None:
        raise RuntimeError("mount")


async def bis(bedingung: Callable[[], bool]) -> None:
    for _ in range(400):
        if bedingung():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("Zustand nicht erreicht")


class Lauf:
    """Startet die App ohne ``run_test``: das meldet Fehler selbst und verdeckt das Verhalten."""

    def __init__(self, app: AbsturzApp) -> None:
        self.app = app

    async def __aenter__(self) -> Lauf:
        self.task = asyncio.create_task(self.app.run_async(headless=True, size=(80, 24)))
        await bis(lambda: self.app.is_running and bool(self.app.screen_stack))
        await asyncio.sleep(0.1)
        return self

    async def __aexit__(self, *_: object) -> None:
        if not self.task.done():
            self.app.exit()
        await asyncio.wait_for(self.task, 5)

    async def dialog(self) -> ErrorScreen:
        await bis(lambda: isinstance(self.app.screen, ErrorScreen))
        assert isinstance(self.app.screen, ErrorScreen)
        return self.app.screen

    async def weiter(self) -> None:
        self.app.simulate_key("escape")
        await bis(lambda: not isinstance(self.app.screen, ErrorScreen) and not self.app._crash_guard_busy)


class TestCrashGuard:
    async def test_fehler_in_tastenaktion_auch_mehrfach(self) -> None:
        async with Lauf(AbsturzApp()) as lauf:
            for _ in range(2):
                lauf.app.simulate_key("b")
                assert "aktion" in (await lauf.dialog())._error_line
                await lauf.weiter()
            lauf.app.simulate_key("c")
            await bis(lambda: lauf.app.zaehler == 1)

    async def test_fehler_im_handler_der_app(self) -> None:
        async with Lauf(AbsturzApp()) as lauf:
            lauf.app.query_one("#app", Button).press()
            assert "handler" in (await lauf.dialog())._error_line
            await lauf.weiter()
            assert not lauf.task.done()

    async def test_fehler_in_on_mount(self) -> None:
        async with Lauf(MountApp()) as lauf:
            assert "mount" in (await lauf.dialog())._error_line
            await lauf.weiter()

    async def test_zweiter_fehler_nach_einem_widget_fehler(self) -> None:
        async with Lauf(AbsturzApp()) as lauf:
            for name in ("#eins", "#zwei"):
                lauf.app.query_one(name, Button).press()
                assert "widget" in (await lauf.dialog())._error_line
                await lauf.weiter()

    async def test_beenden_meldet_den_absturz_nach_aussen(self, capfd: pytest.CaptureFixture[str]) -> None:
        async with Lauf(AbsturzApp()) as lauf:
            lauf.app.simulate_key("b")
            (await lauf.dialog()).query_one("#error-quit", Button).press()
            await asyncio.wait_for(lauf.task, 5)
            assert lauf.app.return_code == 1
            ausgabe = capfd.readouterr()
            assert "RuntimeError: aktion" in ausgabe.out + ausgabe.err


# --- Zweiter Screen ----------------------------------------------------------


class ZweiterScreen(Screen[None]):
    def compose(self) -> ComposeResult:
        yield Static("x", id="ziel")
        yield HorizontalSplitter(target_id="ziel")
        yield LogPanel(id="log")


class RouterApp(LogRouter, App[None]):
    pass


async def test_log_und_splitter_auf_geoeffnetem_screen() -> None:
    app = RouterApp()
    async with app.run_test() as pilot:
        await app.push_screen(ZweiterScreen())
        app.post_message(LogMessage("hallo"))
        await pilot.pause()
        assert app.screen.query_one(LogPanel)._lines[0].endswith("hallo")
        assert app.screen.query_one(HorizontalSplitter)._get_target() is app.screen.query_one("#ziel")


# --- Einzelne Widgets --------------------------------------------------------


class EinWidget(App[None]):
    def __init__(self, bauen: Callable[[], Any]) -> None:
        super().__init__()
        self.bauen = bauen

    def compose(self) -> ComposeResult:
        yield self.bauen()


def zeilen(app: App[Any]) -> str:
    return "\n".join("".join(teil.text for teil in strip) for strip in app.screen._compositor.render_strips())


async def test_log_mit_backslash_am_ende() -> None:
    app = EinWidget(LogPanel)
    async with app.run_test() as pilot:
        panel = app.query_one(LogPanel)
        await pilot.pause()
        panel.write_log("Ordner C:\\temp\\", "error")
        panel.write_log("kaputt [/foo]", "error")
        await pilot.pause()
        assert "bold red" not in zeilen(app)
        assert [zeile[9:] for zeile in panel._lines] == ["Ordner C:\\temp\\", "kaputt [/foo]"]


async def test_datumswahl_zeigt_ihre_knoepfe_und_bleibt_im_kalender() -> None:
    app = EinWidget(lambda: DatePicker(year=9999, month=12))
    async with app.run_test() as pilot:
        await pilot.pause()
        kopf = next(zeile for zeile in zeilen(app).splitlines() if "Dezember 9999" in zeile)
        assert "<<" in kopf and ">>" in kopf
        app.query_one("#dp-next-month", Button).press()
        await pilot.pause()
        assert app.query_one(DatePicker)._year == 9999


@pytest.mark.parametrize(
    ("eingabe", "erwartet"),
    [("2024-05-21", (2024, 5, 21)), ("2024-05", (2024, 5, 0)), ("2024-13-05", None), ("2024-00-05", None)],
)
def test_datumswahl_vorbelegung(eingabe: str, erwartet: tuple[int, int, int] | None) -> None:
    screen = DatePickerScreen(initial_date=eingabe)
    heute = (screen._today.year, screen._today.month, 0)
    assert (screen._year, screen._month, screen._selected_day) == (erwartet or heute)


@pytest.mark.parametrize(
    "eingabe", ["http://[abc", "https://exa mple.com", "http://.", "https://x.de:99999", "mailto:a@b.de", "server"]
)
def test_url_dialog_lehnt_ab(eingabe: str) -> None:
    assert UrlInputScreen._validate(eingabe) is None


@pytest.mark.parametrize("eingabe", ["http://[::1]:8080/", "http://server01:8080", "http://localhost", "https://x.de"])
def test_url_dialog_nimmt_an(eingabe: str) -> None:
    assert UrlInputScreen._validate(eingabe) == eingabe


@pytest.mark.parametrize("inhalt", ["[]", "null", '"x"'])
def test_zustimmung_mit_fremdem_inhalt(tmp_path: Path, inhalt: str) -> None:
    datei = tmp_path / "disclaimer.json"
    datei.write_text(inhalt, encoding="utf-8")
    assert DisclaimerStore(datei).accepted_version is None


def test_terminaltitel_ohne_steuerzeichen(monkeypatch: pytest.MonkeyPatch) -> None:
    class Konsole(io.StringIO):
        def isatty(self) -> bool:
            return True

    konsole = Konsole()
    monkeypatch.setattr("sys.__stdout__", konsole)
    terminal_title.set_terminal_title("Söng\x07\x1b[2J")
    assert "Söng[2J" in konsole.getvalue()
    assert konsole.getvalue().count("\x1b") == 1


async def test_eingabedialog_liest_fremdtext_nicht_als_markup() -> None:
    app: App[None] = App()
    async with app.run_test() as pilot:
        await app.push_screen(
            TextInputScreen(title="Titel", prompt="Song [live].mp3", validator=lambda text: f"{text}?")
        )
        app.screen.query_one(Input).value = "abc[/b]"
        await pilot.press("enter")
        await pilot.pause()
        assert "Song [live].mp3" in zeilen(app)
        assert "abc[/b]?" in zeilen(app)


async def test_about_mit_kaputtem_markup_und_langer_zeile() -> None:
    app: App[None] = App()
    async with app.run_test(size=(80, 30)) as pilot:
        await app.push_screen(
            AboutScreen(app_name="x", version="1", author="a", release="2026", description="[/etc/hosts] " + "x" * 90)
        )
        await pilot.pause()
        assert "[/etc/hosts]" in zeilen(app)
        assert app.screen.query_one("#about-dialog").region.width <= 80


class LinkApp(ClickableLinksMixin, App[None]):
    pass


@pytest.mark.parametrize(
    ("text", "ziel"),
    [
        ("(https://x.de/a).", "https://x.de/a"),
        ("https://de.wikipedia.org/wiki/A_(B)", "https://de.wikipedia.org/wiki/A_(B)"),
        ("siehe https://x.de/a?b=c, dann", "https://x.de/a?b=c"),
    ],
)
def test_link_endet_vor_dem_satzzeichen(text: str, ziel: str) -> None:
    app = LinkApp()
    markup = app.linkify_urls(text)
    assert list(app._link_registry.values()) == [ziel]
    assert Text.from_markup(markup).plain == text


def test_lange_klammerfolge_haelt_die_oberflaeche_nicht_auf() -> None:
    app = LinkApp()
    start = time.perf_counter()
    app.linkify_urls("https://x.de/a" + ")" * 300_000)
    assert list(app._link_registry.values()) == ["https://x.de/a"]
    assert time.perf_counter() - start < 5


def test_fehlerbericht_reicht_keine_steuerzeichen_durch() -> None:
    screen = ErrorScreen(ValueError("a\x1b]52;c;eA==\x07"), "Zeile 1\n\tb\x9b2J ü")
    assert screen._error_line == "ValueError: a\\x1b]52;c;eA==\\x07"
    assert screen._report == "Zeile 1\n\tb\\x9b2J ü"


# --- Suchverlauf -------------------------------------------------------------


async def test_suchverlauf_schliesst_nach_der_auswahl() -> None:
    app = EinWidget(lambda: SearchInputWithHistory(entries=["alpha", "beta"]))
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.press("a")
        await pilot.pause()
        verlauf = app.query_one("SearchHistoryDropdown")
        assert verlauf.has_class("-visible")
        verlauf.focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause(0.1)
        assert app.query_one(Input).value == "alpha"
        assert not verlauf.has_class("-visible")


async def test_suchverlauf_mit_doppelten_eintraegen_bleibt_zu() -> None:
    app = EinWidget(lambda: SearchInputWithHistory(entries=[]))
    async with app.run_test() as pilot:
        feld = app.query_one(SearchInputWithHistory)
        feld.set_entries(["a", "b", "a", "c"])
        await pilot.pause()
        verlauf = app.query_one("SearchHistoryDropdown")
        assert verlauf.visible_entries == ["a", "b", "c"]  # type: ignore[attr-defined]
        assert not verlauf.has_class("-visible")


async def test_suchverlauf_im_ansi_theme() -> None:
    app = EinWidget(lambda: SearchInputWithHistory(entries=["alpha"]))
    async with app.run_test() as pilot:
        app.theme = "ansi-dark" if "ansi-dark" in app.available_themes else "textual-ansi"
        await pilot.press("tab")
        await pilot.press("a")
        await pilot.pause()
        assert "alpha" in zeilen(app)


# --- Bild --------------------------------------------------------------------


class Ersatzbild(Static):
    def __init__(self, _bild: object, **kwargs: Any) -> None:
        super().__init__("bild", **kwargs)


async def test_bildwechsel_im_grafikmodus(monkeypatch: pytest.MonkeyPatch) -> None:
    image = pytest.importorskip("PIL.Image")

    puffer = io.BytesIO()
    image.new("RGB", (4, 4)).save(puffer, "PNG")
    monkeypatch.setattr(terminal_image, "erkenne_protokoll", lambda: "sixel")
    monkeypatch.setattr(terminal_image, "_grafik_klasse", lambda _: Ersatzbild)
    app = EinWidget(lambda: TerminalImage(puffer.getvalue()))
    async with app.run_test() as pilot:
        bild = app.query_one(TerminalImage)
        for _ in range(3):
            bild.zeigen(puffer.getvalue())
            await pilot.pause()
            assert bild.protokoll == "sixel"
            assert len(app.query(Ersatzbild)) == 1
        bild.zeigen(None)
        await pilot.pause()
        assert not app.query(Ersatzbild)
        assert "kein Bild" in zeilen(app)


# --- Tastenbelegung ----------------------------------------------------------


def belegung(korrektur: object, **standard: str) -> tuple[dict[str, tuple[str, ...]], list[str]]:
    gelesen, _ = parse_overrides(korrektur)
    ergebnis = resolve_keymap(
        KeymapStyle.CLASSIC, {name: KeyBinding((taste,)) for name, taste in standard.items()}, overrides=gelesen
    )
    return {name: bindung.keys for name, bindung in ergebnis.bindings.items()}, [p.action for p in ergebnis.problems]


class TestTastenbelegung:
    def test_zwei_tasten_tauschen(self) -> None:
        assert belegung({"a": "y", "b": "x"}, a="x", b="y") == ({"a": ("y",), "b": ("x",)}, [])

    @pytest.mark.parametrize("korrektur", [{"a": "y", "b": "z"}, {"b": "z", "a": "y"}])
    def test_reihenfolge_ist_egal(self, korrektur: dict[str, str]) -> None:
        assert belegung(korrektur, a="x", b="y") == ({"a": ("y",), "b": ("z",)}, [])

    def test_quit_behaelt_seine_taste(self) -> None:
        assert belegung({"a": "q"}, a="x", quit="q") == ({"a": ("x",), "quit": ("q",)}, ["a"])
        assert belegung({"a": "q", "quit": "z"}, a="x", quit="q") == ({"a": ("q",), "quit": ("z",)}, [])

    def test_schreibweisen(self) -> None:
        gelesen, _ = parse_overrides({"a": ["F5", "Ctrl+S", "/", "f6,r", "G", "ctrl++", "+", ","]})
        assert gelesen["a"].keys == ("f5", "ctrl+s", "slash", "f6", "r", "G", "ctrl+plus", "plus", "comma")
