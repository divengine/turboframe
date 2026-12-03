# SPDX-License-Identifier: GPL-3.0-or-later
"""A language server in TurboFrame's editor: completion as you type, a call's signature, hovers, go to
definition, references, go back, and the diagnostics drawn in the text and listed in a Problems window.

    pip install "turboframe[lsp] @ git+https://github.com/divengine/turboframe@v0.2.1"
    python examples/lsp/lsp_editor.py [FILE.py]

The server is toy_server.py, beside this file, so that the example runs anywhere pygls does. A real server
plugs in the same way: add its ServerSpec to LSP_SERVERS (``ServerSpec("pylsp", ("pylsp",),
language="python")``); the first one whose command is found serves the language.

Keys: Ctrl+Space completion, F12 go to definition (or Ctrl+click), Shift+F12 references, F1 symbol
information, Alt+Left go back, F8 problems, F2 save, Alt+X exit.
"""

from __future__ import annotations

import sys
from pathlib import Path

from textual import work
from textual.binding import Binding
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.menus import Menu, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe.lsp.session import ServerSpec
from turboframe.ui.app import DesktopApp
from turboframe.ui.editing import EDITOR_COMMANDS, EditorMixin
from turboframe.ui.editor import CodeEditor, EditorWindow
from turboframe.ui.lsp import (
    CM_LSP_BACK, CM_LSP_DEFINITION, CM_LSP_HOVER, CM_LSP_PROBLEMS, CM_LSP_REFERENCES, CM_LSP_RESTART,
    LSP_COMMANDS, LspMixin,
)

HERE = Path(__file__).resolve().parent
BOTTOM = 10  # lines for the References and Problems windows
TOY = ServerSpec("toy", (sys.executable, str(HERE / "toy_server.py")), language="python")


class PythonEditor(CodeEditor):
    SMART_LANGUAGES = frozenset({"python"})  # a server knows it: completion, signatures, Ctrl+click
    INDENT_AFTER = (":",)  # Enter indents one level more after a colon


class PythonWindow(EditorWindow):
    EDITOR = PythonEditor


def key(binding: str, command: int) -> Binding:
    return Binding(binding, f"cmd({int(command)})", show=False, priority=True)


class LspEditor(LspMixin, EditorMixin, DesktopApp):
    TITLE = "Language server"
    EDITOR_WINDOW = PythonWindow
    LSP_SERVERS = (TOY,)
    BINDINGS = [key("f2", Command.SAVE), key("f3", Command.OPEN), key("f12", CM_LSP_DEFINITION),
                key("shift+f12", CM_LSP_REFERENCES), key("f1", CM_LSP_HOVER), key("alt+left", CM_LSP_BACK),
                key("f8", CM_LSP_PROBLEMS), key("alt+x", Command.QUIT)]

    def __init__(self, file: Path) -> None:
        super().__init__()
        self.file = Path(file).resolve()
        self.folder = self.file.parent  # where the server works (lsp_root)

    def init_menu_bar(self) -> Menu:
        return Menu([
            SubMenu("~F~ile", MenuItem("~O~pen...", Command.OPEN, "F3"), MenuItem("~S~ave", Command.SAVE, "F2"),
                    Separator(), MenuItem("E~x~it", Command.QUIT, "Alt+X")),
            SubMenu("~C~ode", MenuItem("Go to ~d~efinition", CM_LSP_DEFINITION, "F12"),
                    MenuItem("Find ~r~eferences", CM_LSP_REFERENCES, "Shift+F12"),
                    MenuItem("~S~ymbol information", CM_LSP_HOVER, "F1"),
                    MenuItem("Go ~b~ack", CM_LSP_BACK, "Alt+Left"), Separator(),
                    MenuItem("~P~roblems", CM_LSP_PROBLEMS, "F8"),
                    MenuItem("R~e~start the server", CM_LSP_RESTART)),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [
            StatusItem("~F12~ Definition", "f12", CM_LSP_DEFINITION), StatusItem("~F1~ Symbol", "f1", CM_LSP_HOVER),
            StatusItem("~F8~ Problems", "f8", CM_LSP_PROBLEMS), StatusItem("~F2~ Save", "f2", Command.SAVE),
            StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def place_editor(self, window) -> None:
        """EditorMixin: an editor takes the desktop above the bottom ten lines (references, problems)."""
        super().place_editor(window)
        size = self.desktop.size
        window.styles.offset = (0, 0)
        window.styles.width, window.styles.height = size.width, size.height - BOTTOM

    def place_lsp_window(self, window) -> None:
        """LspMixin: the References and Problems windows go along the bottom, the editor stays above."""
        super().place_lsp_window(window)
        size = self.desktop.size
        window.styles.offset = (0, size.height - BOTTOM)
        window.styles.width = size.width
        window.styles.height = BOTTOM

    def on_mount(self) -> None:
        self.call_after_refresh(self.start)

    @work
    async def start(self) -> None:
        await self.open_file(self.file)  # LspMixin hears the open and starts the server
        self.hint("Type a name and Ctrl+Space · F12 on a name · Shift+F12 its uses")

    def action_cmd(self, command: int) -> None:
        if not self.dialog_open():
            self.post_message(CommandMessage(command))

    def on_command_message(self, message: CommandMessage) -> None:
        if message.command == Command.QUIT or message.command in LSP_COMMANDS or message.command in EDITOR_COMMANDS:
            message.stop()
            message.prevent_default()
            self.run_command(message.command, message.info)

    @work(group="command")
    async def run_command(self, command: int, info: object = None) -> None:
        if command == Command.QUIT:
            if await self.close_all():
                await self.lsp_shutdown()  # every server stops before the application exits
                self.exit()
        elif not await self.lsp_command(command, info):
            await self.editor_command(command, info)


if __name__ == "__main__":
    LspEditor(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "sample" / "shop.py").run()
