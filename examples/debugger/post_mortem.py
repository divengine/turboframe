# SPDX-License-Identifier: GPL-3.0-or-later
"""A post-mortem debugger in Turbo Pascal's debugger windows: run a Python program, and when it fails, see
the call stack where it failed and each call's variables.

    python examples/debugger/post_mortem.py [PROGRAM.py]      (sample/average.py by default)

The program runs in a child Python (``turboframe.process.run``) under a small tracer, tracer.py beside this
file, which writes the failing frames as JSON. Then:

- the Call stack window (``CallStackWindow``) lists the calls, the innermost first; Enter (or a double click)
  on one asks the application's ``select_frame(index)``;
- select_frame fills the Variables window (a ``ListWindow``) with that call's variables and shows its line in
  the editor, with the debugger's bar on it;
- Enter on a variable shows its whole value (``ListWindow.activate``).

What a debugger is (this tracer, DAP, DBGp) stays in the application: TurboFrame gives the windows.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from textual import work
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import process
from turboframe.ui.app import DesktopApp
from turboframe.ui.debugwindows import CallStackWindow, ListWindow
from turboframe.ui.dialogs import information
from turboframe.ui.editing import EditorMixin
from turboframe.ui.editor import LogWindow

HERE = Path(__file__).resolve().parent


class VariablesWindow(ListWindow):
    """A call's variables, ``name = value``; Enter shows a value whole."""

    EMPTY = "(no call chosen)"

    def __init__(self, number: int = 0) -> None:
        super().__init__("Variables", number=number)
        self.values: list[tuple[str, str]] = []

    def set_values(self, values: list[tuple[str, str]]) -> None:
        self.values = values
        self.show([f"{name} = {value}" for name, value in values])

    def activate(self, index: int) -> None:
        if index < len(self.values):
            name, value = self.values[index]
            self.app.run_worker(self.app.run_dialog(information(name, value)))


class PostMortem(EditorMixin, DesktopApp):
    TITLE = "Post mortem"

    def __init__(self, program: Path) -> None:
        super().__init__()
        self.program = Path(program).resolve()
        self.folder = self.program.parent
        self.frames: list[dict] = []
        self.stack = CallStackWindow()
        self.variables = VariablesWindow()
        self.output = LogWindow("Program output")

    def init_menu_bar(self) -> Menu:
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "Alt+X"))])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [StatusItem("~F10~ Menu", "f10", Command.MENU),
                                      StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        self.call_after_refresh(self.start)

    @work
    async def start(self) -> None:
        size = self.desktop.size
        top, side = size.height * 2 // 3, size.width * 3 // 5
        for window, (x, y, w, h) in ((self.output, (0, top, side, size.height - top)),
                                     (self.stack, (side, 0, size.width - side, top // 2)),
                                     (self.variables, (side, top // 2, size.width - side, size.height - top // 2))):
            window.number = self.free_number()
            self.insert_window(window)
            window.styles.offset, window.styles.width, window.styles.height = (x, y), w, h
        await self.run_program()

    def place_editor(self, window) -> None:
        """EditorMixin: the program's source at the top left."""
        super().place_editor(window)
        size = self.desktop.size
        window.styles.offset = (0, 0)
        window.styles.width, window.styles.height = size.width * 3 // 5, size.height * 2 // 3

    async def run_program(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "frames.json"
            with self.busy(f"Running {self.program.name}"):
                result = await process.run([sys.executable, str(HERE / "tracer.py"), str(self.program), str(report)],
                                           cwd=self.program.parent, on_line=self.output.add, timeout=60)
            self.frames = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else []
        self.output.add(f"[exit code {result.code}]")
        if not self.frames:
            await self.run_dialog(information("Post mortem", f"{self.program.name} ended without an error."))
            return
        self.stack.show([f"{f['function']}()  {Path(f['file']).name}:{f['line']}" for f in self.frames])
        await self.select_frame(0)

    async def select_frame(self, index: int) -> None:
        """CallStackWindow's Enter: the call's variables, and its line in the editor."""
        frame = self.frames[index]
        self.variables.set_values([(name, value) for name, value in frame["locals"].items()])
        window = await self.open_file(Path(frame["file"]))
        if window is not None:
            row = frame["line"] - 1
            window.editor.go_to(row)
            window.editor.set_debug_marks(set(), row)  # the debugger's bar on the line
            self.raise_window(self.stack)
            self.call_after_refresh(self.stack.list.focus)  # after open_file's own focus on the editor
        self.hint(f"{frame['error']}  ·  in {frame['function']}()")


if __name__ == "__main__":
    PostMortem(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "sample" / "average.py").run()
