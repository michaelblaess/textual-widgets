"""Teilungsbaum fuer ``DockArea``: wo welcher Bereich liegt, ohne Oberflaeche.

Ein Baum besteht aus Bereichs-IDs (Blaetter) und ``DockSplit`` (Knoten). Jeder
Knoten teilt seine Flaeche in zwei Teile, dazwischen liegt eine Trennlinie von
einer Zelle. Alle Funktionen geben einen neuen Baum zurueck.

    DockSplit.column(
        DockSplit.row("tree", DockSplit.column("list", "detail"), ratio=0.3),
        "player",
        second_size=3,
    )
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from typing import Any, Literal

from textual.geometry import Region

DIVIDER = 1
"""Dicke einer Trennlinie in Zellen."""

_MIN_RATIO = 0.02
_MAX_DEPTH = 32

OUTER_SHARE = 0.25
"""Anteil, den ein Bereich am Rand des Ganzen bekommt. Neben einem Ziel ist es die Haelfte."""

DockSide = Literal["left", "right", "top", "bottom"]
MinSize = Callable[[str], tuple[int, int]]
"""Liefert zu einem Bereich die kleinste sinnvolle Breite und Hoehe."""


@dataclass(frozen=True)
class DockSplit:
    """Teilt eine Flaeche in zwei Teile.

    Ohne feste Groesse gilt ``ratio``. ``first_size`` oder ``second_size`` haelt
    einen Teil auf einer Zahl von Zellen, der andere bekommt den Rest.
    """

    horizontal: bool
    """True: nebeneinander. False: uebereinander."""

    first: DockNode
    second: DockNode
    ratio: float = 0.5
    first_size: int | None = None
    second_size: int | None = None

    @classmethod
    def row(
        cls,
        first: DockNode,
        second: DockNode,
        ratio: float = 0.5,
        *,
        first_size: int | None = None,
        second_size: int | None = None,
    ) -> DockSplit:
        """Zwei Teile nebeneinander."""
        return cls(True, first, second, ratio, first_size, second_size)

    @classmethod
    def column(
        cls,
        first: DockNode,
        second: DockNode,
        ratio: float = 0.5,
        *,
        first_size: int | None = None,
        second_size: int | None = None,
    ) -> DockSplit:
        """Zwei Teile uebereinander."""
        return cls(False, first, second, ratio, first_size, second_size)


DockNode = str | DockSplit


@dataclass(frozen=True)
class DockDivider:
    """Eine Trennlinie auf dem Schirm."""

    path: tuple[int, ...]
    """Weg von der Wurzel zum Knoten, 0 fuer den ersten und 1 fuer den zweiten Teil."""

    region: Region
    area: Region
    """Flaeche, die der Knoten aufteilt."""

    horizontal: bool
    """True: die Teile liegen nebeneinander, die Linie selbst steht also senkrecht."""


def pane_ids(node: DockNode) -> list[str]:
    """Alle Bereiche eines Baums von links oben nach rechts unten."""
    return [node] if isinstance(node, str) else [*pane_ids(node.first), *pane_ids(node.second)]


def min_extent(node: DockNode, min_size: MinSize) -> tuple[int, int]:
    """Kleinste Breite und Hoehe, in der jeder Bereich des Baums Platz hat."""
    if isinstance(node, str):
        return min_size(node)
    first, second = min_extent(node.first, min_size), min_extent(node.second, min_size)
    if node.horizontal:
        return first[0] + DIVIDER + second[0], max(first[1], second[1])
    return max(first[0], second[0]), first[1] + DIVIDER + second[1]


def arrange_tree(
    node: DockNode, region: Region, min_size: MinSize, title_rows: int = 0
) -> tuple[dict[str, Region], list[DockDivider]]:
    """Berechnet zu jedem Bereich seine Flaeche und dazu die Trennlinien.

    Args:
        node: der Baum
        region: verfuegbare Flaeche
        min_size: Mindestgroesse je Bereich, Titelzeilen schon eingerechnet
        title_rows: Zeilen, die jeder Bereich zusaetzlich fuer seine Titelzeile
            braucht. Feste Hoehen wachsen darum, sonst fehlten sie dem Inhalt.
    """
    regions: dict[str, Region] = {}
    dividers: list[DockDivider] = []

    def place(part: DockNode, area: Region, path: tuple[int, ...]) -> None:
        if isinstance(part, str):
            regions[part] = area
            return
        total = max(0, (area.width if part.horizontal else area.height) - DIVIDER)
        length = _first_length(part, total, min_size, title_rows)
        if part.horizontal:
            first = Region(area.x, area.y, length, area.height)
            line = Region(area.x + length, area.y, DIVIDER, area.height)
            second = Region(line.right, area.y, total - length, area.height)
        else:
            first = Region(area.x, area.y, area.width, length)
            line = Region(area.x, area.y + length, area.width, DIVIDER)
            second = Region(area.x, line.bottom, area.width, total - length)
        dividers.append(DockDivider(path, line, area, part.horizontal))
        place(part.first, first, (*path, 0))
        place(part.second, second, (*path, 1))

    place(node, region, ())
    return regions, dividers


def resize_split(
    node: DockNode, path: tuple[int, ...], length: int, total: int, min_size: MinSize, title_rows: int = 0
) -> DockNode:
    """Setzt den ersten Teil des Knotens unter ``path`` auf ``length`` Zellen.

    Args:
        node: der Baum
        path: Weg zum Knoten, siehe `DockDivider.path`
        length: gewuenschte Groesse des ersten Teils
        total: Groesse beider Teile zusammen, ohne Trennlinie
        min_size: Mindestgroesse je Bereich
        title_rows: siehe `arrange_tree()`
    """
    if isinstance(node, str):
        return node
    if path:
        part = resize_split(node.second if path[0] else node.first, path[1:], length, total, min_size, title_rows)
        return replace(node, second=part) if path[0] else replace(node, first=part)
    length = _clamp(node, length, total, min_size)
    if node.first_size is not None:
        return replace(node, first_size=max(1, length - _title_extra(node, node.first, title_rows)))
    if node.second_size is not None:
        return replace(node, second_size=max(1, total - length - _title_extra(node, node.second, title_rows)))
    return replace(node, ratio=length / total if total else 0.5)


def remove_pane(node: DockNode, pane: str) -> DockNode | None:
    """Nimmt einen Bereich heraus, sein Nachbar bekommt den Platz.

    Returns:
        Der neue Baum, None wenn nichts uebrig bleibt
    """
    if isinstance(node, str):
        return None if node == pane else node
    first, second = remove_pane(node.first, pane), remove_pane(node.second, pane)
    if first is None or second is None:
        return second if first is None else first
    return replace(node, first=first, second=second)


def insert_pane(
    node: DockNode | None, pane: str, side: DockSide, target: str | None = None, size: int | None = None
) -> DockNode:
    """Legt einen Bereich an eine Seite von ``target``, ohne Ziel an den Rand des Ganzen.

    Args:
        node: der Baum, None fuer einen leeren
        pane: neuer Bereich, er darf noch nicht enthalten sein
        side: Seite des Ziels
        target: Bereich, der dafuer Platz macht
        size: feste Groesse in Zellen, sonst bekommt er die Haelfte des Ziels
            oder `OUTER_SHARE` des Ganzen
    """
    if node is None:
        return pane
    if target is None or node == target:
        horizontal = side in ("left", "right")
        share = OUTER_SHARE if target is None else 0.5
        if side in ("left", "top"):
            return DockSplit(horizontal, pane, node, share, first_size=size)
        return DockSplit(horizontal, node, pane, 1 - share, second_size=size)
    if isinstance(node, str):
        return node
    return replace(
        node,
        first=insert_pane(node.first, pane, side, target, size),
        second=insert_pane(node.second, pane, side, target, size),
    )


def swap_panes(node: DockNode, one: str, other: str) -> DockNode:
    """Vertauscht zwei Bereiche, die Aufteilung bleibt."""
    if isinstance(node, str):
        return {one: other, other: one}.get(node, node)
    return replace(node, first=swap_panes(node.first, one, other), second=swap_panes(node.second, one, other))


def path_to(node: DockNode, pane: str) -> tuple[int, ...] | None:
    """Weg von der Wurzel zu einem Bereich, None wenn er fehlt."""
    if isinstance(node, str):
        return () if node == pane else None
    for index, part in enumerate((node.first, node.second)):
        below = path_to(part, pane)
        if below is not None:
            return (index, *below)
    return None


def layout_to_dict(node: DockNode) -> Any:
    """Baum als einfache Werte, etwa fuer eine JSON-Datei."""
    if isinstance(node, str):
        return node
    data: dict[str, Any] = {
        "split": "row" if node.horizontal else "column",
        "first": layout_to_dict(node.first),
        "second": layout_to_dict(node.second),
        "ratio": round(node.ratio, 4),
    }
    if node.first_size is not None:
        data["first_size"] = node.first_size
    if node.second_size is not None:
        data["second_size"] = node.second_size
    return data


def layout_from_dict(data: Any, known: Collection[str]) -> DockNode | None:
    """Liest einen gespeicherten Baum und laesst weg, was nicht passt.

    Eine Datei von Hand oder aus einer anderen Programmversion darf den Start
    nicht verhindern: unbekannte und doppelte Bereiche entfallen.

    Args:
        data: Ergebnis von `layout_to_dict()`
        known: Bereiche, die es gibt

    Returns:
        Der Baum, None wenn nichts Brauchbares darin steht
    """
    seen: set[str] = set()

    def read(value: Any, depth: int) -> DockNode | None:
        if isinstance(value, str):
            if value not in known or value in seen:
                return None
            seen.add(value)
            return value
        if not isinstance(value, dict) or value.get("split") not in ("row", "column") or depth > _MAX_DEPTH:
            return None
        first, second = read(value.get("first"), depth + 1), read(value.get("second"), depth + 1)
        if first is None or second is None:
            return second if first is None else first
        first_size = _cells(value.get("first_size"))
        return DockSplit(
            value["split"] == "row",
            first,
            second,
            _ratio(value.get("ratio")),
            first_size,
            _cells(value.get("second_size")) if first_size is None else None,
        )

    return read(data, 0)


def _cells(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 10_000 else None


def _ratio(value: Any) -> float:
    # Der Vergleich faengt auch NaN ab, das json.loads durchlaesst
    if isinstance(value, int | float) and _MIN_RATIO <= value <= 1 - _MIN_RATIO:
        return float(value)
    return 0.5


def _title_extra(split: DockSplit, part: DockNode, title_rows: int) -> int:
    """Zeilen, um die eine feste Hoehe wegen der Titelzeilen darin waechst."""
    return 0 if split.horizontal else title_rows * _stacked(part)


def _stacked(node: DockNode) -> int:
    """Wie viele Bereiche hoechstens uebereinander liegen."""
    if isinstance(node, str):
        return 1
    first, second = _stacked(node.first), _stacked(node.second)
    return max(first, second) if node.horizontal else first + second


def _first_length(split: DockSplit, total: int, min_size: MinSize, title_rows: int) -> int:
    if split.first_size is not None:
        length = split.first_size + _title_extra(split, split.first, title_rows)
    elif split.second_size is not None:
        length = total - split.second_size - _title_extra(split, split.second, title_rows)
    else:
        length = round(total * split.ratio)
    return _clamp(split, length, total, min_size)


def _clamp(split: DockSplit, length: int, total: int, min_size: MinSize) -> int:
    """Haelt beide Teile ueber ihrer Mindestgroesse, solange der Platz reicht."""
    axis = 0 if split.horizontal else 1
    first, second = min_extent(split.first, min_size)[axis], min_extent(split.second, min_size)[axis]
    if first + second > total:
        # Zu eng fuer beide: im Verhaeltnis der Mindestgroessen teilen
        return round(total * first / (first + second)) if first + second else 0
    return min(max(length, first), total - second)
