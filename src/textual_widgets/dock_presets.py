"""Vorlagen und benannte Layouts fuer eine ``DockArea``, ohne Oberflaeche.

Vorlagen und gespeicherte Layouts behalten ihre Anordnung und merken sich nur
verstellte Groessen. Wer einen Bereich verschiebt oder ausblendet, arbeitet danach
in einem ungespeicherten Layout (``DRAFT``). Es ueberlebt Wechsel und Neustart und
bekommt erst beim Speichern einen Namen.

``DockLayouts`` liest und schreibt ein Dict mit einfachen Werten, etwa die
Einstellungen einer App. Fremde Schluessel darin bleiben unberuehrt:

- ``layout``: aktives Layout, Name einer Vorlage, ``DRAFT`` oder ``own:<Name>``
- ``layouts``: Teilungsbaeume der verstellten Vorlagen und des ungespeicherten
- ``own_layouts``: Teilungsbaeume der gespeicherten Layouts nach Name
- ``layout_draft_of``: Layout, aus dem das ungespeicherte entstand

Die Oberflaeche dazu ist ``DockWorkspace``.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from textual_widgets.dock_layout import DockNode, layout_from_dict, layout_to_dict, pane_ids

DRAFT = "draft"
_OWN = "own:"

Settings = Mapping[str, Any]


class DockLayouts:
    """Kennt die Vorlagen und rechnet auf den Einstellungen.

    Jede ``with_...``-Methode gibt ein neues Dict zurueck, das uebergebene bleibt.
    """

    DRAFT = DRAFT
    """Kennung des ungespeicherten Layouts."""

    MAX_NAME = 40
    """So lang darf der Name eines Layouts sein."""

    def __init__(self, presets: Mapping[str, DockNode], panes: Collection[str] = ()) -> None:
        """Erstellt die Sammlung.

        Args:
            presets: Vorlagen nach Kennung, die erste ist das Standardlayout
            panes: Bereiche, die in keiner Vorlage vorkommen
        """
        if not presets:
            raise ValueError("DockLayouts braucht mindestens eine Vorlage")
        reserved = [name for name in presets if name == DRAFT or name.startswith(_OWN)]
        if reserved:
            raise ValueError(f"Diese Kennungen sind vergeben: {reserved}")
        self.presets = dict(presets)
        self.standard = next(iter(self.presets))
        self.panes = frozenset(panes).union(*(pane_ids(tree) for tree in self.presets.values()))

    # --- Namen ---

    @staticmethod
    def own_id(name: str) -> str:
        """Kennung des gespeicherten Layouts mit diesem Namen."""
        return f"{_OWN}{name}"

    @staticmethod
    def own_name(layout: str) -> str | None:
        """Name eines gespeicherten Layouts, None bei Vorlagen und dem ungespeicherten."""
        return layout.removeprefix(_OWN) if layout.startswith(_OWN) else None

    @classmethod
    def clean_name(cls, text: str) -> str:
        """Name ohne Steuerzeichen und ueberzaehlige Leerzeichen."""
        printable = "".join(char if char.isprintable() else " " for char in text)
        return " ".join(printable.split())[: cls.MAX_NAME].strip()

    # --- Lesen ---

    def own_names(self, settings: Settings) -> list[str]:
        """Namen der gespeicherten Layouts, alphabetisch."""
        return sorted(self._own(settings), key=str.casefold)

    def names(self, settings: Settings) -> list[str]:
        """Alle waehlbaren Layouts: Vorlagen, gespeicherte, das ungespeicherte."""
        draft = [DRAFT] if self._saved(settings, DRAFT) else []
        return [*self.presets, *map(self.own_id, self.own_names(settings)), *draft]

    def active(self, settings: Settings) -> str:
        """Das aktive Layout."""
        name = settings.get("layout")
        return name if isinstance(name, str) and name in self.names(settings) else self.standard

    def draft_of(self, settings: Settings) -> str:
        """Layout, aus dem das ungespeicherte entstand."""
        name = settings.get("layout_draft_of")
        known = isinstance(name, str) and name != DRAFT and name in self.names(settings)
        return str(name) if known else self.standard

    def is_changed(self, settings: Settings, name: str) -> bool:
        """Ob in dieser Vorlage Groessen verstellt sind."""
        return name in self.presets and self._saved(settings, name) is not None

    def load(self, settings: Settings) -> DockNode:
        """Das aktive Layout, samt Aenderungen."""
        name = self.active(settings)
        return self._saved(settings, name) or self.presets[name]

    # --- Aendern ---

    def with_active(self, settings: Settings, name: str) -> dict[str, Any]:
        """Macht ein anderes Layout aktiv."""
        return {**settings, "layout": name}

    def with_change(self, settings: Settings, tree: DockNode) -> dict[str, Any]:
        """Uebernimmt, was der Benutzer in der Flaeche geaendert hat.

        Neue Groessen merkt sich das aktive Layout, eine neue Anordnung wird zum
        ungespeicherten Layout.
        """
        name = self.active(settings)
        if name != DRAFT and not same_arrangement(tree, self.load(settings)):
            settings = {**settings, "layout": DRAFT, "layout_draft_of": name}
            name = DRAFT
        own = self.own_name(name)
        if own is not None:
            return {**settings, "own_layouts": {**self._own(settings), own: layout_to_dict(tree)}}
        return {**settings, "layouts": {**_changed(settings), name: layout_to_dict(tree)}}

    def with_saved(self, settings: Settings, name: str) -> dict[str, Any]:
        """Speichert die aktuelle Anordnung unter diesem Namen und macht sie aktiv.

        Ein vorhandenes Layout gleichen Namens wird ersetzt, auch bei anderer
        Gross- und Kleinschreibung.
        """
        tree = self.load(settings)
        if self.active(settings) == DRAFT:
            settings = _without_draft(settings)
        others = {key: value for key, value in self._own(settings).items() if key.casefold() != name.casefold()}
        return {**settings, "layout": self.own_id(name), "own_layouts": {**others, name: layout_to_dict(tree)}}

    def with_renamed(self, settings: Settings, name: str) -> dict[str, Any]:
        """Gibt dem aktiven gespeicherten Layout einen anderen Namen."""
        active = self.active(settings)
        if self.own_name(active) is None:
            return dict(settings)
        renamed = {(name if self.own_id(key) == active else key): value for key, value in self._own(settings).items()}
        result = {**settings, "layout": self.own_id(name), "own_layouts": renamed}
        if settings.get("layout_draft_of") == active:
            result["layout_draft_of"] = self.own_id(name)
        return result

    def with_deleted(self, settings: Settings) -> dict[str, Any]:
        """Loescht das aktive gespeicherte Layout und wechselt zum Standardlayout."""
        active = self.active(settings)
        if self.own_name(active) is None:
            return dict(settings)
        others = {key: value for key, value in self._own(settings).items() if self.own_id(key) != active}
        return {**settings, "layout": self.standard, "own_layouts": others}

    def with_reset(self, settings: Settings) -> dict[str, Any]:
        """Verwirft das ungespeicherte Layout oder die Groessen der aktiven Vorlage."""
        name = self.active(settings)
        if name == DRAFT:
            return {**_without_draft(settings), "layout": self.draft_of(settings)}
        return {**settings, "layouts": {key: value for key, value in _changed(settings).items() if key != name}}

    # --- Gespeicherte Werte ---

    def _own(self, settings: Settings) -> dict[str, Any]:
        """Gespeicherte Layouts, unlesbare entfallen."""
        own = settings.get("own_layouts")
        if not isinstance(own, dict):
            return {}
        return {
            name: tree
            for name, tree in own.items()
            if isinstance(name, str)
            and name
            and self.clean_name(name) == name
            and layout_from_dict(tree, self.panes) is not None
        }

    def _saved(self, settings: Settings, layout: str) -> DockNode | None:
        own = self.own_name(layout)
        if own is not None:
            return layout_from_dict(self._own(settings).get(own), self.panes)
        tree = layout_from_dict(_changed(settings).get(layout), self.panes)
        if tree is not None and layout in self.presets and not same_arrangement(tree, self.presets[layout]):
            # Die Vorlage sieht inzwischen anders aus, alte Groessen passen nicht mehr
            return None
        return tree


def same_arrangement(one: DockNode, other: DockNode) -> bool:
    """Ob sich zwei Layouts hoechstens in den Groessen unterscheiden."""
    if isinstance(one, str) or isinstance(other, str):
        return one == other
    return (
        one.horizontal == other.horizontal
        and same_arrangement(one.first, other.first)
        and same_arrangement(one.second, other.second)
    )


def _changed(settings: Settings) -> dict[str, Any]:
    saved = settings.get("layouts")
    return saved if isinstance(saved, dict) else {}


def _without_draft(settings: Settings) -> dict[str, Any]:
    result = {**settings, "layouts": {key: value for key, value in _changed(settings).items() if key != DRAFT}}
    result.pop("layout_draft_of", None)
    return result
