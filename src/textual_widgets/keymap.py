"""Umschaltbare Tastenbelegung fuer Textual-Apps.

Die Belegung hat zwei unabhaengige Achsen:

1. **Stil** - `classic` (Buchstaben, der gewachsene Bestand) oder `function_keys`
   (allgemeine Funktionen auf F-Tasten, damit die Buchstaben fuer die fachlichen
   Aktionen frei werden). Betrifft nur die Aktionen der Anwendung.
2. **Vim-Navigation** - ein Zusatz, kein eigener Stil. Er belegt ausschliesslich
   `DataTable` und Scroll-Bereiche und laesst die Aktionsebene unangetastet,
   laesst sich also mit beiden Stilen kombinieren.

Warum kein drittes Stil-Tabellenpaar fuer vim: Die Navigationstasten haengen am
Widget, die Aktionstasten an der App. Beides in eine Tabelle zu giessen wuerde
jede Aktion doppelt fuehren, ohne dass sich etwas daran unterscheidet.

Die `classic`-Tabelle liefert **die Anwendung**, nicht diese Bibliothek - sie ist
per Definition das, was die Anwendung heute schon bindet, und das ist ueberall
anders. Gemeinsam ist nur die neue Konvention (`COMMON_FUNCTION_KEYS`), die
Vim-Ebene und die Mechanik zum Zusammenfuehren und Pruefen.

Public API:
    - `KeymapStyle` - die beiden Stile.
    - `KeyBinding` - Tastenliste, Footer-Sichtbarkeit und Prioritaet einer Aktion.
    - `COMMON_FUNCTION_KEYS` - die anwendungsuebergreifende F-Tasten-Konvention.
    - `VIM_NAVIGATION` - die Navigationstasten fuer Tabellen und Scroll-Bereiche.
    - `resolve_keymap()` - Grundtabelle, Ergaenzungen und Anwenderkorrekturen
      zu einer geprueften Belegung zusammenfuehren.
    - `ResolvedKeymap` / `KeymapProblem` - Ergebnis und Beanstandungen.
    - `parse_overrides()` - Anwenderkorrekturen aus der Einstellungsdatei lesen.
    - `find_collisions()` - Doppelbelegungen einer fertigen Tabelle finden.
    - `default_style_for_platform()` - Startwert je Betriebssystem.
    - `vim_navigation_bindings()` - die Vim-Ebene fuer ein Tabellen-Widget.
    - `sort_for_footer()` - die Belegung nach F-Tasten-Nummer ordnen.

Usage:
    from textual_widgets import COMMON_FUNCTION_KEYS, KeyBinding, KeymapStyle, resolve_keymap

    CLASSIC = {"quit": KeyBinding(("q", "Q")), "show_settings": KeyBinding(("s", "S"))}

    resolved = resolve_keymap(
        KeymapStyle.FUNCTION_KEYS,
        CLASSIC,
        function_keys=COMMON_FUNCTION_KEYS,
        overrides=user_overrides,
        vim_navigation=True,
    )
    for problem in resolved.problems:
        self.write_log(problem.message)
    for action, binding in resolved.bindings.items():
        self._bindings.bind(
            ",".join(binding.keys),
            action,
            t(LABEL_KEYS[action]),
            key_display=binding.keys[0],
            show=binding.show,
        )

    # Im Tabellen-Widget, in `_on_mount`:
    for key, action in vim_navigation_bindings():
        self._bindings.bind(key, action, show=False)

Zwei Dinge, die beim Binden leicht Zeit kosten:

- **Eine Bindung am Widget schlaegt die gleichnamige an der App**, und die
  App-Aktion feuert dann gar nicht - ohne Fehler und ohne Hinweis im Footer.
  Deshalb darf keine Aktion der App auf einer Taste aus `VIM_NAVIGATION` liegen,
  solange die Vim-Ebene aktiv ist. `resolve_keymap()` prueft das.
- **`ctrl+h` kommt in Textual nicht an**, `alt+h` dagegen schon. Ebenso sind
  `alt+f` und `alt+b` belegt (sie sind `ctrl+right` und `ctrl+left`). Erhoben in
  https://github.com/whyisdifficult/jiratui/pull/327 - dort im selben Zug geloest.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from textual.keys import _character_to_key

__all__ = [
    "COMMON_FUNCTION_KEYS",
    "PROTECTED_ACTIONS",
    "VIM_NAVIGATION",
    "KeyBinding",
    "KeymapProblem",
    "KeymapStyle",
    "ResolvedKeymap",
    "default_style_for_platform",
    "find_collisions",
    "parse_overrides",
    "function_key_number",
    "resolve_keymap",
    "sort_for_footer",
    "vim_navigation_bindings",
]


class KeymapStyle(StrEnum):
    """Die ausgelieferten Belegungsstile."""

    CLASSIC = "classic"
    """Der gewachsene Bestand - allgemeine Funktionen auf Buchstaben."""

    FUNCTION_KEYS = "function_keys"
    """Allgemeine Funktionen auf F-Tasten, Buchstaben bleiben den fachlichen."""


@dataclass(frozen=True, slots=True)
class KeyBinding:
    """Die Tasten einer Aktion samt Darstellung im Footer.

    Args:
        keys: Alle Tasten, die die Aktion ausloesen. Die erste ist die, die im
            Footer steht. Mehrere sind ausdruecklich erwuenscht - eine F-Taste
            und eine Ausweichtaste nebeneinander federt Terminals ab, die die
            F-Reihe selbst abfangen.
        show: Ob die Aktion im Footer erscheint.
        priority: Ob die Bindung Vorrang vor der des fokussierten Widgets hat.
    """

    keys: tuple[str, ...]
    show: bool = True
    priority: bool = False

    def __post_init__(self) -> None:
        if not self.keys:
            raise ValueError("Eine Bindung braucht mindestens eine Taste.")


@dataclass(frozen=True, slots=True)
class KeymapProblem:
    """Eine Beanstandung beim Zusammenfuehren der Belegung.

    Args:
        action: Die betroffene Aktion.
        message: Der Text fuer das Log. Deutsch, an den Anwender gerichtet.
        key: Die ausloesende Taste, falls es um eine bestimmte geht.
    """

    action: str
    message: str
    key: str | None = None


@dataclass(frozen=True, slots=True)
class ResolvedKeymap:
    """Die fertige Belegung und alles, was dabei auffiel.

    Args:
        bindings: Aktion auf Bindung, in der Reihenfolge der Grundtabelle.
        problems: Was verworfen oder zurechtgebogen wurde. Leer heisst sauber.
    """

    bindings: Mapping[str, KeyBinding]
    problems: tuple[KeymapProblem, ...]


COMMON_FUNCTION_KEYS: Mapping[str, KeyBinding] = {
    "show_about": KeyBinding(("f1", "i", "I")),
    "show_settings": KeyBinding(("f2", "s", "S")),
    "focus_filter": KeyBinding(("f3", "slash"), show=False),
    "toggle_log": KeyBinding(("f4", "alt+l")),
    "refresh": KeyBinding(("f5",)),
    "show_details": KeyBinding(("f6", "d", "D")),
    "show_history": KeyBinding(("alt+h",)),
    "quit": KeyBinding(("q", "Q")),
}
"""Die anwendungsuebergreifende Konvention aus `SHORTCUTS.md`.

Die Schluessel sind die **tatsaechlichen** Aktionsnamen aus dem Bestand, nicht
neu erfundene: `show_about` steht in 7 von 8 Anwendungen so da, `toggle_log`
ebenfalls in 7, `show_history` in 6, `show_settings` und `focus_filter` in 5.
Deshalb muss keine Anwendung eine Aktion umbenennen, um die Konvention zu
uebernehmen (erhoben am 08.09.2026 mit `tools/keymap_survey.py`).

Vier Festlegungen, die man sonst nachschlagen muss:

- `show_settings` behaelt `s` als Zweitbelegung. Die F-Taste tritt daneben, sie
  ersetzt den Buchstaben nicht. Folge davon: `s` ist **nicht** frei fuer
  "Start" - die Anwendungen mit einem Lauf brauchen dafuer eine andere Taste.
  Offen, welche.
- `toggle_log` zieht von `l` weg, weil `l` in der Vim-Ebene "nach rechts" ist
  und eine Widget-Bindung die der App verdeckt.
- `show_history` zieht aus demselben Grund von `h` weg. `ctrl+h` kommt in
  Textual nicht an, `alt+h` schon.
- `quit` bekommt **keine** F-Taste. `q` ist die einzige Taste, die in acht von
  acht Anwendungen dasselbe tut, und `f10` ist in console-error-scanner bereits
  belegt (haeufigste Fehler). Auf dem Mac waere f10 ohnehin unsicher.

`show_details` bekommt `f6`, weil `d` in 5 von 8 Anwendungen etwas mit Details
oder einem Diff macht - das ist die einzige fachliche Taste, die einheitlich
genug fuer die gemeinsame Tabelle ist.

**Ab `f7` gehoert die Vergabe der Anwendung.** Was dort sinnvoll liegt, haengt
davon ab, was sie ueberhaupt kann. Sie ergaenzt ihre eigenen Eintraege beim
Aufruf von `resolve_keymap()`. `f11` und `f12` besser meiden - viele Terminals
und Browser belegen sie selbst (Vollbild).

Nicht enthalten sind die uebrigen fachlichen Tasten (`x` Abbrechen,
`c` Kopieren, `e` Exportieren) - dieselbe Begruendung.
"""

VIM_NAVIGATION: Mapping[str, KeyBinding] = {
    "cursor_up": KeyBinding(("up", "k"), show=False),
    "cursor_down": KeyBinding(("down", "j"), show=False),
    "cursor_left": KeyBinding(("left", "h"), show=False),
    "cursor_right": KeyBinding(("right", "l"), show=False),
    "scroll_top": KeyBinding(("g",), show=False),
    "scroll_bottom": KeyBinding(("G",), show=False),
    "page_up": KeyBinding(("pageup", "ctrl+u"), show=False),
    "page_down": KeyBinding(("pagedown", "ctrl+d"), show=False),
}
"""Die Vim-Ebene fuer `DataTable` und Scroll-Bereiche.

Wird am **Widget** gebunden, nicht an der App. Textual bringt davon nichts mit:
`DataTable.BINDINGS` kennt in 8.2.8 nur `enter`, die Pfeiltasten, `pageup`,
`pagedown`, `home`, `end`, `ctrl+home` und `ctrl+end`.
"""

# Die Tasten, die Textual von sich aus schon auf dieselbe Aktion legt. Sie
# stehen in VIM_NAVIGATION nur, damit die Tabelle vollstaendig ist - noch einmal
# zu binden brauchte sie niemand.
_ALREADY_IN_TEXTUAL: frozenset[str] = frozenset({"up", "down", "left", "right", "pageup", "pagedown"})


def function_key_number(binding: KeyBinding) -> int | None:
    """Liefert die Nummer der F-Taste einer Bindung, falls sie eine hat.

    Args:
        binding: Die zu pruefende Bindung.

    Returns:
        Die Zahl aus `f1` bis `f12`, sonst None. Gesucht wird ueber alle Tasten
        der Bindung, nicht nur die erste - eine Anwenderkorrektur kann die
        F-Taste an eine andere Stelle der Liste schieben.
    """

    for key in binding.keys:
        if len(key) in (2, 3) and key[0] == "f" and key[1:].isdigit():
            nummer = int(key[1:])
            if 1 <= nummer <= 12:
                return nummer
    return None


def sort_for_footer(bindings: Mapping[str, KeyBinding]) -> dict[str, KeyBinding]:
    """Bringt die Belegung in die Reihenfolge, in der sie im Footer stehen soll.

    Zuerst alles mit F-Taste, nach ihrer Nummer aufsteigend - `F1` vor `F2` vor
    `F3`. Ohne das steht dort die Reihenfolge der Bestandstabelle, und `F2` kommt
    vor `F1`, was im Footer aussieht wie ein Versehen.

    Danach folgen die Aktionen ohne F-Taste in unveraenderter Reihenfolge. Im
    Bestandsstil hat keine Aktion eine F-Taste ausser `refresh`, dort aendert
    sich also fast nichts.

    Args:
        bindings: Die aufgeloeste Belegung.

    Returns:
        Dieselben Eintraege in der Footer-Reihenfolge.
    """

    mit_f = [(function_key_number(b), a) for a, b in bindings.items() if function_key_number(b) is not None]
    mit_f.sort(key=lambda paar: paar[0] or 0)
    sortiert = {action: bindings[action] for _, action in mit_f}
    sortiert.update({a: b for a, b in bindings.items() if a not in sortiert})
    return sortiert


def vim_navigation_bindings() -> tuple[tuple[str, str], ...]:
    """Liefert die Bindungen der Vim-Ebene, die Textual nicht schon selbst hat.

    Gedacht fuer den `_on_mount`-Haken eines Tabellen- oder Scroll-Widgets:

        for key, action in vim_navigation_bindings():
            self._bindings.bind(key, action, show=False)

    Returns:
        Paare aus Taste und Aktionsname, in der Reihenfolge von
        `VIM_NAVIGATION`. Die Pfeiltasten und `pageup`/`pagedown` fehlen
        bewusst - sie waeren eine Doppelbindung ohne Wirkung.
    """

    return tuple(
        (key, action)
        for action, binding in VIM_NAVIGATION.items()
        for key in binding.keys
        if key not in _ALREADY_IN_TEXTUAL
    )


PROTECTED_ACTIONS: frozenset[str] = frozenset({"quit"})
"""Aktionen, die niemals ohne Taste dastehen duerfen.

Eine Anwenderkorrektur, die `quit` die letzte Taste nimmt, wird verworfen statt
uebernommen - sonst haengt die Anwendung ohne sichtbaren Ausweg.
"""


def default_style_for_platform(platform_name: str | None = None) -> KeymapStyle:
    """Ermittelt den Stil, mit dem eine frische Installation starten sollte.

    Auf macOS senden die F-Tasten ab Werk Systemfunktionen, und F3, F4 und F11
    holt sich das Betriebssystem ganz (Mission Control, Spotlight, Schreibtisch).
    Dort ist der Bestandsstil die freundlichere Vorgabe. Umschalten kann der
    Anwender ueberall.

    `sys.platform` wird BEWUSST erst im Rumpf gelesen und nicht als
    Vorgabewert im Kopf: Ein Vorgabewert wird beim Import ausgewertet und ist
    danach eingefroren - ein spaeterer `monkeypatch` bliebe wirkungslos, und
    der Test dazu waere gruen, ohne etwas zu pruefen.

    Args:
        platform_name: Der zu pruefende Plattformname. None liest `sys.platform`.

    Returns:
        Der vorzuschlagende Stil.
    """

    aktuell = sys.platform if platform_name is None else platform_name
    return KeymapStyle.CLASSIC if aktuell == "darwin" else KeymapStyle.FUNCTION_KEYS


def find_collisions(bindings: Mapping[str, KeyBinding]) -> tuple[KeymapProblem, ...]:
    """Sucht Tasten, die auf mehr als einer Aktion liegen.

    Args:
        bindings: Die zu pruefende Belegung.

    Returns:
        Je doppelt belegter Taste eine Beanstandung, sonst ein leeres Tupel.
    """

    owners: dict[str, list[str]] = {}
    for action, binding in bindings.items():
        for key in binding.keys:
            owners.setdefault(key, []).append(action)

    problems: list[KeymapProblem] = []
    for key, actions in owners.items():
        if len(actions) > 1:
            beteiligte = ", ".join(actions)
            problems.append(
                KeymapProblem(
                    action=actions[0],
                    key=key,
                    message=f"Die Taste {key} liegt auf mehreren Aktionen: {beteiligte}.",
                )
            )
    return tuple(problems)


def _key_names(raw: str) -> list[str]:
    """Bringt eine von Hand geschriebene Taste auf Textuals Namen.

    Aus `F5` wird `f5`, aus `Ctrl+S` `ctrl+s`, aus `/` `slash` und aus `f5,r`
    zwei Tasten. Ohne das bleibt die Taste stumm, und eine Kollision mit der
    richtig geschriebenen faellt nicht auf.
    """

    text = raw.strip()
    if len(text) == 1:
        return [_character_to_key(text)]
    names: list[str] = []
    for part in text.split(","):
        *modifiers, key = part.strip().rsplit("+", 1) if not part.strip().endswith("++") else [part.strip()[:-2], "+"]
        if key:
            name = _character_to_key(key.lower()) if len(key) == 1 else key.lower()
            names.append("+".join([*(modifier.lower() for modifier in modifiers), name]))
    return names


def parse_overrides(raw: object) -> tuple[dict[str, KeyBinding], tuple[KeymapProblem, ...]]:
    """Liest die Anwenderkorrekturen aus der Einstellungsdatei.

    Erwartet wird eine Zuordnung Aktion auf Tastenliste, also
    `{"settings": ["f2", "alt+s"], "log": ["alt+l"]}`. Ein einzelner String
    wird als eine Taste genommen. Alles andere wird beanstandet und uebergangen,
    damit ein Tippfehler nicht die ganze Datei unbrauchbar macht.

    Args:
        raw: Der rohe Wert aus der Einstellungsdatei.

    Returns:
        Die gelesenen Korrekturen und die Beanstandungen dazu.
    """

    problems: list[KeymapProblem] = []
    parsed: dict[str, KeyBinding] = {}

    if raw is None:
        return parsed, ()
    if not isinstance(raw, Mapping):
        return parsed, (
            KeymapProblem(
                action="",
                message="Die eigenen Tastenbelegungen müssen eine Zuordnung Aktion auf Tasten sein.",
            ),
        )

    for action, value in raw.items():
        if not isinstance(action, str) or not action:
            problems.append(KeymapProblem(action=str(action), message=f"Ungültiger Aktionsname: {action!r}."))
            continue
        if isinstance(value, str):
            keys: list[str] = [value]
        elif isinstance(value, Iterable):
            keys = [entry for entry in value if isinstance(entry, str) and entry]
        else:
            problems.append(
                KeymapProblem(action=action, message=f"Die Tasten für {action} müssen eine Liste von Texten sein.")
            )
            continue

        keys = [name for key in keys for name in _key_names(key)]
        if not keys:
            problems.append(KeymapProblem(action=action, message=f"Für {action} ist keine Taste angegeben."))
            continue
        parsed[action] = KeyBinding(tuple(keys))

    return parsed, tuple(problems)


def resolve_keymap(
    style: KeymapStyle,
    classic: Mapping[str, KeyBinding],
    *,
    function_keys: Mapping[str, KeyBinding] | None = None,
    overrides: Mapping[str, KeyBinding] | None = None,
    vim_navigation: bool = False,
) -> ResolvedKeymap:
    """Fuehrt Stil, Ergaenzungen und Anwenderkorrekturen zu einer Belegung zusammen.

    Die Reihenfolge ist: `classic` als Grundlage, im Stil `function_keys` darueber
    die abweichenden Eintraege, ganz oben die Korrekturen des Anwenders. Eine
    Korrektur gewinnt immer - nimmt sie einer anderen Aktion deren Taste weg,
    verliert die andere Aktion genau diese Taste, und wenn ihr danach keine mehr
    bleibt, steht das als Beanstandung im Ergebnis.

    Ausnahme sind `PROTECTED_ACTIONS`: Eine Korrektur, die dort die letzte Taste
    nehmen wuerde, wird verworfen statt uebernommen.

    Args:
        style: Der gewaehlte Stil.
        classic: Die Belegung der Anwendung im Bestandsstil. Bestimmt zugleich,
            welche Aktionen es ueberhaupt gibt und in welcher Reihenfolge sie im
            Footer stehen.
        function_keys: Die im F-Tasten-Stil abweichenden Eintraege. Ueblicherweise
            `COMMON_FUNCTION_KEYS` plus das, was die Anwendung ergaenzt. Wird im
            Stil `classic` nicht angesehen.
        overrides: Die Korrekturen des Anwenders, aus `parse_overrides()`.
        vim_navigation: Ob die Vim-Ebene aktiv ist. Dann wird zusaetzlich geprueft,
            ob eine Aktion auf einer Navigationstaste liegt und dort verdeckt wuerde.

    Returns:
        Die fertige Belegung und alle Beanstandungen.
    """

    problems: list[KeymapProblem] = []
    bindings: dict[str, KeyBinding] = dict(classic)

    if style is KeymapStyle.FUNCTION_KEYS and function_keys:
        for action, binding in function_keys.items():
            # Nur Aktionen ueberschreiben, die die Anwendung auch kennt - eine
            # gemeinsame Konvention darf ihr keine Aktion andichten, die es
            # in ihr gar nicht gibt.
            if action in bindings:
                bindings[action] = replace(binding, show=bindings[action].show, priority=bindings[action].priority)

    for problem in find_collisions(bindings):
        problems.append(
            replace(problem, message=f"{problem.message} Das ist ein Fehler in der ausgelieferten Belegung.")
        )

    if overrides:
        bindings, override_problems = _apply_overrides(bindings, overrides)
        problems.extend(override_problems)

    if vim_navigation:
        problems.extend(_check_vim_shadowing(bindings))

    return ResolvedKeymap(bindings=bindings, problems=tuple(problems))


def _apply_overrides(
    bindings: Mapping[str, KeyBinding],
    overrides: Mapping[str, KeyBinding],
) -> tuple[dict[str, KeyBinding], list[KeymapProblem]]:
    """Legt die Anwenderkorrekturen ueber die ausgelieferte Belegung.

    Args:
        bindings: Die ausgelieferte Belegung.
        overrides: Die Korrekturen des Anwenders.

    Returns:
        Die korrigierte Belegung und die Beanstandungen.
    """

    problems: list[KeymapProblem] = []
    active: dict[str, KeyBinding] = {}
    for action, override in overrides.items():
        if action in bindings:
            active[action] = replace(override, show=bindings[action].show, priority=bindings[action].priority)
        else:
            problems.append(
                KeymapProblem(action=action, message=f"Die Anwendung kennt keine Aktion namens {action} - übergangen.")
            )

    # Erst alle Korrekturen gemeinsam eintragen, dann die belegten Tasten
    # wegnehmen. Der Reihe nach verloere beim Tausch zweier Tasten eine Aktion
    # ihre alte Taste, bevor sie die neue bekommt.
    while True:
        wanted = {action: active.get(action, binding) for action, binding in bindings.items()}
        owner = {key: action for action, override in active.items() for key in override.keys}
        remaining = {
            action: tuple(key for key in binding.keys if owner.get(key, action) == action)
            for action, binding in wanted.items()
        }
        rejected = {
            owner[key]: action
            for action, keys in remaining.items()
            if action in PROTECTED_ACTIONS and wanted[action].keys and not keys
            for key in wanted[action].keys
        }
        if not rejected:
            break
        for action, protected in rejected.items():
            del active[action]
            problems.append(
                KeymapProblem(
                    action=action,
                    message=f"Die eigene Belegung für {action} würde {protected} die letzte Taste nehmen - verworfen.",
                )
            )

    result: dict[str, KeyBinding] = {}
    for action, keys in remaining.items():
        if keys or not wanted[action].keys:
            result[action] = replace(wanted[action], keys=keys)
            continue
        thieves = ", ".join(dict.fromkeys(owner[key] for key in wanted[action].keys))
        problems.append(
            KeymapProblem(
                action=action,
                message=(
                    f"{action} hat keine Taste mehr, weil die eigene Belegung für {thieves} sie belegt - "
                    f"die Aktion ist nur noch über die Oberfläche erreichbar."
                ),
            )
        )
    return result, problems


def _check_vim_shadowing(bindings: Mapping[str, KeyBinding]) -> list[KeymapProblem]:
    """Findet Aktionen, die von der Vim-Ebene verdeckt werden.

    Eine Bindung am Widget schlaegt die gleichnamige an der App. Liegt eine
    Aktion auf `j`, `k`, `h`, `l`, `g` oder `G`, ist sie stumm, sobald eine
    Tabelle den Fokus hat - ohne Fehler und ohne Hinweis.

    Args:
        bindings: Die fertige Belegung der Anwendung.

    Returns:
        Je verdeckter Taste eine Beanstandung.
    """

    vim_keys = {key for binding in VIM_NAVIGATION.values() for key in binding.keys}
    # Pfeiltasten und Bild-auf/ab sind in beiden Ebenen dasselbe und stoeren nicht.
    vim_keys -= {"up", "down", "left", "right", "pageup", "pagedown"}

    problems: list[KeymapProblem] = []
    for action, binding in bindings.items():
        for key in binding.keys:
            if key in vim_keys:
                problems.append(
                    KeymapProblem(
                        action=action,
                        key=key,
                        message=(
                            f"{action} liegt auf {key} und ist bei aktiver Vim-Navigation stumm, "
                            f"solange eine Tabelle den Fokus hat."
                        ),
                    )
                )
    return problems
