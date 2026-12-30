"""Nur Webadressen und vorhandene lokale Dateien duerfen das System erreichen."""

from __future__ import annotations

import platform
from pathlib import Path

import pytest

from textual_widgets import clickable_links
from textual_widgets.clickable_links import ClickableLinksMixin


@pytest.fixture
def geoeffnet(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    ziele: list[str] = []
    monkeypatch.setattr(clickable_links.webbrowser, "open", ziele.append)
    if platform.system() == "Windows":
        monkeypatch.setattr(clickable_links.os, "startfile", ziele.append)
    else:
        monkeypatch.setattr(clickable_links.subprocess, "Popen", lambda befehl, **_: ziele.append(befehl[-1]))
    return ziele


def _klick(ziel: str) -> None:
    app = ClickableLinksMixin()
    app.link_markup("Text", ziel)
    app.action_open_link("1")


def test_webadresse_und_vorhandene_datei(geoeffnet: list[str], tmp_path: Path) -> None:
    bericht = tmp_path / "bericht.json"
    bericht.write_text("{}")
    _klick("https://example.com/")
    _klick(str(bericht))
    assert geoeffnet == ["https://example.com/", str(bericht)]


@pytest.mark.parametrize(
    "ziel",
    ["file:///C:/Windows/win.ini", "file:///etc/hosts", "ms-settings:about", "\\\\localhost\\c$", "//localhost/c$"],
)
def test_fremde_schemata_und_netzwerkpfade(geoeffnet: list[str], ziel: str) -> None:
    _klick(ziel)
    assert geoeffnet == []


def test_fehlende_datei(geoeffnet: list[str], tmp_path: Path) -> None:
    _klick(str(tmp_path / "fehlt.json"))
    assert geoeffnet == []
