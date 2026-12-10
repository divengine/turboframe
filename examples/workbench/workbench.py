# SPDX-License-Identifier: GPL-3.0-or-later
"""A workbench: a small code editor built from TurboFrame's components, and nothing else.

    python examples/workbench/workbench.py [FOLDER] [--language es]

It shows, in one application:

- the explorer of FOLDER (the last folder opened when none is given): open, create, rename, move and delete
  files; with the ``watch`` extra it follows changes made outside the application;
- editors: New, Open, Save (atomic, asking before overwriting a file changed on disk), Save as, Close, Go to
  line; syntax colours with ``textual[syntax]``;
- Find, Replace and Search again in the editor, Find in files in the folder;
- Go to file and the command palette;
- Run > Run file (a Python file's output in a log window) and Run > Check syntax (in the Output window);
- Options > Colors and Options > Language, kept with the histories and the recent files in one settings file
  (``turboframe.config.JsonStore``: ``~/.config/turboframe-workbench/config.json``, ``%APPDATA%`` on Windows);
- its own texts in English and Spanish (``locale/``), with TurboFrame's;
- in a browser, alone (``--web``) or for several people with accounts (``--web-config FILE``, the hosted mode:
  ``hosted.yaml`` beside it is a sample). Hosted, the folder is the account's workspace, and Run file runs only
  when the server allows programs (in a sandbox).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from textual import work
from textual.binding import Binding
from textual.geometry import Region
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.menus import Menu, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import hosting, i18n, process, web, workspace
from turboframe.config import JsonStore
from turboframe.recent import Recent
from turboframe.ui import history
from turboframe.ui.app import DesktopApp
from turboframe.ui.dialogs import information
from turboframe.ui.editing import CM_GOTO_LINE, EDITOR_COMMANDS, EditorMixin
from turboframe.ui.editor import EditorWindow, LogWindow, OutputWindow
from turboframe.ui.explorer import ExplorerMixin, ExplorerWindow
from turboframe.ui.findfiles import FindInFilesMixin
from turboframe.ui.language import CM_LANGUAGE, LanguageMixin
from turboframe.ui.palette import CM_COMMANDS, CM_GOTO_FILE, PALETTE_COMMANDS, PaletteMixin
from turboframe.ui.searching import CM_FIND, CM_REPLACE, CM_SEARCH_AGAIN, SEARCH_COMMANDS, SearchMixin

HERE = Path(__file__).resolve().parent
APP = "turboframe-workbench"  # the settings' folder

# The application's own texts: its catalogue in locale/ (see the wiki's "Translating Your Application").
# DOMAIN.use() switches them and TurboFrame's together.
DOMAIN = i18n.Domain("workbench", HERE / "locale")
_ = DOMAIN.gettext

# The application's own commands, from Command.USER. TurboFrame's components take FRAMEWORK_COMMANDS
# (Command.USER + 10000 and up), so the two never meet.
CM_FIND_IN_FILES = Command.USER + 1
CM_EXPLORER = Command.USER + 2
CM_RUN = Command.USER + 3
CM_CHECK = Command.USER + 4
CM_TILE = Command.USER + 5
CM_CASCADE = Command.USER + 6
CM_NEXT = Command.USER + 7
CM_COLORS = Command.USER + 8
CM_ABOUT = Command.USER + 9
CM_REOPEN = Command.USER + 20  # + the recent file's index
RECENT_SHOWN = 5
EXPLORER_WIDTH = 30
MINE = {CM_FIND_IN_FILES, CM_EXPLORER, CM_RUN, CM_CHECK, CM_TILE, CM_CASCADE, CM_NEXT, CM_COLORS, CM_ABOUT,
        CM_LANGUAGE, Command.QUIT, *EDITOR_COMMANDS, *SEARCH_COMMANDS, *PALETTE_COMMANDS,
        *range(CM_REOPEN, CM_REOPEN + RECENT_SHOWN)}


def key(binding: str, command: int) -> Binding:
    """A key that runs a command wherever the focus is (priority: before the focused widget's own keys)."""
    return Binding(binding, f"cmd({int(command)})", show=False, priority=True)


class Workbench(LanguageMixin, PaletteMixin, FindInFilesMixin, SearchMixin, EditorMixin, ExplorerMixin,
                DesktopApp):
    """The mixins first, DesktopApp last: each mixin's hooks call super(), so all of them hear an open or a
    save whatever their order."""

    TITLE = "Workbench"
    MASK_HINT = "*.py;*.md"  # Find in files: the example under its file masks
    BINDINGS = [key("f2", Command.SAVE), key("f3", Command.OPEN), key("alt+f3", Command.CLOSE),
                key("ctrl+f", CM_FIND), key("ctrl+l", CM_SEARCH_AGAIN), key("ctrl+g", CM_GOTO_LINE),
                key("f5", CM_FIND_IN_FILES), key("ctrl+p", CM_GOTO_FILE), key("alt+p", CM_COMMANDS),
                key("f4", CM_EXPLORER), key("f6", CM_NEXT), key("f9", CM_RUN), key("alt+x", Command.QUIT)]

    def __init__(self, folder: Path, store=None) -> None:
        # One store for every setting: the colours, the histories, the language, the recent files.
        self.store = store if store is not None else JsonStore(APP)
        self.colors_store = self.store  # Options > Colors (DesktopApp starts in what it keeps)
        self.language_store = self.store  # Options > Language
        self.language_domain = DOMAIN
        history.set_store(self.store)  # the input lines' histories (Find, Open...)
        self.recent = Recent(self.store)
        self.reopen = self.recent.entries("files")[:RECENT_SHOWN]  # File > 1..5, read before the menus are made
        super().__init__()
        self.folder = workspace.path(folder).resolve()  # the explorer's, Find in files' and Go to file's folder
        self.recent.add("folders", self.folder)

    # ------------------------------------------------------------- menus and status line
    def init_menu_bar(self) -> Menu:
        recent = [MenuItem(f"~{n + 1}~ {p.name}", CM_REOPEN + n) for n, p in enumerate(self.reopen)]
        return Menu([
            SubMenu(_("~F~ile"), MenuItem(_("~N~ew"), Command.NEW), MenuItem(_("~O~pen..."), Command.OPEN, "F3"),
                    MenuItem(_("~S~ave"), Command.SAVE, "F2"), MenuItem(_("Save ~a~s..."), Command.SAVE_AS),
                    MenuItem(_("Save a~l~l"), Command.SAVE_ALL), MenuItem(_("~C~lose"), Command.CLOSE, "Alt+F3"),
                    *([Separator(), *recent] if recent else []),
                    Separator(), MenuItem(_("E~x~it"), Command.QUIT, "Alt+X")),
            SubMenu(_("~S~earch"), MenuItem(_("~F~ind..."), CM_FIND, "Ctrl+F"),
                    MenuItem(_("~R~eplace..."), CM_REPLACE), MenuItem(_("~S~earch again"), CM_SEARCH_AGAIN, "Ctrl+L"),
                    Separator(), MenuItem(_("Find in f~i~les..."), CM_FIND_IN_FILES, "F5"),
                    MenuItem(_("Go to fil~e~..."), CM_GOTO_FILE, "Ctrl+P"),
                    MenuItem(_("Go to ~l~ine..."), CM_GOTO_LINE, "Ctrl+G")),
            SubMenu(_("~R~un"), MenuItem(_("~R~un file"), CM_RUN, "F9"), MenuItem(_("~C~heck syntax"), CM_CHECK)),
            SubMenu(_("~O~ptions"), MenuItem(_("~C~olors..."), CM_COLORS), MenuItem(_("~L~anguage..."), CM_LANGUAGE)),
            SubMenu(_("~W~indow"), MenuItem(_("~E~xplorer"), CM_EXPLORER, "F4"), MenuItem(_("~T~ile"), CM_TILE),
                    MenuItem(_("C~a~scade"), CM_CASCADE), MenuItem(_("~N~ext"), CM_NEXT, "F6"),
                    MenuItem(_("~C~ommands..."), CM_COMMANDS, "Alt+P")),
            SubMenu(_("~H~elp"), MenuItem(_("~A~bout..."), CM_ABOUT)),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [
            StatusItem(_("~F2~ Save"), "f2", Command.SAVE), StatusItem(_("~F3~ Open"), "f3", Command.OPEN),
            StatusItem(_("~F5~ Find in files"), "f5", CM_FIND_IN_FILES),
            StatusItem(_("~Ctrl+P~ Go to file"), "ctrl+p", CM_GOTO_FILE), StatusItem(_("~F9~ Run"), "f9", CM_RUN),
            StatusItem(_("~F10~ Menu"), "f10", Command.MENU), StatusItem(_("~Alt+X~ Exit"), "alt+x", Command.QUIT)])]

    # ------------------------------------------------------------- start and commands
    def on_mount(self) -> None:
        self.call_after_refresh(self.start)

    def start(self) -> None:
        explorer = self.show_explorer()
        if explorer is not None:
            size = self.desktop.size
            explorer.styles.offset = (0, 0)
            explorer.styles.width = EXPLORER_WIDTH
            explorer.styles.height = size.height
        self.hint(_("Enter on a file opens it · Ctrl+P go to file · F5 find in files"))

    def action_cmd(self, command: int) -> None:
        if not self.dialog_open():
            self.post_message(CommandMessage(command))

    def on_command_message(self, message: CommandMessage) -> None:
        if message.command in MINE:  # the others (F10, a window's own) are textual-vision's
            message.stop()
            message.prevent_default()
            self.run_command(message.command, message.info)

    @work(group="command")
    async def run_command(self, command: int, info: object = None) -> None:
        """Every command runs here, in a worker: a dialog is awaited (``run_dialog``) as a modal box."""
        if command == Command.QUIT:
            if await self.close_all():  # asks about unsaved changes
                self.exit()
        elif command == CM_FIND_IN_FILES:
            await self.find_in_files()
        elif command == CM_EXPLORER:
            self.show_explorer()
        elif command == CM_RUN:
            await self.run_file()
        elif command == CM_CHECK:
            self.check_syntax()
        elif command == CM_TILE:
            self.arrange()
        elif command == CM_CASCADE:
            self.desktop.cascade(self.editor_region())
        elif command == CM_NEXT:
            self.cycle_windows(forward=True)
        elif command == CM_COLORS:
            await self.choose_colors()
        elif command == CM_ABOUT:
            await self.run_dialog(information(_("About"), _("A workbench made of TurboFrame's components.")))
        elif CM_REOPEN <= command < CM_REOPEN + RECENT_SHOWN:
            await self.open_file(self.reopen[command - CM_REOPEN])
        else:  # each mixin's dispatcher says whether the command was its own
            await self.editor_command(command, info) or await self.search_command(command) \
                or await self.palette_command(command) or await self.language_command(command)

    # ------------------------------------------------------------- the mixins' hooks
    def place_editor(self, window: EditorWindow) -> None:
        """EditorMixin: a new editor goes beside the explorer, the editors tiled there."""
        super().place_editor(window)
        self.call_after_refresh(self.arrange)

    def show_find_results(self, window):
        """FindInFilesMixin: the results beside the explorer too."""
        window = super().show_find_results(window)
        self.call_after_refresh(self.arrange)
        return window

    def after_open(self, window: EditorWindow) -> None:
        super().after_open(window)  # cooperative: the other mixins hear it too
        if window.path is not None:
            self.recent.add("files", window.path)

    def palette_recent_files(self) -> list[str]:
        """PaletteMixin: Go to file lists the files open, then those opened lately, first."""
        shown = super().palette_recent_files()
        for path in self.recent.entries("files"):
            if path.is_relative_to(self.folder):
                rel = path.relative_to(self.folder).as_posix()
                if rel not in shown:
                    shown.append(rel)
        return shown

    # ------------------------------------------------------------- the application's own features
    def editor_region(self) -> Region:
        size = self.desktop.size
        return Region(EXPLORER_WIDTH, 0, max(20, size.width - EXPLORER_WIDTH), size.height)

    def arrange(self) -> None:
        """Window > Tile: the explorer keeps the left; the editors share the top of the rest, side by side, and
        the tool windows (find results, a run's log, the Output) its bottom."""
        region = self.editor_region()
        editors = self.editors()
        tools = [w for w in self.windows() if w is not self.explorer_window() and w not in editors]
        if editors and tools:
            top = region.height * 3 // 5
            self.side_by_side(editors, Region(region.x, region.y, region.width, top))
            self.side_by_side(tools, Region(region.x, region.y + top, region.width, region.height - top))
        else:
            self.side_by_side(editors or tools, region)

    @staticmethod
    def side_by_side(windows: list, region: Region) -> None:
        for n, window in enumerate(windows):
            x = region.x + region.width * n // len(windows)
            window.styles.offset = (x, region.y)
            window.styles.width = region.x + region.width * (n + 1) // len(windows) - x
            window.styles.height = region.height

    async def run_file(self) -> None:
        """Run > Run file: the active editor's Python file, its output line by line in a log window."""
        window = self.active_editor()
        if window is None or window.path is None or window.path.suffix != ".py":
            await self.run_dialog(information(_("Run file"), _("Open a Python file to run it.")))
            return
        if not hosting.programs_allowed():  # a hosted session without a sandbox: said, not tried
            await self.run_dialog(information(_("Run file"), hosting.current().reason()))
            return
        if window.dirty and not await self.save(window):
            return
        log = LogWindow(_("Run: {name}").format(name=window.path.name), number=self.free_number())
        self.insert_window(log)
        self.arrange()
        with self.busy(_("Running")):
            try:
                # a program gets real paths (a hosted workspace's, after the VFS's checks)
                result = await process.run([sys.executable, str(workspace.real(window.path))],
                                           cwd=workspace.real(window.path.parent), on_line=log.add, timeout=60)
                log.add(_("[exit code {code}]").format(code=result.code))
            except TimeoutError:
                log.add(_("[stopped after 60 seconds]"))
            except OSError as exc:
                log.add(_("[cannot run it: {why}]").format(why=exc.strerror or exc))

    def check_syntax(self) -> None:
        """Run > Check syntax: Python compiles the active editor's text; the verdict in the Output window."""
        window = self.active_editor()
        if window is None:
            return
        name = window.path.name if window.path is not None else window.title
        try:
            compile(window.editor.text, name, "exec")
            verdict = _("{name}: no syntax errors.").format(name=name)
        except SyntaxError as exc:
            verdict = _("{name}, line {line}: {error}").format(name=name, line=exc.lineno, error=exc.msg)
            if exc.lineno:
                window.editor.go_to(exc.lineno - 1, max(0, (exc.offset or 1) - 1), 0)
        output = next((w for w in self.windows() if isinstance(w, OutputWindow) and not isinstance(w, LogWindow)),
                      None)
        if output is None:
            output = OutputWindow(number=self.free_number())
            self.insert_window(output)
            self.call_after_refresh(self.arrange)
        output.show(_("Output"), verdict)


def main(argv: list[str] | None = None) -> None:
    args_in = sys.argv[1:] if argv is None else list(argv)
    # --web [HOST:PORT] [--res COLSxROWS|auto]: the same workbench in a browser (the web extra); --web-config FILE:
    # for several people with accounts (the hosted extra too). hosted=True: it runs programs through TurboFrame.
    if web.launch(["workbench", *args_in], title="Workbench", hosted=True):
        return
    parser = argparse.ArgumentParser(prog="workbench", description="A workbench made of TurboFrame's components.",
                                     epilog="--web [HOST:PORT] [--res COLSxROWS|auto] serves it to a web browser "
                                            "(pip install \"turboframe[web]\"); --web-config FILE to several people "
                                            "with accounts (pip install \"turboframe[web,hosted]\").")
    parser.add_argument("folder", nargs="?", type=Path, help="the folder to open (default: the last one)")
    parser.add_argument("--language", help="en, es or auto (kept with Options > Language otherwise)")
    args = parser.parse_args(args_in)
    store = JsonStore(APP)
    # The language first: the menus' texts are made when the application starts.
    DOMAIN.use(i18n.choose_language(env="WORKBENCH_LANGUAGE", setting=store.get("language"))
               if args.language in (None, "auto") else args.language)
    folders = Recent(store).entries("folders")
    folder = args.folder or (folders[0] if folders else Path.cwd())
    if workspace.hosted():  # a hosted session: the account's workspace, whatever was given
        folder = workspace.start()
    Workbench(folder, store).run()


if __name__ == "__main__":
    main()
