"""Clickable-Links-Mixin fuer Textual-Apps.

Standardisiert klickbare Links in jeder Textual-App: rohe URLs in Rich-Text
werden zu Textual-Action-Markup-Schnipseln umgeschrieben, das Textual ohne
CTRL-Klick aufnimmt und beim Maus-Hover automatisch hervorhebt.

Verwendung:

    class MyApp(ClickableLinksMixin, App):
        ...

    # Irgendwo im Code
    self._log.write(self.linkify_urls("Sitemap geschrieben: https://example.com"))
    self._panel.update(self.link_markup("Dokumentation", "https://docs.example.com"))

Beide Methoden produzieren ein Markup-Snippet vom Format
``[@click=app.open_link({id})]label[/]``. Beim Klick (oder Enter waehrend
Hover) ruft Textual ``action_open_link(id)`` auf, das die Mixin bereitstellt:
http(s)-URLs gehen ueber ``webbrowser.open``, vorhandene lokale Dateien ueber das
jeweilige Standard-OS-Kommando. Andere Schemata (``file:``, ``ms-settings:``) und
Netzwerkpfade werden ignoriert, sie kaemen sonst ungeprueft beim Betriebssystem an.

Sonderzeichen in URLs/Pfaden sind unkritisch, weil die Targets in einer
internen Registry liegen und das Markup nur die ID enthaelt.
"""

from __future__ import annotations

import contextlib
import os
import platform
import re
import subprocess
import webbrowser
from pathlib import Path
from typing import Any

# http(s)-URL — vermeidet die Re-Linkifizierung von URLs, die bereits in einem
# ``[link …]``- oder ``[@click=…]``-Markup-Block stecken.
_URL_RE = re.compile(r"(?<!=)(?<!\])(?<!\")(https?://[^\s\[\]<>\"']+)")

# "file:", "ms-settings:" - ein einzelner Buchstabe ist ein Windows-Laufwerk.
_SCHEMA_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+:")


def _ist_lokale_datei(target: str) -> bool:
    """Prueft, ob das Ziel ein vorhandener lokaler Pfad ist.

    Args:
        target:
            Das registrierte Klick-Ziel.

    Returns:
        False bei Netzwerkpfaden, fremden Schemata und fehlenden Dateien.
    """
    if target.startswith(("\\\\", "//", "\\/", "/\\", "-")) or _SCHEMA_RE.match(target):
        return False
    try:
        return Path(target).exists()
    except (OSError, ValueError):
        return False


class ClickableLinksMixin:
    """Mixin: registriert Klick-Ziele und oeffnet sie auf Klick.

    Verbraucht eine kleine integer-Counter-State, registriert URLs/Pfade
    on demand und stellt die Aktion bereit, die Textual beim Klick aufruft.
    """

    _link_registry: dict[int, str]
    _link_counter: int

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._link_registry = {}
        self._link_counter = 0

    def link_markup(self, text: str, target: str) -> str:
        """Erzeugt Textual-Action-Markup fuer einen klickbaren Link.

        Args:
            text:
                Sichtbarer Linktext. Wird als Markup eingesetzt, Fremdtext (URLs,
                Seitentitel) muss der Aufrufer vorher maskieren.
            target:
                URL (``http://`` / ``https://``) oder lokaler Dateipfad.

        Returns:
            Markup-Snippet, das in beliebigen Rich-Text-Kontexten verwendet
            werden kann. Bei leerem ``target`` wird ``text`` unveraendert
            zurueckgegeben.
        """
        if not target:
            return text
        self._link_counter += 1
        link_id = self._link_counter
        self._link_registry[link_id] = target
        return f"[@click=app.open_link({link_id})]{text}[/]"

    def linkify_urls(self, message: str) -> str:
        """Rewrites jede rohe ``http(s)``-URL in ``message`` zu klickbarem Markup.

        URLs, die bereits in einem ``[link …]``- oder ``[@click=…]``-Markup
        stecken, werden in Ruhe gelassen.

        Args:
            message:
                Beliebige Rich-Text-Nachricht.

        Returns:
            Die Nachricht mit allen rohen URLs als klickbarem Markup.
        """
        return _URL_RE.sub(self._url_markup, message)

    def _url_markup(self, match: re.Match[str]) -> str:
        """Markup zu einer gefundenen URL, Satzzeichen am Ende bleiben Text."""
        found = match.group(1)
        end = len(found)
        # "(siehe https://x.de/a)" - die Klammer gehoert nur dazu, wenn sie in der URL aufging.
        # Einmal zaehlen und nur den Index bewegen: der Text kann fremd und sehr lang sein.
        unmatched = found.count(")") - found.count("(")
        while end and (found[end - 1] in ".,;:!?" or (found[end - 1] == ")" and unmatched > 0)):
            end -= 1
            if found[end] == ")":
                unmatched -= 1
        url = found[:end]
        return f"{self.link_markup(url, url)}{found[len(url) :]}"

    def action_open_link(self, link_id: str) -> None:
        """Oeffnet das zur ID registrierte URL/Datei-Ziel im OS-Standard-Programm.

        Args:
            link_id:
                Die in ``link_markup`` vergebene ID — Textual reicht sie als
                String aus dem Markup durch.
        """
        try:
            key = int(link_id)
        except (TypeError, ValueError):
            return
        target = self._link_registry.get(key, "")
        if not target:
            return
        if target.startswith(("http://", "https://")):
            with contextlib.suppress(Exception):
                webbrowser.open(target)
            return
        if not _ist_lokale_datei(target):
            return
        with contextlib.suppress(Exception):
            if platform.system() == "Windows":
                os.startfile(target)  # type: ignore[attr-defined,unused-ignore]
            elif platform.system() == "Darwin":
                subprocess.Popen(
                    ["open", target], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
            else:
                subprocess.Popen(
                    ["xdg-open", target], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
