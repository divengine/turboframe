# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tools/wiki_shots.py (rasterise, the SVG fixes) and tools/screencast.py (the
# recorder, the captions band, the GIF palette), 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: one tool for both; it drives the tutorial's applications and the examples (examples/).
"""The wiki's screenshots (PNG) and screencasts (GIF), taken from the real applications in examples/.

    python tools/wiki_media.py --out ../turboframe.wiki/images [name ...]

Each shot and each scene starts an application of examples/ (the tutorial's steps, the workbench, the language
server, Git, watching and debugger examples) and drives it with Textual's Pilot: keys, and the commands its menus
send; a few calls only put things in place where keys would take long (a folder unfolded, the cursor on a line,
a file another program changes). Nothing on screen is drawn by hand. A shot exports the
screen as SVG and converts it to PNG with rsvg-convert; a scene records a frame at each step, with how long
it stays and its caption, and ffmpeg makes a GIF with the captions in a band below the screen and a palette
of its own (a text screen has flat colours: no dithering). Nothing is written outside --out and a temporary
folder: the applications' settings go to an in-memory store.

Needs rsvg-convert (librsvg), the Liberation Mono font, and ffmpeg with libass (for the GIFs); for the examples'
pictures, TurboFrame's watch and lsp extras, git, and textual[syntax] (the editors' syntax colours).

Two fixes make the SVG rasterise as the terminal draws it: Liberation Mono advances 12.0px per cell where
Textual lays out 12.2px, hence letter-spacing 0.2px; and librsvg drops a text span's leading no-break space,
hence plain spaces with xml:space="preserve".
"""

from __future__ import annotations

import argparse
import asyncio
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples" / "tutorial"))
sys.path.insert(0, str(ROOT / "examples"))

from textual_vision.events import CommandMessage  # noqa: E402

import step1_hello  # noqa: E402
import step2_windows  # noqa: E402
import step3_dialogs  # noqa: E402
import step4_themes  # noqa: E402
import step5_tasks  # noqa: E402
from turboframe.testing import dialog_ready  # noqa: E402
from turboframe.ui import history, themes  # noqa: E402
from turboframe.ui.colors import ColorsDialog  # noqa: E402
from turboframe.ui.dialogs import FileDialog, SearchDialog  # noqa: E402
from turboframe.ui.diffview import DiffView  # noqa: E402
from turboframe.ui.findfiles import FindResultsWindow  # noqa: E402
from turboframe.ui.history import HistoryList, MemoryStore  # noqa: E402
from turboframe.ui.progress import ProgressDialog, ProgressScreen  # noqa: E402
from turboframe.ui.windows import LocationsWindow  # noqa: E402

SIZE = (100, 30)
TITLE = "TurboFrame"
OUT = Path()
WORK = Path()
FONT = "Liberation Sans"


# ------------------------------------------------------------------ drawing
def rasterise(svg: str, png: Path) -> None:
    """Textual's SVG screenshot as a PNG, drawn as the terminal draws it (see above)."""
    svg = re.sub(r'font-family:[^;"]*', "font-family: Liberation Mono; letter-spacing: 0.2px", svg)
    svg = svg.replace("&#160;", " ").replace("<svg ", '<svg xml:space="preserve" ', 1)
    tmp = WORK / (png.stem + ".svg")
    tmp.write_text(svg, encoding="utf-8")
    subprocess.run(["rsvg-convert", str(tmp), "-o", str(png)], check=True)


async def settle(pilot, n: int = 6) -> None:
    for _ in range(n):
        await pilot.pause()


async def until(pilot, pred, tries: int = 200) -> None:
    for _ in range(tries):
        if pred():
            return
        await pilot.pause(0.05)
    raise SystemExit(f"timed out waiting for the application: {pred}")


def save(app, name: str) -> None:
    """The screen as an 8-bit PNG: a text screen has few colours, so a palette of its own loses nothing."""
    full = WORK / f"{name}-full.png"
    rasterise(app.export_screenshot(title=TITLE), full)
    out = OUT / f"{name}.png"
    ffmpeg("-i", str(full), "-vf", "split[a][b];[a]palettegen=max_colors=96:stats_mode=full[p];"
           "[b][p]paletteuse=dither=none", str(out))
    print("saved", out.name, f"{out.stat().st_size // 1024} KiB")


def command(app, value: int) -> None:
    app.post_message(CommandMessage(value))


def fresh() -> MemoryStore:
    store = MemoryStore()
    history.set_store(store)
    DiffView.store = store
    return store


def git_project(folder: Path) -> Path:
    """A small repository with a change in its working tree, for the git and diff pictures."""
    def run(*args: str) -> None:
        subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)

    (folder / "src").mkdir(parents=True)
    (folder / "src" / "shop.py").write_text(
        'def total(items):\n    """The sum of the prices."""\n    return sum(i.price for i in items)\n\n\n'
        'def label(item):\n    return item.name\n', encoding="utf-8")
    (folder / "src" / "tax.py").write_text("RATE = 0.21\n", encoding="utf-8")
    run("init", "-q", "-b", "main")
    run("config", "user.email", "docs@example.org")
    run("config", "user.name", "Docs")
    run("add", ".")
    run("commit", "-q", "-m", "first")
    (folder / "src" / "shop.py").write_text(
        'def total(items, tax=0.0):\n    """The sum of the prices, with the tax."""\n'
        '    return sum(i.price for i in items) * (1 + tax)\n\n\ndef label(item):\n    return item.name.title()\n',
        encoding="utf-8")
    return folder


async def desk_of_four(app, pilot) -> None:
    """Step 4's desktop with four windows, tiled: the roles, a source file, a note and the files."""
    await until(pilot, lambda: app.windows())
    app.open_file(ROOT / "examples" / "tutorial" / "step1_hello.py")
    command(app, step2_windows.CM_NEW)
    command(app, step2_windows.CM_FILES)
    await until(pilot, lambda: len(app.windows()) >= 4 and app.query(LocationsWindow)
                and app.query_one(LocationsWindow).items)
    app.desktop.tile()
    await settle(pilot, 10)


# ------------------------------------------------------------------ shots (PNG)
async def shot_hello() -> None:
    app = step1_hello.Hello()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        save(app, "hello")


async def shot_windows() -> None:
    app = step2_windows.Windows()
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: len(app.windows()) == 2)
        command(app, step2_windows.CM_FILES)
        await until(pilot, lambda: app.query(LocationsWindow) and app.query_one(LocationsWindow).items)
        app.desktop.tile()
        files = app.query_one(LocationsWindow)
        files.list.focus()
        await pilot.press(*"step")
        await settle(pilot, 10)
        save(app, "windows")
        await pilot.press("escape", "escape", "f10", "right")
        await settle(pilot)
        save(app, "menus")


async def shot_dialogs() -> None:
    store = fresh()
    store.save({"history": {"find": ["JsonStore", "def find", "run_dialog"]}})
    app = step3_dialogs.Dialogs(store)
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: app.windows())
        await settle(pilot, 10)
        command(app, step3_dialogs.CM_FIND)
        await until(pilot, lambda: dialog_ready(app) and app.screen.query(SearchDialog))
        await settle(pilot)
        save(app, "find-dialog")
        await pilot.press("down")
        await until(pilot, lambda: app.screen.query(HistoryList))
        await settle(pilot)
        save(app, "history")
        await pilot.press("escape", "escape")
        await settle(pilot)
        command(app, step3_dialogs.CM_OPEN)
        await until(pilot, lambda: dialog_ready(app) and app.screen.query(FileDialog))
        await settle(pilot, 10)
        save(app, "file-dialog")
        await pilot.press("escape")
        await settle(pilot)
        command(app, step3_dialogs.CM_ABOUT)
        await until(pilot, lambda: dialog_ready(app))
        await settle(pilot)
        save(app, "message-box")


async def shot_themes() -> None:
    store = fresh()
    app = step4_themes.Themes(store)
    async with app.run_test(size=SIZE) as pilot:
        await desk_of_four(app, pilot)
        save(app, "desktop")
        for name in ("free-pascal", "modern-dark", "phosphor-amber", "phosphor-green"):
            app.theme = name
            await settle(pilot, 8)
            save(app, f"theme-{name}")
        app.theme = themes.DEFAULT
        await settle(pilot)
        command(app, step4_themes.CM_COLORS)
        await until(pilot, lambda: dialog_ready(app) and app.screen.query(ColorsDialog))
        await settle(pilot)
        save(app, "colors-dialog")


async def shot_tasks() -> None:
    fresh()
    with tempfile.TemporaryDirectory() as folder:
        root = git_project(Path(folder))
        app = step5_tasks.Tasks(MemoryStore(), root=ROOT)
        app.root = ROOT  # Count lines: TurboFrame's own sources
        async with app.run_test(size=SIZE) as pilot:
            await settle(pilot)
            command(app, step5_tasks.CM_COUNT)
            await until(pilot, lambda: app.screen.query(ProgressDialog)
                        and (app.screen.query_one(ProgressDialog).fraction or 0) > 0.5)
            save(app, "progress")
            await until(pilot, lambda: app.counted is not None)
            await until(pilot, lambda: not isinstance(app.screen, ProgressScreen))
            command(app, step5_tasks.CM_RUN)
            await until(pilot, lambda: any("exit code" in i.text for w in app.query(LocationsWindow) for i in w.items))
            app.root = root
            command(app, step5_tasks.CM_CHANGES)
            await until(pilot, lambda: app.query(step5_tasks.DiffWindow) and app.query_one(DiffView).rows)
            view = app.query_one(DiffView)
            view.focus()
            await settle(pilot, 8)
            save(app, "diff")
            await pilot.press("s")
            await settle(pilot, 8)
            save(app, "diff-side-by-side")
            await pilot.press("s")


SHOTS = {"hello": shot_hello, "windows": shot_windows, "dialogs": shot_dialogs, "themes": shot_themes,
         "tasks": shot_tasks}


# ------------------------------------------------------------------ scenes (GIF)
@dataclass
class Recorder:
    """The frames of a scene, each with its time on screen, and the captions."""

    app: object
    pilot: object
    frames: list[list] = field(default_factory=list)  # [png, seconds, svg]
    captions: list[list] = field(default_factory=list)  # [start, end, text]
    time: float = 0.0

    async def snap(self, seconds: float, settle_first: int = 4) -> None:
        await settle(self.pilot, settle_first)
        svg = self.app.export_screenshot(title=TITLE)
        if self.frames and self.frames[-1][2] == svg:
            self.frames[-1][1] += seconds
        else:
            png = WORK / f"f{len(self.frames):04d}.png"
            rasterise(svg, png)
            self.frames.append([png, seconds, svg])
        self.time += seconds

    async def press(self, *keys: str, hold: float = 0.7) -> None:
        for key in keys:
            await self.pilot.press(key)
            await self.snap(hold)

    async def type(self, text: str, per: float = 0.14) -> None:
        for char in text:
            await self.pilot.press(char)
            await self.snap(per, 3)

    async def until(self, pred, step: float = 0.2, tries: int = 100) -> None:
        for _ in range(tries):
            if pred():
                return
            await self.snap(step, 2)
        raise SystemExit(f"timed out waiting for the application: {pred}")

    def caption(self, text: str) -> None:
        if self.captions and self.captions[-1][1] is None:
            self.captions[-1][1] = self.time
        self.captions.append([self.time, None, text])

    def finish(self) -> None:
        if self.captions and self.captions[-1][1] is None:
            self.captions[-1][1] = self.time


async def scene_windows(rec_make) -> Recorder:
    app = step2_windows.Windows()
    async with app.run_test(size=SIZE) as pilot:
        rec = rec_make(app, pilot)
        await until(pilot, lambda: len(app.windows()) == 2)
        rec.caption("A desktop of numbered windows")
        await rec.snap(1.6)
        rec.caption("F4: a new window, numbered")
        await rec.press("f4", hold=1.2)
        rec.caption("Alt+1 brings window 1 to the front")
        await rec.press("alt+1", hold=1.2)
        rec.caption("F6 cycles through the windows")
        await rec.press("f6", "f6", hold=1.0)
        rec.caption("Window > Tile")
        await rec.press("alt+w", hold=0.9)
        await rec.press("t", hold=1.4)
        rec.caption("F3: a list of files; type to filter it")
        await rec.press("f3", hold=1.0)
        await rec.type("step")
        await rec.snap(1.0)
        await rec.type("3")
        await rec.snap(1.4)
        rec.caption("Enter goes to the place")
        await rec.press("enter", hold=1.8)
        rec.finish()
        return rec


async def scene_menus(rec_make) -> Recorder:
    app = step3_dialogs.Dialogs(fresh())
    async with app.run_test(size=SIZE) as pilot:
        rec = rec_make(app, pilot)
        await until(pilot, lambda: app.windows())
        rec.caption("F10 opens the menu bar")
        await rec.snap(1.0)
        await rec.press("f10", hold=1.2)
        rec.caption("Arrows move through the menus")
        await rec.press("right", "right", "right", hold=0.9)
        await rec.press("escape", "escape", hold=0.6)
        rec.caption("Alt+F opens File directly: the hotkey is the letter shown")
        await rec.press("alt+f", hold=1.4)
        rec.caption("A letter runs its item: R, Rename window")
        await rec.press("r", hold=1.2)
        await rec.until(lambda: dialog_ready(app))
        await rec.snap(0.6)
        await rec.press("end", hold=0.3)
        await rec.type(" (renamed)", per=0.1)
        await rec.press("enter", hold=1.8)
        rec.finish()
        return rec


async def scene_dialogs(rec_make) -> Recorder:
    store = fresh()
    store.save({"history": {"find": ["run_dialog", "def find"]}})
    app = step3_dialogs.Dialogs(store)
    async with app.run_test(size=SIZE) as pilot:
        rec = rec_make(app, pilot)
        await until(pilot, lambda: app.windows())
        await settle(pilot, 10)
        rec.caption("Edit > Find: a dialog with options and a history")
        await rec.snap(1.0)
        command(app, step3_dialogs.CM_FIND)
        await rec.until(lambda: dialog_ready(app) and app.screen.query(SearchDialog))
        await rec.snap(1.0)
        rec.caption("Down opens what was searched before")
        await rec.press("down", hold=1.4)
        rec.caption("Type to filter it, Enter to take one")
        await rec.type("run")
        await rec.snap(0.8)
        await rec.press("enter", hold=1.0)
        rec.caption("Enter in the line presses OK: found, and selected")
        await rec.press("enter", hold=2.0)
        rec.caption("File > Open: files and folders, with their history too")
        command(app, step3_dialogs.CM_OPEN)
        await rec.until(lambda: dialog_ready(app) and app.screen.query(FileDialog))
        await rec.snap(1.4)
        await rec.press("tab", hold=0.6)
        await rec.press("down", "down", hold=0.6)
        await rec.press("enter", hold=1.8)
        rec.finish()
        return rec


async def scene_themes(rec_make) -> Recorder:
    store = fresh()
    app = step4_themes.Themes(store)
    async with app.run_test(size=SIZE) as pilot:
        rec = rec_make(app, pilot)
        await desk_of_four(app, pilot)
        rec.caption("Options > Colors: every theme, previewed as you reach it")
        await rec.snap(1.2)
        command(app, step4_themes.CM_COLORS)
        await rec.until(lambda: dialog_ready(app) and app.screen.query(ColorsDialog))
        await rec.snap(1.0)
        app.screen.query_one(ColorsDialog).themes.focus()
        for _ in range(8):
            await rec.press("down", hold=1.1)
        await rec.press("up", "up", "up", "up", "up", "up", hold=0.9)
        rec.caption("OK keeps it, for the next start too")
        await rec.press("enter", hold=2.0)
        rec.finish()
        return rec


async def scene_progress(rec_make) -> Recorder:
    fresh()
    app = step5_tasks.Tasks(MemoryStore(), root=ROOT)
    async with app.run_test(size=SIZE) as pilot:
        rec = rec_make(app, pilot)
        await settle(pilot)
        rec.caption("Run > Count lines: a job under the progress box")
        await rec.snap(1.0)
        await rec.press("alt+r", hold=1.0)
        await rec.press("c", hold=0.3)
        await rec.until(lambda: app.counted is not None, step=0.15)
        rec.caption("Its verdict; any key closes it (a success closes by itself)")
        await rec.snap(2.0)
        await rec.until(lambda: not isinstance(app.screen, ProgressScreen))
        rec.caption("Run > Python's version: a command's output, line by line")
        await rec.press("alt+r", hold=0.8)
        await rec.press("p", hold=0.3)
        await rec.until(lambda: any("exit code" in i.text for w in app.query(LocationsWindow) for i in w.items))
        await rec.snap(2.2)
        rec.finish()
        return rec


SCENES = {"windows": scene_windows, "menus": scene_menus, "dialogs": scene_dialogs, "themes": scene_themes,
          "progress": scene_progress}


# ------------------------------------------------------------------ v0.2.0: the example applications
# The workbench, the language server, Git, watching and the debugger windows (examples/*/). Each runs on a small
# project made in a temporary folder named like a real one ("shop"), so no path of this machine is on screen.
WIDE = (110, 32)


def shop_project(folder: Path) -> Path:
    """A small Python project for the workbench's pictures."""
    root = folder / "shop"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src" / "shop.py").write_text(
        '"""A small shop: items, a basket and its total."""\n\nfrom tax import RATE\n\n\n'
        'class Item:\n    def __init__(self, name, price):\n        self.name = name\n        self.price = price\n\n\n'
        'def subtotal(items):\n    return sum(item.price for item in items)\n\n\n'
        'def total(items, discount=0.0):\n    # TODO: round to cents\n'
        '    return subtotal(items) * (1 + RATE) * (1 - discount)\n\n\n'
        'if __name__ == "__main__":\n    basket = [Item("tea", 3.5), Item("cake", 4.25)]\n'
        '    print(f"Total: {total(basket):.2f}")\n', encoding="utf-8")
    (root / "src" / "tax.py").write_text('"""The tax rate."""\n\nRATE = 0.21\n', encoding="utf-8")
    (root / "tests" / "test_shop.py").write_text(
        "from shop import Item, total\n\n\ndef test_total():\n    assert round(total([Item('tea', 1.0)]), 2) == 1.21\n",
        encoding="utf-8")
    (root / "README.md").write_text("# Shop\n\nA small shop: `python src/shop.py` prints a basket's total.\n",
                                    encoding="utf-8")
    return root


def examples_module(name: str, folder: str):
    path = str(ROOT / "examples" / folder)
    if path not in sys.path:
        sys.path.insert(0, path)
    return __import__(name)


async def open_in_tree(pilot, app, *names: str) -> None:
    """Open files from the explorer as a person does: the bar down to the name, Enter."""
    tree = app.explorer_window().explorer_tree
    for name in names:
        tree.focus()
        await until(pilot, lambda: tree.cursor_node is not None)
        for _ in range(40):
            node = tree.cursor_node
            if node is not None and str(node.label).strip().endswith(name):
                break
            await pilot.press("down")
            await settle(pilot, 2)
        await pilot.press("enter")
        await until(pilot, lambda n=name: any(w.path is not None and w.path.name == n for w in app.editors()))
        await settle(pilot, 4)


async def workbench_ready(pilot, app, root: Path) -> None:
    await until(pilot, lambda: app.explorer_window() is not None)
    tree = app.explorer_window().explorer_tree
    await until(pilot, lambda: tree.root.children)
    for node in tree.root.children:  # src and tests unfolded
        if node.data is not None and Path(node.data.path).is_dir():
            node.expand()
    await settle(pilot, 10)


async def shot_workbench() -> None:
    wb = examples_module("workbench", "workbench")
    from turboframe.ui.palette import PaletteDialog
    with tempfile.TemporaryDirectory() as folder:
        root = shop_project(Path(folder))
        app = wb.Workbench(root, MemoryStore())
        async with app.run_test(size=WIDE) as pilot:
            await workbench_ready(pilot, app, root)
            await open_in_tree(pilot, app, "shop.py", "README.md")
            command(app, wb.CM_FIND_IN_FILES)
            await until(pilot, lambda: dialog_ready(app))
            save(app, "workbench-find-in-files")
            await pilot.press(*"total", "enter")
            await until(pilot, lambda: app.query(FindResultsWindow))
            await settle(pilot, 12)
            save(app, "workbench")
            command(app, wb.CM_GOTO_FILE)
            await until(pilot, lambda: dialog_ready(app) and app.screen.query(PaletteDialog))
            await pilot.press(*"ta")
            await settle(pilot, 8)
            save(app, "palette-files")
            await pilot.press("escape")
            await settle(pilot)
            command(app, wb.CM_COMMANDS)
            await until(pilot, lambda: dialog_ready(app) and app.screen.query(PaletteDialog))
            await pilot.press(*"save")
            await settle(pilot, 8)
            save(app, "palette-commands")
            await pilot.press("escape")
            await settle(pilot)
            shop = next(w for w in app.editors() if w.path.name == "shop.py")
            app.raise_window(shop)
            shop.editor.focus()
            await settle(pilot)
            command(app, wb.CM_RUN)
            await until(pilot, lambda: any("exit code" in line for w in app.query(wb.LogWindow) for line in w.lines))
            command(app, wb.CM_CHECK)
            await until(pilot, lambda: [w for w in app.query(wb.OutputWindow) if not isinstance(w, wb.LogWindow)])
            await settle(pilot, 12)
            save(app, "output-and-log")
            tree = app.explorer_window().explorer_tree
            tree.focus()
            await settle(pilot)
            await pilot.press("alt+f10")
            await settle(pilot, 8)
            save(app, "explorer-local-menu")


async def shot_workbench_spanish() -> None:
    wb = examples_module("workbench", "workbench")
    from turboframe.ui.language import LanguageDialog
    wb.DOMAIN.use("es")
    try:
        with tempfile.TemporaryDirectory() as folder:
            root = shop_project(Path(folder))
            app = wb.Workbench(root, MemoryStore())
            async with app.run_test(size=WIDE) as pilot:
                await workbench_ready(pilot, app, root)
                await open_in_tree(pilot, app, "shop.py")
                await pilot.press("alt+b")
                await settle(pilot, 8)
                save(app, "workbench-spanish")
                await pilot.press("escape", "escape")
                await settle(pilot)
                command(app, wb.CM_LANGUAGE)
                await until(pilot, lambda: dialog_ready(app) and app.screen.query(LanguageDialog))
                await settle(pilot)
                save(app, "language-dialog")
    finally:
        wb.DOMAIN.use("en")


def lsp_project(folder: Path) -> Path:
    root = folder / "shop"
    root.mkdir()
    shutil.copy(ROOT / "examples" / "lsp" / "sample" / "shop.py", root / "shop.py")
    return root / "shop.py"


async def lsp_ready(pilot, app) -> object:
    await until(pilot, lambda: app.editors() and app.editors()[0].editor.diagnostics, tries=600)
    window = app.editors()[0]
    await settle(pilot, 8)
    return window


async def shot_lsp() -> None:
    le = examples_module("lsp_editor", "lsp")
    from turboframe.ui.completion import CompletionPopup
    from turboframe.ui.lsp import CM_LSP_PROBLEMS, CM_LSP_REFERENCES, ProblemsWindow, ReferencesWindow
    with tempfile.TemporaryDirectory() as folder:
        app = le.LspEditor(lsp_project(Path(folder)))
        async with app.run_test(size=WIDE) as pilot:
            window = await lsp_ready(pilot, app)
            editor = window.editor
            editor.focus()
            editor.go_to(11, 6)  # subtotal, where it is defined
            command(app, CM_LSP_REFERENCES)
            await until(pilot, lambda: app.query(ReferencesWindow) and app.query_one(ReferencesWindow).items, tries=600)
            await settle(pilot, 10)
            save(app, "lsp-references")
            command(app, CM_LSP_PROBLEMS)
            await until(pilot, lambda: app.query(ProblemsWindow) and app.query_one(ProblemsWindow).items, tries=600)
            editor.focus()
            editor.go_to(16, 6)
            await settle(pilot, 12)
            save(app, "lsp-problems")
            for found in (*app.query(ReferencesWindow), *app.query(ProblemsWindow)):
                found.remove()
            editor.focus()
            editor.go_to(23, 0)
            await pilot.press("end", "enter", *"print(sub")
            await pilot.press("ctrl+space")
            await until(pilot, lambda: app.screen.query(CompletionPopup), tries=600)
            await settle(pilot, 30)
            save(app, "completion")
            await pilot.press("enter")
            await pilot.press(*"(bas")
            await until(pilot, lambda: app.screen.query(CompletionPopup), tries=600)
            await settle(pilot, 30)
            save(app, "signature")


async def shot_git() -> None:
    gd = examples_module("git_desk", "git")
    from turboframe.ui.git import CM_GIT_BLAME, CM_GIT_BRANCHES, CM_GIT_CHANGES, CM_GIT_HISTORY
    with tempfile.TemporaryDirectory() as folder:
        root = gd.demo_repository(Path(folder) / "shop")
        app = gd.GitDesk(root, MemoryStore())
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: app.git_state is not None, tries=600)
            await settle(pilot, 10)
            for name, cm in (("git-changes", CM_GIT_CHANGES), ("git-history", CM_GIT_HISTORY),
                             ("git-branches", CM_GIT_BRANCHES)):
                command(app, cm)
                await until(pilot, lambda: len(app.git_windows()) >= 1 and app.active_window() in app.git_windows())
                await settle(pilot, 20)
                save(app, name)
                for window in app.git_windows():
                    window.remove()
                await settle(pilot, 6)
            await app.open_file(root / "src" / "shop.py")
            await settle(pilot, 10)
            command(app, CM_GIT_BLAME)
            await until(pilot, lambda: any(type(w).__name__ == "BlameWindow" for w in app.windows()), tries=600)
            await settle(pilot, 20)
            save(app, "git-blame")


async def shot_watch() -> None:
    wf = examples_module("watch_folder", "watch")
    with tempfile.TemporaryDirectory() as folder:
        root = shop_project(Path(folder))
        app = wf.WatchDesk(root)
        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: app.log_window.lines)
            await workbench_ready(pilot, app, root)  # src and tests unfolded: they are watched
            (root / "src" / "discounts.py").write_text("RATES = {}\n", encoding="utf-8")
            await until(pilot, lambda: len(app.log_window.lines) >= 2, tries=400)
            (root / "CHANGELOG.md").write_text("# Changes\n", encoding="utf-8")
            await until(pilot, lambda: len(app.log_window.lines) >= 3, tries=400)
            await settle(pilot, 20)
            save(app, "watch")


async def shot_console() -> None:
    """Two consoles side by side: git's log in the shell, and Python's REPL. bash without its start-up files and
    with a plain prompt, so the picture shows nothing of the machine it was taken on."""
    import os

    from turboframe.ui.console import CM_NEW_CONSOLE, ConsoleWindow

    cd = examples_module("console_desk", "console")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "shop"
        root.mkdir()
        git_project(root)
        for message in ("Tax on totals", "Labels in title case"):
            subprocess.run(["git", "commit", "-q", "-am", message], cwd=root, check=True, capture_output=True)
            (root / "src" / "tax.py").write_text(f"RATE = 0.21  # {message}\n", encoding="utf-8")
        os.environ["PS1"] = "shop$ "
        app = cd.ConsoleDesk(root, ["bash", "--noprofile", "--norc"])

        def consoles():
            return [w for w in app.windows() if isinstance(w, ConsoleWindow) and w.view.session]

        async def type_in(window, text: str, shown: str) -> None:
            window.view.focus()
            for char in text:
                await pilot.press("enter" if char == "\n" else ("space" if char == " " else char))
            await until(pilot, lambda: shown in window.view.session.emulator.text(), tries=400)

        async with app.run_test(size=WIDE) as pilot:
            await until(pilot, lambda: len(consoles()) == 1, tries=400)
            command(app, CM_NEW_CONSOLE)
            await until(pilot, lambda: len(consoles()) == 2, tries=400)
            await settle(pilot, 10)
            first, second = consoles()
            await until(pilot, lambda: "shop$" in first.view.session.emulator.text(), tries=400)
            await type_in(first, "git log --oneline --graph --decorate --color\n", "first")
            await type_in(first, "ls src\n", "tax.py")
            await type_in(second, "python3 -q\n", ">>>")
            await type_in(second, "[n * n for n in range(12)]\n", "121]")
            await type_in(second, "import sys; sys.version_info[:2]\n", "(3,")
            await settle(pilot, 20)
            save(app, "console")


async def shot_debugger() -> None:
    pm = examples_module("post_mortem", "debugger")
    app = pm.PostMortem(ROOT / "examples" / "debugger" / "sample" / "average.py")
    async with app.run_test(size=WIDE) as pilot:
        await until(pilot, lambda: app.frames and app.editors(), tries=600)
        await until(pilot, lambda: app.focused is app.stack.list)
        await pilot.press("down", "enter")
        await until(pilot, lambda: "name = 'nights'" in app.variables.lines)
        await settle(pilot, 12)
        save(app, "debugger")


# ------------------------------------------------------------------ v0.2.0 scenes (GIF)
async def scene_workbench(rec_make) -> Recorder:
    wb = examples_module("workbench", "workbench")
    from turboframe.ui.palette import PaletteDialog
    with tempfile.TemporaryDirectory() as folder:
        root = shop_project(Path(folder))
        app = wb.Workbench(root, MemoryStore())
        async with app.run_test(size=WIDE) as pilot:
            rec = rec_make(app, pilot)
            await workbench_ready(pilot, app, root)
            rec.caption("The workbench: the explorer, editors, search, settings kept")
            await rec.snap(1.6)
            rec.caption("Enter on a file in the explorer opens it beside the tree")
            tree = app.explorer_window().explorer_tree
            tree.focus()
            for _ in range(10):
                node = tree.cursor_node
                if node is not None and str(node.label).strip().endswith("shop.py"):
                    break
                await rec.press("down", hold=0.4)
            await rec.press("enter", hold=1.4)
            await rec.until(lambda: app.editors())
            rec.caption("Edit: the window says it has unsaved changes")
            editor = app.editors()[0].editor
            editor.go_to(2, 0)  # the start of "from tax import RATE"
            await rec.type("import math")
            await rec.press("enter", hold=1.0)
            rec.caption("F2 saves it, atomically")
            await rec.press("f2", hold=1.4)
            rec.caption("Ctrl+P: go to a file by typing a few letters of its name")
            await rec.press("ctrl+p", hold=0.8)
            await rec.until(lambda: dialog_ready(app) and app.screen.query(PaletteDialog))
            await rec.type("tax")
            await rec.snap(1.0)
            await rec.press("enter", hold=1.4)
            rec.caption("F5: find in files, with a results window")
            await rec.press("f5", hold=0.8)
            await rec.until(lambda: dialog_ready(app))
            await rec.type("RATE")
            await rec.press("enter", hold=1.8)
            rec.caption("F9 runs the file: its output, line by line")
            shop = next(w for w in app.editors() if w.path.name == "shop.py")
            app.raise_window(shop)
            shop.editor.focus()
            await rec.snap(0.6)
            await rec.press("f9", hold=0.6)
            await rec.until(lambda: any("exit code" in line for w in app.query(wb.LogWindow) for line in w.lines))
            await rec.snap(2.2)
            rec.finish()
            return rec


async def scene_lsp(rec_make) -> Recorder:
    le = examples_module("lsp_editor", "lsp")
    from turboframe.ui.completion import CompletionPopup
    from turboframe.ui.lsp import ReferencesWindow
    with tempfile.TemporaryDirectory() as folder:
        app = le.LspEditor(lsp_project(Path(folder)))
        async with app.run_test(size=WIDE) as pilot:
            rec = rec_make(app, pilot)
            window = await lsp_ready(pilot, app)
            editor = window.editor
            rec.caption("A language server in the editor: its warning drawn in the text")
            editor.focus()
            editor.go_to(16, 6)
            await rec.snap(1.8)
            rec.caption("Completion as you type, the documentation beside it")
            editor.go_to(23, 0)
            await rec.press("end", "enter", hold=0.4)
            await rec.type("print(sub")
            await rec.press("ctrl+space", hold=0.4)
            await rec.until(lambda: app.screen.query(CompletionPopup))
            await rec.snap(1.6)
            rec.caption("A call's signature, its parameter marked")
            await rec.press("enter", hold=0.6)
            await rec.type("(bas")
            await rec.snap(1.8)
            await rec.press("escape", hold=0.3)
            await rec.press("escape", hold=0.3)
            rec.caption("F12 goes to a definition")
            editor.go_to(17, 12)
            await rec.snap(0.8)
            await rec.press("f12", hold=1.6)
            rec.caption("Shift+F12 lists its uses; Enter goes to one")
            await rec.press("shift+f12", hold=0.6)
            await rec.until(lambda: app.query(ReferencesWindow) and app.query_one(ReferencesWindow).items)
            await rec.snap(2.0)
            rec.finish()
            return rec


async def scene_git(rec_make) -> Recorder:
    gd = examples_module("git_desk", "git")
    from turboframe.ui.git import GitChangesWindow, GitHistoryWindow
    with tempfile.TemporaryDirectory() as folder:
        root = gd.demo_repository(Path(folder) / "shop")
        app = gd.GitDesk(root, MemoryStore())
        async with app.run_test(size=WIDE) as pilot:
            rec = rec_make(app, pilot)
            await until(pilot, lambda: app.git_state is not None, tries=600)
            await settle(pilot, 10)
            rec.caption("The explorer marks what git sees changed")
            await rec.snap(1.6)
            rec.caption("Alt+G: Changes, the diff of the file under the bar")
            await rec.press("alt+g", hold=0.6)
            await rec.until(lambda: app.query(GitChangesWindow))
            await rec.snap(1.8)
            await rec.press("down", hold=1.2)
            rec.caption("Alt+H: History, each commit with what it changed")
            await rec.press("alt+h", hold=0.6)
            await rec.until(lambda: app.query(GitHistoryWindow))
            await rec.snap(1.6)
            await rec.press("down", hold=1.6)
            rec.finish()
            return rec


async def scene_watch(rec_make) -> Recorder:
    wf = examples_module("watch_folder", "watch")
    with tempfile.TemporaryDirectory() as folder:
        root = shop_project(Path(folder))
        app = wf.WatchDesk(root)
        async with app.run_test(size=WIDE) as pilot:
            rec = rec_make(app, pilot)
            await until(pilot, lambda: app.log_window.lines)
            await workbench_ready(pilot, app, root)
            rec.caption("Another program changes the folder...")
            await rec.snap(1.4)
            (root / "src" / "discounts.py").write_text("RATES = {}\n", encoding="utf-8")
            await rec.until(lambda: len(app.log_window.lines) >= 2, step=0.2, tries=200)
            rec.caption("...and the explorer shows it: only that folder is read again")
            await rec.snap(1.8)
            (root / "notes.md").write_text("# Notes\n", encoding="utf-8")
            await rec.until(lambda: len(app.log_window.lines) >= 3, step=0.2, tries=200)
            await rec.snap(1.4)
            rec.caption("A file renamed or deleted elsewhere moves or goes")
            (root / "notes.md").rename(root / "TODO.md")
            await rec.until(lambda: len(app.log_window.lines) >= 4, step=0.2, tries=200)
            await rec.snap(1.4)
            (root / "tests" / "test_shop.py").unlink()
            await rec.until(lambda: len(app.log_window.lines) >= 5, step=0.2, tries=200)
            await rec.snap(2.0)
            rec.finish()
            return rec


async def scene_debugger(rec_make) -> Recorder:
    pm = examples_module("post_mortem", "debugger")
    app = pm.PostMortem(ROOT / "examples" / "debugger" / "sample" / "average.py")
    async with app.run_test(size=WIDE) as pilot:
        rec = rec_make(app, pilot)
        await until(pilot, lambda: app.frames and app.editors(), tries=600)
        await until(pilot, lambda: app.focused is app.stack.list)
        rec.caption("A program failed: the call stack where it did, innermost first")
        await rec.snap(2.0)
        rec.caption("Enter on a call: its variables, and its line in the editor")
        for _ in range(2):
            await rec.press("down", hold=0.5)
            await rec.press("enter", hold=1.6)
        await rec.press("up", hold=0.5)
        await rec.press("enter", hold=1.8)
        rec.finish()
        return rec


async def shot_palettes() -> None:
    """The six window palettes (examples/palettes.py) in four themes, the red window active."""
    import palettes

    app = palettes.Palettes(themes.DEFAULT)
    async with app.run_test(size=(120, 36)) as pilot:
        await settle(pilot, 10)
        app.raise_window(next(w for w in app.windows() if w.palette == "red"))
        await settle(pilot)
        for name in ("turbo-pascal", "free-pascal", "modern-dark", "phosphor-amber"):
            app.theme = name
            await settle(pilot, 8)
            save(app, f"palettes-{name}")


async def shot_catalog() -> None:
    """The catalog: the list filtered by typing, a scenario open, then a native one beside its code (F4)."""
    fresh()
    catalog = examples_module("catalog", "catalog")
    scenarios = examples_module("scenarios", "catalog")
    def of(run):
        return next(s for s in scenarios.SCENARIOS if s.run is run)

    app = catalog.Catalog()
    async with app.run_test(size=(120, 34)) as pilot:
        window = app.query_one(catalog.ScenariosWindow)
        await until(pilot, lambda: len(window.items) == len(scenarios.SCENARIOS))
        app.open_scenario(of(scenarios.vision_controls))
        await settle(pilot, 8)
        window.list.focus()
        await pilot.press(*"input")
        await settle(pilot, 8)
        save(app, "catalog")
        await pilot.press("escape")
        app.open_scenario(of(scenarios.data_table))
        await settle(pilot)
        command(app, catalog.CM_SOURCE)
        await until(pilot, lambda: app.query(catalog.SourceWindow))
        await settle(pilot, 8)
        save(app, "catalog-source")


async def shot_commands() -> None:
    """examples/commands: the View menu open over a note, Word wrap checked, the hint in the status line."""
    fresh()
    desk = examples_module("commands_desk", "commands")
    app = desk.CommandsDesk()
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: isinstance(app.focused, desk.TextArea) and app.note() is not None)
        app.desktop.tile()
        await pilot.press(*"Commands defined once: menus, keys and status line come from them.", "f8", "f2")
        await settle(pilot)
        await pilot.press("alt+v")
        await settle(pilot, 8)
        save(app, "commands")


async def shot_workspace() -> None:
    """examples/workspace: the Index docked at the left, the Messages at the bottom, the split Outline and the
    tabbed Documents tiled between them."""
    fresh()
    desk = examples_module("workspace_desk", "workspace")
    app = desk.WorkspaceDesk(fresh=True)
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: len(app.windows()) == 4 and len(app.documents.tabs) == 2)
        await settle(pilot)
        app.desktop.tile()
        await settle(pilot)
        app.raise_window(app.documents)
        await pilot.press("ctrl+n")
        await settle(pilot, 8)
        save(app, "workspace")


async def shot_forms() -> None:
    """examples/forms: a booking's form dialog after OK, saying what is wrong with it."""
    desk = examples_module("forms_desk", "forms")
    app = desk.FormsDesk()
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: len(app.list_window.list.all_items) == 1)
        await pilot.press("insert")
        await until(pilot, lambda: dialog_ready(app))
        dialog = app.screen.dialog
        await pilot.press(*"Grace Hopper")
        dialog.current = dialog.form.controls["room"]
        await pilot.press("right", "space")
        dialog.form.controls["price"].data = "80.123"
        await pilot.press("enter")
        await settle(pilot, 8)
        save(app, "forms")


async def shot_forms_wizard() -> None:
    """examples/forms: the wizard's company step, shown because the guest comes for a company."""
    desk = examples_module("forms_desk", "forms")
    app = desk.FormsDesk()
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: len(app.list_window.list.all_items) == 1)
        await pilot.press("f7")
        await until(pilot, lambda: dialog_ready(app))
        wizard = app.screen.dialog
        await pilot.press(*"Linus")
        wizard.current = wizard.steps[0].form.controls["comes_for"]
        await pilot.press("right", "space", "enter")
        await until(pilot, lambda: wizard.index == 1)
        await pilot.press(*"Kernel Ltd")
        await settle(pilot, 8)
        save(app, "forms-wizard")


async def shot_files() -> None:
    """examples/files: the Open dialog with file types, two files marked and the folder as breadcrumbs."""
    desk = examples_module("files_desk", "files")
    root = WORK / "files-demo"
    desk.demo_folder(root)
    try:
        app = desk.FilesDesk(root)
        async with app.run_test(size=SIZE) as pilot:
            await settle(pilot)
            await pilot.press("f3")
            await until(pilot, lambda: dialog_ready(app) and app.screen.dialog._entries)
            dialog = app.screen.dialog
            dialog.current = dialog.type_box
            await pilot.press("down")
            await until(pilot, lambda: "readme.txt" in dialog._entries)
            dialog.current = dialog.list
            dialog.list.focus()
            dialog.list.focus_original(dialog._entries.index("notes.md"))
            await pilot.press("insert")
            await settle(pilot, 8)
            save(app, "files")
    finally:
        if (root / "locked").exists():
            (root / "locked").chmod(0o755)


async def shot_data() -> None:
    """examples/data: a million orders a page at a time, sorted by Qty, two marked; the regions' tree opened."""
    desk = examples_module("data_desk", "data")
    app = desk.DataDesk(delay=0.0)
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        table = app.table
        await until(pilot, lambda: table.row_count and not table.loading)
        table.sort_by("qty", descending=True)
        await until(pilot, lambda: table.query_now.sort == "qty" and not table.loading)
        table.focus()
        await settle(pilot, 2)
        await pilot.press("down", "space", "space")
        south = app.regions.root.children[1]
        south.expand()
        await until(pilot, lambda: app.regions.loaded(south))
        south.children[0].expand()
        await until(pilot, lambda: app.regions.loaded(south.children[0]))
        table.focus()
        await settle(pilot, 8)
        save(app, "data")


async def shot_settings() -> None:
    """examples/settings: the theme editor, its own frame already in the colour just applied."""
    import os
    desk = examples_module("settings_desk", "settings")
    os.environ["XDG_CONFIG_HOME"] = str(WORK / "settings-config")
    from turboframe.ui.themeeditor import ThemeEditorDialog
    app = desk.SettingsDesk(desk.make_settings())
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        app.theme_editor()
        await until(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, ThemeEditorDialog))
        dialog = app.screen.dialog
        dialog.pick(dialog.roles.index(("ui", "dialog-frame")))
        dialog.colour_line.data = "yellow"
        await pilot.press("enter")
        dialog.name_line.data = "harbour"
        dialog.pick(dialog.roles.index(("ui", "dialog-frame")))
        await settle(pilot, 8)
        save(app, "settings")


async def shot_viewers() -> None:
    """examples/viewers: a binary file with two bytes changed beside a log of 200,000 lines, its match found."""
    desk = examples_module("viewers_desk", "viewers")
    from turboframe.search import SearchOptions, compile_pattern
    from turboframe.ui.hexview import HexWindow
    from turboframe.ui.textview import TextFileWindow
    folder = WORK / "viewers"
    paths = desk.make_samples(folder)
    app = desk.ViewersDesk([paths[1], paths[0]], folder)
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: len(app.query(HexWindow)) == 1 and len(app.query(TextFileWindow)) == 1)
        await settle(pilot)
        log = app.query_one(TextFileWindow)
        await until(pilot, lambda: log.view.index.done)
        await log.view.find(compile_pattern("café", SearchOptions()))
        hexes = app.query_one(HexWindow)
        app.desktop.current = hexes
        await settle(pilot)
        hexes.view.editing = True
        hexes.view.goto(0x10)
        await pilot.press("c", "a", "f", "e")
        await settle(pilot, 8)
        save(app, "viewers")


async def shot_charts() -> None:
    """examples/charts: bars with a legend, a plot on axes, an image in half cells, and the colour dialog."""
    desk = examples_module("charts_desk", "charts")
    from turboframe.ui.colorpicker import ColorDialog
    from turboframe.ui.images import ImagePreview
    folder = WORK / "charts"
    folder.mkdir(parents=True, exist_ok=True)
    app = desk.ChartsDesk(desk.gradient(folder / "gradient.png"))
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: len(app.query(ImagePreview)) == 1 and app.query_one(ImagePreview).children)
        await settle(pilot, 6)
        await pilot.press("f9")
        await until(pilot, lambda: isinstance(getattr(app.screen, "dialog", None), ColorDialog))
        dialog = app.screen.dialog
        await until(pilot, lambda: dialog.fg_grid.has_focus)
        await pilot.press("left", "tab")  # yellow -> light red
        await settle(pilot, 6)
        save(app, "charts")


async def shot_tasks() -> None:
    """examples/tasks: three tasks and a child process in the task list, one that failed, the task dialog."""
    desk = examples_module("tasks_desk", "tasks")
    from textual_vision.events import CommandMessage
    from turboframe.ui.tasks import TaskDialog, TaskListWindow, start_task, tasks_of
    app = desk.TasksDesk()
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: len(app.query(TaskListWindow)) == 1)
        app.query_one(TaskListWindow).zoom()
        app.post_message(CommandMessage(desk.CM_THREE))
        app.post_message(CommandMessage(desk.CM_PROCESS))
        failed = start_task(app, "Read the configuration", desk.fail)
        await until(pilot, lambda: failed.state == "failed")
        await settle(pilot, 10)
        app.post_message(CommandMessage(desk.CM_COUNT))
        await until(pilot, lambda: isinstance(getattr(app.screen, "dialog", None), TaskDialog))
        await settle(pilot, 12)
        save(app, "tasks")
        tasks_of(app).cancel_all()


async def shot_quality() -> None:
    """examples/quality: the Contract window, every rule checked on the application itself."""
    desk = examples_module("quality_desk", "quality")
    app = desk.QualityDesk()
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: app.contract_window.lines)
        app.contract_window.zoom()
        await settle(pilot, 8)
        app.check()
        await settle(pilot, 4)
        save(app, "quality")


async def shot_designer() -> None:
    """examples/designer: the form designer beside the inspector, which points at the designer's list."""
    from turboframe.ui.inspector import open_inspector

    desk = examples_module("designer_desk", "designer")
    app = desk.DesignerDesk()
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: app.designer.is_mounted and app.designer.fields.items)
        app.designer.fields.focus()
        await settle(pilot, 4)
        window = open_inspector(app)
        await until(pilot, lambda: window.nodes)
        app.desktop.tile()
        await settle(pilot, 6)
        window.action_to_focus()
        await settle(pilot, 6)
        save(app, "designer")


async def shot_designer_source() -> None:
    """examples/designer: the source the designer writes, beside its fields."""
    desk = examples_module("designer_desk", "designer")
    app = desk.DesignerDesk()
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: app.designer.is_mounted and app.designer.fields.items)
        app.designer.fields.focus()
        source = app.designer.show_source()
        await settle(pilot, 4)
        source.zoom()
        await settle(pilot, 6)
        save(app, "designer-source")


SHOTS.update({"workbench": shot_workbench, "palettes": shot_palettes, "workbench-spanish": shot_workbench_spanish,
              "lsp": shot_lsp,
              "git": shot_git, "watch": shot_watch, "debugger": shot_debugger, "console": shot_console,
              "catalog": shot_catalog, "commands": shot_commands, "workspace": shot_workspace,
              "forms": shot_forms, "forms-wizard": shot_forms_wizard, "files": shot_files, "data": shot_data, "settings": shot_settings,
              "viewers": shot_viewers, "charts": shot_charts, "tasks": shot_tasks,
              "quality": shot_quality, "designer": shot_designer,
              "designer-source": shot_designer_source})
SCENES.update({"workbench": scene_workbench, "lsp": scene_lsp, "git": scene_git, "watch": scene_watch,
               "debugger": scene_debugger})



def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def frame_size(png: Path) -> tuple[int, int]:
    data = png.read_bytes()[16:24]  # the PNG's IHDR: width, height
    return int.from_bytes(data[:4], "big"), int.from_bytes(data[4:], "big")


def _ass_time(seconds: float) -> str:
    cs = round(seconds * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def make_gif(rec: Recorder, out: Path, width: int, colors: int) -> None:
    concat = WORK / "frames.txt"
    lines = []
    for png, seconds, _svg in rec.frames:
        lines += [f"file '{png}'", f"duration {seconds:.3f}"]
    lines.append(f"file '{rec.frames[-1][0]}'")
    concat.write_text("\n".join(lines) + "\n", encoding="utf-8")
    w, h = frame_size(rec.frames[0][0])
    screen = round(h * width / w / 2) * 2
    band = round(screen * 0.085 / 2) * 2
    size = round(band * 0.5)
    ass = WORK / "captions.ass"
    events = []
    for n, (start, end, text) in enumerate(rec.captions):
        end = end + 0.1 if n == len(rec.captions) - 1 else end - 0.015
        events.append(f"Dialogue: 0,{_ass_time(max(0.0, start - 0.015))},{_ass_time(max(0.0, end))},Caption,{text}")
    ass.write_text("\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {screen + band}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, BorderStyle, "
        "Outline, Shadow, Alignment, MarginL, MarginR, MarginV",
        f"Style: Caption,{FONT},{size},&H00F0F0F0,&H00000000,&H00000000,0,0,1,0,0,2,20,20,{(band - size) // 2}", "",
        "[Events]", "Format: Layer, Start, End, Style, Text", *events]) + "\n", encoding="utf-8")
    ffmpeg("-f", "concat", "-safe", "0", "-i", str(concat), "-vf",
           f"scale={width}:{screen}:flags=lanczos,pad={width}:{screen + band}:0:0:color=0x16181d,ass={ass},"
           f"split[a][b];[a]palettegen=max_colors={colors}:stats_mode=full[p];[b][p]paletteuse=dither=none"
           ":diff_mode=rectangle", "-fps_mode", "vfr", str(out))
    print("saved", out.name, f"{out.stat().st_size // 1024} KiB")


async def record(name: str, width: int, colors: int) -> None:
    global WORK
    base = WORK
    WORK = base / f"scene-{name}"
    WORK.mkdir()
    try:
        rec = await SCENES[name](lambda app, pilot: Recorder(app, pilot))
        make_gif(rec, OUT / f"{name}.gif", width, colors)
    finally:
        WORK = base


async def main() -> None:
    global OUT, WORK
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--gif-width", type=int, default=800)
    parser.add_argument("--gif-colors", type=int, default=48)
    parser.add_argument("names", nargs="*", help=f"shots {sorted(SHOTS)}, scenes {sorted(SCENES)} (as NAME.gif)")
    args = parser.parse_args()
    for tool in ("rsvg-convert", "ffmpeg"):
        if shutil.which(tool) is None:
            raise SystemExit(f"needs {tool}")
    OUT = args.out
    OUT.mkdir(parents=True, exist_ok=True)
    wanted = args.names or [*SHOTS, *(f"{s}.gif" for s in SCENES)]
    with tempfile.TemporaryDirectory() as work:
        WORK = Path(work)
        for name in wanted:
            themes.use(themes.DEFAULT)
            if name.endswith(".gif"):
                await record(name[:-4], args.gif_width, args.gif_colors)
            else:
                await SHOTS[name]()


if __name__ == "__main__":
    asyncio.run(main())
