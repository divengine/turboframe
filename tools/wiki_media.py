# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tools/wiki_shots.py (rasterise, the SVG fixes) and tools/screencast.py (the
# recorder, the captions band, the GIF palette), 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: one tool for both; it drives the tutorial's applications and the example (examples/).
"""The wiki's screenshots (PNG) and screencasts (GIF), taken from the real applications in examples/.

    python tools/wiki_media.py --out ../turboframe.wiki/images [name ...]

Each shot and each scene starts an application of examples/ (the tutorial's steps, the example desktop) and
drives it with Textual's Pilot, as a person would: keys, never calls behind its back. A shot exports the
screen as SVG and converts it to PNG with rsvg-convert; a scene records a frame at each step, with how long
it stays and its caption, and ffmpeg makes a GIF with the captions in a band below the screen and a palette
of its own (a text screen has flat colours: no dithering). Nothing is written outside --out and a temporary
folder: the applications' settings go to an in-memory store.

Needs rsvg-convert (librsvg), the Liberation Mono font, and ffmpeg with libass (for the GIFs).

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
