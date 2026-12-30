"""``DockArea`` mit fertigem Menue fuer Vorlagen und benannte Layouts.

Das Menue wechselt das Layout, speichert, benennt um und loescht, schaltet das
Verschieben mit der Maus ein und bewegt jeden Bereich auch ohne Maus. Die App gibt
die Vorlagen an und sagt, wie ihre Einstellungen geladen und gespeichert werden.
Was darin steht, erklaert ``dock_presets``.

    LAYOUTS = DockLayouts({
        "standard": DockSplit.row("files", "list", ratio=0.3),
        "swapped": DockSplit.row("list", "files", ratio=0.7),
    })

    def compose(self) -> ComposeResult:
        with DockWorkspace(
            layouts=LAYOUTS,
            load=self._store.load,
            save=self._store.save,
            preset_labels={"standard": "Standard", "swapped": "Getauscht"},
            lang="de",
        ):
            yield DockPane(DirectoryTree("."), title="Dateien", id="files")
            yield DockPane(DataTable(), title="Liste", id="list")

    def action_show_layout(self) -> None:
        self.query_one(DockWorkspace).show_layout_menu()

ESC beendet das Anpassen, solange der Fokus in der Flaeche liegt. Liegt er
woanders, ruft die App ``leave_editing()`` auf. Wann das noetig ist, meldet
``DockArea.EditingChanged``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any, ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static

from textual_widgets.context_menu import ContextMenuItem, ContextMenuScreen
from textual_widgets.dock_area import DockArea, DockPane
from textual_widgets.dock_layout import DockSide, pane_ids
from textual_widgets.dock_presets import DockLayouts

_SIDES: tuple[DockSide, ...] = ("left", "right", "top", "bottom")
_CHECK = "✓"

# Texte pro Sprache. Andere Sprachen fallen auf Englisch zurueck.
_TEXT: dict[str, dict[str, str]] = {
    "de": {
        "changed": "{name} (Größen angepasst)",
        "draft": "Nicht gespeichert",
        "own": "Eigene Layouts...",
        "own_active": "Eigene Layouts: {name}...",
        "save": '"{name}" überschreiben',
        "save_as": "Layout speichern unter...",
        "discard": "Änderungen verwerfen",
        "reset": "Auf Vorgabe zurücksetzen",
        "edit": "Bereiche verschieben",
        "panes": "Bereiche...",
        "rename": '"{name}" umbenennen...',
        "delete": '"{name}" löschen...',
        "delete_yes": '"{name}" endgültig löschen',
        "cancel": "Abbrechen (Esc)",
        "save_as_title": "Layout speichern unter",
        "rename_title": "Layout umbenennen",
        "name_placeholder": "Name des Layouts",
        "name_replaces": "Den Namen gibt es schon. Speichern ersetzt das vorhandene Layout.",
        "name_taken": "Den Namen gibt es schon.",
        "btn_save": "Speichern (Enter)",
        "swap": "Tauschen mit...",
        "to_left": "Ganz nach links",
        "to_right": "Ganz nach rechts",
        "to_top": "Ganz nach oben",
        "to_bottom": "Ganz nach unten",
        "grow": "Größer",
        "shrink": "Kleiner",
        "hide": "Ausblenden",
        "hint": "Bereiche an der Titelzeile ziehen, Rechtsklick darauf öffnet das Menü, ESC beendet",
        "used": "Layout: {name}",
        "saved": "Layout gespeichert: {name}",
        "deleted": "Layout gelöscht: {name}",
        "now_draft": 'Layout geändert. Behalten mit "Layout speichern unter..."',
        "now_draft_key": 'Layout geändert. Behalten über {key}, "Layout speichern unter..."',
        "drop_left": "links neben {target}",
        "drop_right": "rechts neben {target}",
        "drop_top": "über {target}",
        "drop_bottom": "unter {target}",
        "drop_swap": "tauschen mit {target}",
        "drop_outer_left": "ganz nach links",
        "drop_outer_right": "ganz nach rechts",
        "drop_outer_top": "ganz nach oben",
        "drop_outer_bottom": "ganz nach unten",
    },
    "en": {
        "changed": "{name} (resized)",
        "draft": "Not saved",
        "own": "My layouts...",
        "own_active": "My layouts: {name}...",
        "save": 'Overwrite "{name}"',
        "save_as": "Save layout as...",
        "discard": "Discard changes",
        "reset": "Reset to default",
        "edit": "Move panes",
        "panes": "Panes...",
        "rename": 'Rename "{name}"...',
        "delete": 'Delete "{name}"...',
        "delete_yes": 'Delete "{name}" for good',
        "cancel": "Cancel (Esc)",
        "save_as_title": "Save layout as",
        "rename_title": "Rename layout",
        "name_placeholder": "Name of the layout",
        "name_replaces": "This name exists already. Saving replaces that layout.",
        "name_taken": "This name exists already.",
        "btn_save": "Save (Enter)",
        "swap": "Swap with...",
        "to_left": "Far left",
        "to_right": "Far right",
        "to_top": "Very top",
        "to_bottom": "Very bottom",
        "grow": "Larger",
        "shrink": "Smaller",
        "hide": "Hide",
        "hint": "Drag panes by their title bar, right-click it for a menu, ESC when done",
        "used": "Layout: {name}",
        "saved": "Layout saved: {name}",
        "deleted": "Layout deleted: {name}",
        "now_draft": 'Layout changed. Keep it with "Save layout as..."',
        "now_draft_key": 'Layout changed. Keep it with {key}, "Save layout as..."',
    },
}


def _texts(lang: str) -> dict[str, str]:
    return _TEXT.get(lang, _TEXT["en"])


class LayoutNameScreen(ModalScreen[str | None]):
    """Fragt nach dem Namen eines Layouts, None bei Abbruch."""

    DEFAULT_CSS = """
    LayoutNameScreen {
        align: center middle;
    }
    LayoutNameScreen > Vertical {
        width: 60;
        max-width: 95%;
        height: auto;
        border: solid $accent;
        background: $surface;
        padding: 1 2;
    }
    LayoutNameScreen #layout-name-title {
        text-style: bold;
        width: 100%;
        content-align: center middle;
        padding-bottom: 1;
    }
    LayoutNameScreen #layout-name-hint {
        height: 2;
        padding: 0 1;
        color: $text-warning;
    }
    LayoutNameScreen Horizontal {
        height: 3;
        align: center middle;
    }
    LayoutNameScreen #layout-name-save {
        margin-right: 2;
    }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "close", show=False),
        Binding("ctrl+s", "save", show=False, priority=True),
    ]

    def __init__(self, title: str, name: str, taken: Iterable[str], *, may_replace: bool, lang: str = "en") -> None:
        """Erstellt den Dialog.

        Args:
            title: Ueberschrift
            name: Vorschlag im Eingabefeld
            taken: Namen der vorhandenen Layouts
            may_replace: Ob ein vergebener Name das andere Layout ersetzen darf
            lang: Sprache der Texte, "de" oder "en"
        """
        super().__init__()
        self._title_text = title
        self._name = name
        self._taken = {other.casefold() for other in taken}
        self._may_replace = may_replace
        self._text = _texts(lang)

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self._title_text, id="layout-name-title", markup=False)
            yield Input(
                self._name,
                placeholder=self._text["name_placeholder"],
                max_length=DockLayouts.MAX_NAME,
                id="layout-name",
            )
            yield Static("", id="layout-name-hint", markup=False)
            with Horizontal():
                yield Button(self._text["btn_save"], id="layout-name-save", variant="primary")
                yield Button(self._text["cancel"], id="layout-name-cancel")

    @property
    def _entered(self) -> str:
        return DockLayouts.clean_name(self.query_one("#layout-name", Input).value)

    def on_mount(self) -> None:
        self._check()

    @on(Input.Changed, "#layout-name")
    def _check(self) -> None:
        """Sagt schon beim Tippen, wenn der Name vergeben ist."""
        taken = self._entered.casefold() in self._taken
        hint = self._text["name_replaces" if self._may_replace else "name_taken"]
        self.query_one("#layout-name-hint", Static).update(hint if taken else "")
        blocked = not self._entered or (taken and not self._may_replace)
        self.query_one("#layout-name-save", Button).disabled = blocked

    @on(Input.Submitted, "#layout-name")
    @on(Button.Pressed, "#layout-name-save")
    def action_save(self) -> None:
        name = self._entered
        if name and (self._may_replace or name.casefold() not in self._taken):
            self.dismiss(name)

    @on(Button.Pressed, "#layout-name-cancel")
    def action_close(self) -> None:
        self.dismiss(None)


class DockWorkspace(DockArea):
    """Flaeche mit frei anordenbaren Bereichen, Vorlagen und benannten Layouts."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "leave_editing", show=False, priority=True)]

    def __init__(
        self,
        *panes: DockPane,
        layouts: DockLayouts,
        load: Callable[[], Mapping[str, Any]],
        save: Callable[[dict[str, Any]], None],
        preset_labels: Mapping[str, str] | None = None,
        lang: str = "en",
        menu_key: str = "",
        **kwargs: Any,
    ) -> None:
        """Erstellt die Flaeche mit dem zuletzt aktiven Layout.

        Args:
            panes: alle Bereiche, auch die anfangs ausgeblendeten
            layouts: Vorlagen
            load: liefert die Einstellungen der App
            save: speichert sie, fremde Schluessel sind unveraendert enthalten
            preset_labels: Namen der Vorlagen im Menue, sonst steht dort ihre Kennung
            lang: Sprache der Texte, "de" oder "en"
            menu_key: Taste, mit der die App das Menue oeffnet, fuer den Hinweis
                nach einem Umbau
        """
        self._text = _texts(lang)
        self._lang = lang
        drop_labels = {key.removeprefix("drop_"): text for key, text in self._text.items() if key.startswith("drop_")}
        super().__init__(*panes, layout=layouts.load(load()), drop_labels=drop_labels, **kwargs)
        self.layouts = layouts
        self._load = load
        self._save = save
        self._preset_labels = dict(preset_labels or {})
        self._menu_key = menu_key

    # --- Layouts ---

    @property
    def hint(self) -> str:
        """Kurze Anleitung zum Verschieben, etwa fuer eine Zeile unter der Flaeche."""
        return self._text["hint"]

    def layout_label(self, layout: str) -> str:
        """Anzeigename eines Layouts."""
        own = self.layouts.own_name(layout)
        if own is not None:
            return own
        return self._text["draft"] if layout == DockLayouts.DRAFT else self._preset_labels.get(layout, layout)

    def apply_settings(self) -> None:
        """Ordnet die Bereiche neu an, nachdem die App die Einstellungen geaendert hat."""
        self.dock_layout = self.layouts.load(self._load())
        self._release_hidden_focus()

    def use_layout(self, layout: str) -> None:
        """Wechselt zu einer Vorlage, einem gespeicherten Layout oder dem ungespeicherten."""
        self._save(self.layouts.with_active(self._load(), layout))
        self.apply_settings()
        self._tell("used", self.layout_label(self.layouts.active(self._load())))

    def save_layout(self, name: str) -> None:
        """Speichert die Anordnung unter diesem Namen, ein leerer Name bewirkt nichts."""
        name = self.layouts.clean_name(name)
        if not name:
            return
        # LayoutChanged kommt erst noch an, wenn die App gerade selbst etwas verschoben hat
        settings = self.layouts.with_change(self._load(), self.dock_layout)
        self._save(self.layouts.with_saved(settings, name))
        self.editing = False
        self._tell("saved", name)

    def leave_editing(self) -> None:
        """Bricht zuerst ein laufendes Ziehen ab, sonst endet das Anpassen."""
        if self.dragging:
            self.cancel_drag()
        else:
            self.editing = False

    def action_leave_editing(self) -> None:
        self.leave_editing()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """ESC gehoert nur waehrend des Anpassens hierher."""
        return self.editing if action == "leave_editing" else super().check_action(action, parameters)

    def _tell(self, key: str, name: str = "") -> None:
        text = self._text[key].replace("{key}", self._menu_key).replace("{name}", name)
        self.notify(text, timeout=4, markup=False)

    def _label(self, key: str, name: str = "") -> str:
        return self._text[key].replace("{name}", name)

    def _release_hidden_focus(self) -> None:
        """Ein ausgeblendeter Bereich darf die Tasten nicht behalten."""
        focused = self.screen.focused
        if focused is not None and any(pane in focused.ancestors for pane in self.hidden_panes):
            self.screen.set_focus(None)

    def _on_dock_area_layout_changed(self, event: DockArea.LayoutChanged) -> None:
        if event.area is not self:
            return
        before = self._load()
        after = self.layouts.with_change(before, event.layout)
        self._save(after)
        if self.layouts.active(after) != self.layouts.active(before):
            self._tell("now_draft_key" if self._menu_key else "now_draft")
        self._release_hidden_focus()

    def _on_dock_area_pane_menu_requested(self, event: DockArea.PaneMenuRequested) -> None:
        if event.area is self:
            self.show_pane_menu(str(event.pane.id), event.at)

    # --- Menues ---

    def _open(self, items: list[ContextMenuItem], at: tuple[int, int], chosen: Callable[[str], None]) -> None:
        self.app.push_screen(
            ContextMenuScreen(items, at=at), callback=lambda action: chosen(action) if action else None
        )

    def _center(self) -> tuple[int, int]:
        size = self.app.size
        return max(0, size.width // 2 - 15), max(0, size.height // 2 - 6)

    def show_layout_menu(self, at: tuple[int, int] | None = None) -> None:
        """Layouts zur Auswahl, dazu alles, womit sich das aktive anpassen laesst.

        Args:
            at: Bildschirmkoordinaten, ohne Angabe in der Mitte
        """
        at = at or self._center()
        settings, layouts = self._load(), self.layouts
        active = layouts.active(settings)
        active_own = layouts.own_name(active)
        is_draft = active == layouts.DRAFT

        items = []
        for name in layouts.presets:
            label = self.layout_label(name)
            if layouts.is_changed(settings, name):
                label = self._label("changed", label)
            items.append(ContextMenuItem(f"use:{name}", label, icon=_mark(name == active)))
        if layouts.own_names(settings):
            label = self._text["own"] if active_own is None else self._label("own_active", active_own)
            items.append(ContextMenuItem("own", label, icon=_mark(active_own is not None)))
        if layouts.DRAFT in layouts.names(settings):
            items.append(ContextMenuItem(f"use:{layouts.DRAFT}", self._text["draft"], icon=_mark(is_draft)))
        items.append(ContextMenuItem.separator())
        base = layouts.own_name(layouts.draft_of(settings)) if is_draft else None
        if base is not None:
            items.append(ContextMenuItem("save", self._label("save", base), icon=" "))
        items.append(ContextMenuItem("save_as", self._text["save_as"], icon=" "))
        if is_draft:
            items.append(ContextMenuItem("reset", self._text["discard"], icon=" "))
        elif active_own is None:
            changed = layouts.is_changed(settings, active)
            items.append(ContextMenuItem("reset", self._text["reset"], icon=" ", enabled=changed))
        items += [
            ContextMenuItem.separator(),
            ContextMenuItem("edit", self._text["edit"], icon=_mark(self.editing)),
            ContextMenuItem("panes", self._text["panes"], icon=" "),
        ]

        def chosen(action: str) -> None:
            if action == "edit":
                self.editing = not self.editing
            elif action == "panes":
                self.show_panes_menu(at)
            elif action == "own":
                self._show_own_menu(at)
            elif action == "save" and base is not None:
                self.save_layout(base)
            elif action == "save_as":
                self._ask_name("save_as_title", "", self.save_layout, may_replace=True)
            elif action == "reset":
                self._save(self.layouts.with_reset(self._load()))
                self.apply_settings()
            else:
                self.use_layout(action.removeprefix("use:"))

        self._open(items, at, chosen)

    def _show_own_menu(self, at: tuple[int, int]) -> None:
        """Untermenue mit den gespeicherten Layouts."""
        settings = self._load()
        active = self.layouts.own_name(self.layouts.active(settings))
        items = [
            ContextMenuItem(f"use:{self.layouts.own_id(name)}", name, icon=_mark(name == active))
            for name in self.layouts.own_names(settings)
        ]
        if active is not None:
            items += [
                ContextMenuItem.separator(),
                ContextMenuItem("rename", self._label("rename", active), icon=" "),
                ContextMenuItem("delete", self._label("delete", active), icon=" "),
            ]

        def chosen(action: str) -> None:
            if action == "rename" and active is not None:
                self._ask_name("rename_title", active, self._rename, may_replace=False)
            elif action == "delete" and active is not None:
                self._delete(active, at)
            else:
                self.use_layout(action.removeprefix("use:"))

        self._open(items, at, chosen)

    def _ask_name(self, title: str, name: str, named: Callable[[str], None], *, may_replace: bool) -> None:
        taken = [other for other in self.layouts.own_names(self._load()) if other != name]
        self.app.push_screen(
            LayoutNameScreen(self._text[title], name, taken, may_replace=may_replace, lang=self._lang),
            callback=lambda entered: named(entered) if entered else None,
        )

    def _rename(self, name: str) -> None:
        self._save(self.layouts.with_renamed(self._load(), name))

    def _delete(self, name: str, at: tuple[int, int]) -> None:
        """Fragt nach, denn Loeschen laesst sich nicht zuruecknehmen."""

        def chosen(action: str) -> None:
            if action == "yes":
                self._save(self.layouts.with_deleted(self._load()))
                self.apply_settings()
                self._tell("deleted", name)

        items = [
            ContextMenuItem("no", self._text["cancel"]),
            ContextMenuItem("yes", self._label("delete_yes", name)),
        ]
        self._open(items, at, chosen)

    def show_panes_menu(self, at: tuple[int, int] | None = None) -> None:
        """Alle Bereiche, die sichtbaren mit Haken."""
        at = at or self._center()
        shown = pane_ids(self.dock_layout)
        items = [ContextMenuItem(name, pane.title, icon=_mark(name in shown)) for name, pane in self.panes.items()]
        self._open(items, at, lambda name: self.show_pane_menu(name, at))

    def show_pane_menu(self, pane: str, at: tuple[int, int] | None = None) -> None:
        """Verschieben, Groesse und Ausblenden ohne Ziehen. Ein ausgeblendeter Bereich erscheint wieder."""
        at = at or self._center()
        shown = pane_ids(self.dock_layout)
        if pane not in shown:
            self.show_pane(pane)
            return
        several = len(shown) > 1
        items = [
            ContextMenuItem("swap", self._text["swap"], enabled=several),
            *(ContextMenuItem(f"to:{side}", self._text[f"to_{side}"], enabled=several) for side in _SIDES),
            ContextMenuItem.separator(),
            ContextMenuItem("grow", self._text["grow"], enabled=several),
            ContextMenuItem("shrink", self._text["shrink"], enabled=several),
            ContextMenuItem.separator(),
            ContextMenuItem("hide", self._text["hide"], enabled=several),
        ]

        def chosen(action: str) -> None:
            if action == "swap":
                self._show_swap_menu(pane, at)
            elif action == "hide":
                self.hide_pane(pane)
            elif action in ("grow", "shrink"):
                self.grow_pane(pane, 2 if action == "grow" else -2)
                # Das Menue bleibt offen, ein Schritt reicht selten
                self.show_pane_menu(pane, at)
            for side in _SIDES:
                if action == f"to:{side}":
                    self.move_pane(pane, side)

        self._open(items, at, chosen)

    def _show_swap_menu(self, pane: str, at: tuple[int, int]) -> None:
        others = [name for name in pane_ids(self.dock_layout) if name != pane]
        items = [ContextMenuItem(name, self.panes[name].title) for name in others]
        self._open(items, at, lambda other: self.swap_panes(pane, other))


def _mark(active: bool) -> str:
    return _CHECK if active else " "
