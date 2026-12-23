# SPDX-License-Identifier: GPL-3.0-or-later
"""Viewers (#18): a text file of any size, a file's bytes, code read only, Markdown, and the system clipboard.

    python examples/viewers/viewers_desk.py [FILE...] [--demo DIR]   (or ... --web)

Without files it makes a folder of samples (``--demo``, by default a temporary one) and opens them: a log of
200,000 lines, a small binary file, a Python file and a Markdown file.

What to try:

- The log (``big.log``): it opens at once while its lines are counted (the status line says how many); Ctrl+End,
  PgDn and Up move the bar; Search > Find (Ctrl+F) and Search again (Ctrl+L) go through the whole file; Go to
  line (Ctrl+G); the line with Chinese and accented characters keeps its columns.
- The bytes (``sample.bin``): the arrows, Tab between the hexadecimal and the text column. Typing changes
  nothing until Edit > Editing (Ctrl+E); then a hexadecimal digit changes half a byte, Ctrl+Z and Ctrl+Y undo
  and redo, the changed bytes show in another colour and the title gets ``*``. File > Save (F2) writes them;
  the size never changes.
- Shift with the arrows selects; Edit > Copy (or Ctrl+C) copies, also to the system's clipboard: paste it in
  another program.
- File > Open text, Open bytes, Open as code and Open Markdown open other files.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from textual import work
from textual.widgets import MarkdownViewer
from textual_vision.constants import Command
from textual_vision.menus import Menu, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import web
from turboframe.files import FileProblem, read_source
from turboframe.ui.app import DesktopApp
from turboframe.ui.clipboard import ClipboardMixin
from turboframe.ui.commands import CommandDef
from turboframe.ui.dialogs import information, open_file
from turboframe.ui.editor import EditorWindow
from turboframe.ui.hexview import HexView, HexWindow
from turboframe.ui.textview import TextFileView, TextFileWindow
from turboframe.ui.windows import TVWindow

(CM_OPEN_TEXT, CM_OPEN_BYTES, CM_OPEN_CODE, CM_OPEN_MARKDOWN, CM_SAVE, CM_FIND, CM_AGAIN, CM_GOTO, CM_COPY,
 CM_EDITING) = (Command.USER + n for n in range(1, 11))

MARKDOWN = """# Viewers

TurboFrame shows **any text file**, however large, a screen at a time, and a file's *bytes*.

| Viewer | For |
|---|---|
| `TextFileView` | logs and dumps of any size |
| `HexView` | binary files, changed only when asked |
| `MarkdownViewer` | documents (Textual's own) |

```python
window = TextFileWindow(Path("big.log"))
```
"""

PYTHON = '''"""A file shown read only, with its colours."""


def greet(name: str) -> str:
    return f"Hello, {name}!"
'''


def make_samples(folder: Path, lines: int = 200_000) -> list[Path]:
    """The sample files, made once in ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "big.log"
    if not log.exists():
        with open(log, "w", encoding="utf-8") as handle:
            for n in range(lines):
                level = "ERROR" if n % 997 == 0 else "INFO"
                handle.write(f"2026-12-23 10:{n // 6000 % 60:02d}:{n // 100 % 60:02d} {level} request {n} served\n")
                if n == 150_000:
                    handle.write("2026-12-23 10:25:00 WARN 用户 名前 café: wide and accented characters\n")
    binary = folder / "sample.bin"
    if not binary.exists():
        binary.write_bytes(b"TFHX\x00\x01" + bytes(range(256)) * 4 + "texto con eñe".encode("utf-8"))
    code = folder / "greet.py"
    if not code.exists():
        code.write_text(PYTHON, encoding="utf-8")
    document = folder / "README.md"
    if not document.exists():
        document.write_text(MARKDOWN, encoding="utf-8")
    return [log, binary, code, document]


class MarkdownWindow(TVWindow):
    def __init__(self, path: Path) -> None:
        super().__init__(path.name)
        self.viewer = MarkdownViewer(path.read_text(encoding="utf-8"), show_table_of_contents=False)

    def compose_content(self):
        yield self.viewer


class ViewersDesk(ClipboardMixin, DesktopApp):
    TITLE = "Viewers"
    COMMAND_DEFS = [
        CommandDef(CM_OPEN_TEXT, "file.text", "Open ~t~ext...", "f3", "A text file of any size, read only"),
        CommandDef(CM_OPEN_BYTES, "file.bytes", "Open ~b~ytes...", "", "A file's bytes in hexadecimal"),
        CommandDef(CM_OPEN_CODE, "file.code", "Open as ~c~ode...", "", "A source file, read only, with colours"),
        CommandDef(CM_OPEN_MARKDOWN, "file.markdown", "Open ~M~arkdown...", "", "A Markdown document"),
        CommandDef(CM_SAVE, "file.save", "~S~ave bytes", "f2", "Write the bytes changed", scope=HexWindow),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave"),
        CommandDef(CM_COPY, "edit.copy", "~C~opy", "", "The selection, also to the system's clipboard"),
        CommandDef(CM_EDITING, "edit.editing", "~E~diting", "ctrl+e", "Let typing change the bytes",
                   scope=HexWindow, checkable=True),
        CommandDef(CM_FIND, "search.find", "~F~ind...", "ctrl+f", "Find text in the file", scope=TextFileWindow),
        CommandDef(CM_AGAIN, "search.again", "Search ~a~gain", "ctrl+l", "Find the same text again",
                   scope=TextFileWindow),
        CommandDef(CM_GOTO, "search.goto", "~G~o to line...", "ctrl+g", "Go to a line number",
                   scope=TextFileWindow),
    ]

    def __init__(self, paths: list[Path], folder: Path) -> None:
        super().__init__()
        self.paths = paths
        self.folder = folder

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([
            SubMenu("~F~ile", item(CM_OPEN_TEXT), item(CM_OPEN_BYTES), item(CM_OPEN_CODE), item(CM_OPEN_MARKDOWN),
                    Separator(), item(CM_SAVE), Separator(), item(Command.QUIT)),
            SubMenu("~E~dit", item(CM_COPY), item(CM_EDITING)),
            SubMenu("~S~earch", item(CM_FIND), item(CM_AGAIN), item(CM_GOTO)),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_OPEN_TEXT, CM_SAVE, CM_FIND, Command.QUIT)])]

    def on_mount(self) -> None:
        for path in self.paths:
            self.open(path)
        self.call_after_refresh(self.desktop.tile)

    # ------------------------------------------------------------------ opening
    def open(self, path: Path, kind: str | None = None) -> None:
        kind = kind or {".bin": "bytes", ".py": "code", ".md": "markdown"}.get(path.suffix, "text")
        try:
            if kind == "bytes":
                window = HexWindow(path)
            elif kind == "code":
                window = EditorWindow(read_source(path, lf=True), read_only=True)
            elif kind == "markdown":
                window = MarkdownWindow(path)
            else:
                window = TextFileWindow(path)
        except (FileProblem, OSError) as exc:
            self.notify(str(exc), severity="error")
            return
        self.insert_window(window)

    @work(group="dialog", exclusive=True)
    async def open_dialog(self, kind: str) -> None:
        path = await open_file(self, f"Open {kind}", self.folder)
        if path is not None:
            self.open(path, kind)
            self.call_after_refresh(self.desktop.tile)

    # ------------------------------------------------------------------ commands
    def command_checked(self, command: int) -> bool | None:
        if command == CM_EDITING:
            window = self.active_window()
            return isinstance(window, HexWindow) and window.view.editing
        return None

    def on_command_message(self, message) -> None:
        window = self.active_window()
        command = message.command
        openers = {CM_OPEN_TEXT: "text", CM_OPEN_BYTES: "bytes", CM_OPEN_CODE: "code", CM_OPEN_MARKDOWN: "markdown"}
        if command in openers:
            self.open_dialog(openers[command])
        elif command == CM_SAVE and isinstance(window, HexWindow):
            self.save(window)
        elif command == CM_EDITING and isinstance(window, HexWindow):
            window.view.editing = not window.view.editing
        elif command == CM_COPY:
            target = self.focused
            if hasattr(target, "action_copy"):
                target.action_copy()
        elif command in (CM_FIND, CM_AGAIN, CM_GOTO) and isinstance(window, TextFileWindow):
            self.search(window, command)
        else:
            return
        message.prevent_default()

    def save(self, window: HexWindow) -> None:
        try:
            window.document.save()
        except FileProblem as exc:
            self.say_problem(str(exc))
            return
        window.view.refresh_document()
        self.hint(f"{window.document.path.name} saved")

    @work(group="dialog", exclusive=True)
    async def say_problem(self, text: str) -> None:
        await self.run_dialog(information("Viewers", text))

    @work(group="dialog", exclusive=True)
    async def search(self, window: TextFileWindow, command: int) -> None:
        if command == CM_FIND:
            await window.find_dialog()
        elif command == CM_AGAIN:
            await window.search_again()
        else:
            await window.goto_dialog()
        window.view.focus()

    # ------------------------------------------------------------------ the status line
    def on_text_file_view_indexed(self, message: TextFileView.Indexed) -> None:
        state = "" if message.done else ", counting..."
        self.hint(f"{message.lines:,} lines{state}")

    def on_text_file_view_moved(self, message: TextFileView.Moved) -> None:
        self.hint(f"line {message.line + 1:,} of {message.view.index.lines:,}")

    def on_hex_view_moved(self, message: HexView.Moved) -> None:
        view = message.view
        value = view.document.byte(message.offset) if view.document.size else 0
        mode = "editing" if view.editing else "viewing"
        self.hint(f"offset {message.offset:#x} ({message.offset:,}): {value:#04x} = {value}   {mode}")

    def on_hex_view_changed(self, message: HexView.Changed) -> None:
        changes = len(message.view.document.changes)
        self.hint(f"{changes} bytes changed" if changes else ("editing" if message.view.editing else "viewing"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Viewers")
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--demo", type=Path, help="the folder of the samples (by default a temporary one)")
    args, _ = parser.parse_known_args()
    folder = args.demo or Path(tempfile.mkdtemp(prefix="viewers-"))
    paths = args.files or make_samples(folder)
    if not web.launch(title="Viewers"):
        ViewersDesk(paths, args.files[0].parent if args.files else folder).run()


if __name__ == "__main__":
    sys.exit(main())
