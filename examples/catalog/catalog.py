# SPDX-License-Identifier: GPL-3.0-or-later
"""TurboFrame's catalog: every scenario of scenarios.py, found by typing, opened with Enter, its code with F4.

Each line of the Scenarios window says whose component it is: [native, Textual] and [native, textual-vision]
are used as they are; [composed, TurboFrame] are TurboFrame's (docs/capability-matrix.md). Options switches
the theme, so every scenario can be seen in each.

Run it from a checkout:  python examples/catalog/catalog.py   (or ... --web 127.0.0.1:9090; Alt+X exits)
"""

from __future__ import annotations

import sys
from pathlib import Path

import textual.widgets as tw
from textual import work
from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scenarios import SCENARIOS, Scenario  # noqa: E402

from turboframe import web  # noqa: E402
from turboframe.ui import themes  # noqa: E402
from turboframe.ui.app import DesktopApp  # noqa: E402
from turboframe.ui.desktop import FRAMEWORK_COMMANDS, check_commands  # noqa: E402
from turboframe.ui.editor import CodeEditor  # noqa: E402
from turboframe.ui.windows import LocationsWindow, MessageItem, TVWindow  # noqa: E402

CM_SCENARIOS = Command.USER + 1
CM_SOURCE = Command.USER + 2
CM_TILE = Command.USER + 3
CM_NEXT = Command.USER + 4
CM_THEME = Command.USER + 100  # + the index of the theme
THEME_NAMES = list(themes.THEMES)
check_commands([CM_SCENARIOS, CM_SOURCE, CM_TILE, CM_NEXT, *(CM_THEME + n for n in range(len(THEME_NAMES)))])
assert CM_THEME + len(THEME_NAMES) < FRAMEWORK_COMMANDS.start


class ScenariosWindow(LocationsWindow):
    """The list of scenarios: type to filter it, Enter opens the one under the bar. The left half of the
    desktop; scenarios open in the right half."""

    DEFAULT_CSS = "ScenariosWindow { width: 50%; height: 100%; }"

    def __init__(self) -> None:
        super().__init__("Scenarios", number=1)

    def on_mount(self) -> None:
        self.call_after_refresh(self.show, [MessageItem(s.label) for s in SCENARIOS])

    def activate(self, index: int) -> None:
        if 0 <= index < len(SCENARIOS):
            self.app.call_later(self.app.open_scenario, SCENARIOS[index])  # type: ignore[attr-defined]


class ScenarioWindow(TVWindow):
    """A scenario's widgets under a line that says what they are and which keys they take."""

    DEFAULT_CSS = """
    ScenarioWindow { width: 50%; height: 100%; offset: 50vw 0; }
    ScenarioWindow .about { color: $text-muted; padding: 0 1 1 1; }
    ScenarioWindow VerticalScroll { padding: 0 1; }
    ScenarioWindow VerticalScroll > * { margin: 0 2 1 0; }  /* the scroll bar sits on the border */
    """

    def __init__(self, scenario: Scenario, number: int) -> None:
        super().__init__(scenario.title, number=number, palette=scenario.palette)
        self.scenario = scenario

    def compose_content(self) -> ComposeResult:
        s = self.scenario
        keys = f"  Keys: {s.keys}." if s.keys else ""
        yield tw.Static(f"[{s.kind}, {s.source}] {s.about}{keys}", classes="about", markup=False)
        with VerticalScroll():
            yield from s.run()


class SourceWindow(TVWindow):
    """A scenario's function, as scenarios.py has it, over the scenario's window."""

    DEFAULT_CSS = "SourceWindow { width: 50%; height: 100%; offset: 50vw 0; }"

    def __init__(self, scenario: Scenario, number: int) -> None:
        super().__init__(f"Source: {scenario.title}", number=number)
        self.scenario = scenario

    def compose_content(self) -> ComposeResult:
        # TurboFrame's editor: the theme's editor colours, Python's syntax with textual[syntax], no wrapping
        yield CodeEditor(self.scenario.code, path=Path("scenarios.py"), read_only=True)


class Catalog(DesktopApp):
    TITLE = "TurboFrame catalog"

    def __init__(self, palette: str | None = None) -> None:
        super().__init__(palette=palette)
        self.current: Scenario | None = None  # the scenario opened last: F4 shows its code

    def init_menu_bar(self) -> Menu:
        return Menu([
            SubMenu("~C~atalog", MenuItem("~S~cenarios", CM_SCENARIOS, "f3"), MenuItem("S~o~urce", CM_SOURCE, "f4"),
                    Separator(), MenuItem("E~x~it", Command.QUIT, "alt+x")),
            SubMenu("~W~indow", MenuItem("~T~ile", CM_TILE), MenuItem("~N~ext", CM_NEXT, "f6")),
            SubMenu("~O~ptions", *(MenuItem(themes.get(n).label, CM_THEME + i) for i, n in enumerate(THEME_NAMES))),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [StatusItem("~F3~ Scenarios", "f3", CM_SCENARIOS),
                                      StatusItem("~F4~ Source", "f4", CM_SOURCE),
                                      StatusItem("~F10~ Menu", "f10", Command.MENU),
                                      StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        self.insert_window(ScenariosWindow())
        self.hint(f"{len(SCENARIOS)} scenarios: type to filter, Enter opens one")

    def on_command_message(self, message) -> None:
        # Textual also calls DesktopApp's handler, and textual-vision's (Exit, F10) unless this one prevents it.
        command = message.command
        if command == CM_SCENARIOS:
            self.raise_window(self.scenarios_window())
        elif command == CM_SOURCE:
            self.show_source()
        elif command == CM_TILE:
            self.desktop.tile()
        elif command == CM_NEXT:
            self.cycle_windows(forward=True)
        elif CM_THEME <= command < CM_THEME + len(THEME_NAMES):
            self.theme = THEME_NAMES[command - CM_THEME]
        else:
            return
        message.prevent_default()

    def watch_theme(self, name: str) -> None:
        super().watch_theme(name)
        self.hint(name)

    def scenarios_window(self) -> ScenariosWindow:
        found = [w for w in self.windows() if isinstance(w, ScenariosWindow)]
        if found:
            return found[0]
        window = ScenariosWindow()
        self.insert_window(window)
        return window

    def open_scenario(self, scenario: Scenario) -> None:
        self.current = scenario
        if scenario.action:
            self.play(scenario)
            return
        for window in self.windows():  # one window per scenario: the open one comes up
            if isinstance(window, ScenarioWindow) and window.scenario is scenario:
                self.raise_window(window)
                return
        self.insert_window(ScenarioWindow(scenario, self.free_number()))

    @work
    async def play(self, scenario: Scenario) -> None:
        self.hint(await scenario.run(self))

    def show_source(self) -> None:
        if self.current is None:
            self.hint("Open a scenario first (Enter in Scenarios)")
            return
        self.insert_window(SourceWindow(self.current, self.free_number()))


if __name__ == "__main__":
    if not web.launch(title="TurboFrame catalog"):
        Catalog().run()
