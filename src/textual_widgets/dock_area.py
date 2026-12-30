"""Bereiche, die der Benutzer wie in Visual Studio frei anordnen kann.

``DockArea`` ordnet ihre ``DockPane`` nach einem Teilungsbaum an (siehe
``dock_layout``). Umgehaengt wird dabei nie etwas: alle Bereiche bleiben Kinder
derselben Flaeche, nur ihr Platz aendert sich. Cursor, Scrollposition und
Eingaben ueberleben deshalb jeden Umbau.

- Trennlinien lassen sich immer ziehen, ein Griff in ihrer Mitte zeigt das an.
- Im Bearbeitungsmodus (``editing``) bekommt jeder Bereich eine Titelzeile mit
  Griff. Zieht man daran, haengt sein Bild an der Maus und sagt, was beim
  Loslassen passiert: am Rand eines anderen Bereichs landet er daneben, in dessen
  Mitte tauschen beide, am Rand des Ganzen bekommt er die volle Laenge. Die neue
  Stelle ist schraffiert, die alte verblasst. ESC bricht ab.
- Alles geht auch ohne Maus ueber Methoden, etwa aus einem Kontextmenue. Ein
  Rechtsklick auf die Titelzeile meldet sich als ``PaneMenuRequested``.

Bereiche und Inhalt lassen sich auch per ``with DockArea(layout=...):`` und
``with DockPane(...):`` angeben.

Gespeichert wird nichts, das macht der Konsument bei ``LayoutChanged``.

    def compose(self) -> ComposeResult:
        yield DockArea(
            DockPane(DirectoryTree("."), title="Dateien", id="files", min_width=20),
            DockPane(DataTable(), title="Liste", id="list"),
            layout=DockSplit.row("files", "list", ratio=0.3),
        )

    def on_dock_area_layout_changed(self, event: DockArea.LayoutChanged) -> None:
        self._settings["layout"] = layout_to_dict(event.layout)
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, ClassVar

from rich.segment import Segment
from textual import events
from textual.app import ComposeResult, RenderResult
from textual.binding import Binding, BindingType
from textual.content import Content
from textual.geometry import Offset, Region, Size, Spacing
from textual.layout import Layout, WidgetPlacement
from textual.message import Message
from textual.strip import Strip
from textual.timer import Timer
from textual.widget import Widget

from textual_widgets.dock_layout import (
    DIVIDER,
    OUTER_SHARE,
    DockDivider,
    DockNode,
    DockSide,
    DockSplit,
    arrange_tree,
    insert_pane,
    pane_ids,
    path_to,
    remove_pane,
    resize_split,
    swap_panes,
)

_GRIP = "⠿"
_RESIZE_STEP = 2

# Anteil eines Bereichs, der als Rand gilt. In der Mitte wird getauscht.
_EDGE = 0.3

# In flacheren Bereichen waeren oben und unten nicht zu treffen
_MIN_ROWS_FOR_TOP_BOTTOM = 7

# So viele Spalten am Rand des Ganzen zaehlen als aeusserer Rand
_OUTER_COLUMNS = 2

# Bild des gezogenen Bereichs an der Maus
_GHOST_WIDTH = (32, 46)
_GHOST_HEIGHT = (4, 9)
_GHOST_GRIP = 3

# Abstand zwischen zwei Bildern beim Ziehen. Die Maus meldet jede Zelle einzeln,
# das kaeme mit dem Zeichnen nicht mit.
_DRAG_INTERVAL = 1 / 30

DROP_LABELS: dict[str, str] = {
    "left": "left of {target}",
    "right": "right of {target}",
    "top": "above {target}",
    "bottom": "below {target}",
    "swap": "swap with {target}",
    "outer_left": "far left",
    "outer_right": "far right",
    "outer_top": "very top",
    "outer_bottom": "very bottom",
}
"""Beschriftungen beim Ziehen, ueber ``drop_labels`` zu uebersetzen."""

_Drop = tuple[str | None, DockSide | None]

# Griff in der Mitte jeder Trennlinie, wie bei VerticalSplitter und HorizontalSplitter
_HANDLE_SIZE = 4
_HANDLES = {"│": "┊", "─": "┄"}

# Linienzeichen nach angrenzenden Linien: 1 oben, 2 rechts, 4 unten, 8 links
_LINES = {3: "└", 6: "┌", 7: "├", 9: "┘", 11: "┴", 12: "┐", 13: "┤", 14: "┬", 15: "┼"}


class _DockLayout(Layout):
    """Setzt die Bereiche dorthin, wo der Baum sie vorsieht."""

    name = "dock"

    def __init__(self, area: DockArea) -> None:
        self._area = area

    def arrange(self, parent: Widget, children: list[Widget], size: Size, greedy: bool = True) -> list[WidgetPlacement]:
        regions = self._area._compute(size)
        placements = []
        for child in children:
            if isinstance(child, _DropPreview | _Ghost):
                region, order = child.target, 1 + isinstance(child, _Ghost)
            else:
                region, order = regions.get(child.id or "", Region()), 0
            if region:
                placements.append(WidgetPlacement(region, Offset(), Spacing(), child, order=order, overlay=order > 0))
        return placements


class _DropPreview(Widget):
    """Schraffiert waehrend des Ziehens die Stelle, an der der Bereich landet."""

    DEFAULT_CSS = """
    _DropPreview {
        display: none;
        layer: dock-preview;
        background: $accent 20%;
        hatch: right $accent 60%;
    }
    """

    target: Region = Region()

    def render(self) -> RenderResult:
        return ""


class _Ghost(Widget):
    """Bild des gezogenen Bereichs, haengt mit seiner Titelzeile an der Maus."""

    DEFAULT_CSS = """
    _Ghost {
        display: none;
        layer: dock-preview;
        background: $surface;
        border: heavy $accent;
        border-title-color: $text;
        border-title-background: $accent;
        border-title-style: bold;
    }
    """

    target: Region = Region()

    def __init__(self) -> None:
        super().__init__()
        self._picture: list[Strip] = []

    def take(self, pane: DockPane) -> None:
        """Merkt sich, wie der Inhalt des Bereichs gerade aussieht."""
        region = pane.region
        lines = pane.screen._compositor.render_strips()[region.y + 1 : region.bottom]
        self._picture = [line.crop(region.x, region.right) for line in lines]

    def render_line(self, y: int) -> Strip:
        width, style = self.content_size.width, self.rich_style
        if y >= len(self._picture):
            return Strip.blank(width, style)
        return self._picture[y].crop(0, width).adjust_cell_length(width, style)


class DockTitle(Widget):
    """Titelzeile eines Bereichs, an ihr wird er gezogen."""

    ALLOW_SELECT = False

    DEFAULT_CSS = """
    DockTitle {
        display: none;
        height: 1;
        background: $panel;
        color: $text-muted;
        padding: 0 1;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    DockTitle:hover {
        background: $accent;
        color: $text;
    }
    """

    def __init__(self, title: str) -> None:
        super().__init__()
        self.title = title

    def render(self) -> RenderResult:
        return Content(f"{_GRIP} {self.title}")


class DockPane(Widget):
    """Ein Bereich in einer ``DockArea``, er braucht eine ``id``."""

    DEFAULT_CSS = """
    DockPane {
        layout: vertical;
        width: 1fr;
        height: 1fr;
    }
    DockPane.-dragging {
        opacity: 35%;
    }
    """

    def __init__(
        self,
        *children: Widget,
        title: str,
        id: str,
        min_width: int = 10,
        min_height: int = 3,
        preferred_width: int | None = None,
        preferred_height: int | None = None,
        **kwargs: Any,
    ) -> None:
        """Erstellt den Bereich.

        Args:
            children: Inhalt
            title: Name in der Titelzeile
            id: Name im Teilungsbaum
            min_width: kleinste Breite in Zellen
            min_height: kleinste Hoehe in Zellen, ohne Titelzeile
            preferred_width: feste Breite, wenn er links oder rechts abgelegt wird
            preferred_height: feste Hoehe, wenn er oben oder unten abgelegt wird
        """
        super().__init__(id=id, **kwargs)
        self.title = title
        self.min_width = max(1, min_width)
        self.min_height = max(1, min_height)
        self.preferred_width = preferred_width
        self.preferred_height = preferred_height
        self._title_bar = DockTitle(title)
        self._content = list(children)

    def compose_add_child(self, widget: Widget) -> None:
        """Nimmt den Inhalt aus ``with DockPane(...):`` entgegen."""
        self._content.append(widget)

    def compose(self) -> ComposeResult:
        yield self._title_bar
        yield from self._content

    def preferred_size(self, side: DockSide) -> int | None:
        """Feste Groesse, wenn er an dieser Seite abgelegt wird."""
        return self.preferred_width if side in ("left", "right") else self.preferred_height


class DockArea(Widget):
    """Flaeche mit frei anordenbaren Bereichen."""

    class LayoutChanged(Message):
        """Der Benutzer hat etwas umgeordnet oder in der Groesse veraendert."""

        def __init__(self, area: DockArea, layout: DockNode, resized: bool) -> None:
            super().__init__()
            self.area = area
            self.layout = layout
            self.resized = resized
            """True, wenn sich nur eine Groesse geaendert hat."""

        @property
        def control(self) -> DockArea:
            return self.area

    class EditingChanged(Message):
        """Das Anpassen mit den Titelzeilen hat begonnen oder ist zu Ende."""

        def __init__(self, area: DockArea, editing: bool) -> None:
            super().__init__()
            self.area = area
            self.editing = editing

        @property
        def control(self) -> DockArea:
            return self.area

    class PaneMenuRequested(Message):
        """Rechtsklick auf die Titelzeile eines Bereichs."""

        def __init__(self, area: DockArea, pane: DockPane, at: tuple[int, int]) -> None:
            super().__init__()
            self.area = area
            self.pane = pane
            self.at = at
            """Bildschirmkoordinaten, passend fuer `ContextMenuScreen`."""

        @property
        def control(self) -> DockArea:
            return self.area

    ALLOW_SELECT = False

    COMPONENT_CLASSES: ClassVar[set[str]] = {"dock-area--divider", "dock-area--divider-active", "dock-area--handle"}

    DEFAULT_CSS = """
    DockArea {
        width: 1fr;
        height: 1fr;
        layers: default dock-preview;
        overflow: hidden;
    }
    DockArea > .dock-area--divider {
        color: $foreground 30%;
    }
    DockArea > .dock-area--handle {
        color: $foreground;
        text-style: bold;
    }
    DockArea > .dock-area--divider-active {
        color: $accent;
        text-style: bold;
    }
    DockArea.-editing DockTitle {
        display: block;
    }
    """

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel_drag", show=False, priority=True)]

    def __init__(
        self, *panes: DockPane, layout: DockNode, drop_labels: Mapping[str, str] | None = None, **kwargs: Any
    ) -> None:
        """Erstellt die Flaeche.

        Args:
            panes: alle Bereiche, auch die anfangs ausgeblendeten
            layout: Anordnung. Ein Bereich, der darin fehlt, ist ausgeblendet.
            drop_labels: uebersetzte Texte zu `DROP_LABELS`
        """
        super().__init__(**kwargs)
        self._panes = {str(pane.id): pane for pane in panes}
        self._preview = _DropPreview()
        self._ghost = _Ghost()
        self._drop_labels = {**DROP_LABELS, **(drop_labels or {})}
        self._dock_layout = _DockLayout(self)
        self._tree_node: DockNode = layout
        self._editing = False
        self._dividers: list[DockDivider] = []
        self._cells: dict[int, dict[int, tuple[str, int]]] = {}
        self._active_divider: tuple[int, ...] | None = None
        self._resizing: DockDivider | None = None
        self._resized = False
        self._dragged: DockPane | None = None
        self._drop: _Drop | None = None
        self._mouse: Offset | None = None
        self._drag_timer: Timer | None = None
        if panes:
            self._check(layout)

    def compose_add_child(self, widget: Widget) -> None:
        """Nimmt die Bereiche aus ``with DockArea(...):`` entgegen."""
        if not isinstance(widget, DockPane):
            raise TypeError(f"DockArea nimmt nur DockPane auf, nicht {type(widget).__name__}")
        self._panes[str(widget.id)] = widget

    def compose(self) -> ComposeResult:
        self._check(self._tree_node)
        self._update_visibility()
        yield from self._panes.values()
        yield self._preview
        yield self._ghost

    # --- Anordnung ---

    @property
    def layout(self) -> Layout:
        """Das eigene Layout, unabhaengig vom Stylesheet."""
        return self._dock_layout

    @property
    def dock_layout(self) -> DockNode:
        """Die Anordnung. Eine neue zu setzen loest kein ``LayoutChanged`` aus."""
        return self._tree_node

    @dock_layout.setter
    def dock_layout(self, node: DockNode) -> None:
        self._check(node)
        self._end_drag()
        self._tree_node = node
        self._update_visibility()
        self._rearrange()

    @property
    def panes(self) -> dict[str, DockPane]:
        """Alle Bereiche nach ID, auch die ausgeblendeten."""
        return dict(self._panes)

    @property
    def hidden_panes(self) -> list[DockPane]:
        """Bereiche, die gerade nicht zu sehen sind."""
        shown = pane_ids(self._tree_node)
        return [pane for name, pane in self._panes.items() if name not in shown]

    @property
    def editing(self) -> bool:
        """Ob die Titelzeilen mit den Griffen zu sehen sind."""
        return self._editing

    @editing.setter
    def editing(self, value: bool) -> None:
        self._end_drag()
        if value == self._editing:
            return
        self._editing = value
        self.set_class(value, "-editing")
        self._rearrange()
        self.post_message(self.EditingChanged(self, value))

    @property
    def dragging(self) -> bool:
        """Ob gerade ein Bereich an der Maus haengt."""
        return self._dragged is not None

    def cancel_drag(self) -> None:
        """Bricht das Verschieben ab, der Bereich bleibt, wo er war.

        ESC macht dasselbe, solange der Fokus in der Flaeche liegt. Liegt er
        woanders, etwa in einem Suchfeld darueber, ruft die App das hier auf.
        """
        self._end_drag()

    def move_pane(self, pane: str, side: DockSide, target: str | None = None) -> None:
        """Verschiebt einen Bereich an eine Seite von ``target`` oder an den Rand des Ganzen."""
        if pane == target or pane not in self._panes:
            return
        rest = remove_pane(self._tree_node, pane)
        if target is not None and (rest is None or target not in pane_ids(rest)):
            return
        self._change(insert_pane(rest, pane, side, target, self._panes[pane].preferred_size(side)))

    def swap_panes(self, one: str, other: str) -> None:
        """Vertauscht zwei sichtbare Bereiche."""
        shown = pane_ids(self._tree_node)
        if one in shown and other in shown:
            self._change(swap_panes(self._tree_node, one, other))

    def hide_pane(self, pane: str) -> bool:
        """Blendet einen Bereich aus. False beim letzten, der bleibt stehen."""
        rest = remove_pane(self._tree_node, pane)
        if rest is None:
            return False
        self._change(rest)
        return True

    def show_pane(self, pane: str, side: DockSide = "bottom") -> None:
        """Blendet einen Bereich am Rand des Ganzen wieder ein."""
        if pane not in pane_ids(self._tree_node):
            self.move_pane(pane, side)

    def grow_pane(self, pane: str, step: int = _RESIZE_STEP) -> None:
        """Macht einen Bereich an seiner naechsten Trennlinie groesser, mit negativem Wert kleiner."""
        path = path_to(self._tree_node, pane)
        if not path:
            return
        for divider in self._dividers:
            if divider.path == path[:-1]:
                before = self._tree_node
                self._resize(divider, self._first_length(divider) + (-step if path[-1] else step))
                if self._tree_node != before:
                    self.post_message(self.LayoutChanged(self, self._tree_node, True))
                return

    def _check(self, node: DockNode) -> None:
        names = pane_ids(node)
        unknown = [name for name in names if name not in self._panes]
        if unknown or len(names) != len(set(names)):
            raise ValueError(f"Layout nennt unbekannte oder doppelte Bereiche: {names}")

    def _change(self, node: DockNode) -> None:
        if node == self._tree_node:
            return
        self.dock_layout = node
        self.post_message(self.LayoutChanged(self, node, False))

    def _rearrange(self) -> None:
        """Laesst die Bereiche neu anordnen.

        Textual verwirft bei ``refresh(layout=True)`` die gemerkte Anordnung der
        Eltern, nicht die eigene. Deshalb fragt ein Kind danach.
        """
        self._preview.refresh(layout=True)
        self.refresh()

    def _update_visibility(self) -> None:
        shown = pane_ids(self._tree_node)
        for name, pane in self._panes.items():
            pane.display = name in shown

    def _min_size(self, name: str) -> tuple[int, int]:
        pane = self._panes[name]
        return pane.min_width, pane.min_height + self._title_rows

    @property
    def _title_rows(self) -> int:
        return int(self._editing)

    def _compute(self, size: Size) -> dict[str, Region]:
        """Flaechen aller Bereiche, merkt sich nebenbei die Trennlinien zum Zeichnen."""
        regions, self._dividers = arrange_tree(self._tree_node, size.region, self._min_size, self._title_rows)
        cells = self._draw_dividers()
        if cells != self._cells:
            self._cells = cells
            # Gezeichnet wurde womoeglich schon mit den alten Linien
            self.call_later(self.refresh)
        return regions

    # --- Trennlinien ---

    def _draw_dividers(self) -> dict[int, dict[int, tuple[str, int]]]:
        """Zeichen je Zelle der Trennlinien, mit Ecken und Kreuzungen, dazu ihre Nummer."""
        owner = {
            (x, y): (number, divider.horizontal)
            for number, divider in enumerate(self._dividers)
            for y in range(divider.region.y, divider.region.bottom)
            for x in range(divider.region.x, divider.region.right)
        }
        cells: dict[int, dict[int, tuple[str, int]]] = {}
        for (x, y), (number, upright) in owner.items():
            links = 5 if upright else 10
            for bit, neighbour, needs_upright in (
                (1, (x, y - 1), True),
                (2, (x + 1, y), False),
                (4, (x, y + 1), True),
                (8, (x - 1, y), False),
            ):
                if neighbour in owner and owner[neighbour][1] is needs_upright:
                    links |= bit
            char = _LINES.get(links, "│" if upright else "─")
            if self._is_handle(self._dividers[number], x, y):
                char = _HANDLES.get(char, char)
            cells.setdefault(y, {})[x] = (char, number)
        return cells

    @staticmethod
    def _is_handle(divider: DockDivider, x: int, y: int) -> bool:
        """Ob die Zelle zum Griff in der Mitte der Linie gehoert."""
        region = divider.region
        length, at = (region.height, y - region.y) if divider.horizontal else (region.width, x - region.x)
        start = max(0, length - _HANDLE_SIZE) // 2
        return start <= at < start + _HANDLE_SIZE

    def render_line(self, y: int) -> Strip:
        """Zeichnet die Trennlinien in die Luecken zwischen den Bereichen."""
        base = self.rich_style
        row = self._cells.get(y)
        if not row:
            return Strip.blank(self.size.width, base)
        normal = self.get_component_rich_style("dock-area--divider")
        active = self.get_component_rich_style("dock-area--divider-active")
        handle = self.get_component_rich_style("dock-area--handle")
        segments = []
        for x in range(self.size.width):
            char, number = row.get(x, (" ", -1))
            is_active = number >= 0 and self._dividers[number].path == self._active_divider
            line = handle if char in _HANDLES.values() else normal
            segments.append(Segment(char, base if number < 0 else active if is_active else line))
        return Strip(segments, self.size.width).simplify()

    def _divider_at(self, position: Offset) -> DockDivider | None:
        cell = self._cells.get(position.y, {}).get(position.x)
        return None if cell is None else self._dividers[cell[1]]

    @staticmethod
    def _first_length(divider: DockDivider) -> int:
        if divider.horizontal:
            return divider.region.x - divider.area.x
        return divider.region.y - divider.area.y

    def _resize(self, divider: DockDivider, length: int) -> None:
        total = (divider.area.width if divider.horizontal else divider.area.height) - DIVIDER
        self._tree_node = resize_split(self._tree_node, divider.path, length, total, self._min_size, self._title_rows)
        self._rearrange()

    def _set_active_divider(self, path: tuple[int, ...] | None) -> None:
        if path != self._active_divider:
            self._active_divider = path
            self.refresh()

    # --- Maus ---

    def on_mouse_down(self, event: events.MouseDown) -> None:
        """Beginnt an einer Trennlinie die Groesse zu aendern, an einem Titel zu verschieben."""
        if event.button != 1:
            return
        position = event.screen_offset - self.content_region.offset
        divider, titled = self._divider_at(position), self._titled_pane_at(event)
        if divider is not None:
            self._resizing, self._resized = divider, False
            self._set_active_divider(divider.path)
        elif titled is not None:
            self._dragged = titled
        else:
            return
        self.capture_mouse()
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        position = event.screen_offset - self.content_region.offset
        if self._resizing is not None:
            origin = self._resizing.area
            before = self._tree_node
            self._resize(self._resizing, position.x - origin.x if self._resizing.horizontal else position.y - origin.y)
            self._resized = self._resized or self._tree_node != before
        elif self._dragged is not None:
            self._mouse = position
            if self._drag_timer is None:
                self._start_moving(self._dragged)
        else:
            divider = self._divider_at(position)
            self._set_active_divider(None if divider is None else divider.path)

    def on_mouse_up(self, event: events.MouseUp) -> None:
        """Legt ab oder uebernimmt die neue Groesse."""
        if self._resizing is None and self._dragged is None:
            return
        event.stop()
        if self._drag_timer is not None:
            # Es gilt die Stelle des Loslassens, nicht das zuletzt gezeichnete Bild
            self._drop, _ = self._find_drop(event.screen_offset - self.content_region.offset)
        dragged, drop, resized = self._dragged, self._drop, self._resizing is not None and self._resized
        self._end_drag()
        if resized:
            self.post_message(self.LayoutChanged(self, self._tree_node, True))
        elif dragged is not None and drop is not None:
            target, side = drop
            if side is not None:
                self.move_pane(str(dragged.id), side, target)
            elif target is not None:
                self.swap_panes(str(dragged.id), target)

    def _titled_pane_at(self, event: events.MouseEvent) -> DockPane | None:
        """Bereich, auf dessen Titelzeile die Maus steht."""
        if not self._editing:
            return None
        for name in pane_ids(self._tree_node):
            if self._panes[name]._title_bar.region.contains_point(event.screen_offset):
                return self._panes[name]
        return None

    def on_leave(self, event: events.Leave) -> None:
        if self._resizing is None:
            self._set_active_divider(None)

    def on_click(self, event: events.Click) -> None:
        """Rechtsklick auf eine Titelzeile."""
        titled = self._titled_pane_at(event) if event.button == 3 else None
        if titled is not None:
            event.stop()
            self.post_message(self.PaneMenuRequested(self, titled, (event.screen_x, event.screen_y)))

    def on_mouse_release(self, event: events.MouseRelease) -> None:
        """Die Maus wurde anderweitig vergeben, etwa von einem neuen Dialog."""
        self._end_drag()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """ESC gehoert nur waehrend des Ziehens hierher."""
        return self._dragged is not None if action == "cancel_drag" else True

    def action_cancel_drag(self) -> None:
        """ESC waehrend des Ziehens."""
        self.cancel_drag()

    def _end_drag(self) -> None:
        if self._resizing is None and self._dragged is None:
            return
        if self._dragged is not None:
            self._dragged.remove_class("-dragging")
        if self._drag_timer is not None:
            self._drag_timer.stop()
        self._drag_timer = self._mouse = None
        self._resizing = self._dragged = self._drop = None
        self._set_active_divider(None)
        self._set_overlays(Region(), Region())
        self.release_mouse()

    def _set_overlays(self, preview: Region, ghost: Region) -> None:
        if (preview, ghost) == (self._preview.target, self._ghost.target):
            return
        for widget, region in ((self._preview, preview), (self._ghost, ghost)):
            widget.target = region
            widget.display = bool(region)
        self._rearrange()

    # --- Ablegen ---

    def _start_moving(self, pane: DockPane) -> None:
        """Ab der ersten Bewegung haengt das Bild an der Maus. Ein Klick allein bewegt nichts."""
        self._ghost.take(pane)
        pane.add_class("-dragging")
        self._drag_timer = self.set_interval(_DRAG_INTERVAL, self._follow_mouse)
        self._follow_mouse()

    def _follow_mouse(self) -> None:
        """Zeichnet den Stand der Maus, Zwischenschritte entfallen."""
        if self._mouse is None or self._dragged is None:
            return
        position, self._mouse = self._mouse, None
        self._drop, preview = self._find_drop(position)
        label = Content(self._describe_drop(self._dragged))
        self._ghost.border_title = label
        self._set_overlays(preview, self._ghost_region(self._dragged, position, label.cell_length))

    def _ghost_region(self, pane: DockPane, position: Offset, label: int) -> Region:
        room = self.content_size
        # Beschriftung mit Ecken und Abstaenden
        width = min(max(min(pane.size.width, _GHOST_WIDTH[1]), _GHOST_WIDTH[0], label + 6), room.width)
        height = min(max(pane.size.height, _GHOST_HEIGHT[0]), _GHOST_HEIGHT[1], room.height)
        # Die Titelzeile bleibt unter der Maus und im Bild, unten darf es herausragen
        x = min(max(0, position.x - _GHOST_GRIP), room.width - width)
        y = min(max(0, position.y), room.height - 1)
        return Region(x, y, width, height)

    def _describe_drop(self, pane: DockPane) -> str:
        """Titel des Bereichs und was beim Loslassen mit ihm passiert."""
        if self._drop is None:
            return pane.title
        target, side = self._drop
        key = "swap" if side is None else side if target is not None else f"outer_{side}"
        label = self._drop_labels[key].replace("{target}", self._panes[target].title if target else "")
        return f"{pane.title}: {label}"

    def _find_drop(self, position: Offset) -> tuple[_Drop | None, Region]:
        """Ziel und Seite unter der Maus, dazu die Flaeche fuer die Vorschau."""
        dragged = str(self._dragged.id) if self._dragged is not None else ""
        whole = self.content_size.region
        # Ueber der Flaeche steht meist noch etwas, etwa eine Kopfzeile. Dorthin zu
        # ziehen heisst "ganz nach oben". Nur ohne Platz zaehlt die erste Zeile selbst.
        side = _outer_side(whole, position, self.content_region, self.screen.size)
        if side is not None and pane_ids(self._tree_node) != [dragged]:
            return (None, side), self._preview_region(whole, side, OUTER_SHARE)
        for name, region in self._visible_regions():
            if name != dragged and region.contains_point(position):
                side = _inner_side(region, position)
                return (name, side), region if side is None else self._preview_region(region, side, 0.5)
        return None, Region()

    def _preview_region(self, region: Region, side: DockSide, share: float) -> Region:
        """Der Streifen an dieser Seite, so gross wie der abgelegte Bereich."""
        horizontal = side in ("left", "right")
        room = region.width if horizontal else region.height
        size = self._dragged.preferred_size(side) if self._dragged is not None else None
        if size is None:
            size = round(room * share)
        elif not horizontal:
            size += self._title_rows
        size = min(max(1, size), room)
        if horizontal:
            return Region(region.x if side == "left" else region.right - size, region.y, size, region.height)
        return Region(region.x, region.y if side == "top" else region.bottom - size, region.width, size)

    def _visible_regions(self) -> Iterable[tuple[str, Region]]:
        regions, _ = arrange_tree(self._tree_node, self.content_size.region, self._min_size, self._title_rows)
        return regions.items()


def _outer_side(whole: Region, position: Offset, on_screen: Region, screen: Size) -> DockSide | None:
    """Rand des Ganzen, an dem oder hinter dem die Maus steht."""
    if position.y < (1 if on_screen.y == 0 else 0):
        return "top"
    if position.y >= whole.bottom - (1 if on_screen.bottom >= screen.height else 0):
        return "bottom"
    if position.x < _OUTER_COLUMNS:
        return "left"
    return "right" if position.x >= whole.right - _OUTER_COLUMNS else None


def _inner_side(region: Region, position: Offset) -> DockSide | None:
    """Naechster Rand eines Bereichs, None in seiner Mitte."""
    across = (position.x - region.x + 0.5) / region.width
    down = (position.y - region.y + 0.5) / region.height
    distances: list[tuple[float, DockSide]] = [(across, "left"), (1 - across, "right")]
    if region.height >= _MIN_ROWS_FOR_TOP_BOTTOM:
        distances += [(down, "top"), (1 - down, "bottom")]
    distance, side = min(distances)
    return side if distance < _EDGE else None


__all__ = ["DROP_LABELS", "DockArea", "DockPane", "DockSplit", "DockTitle"]
