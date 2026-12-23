# SPDX-License-Identifier: GPL-3.0-or-later
"""Charts, colours and images (#19): bars with a legend, a plot on axes, an image's preview and the colour dialog.

    pip install "turboframe[charts,images]"      (optional: without them the bars and the colours still work)
    python examples/charts/charts_desk.py [IMAGE] [--mono] [--ascii]   (or ... --web)

What to try:

- The bars (``BarChart``, no extra needed): two series with their legend. ``--mono`` draws them as a monochrome
  terminal shows them (as does the environment variable ``NO_COLOR``, or a phosphor theme in Options > Theme):
  each series keeps its own fill, so they are still told apart; ``--ascii`` uses ``#``, ``=``... instead of
  block characters.
- The plot (``Chart``, the extra ``charts``): lines on axes; Chart > Lines, Scatter and Bars change it. It is
  painted in the theme's colours and follows a change of theme.
- The image (``ImagePreview``, the extra ``images``): a gradient made at start, or IMAGE. In a terminal with
  the Kitty graphics protocol or Sixel it is drawn in pixels, otherwise in half cells; the status line says
  which. In ``--mono``, without the extra, or for a file that is not an image, a frame says its name, format
  and size.
- Options > Colours... (F9): the colour dialog. The arrows choose among the theme's 16 colours, a ``#RRGGBB``
  can be typed, and bold, italic, underline and reverse; the sample changes as you go. OK paints the bars with
  what was chosen and writes it on the status line.
"""

from __future__ import annotations

import argparse
import struct
import sys
import tempfile
import zlib
from pathlib import Path

from textual import work
from textual.widgets import Static
from textual_vision.constants import Command
from textual_vision.menus import Menu, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import web
from turboframe.ui import images
from turboframe.ui.app import DesktopApp
from turboframe.ui.charts import BarChart, charts_available
from turboframe.ui.colorpicker import Attribute, pick_attribute
from turboframe.ui.commands import CommandDef
from turboframe.ui.images import ImagePreview
from turboframe.ui.windows import TVWindow

CM_COLOURS, CM_LINES, CM_SCATTER, CM_BARS = (Command.USER + n for n in range(1, 5))

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"]
MAIL = {"Sent": [120, 340, 210, 280, 90], "Failed": [8, 30, 12, 4, 2]}
LATENCY = {"p50": [12, 14, 11, 19, 13, 12, 15, 22], "p99": [40, 55, 38, 71, 45, 42, 50, 88]}


def gradient(path: Path, width: int = 96, height: int = 64) -> Path:
    """A PNG of colours, made without any library."""
    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            row += bytes((x * 255 // (width - 1), y * 255 // (height - 1), 255 - x * 255 // (width - 1)))
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))
    return path


class Holder(TVWindow):
    """A window around one widget."""

    def __init__(self, title: str, widget) -> None:
        super().__init__(title)
        self.widget = widget

    def compose_content(self):
        yield self.widget


class ChartsDesk(DesktopApp):
    TITLE = "Charts"
    COMMAND_DEFS = [
        CommandDef(CM_COLOURS, "options.colours", "~C~olours...", "f9", "Choose a colour and attributes"),
        CommandDef(CM_LINES, "chart.lines", "~L~ines", "", "The plot as lines"),
        CommandDef(CM_SCATTER, "chart.scatter", "~S~catter", "", "The plot as points"),
        CommandDef(CM_BARS, "chart.bars", "~B~ars", "", "The plot as bars"),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave"),
    ]

    def __init__(self, image: Path, *, mono: bool | None = None, ascii: bool = False) -> None:
        super().__init__()
        self.image = image
        self.mono = mono
        self.ascii = ascii
        self.bars = BarChart(DAYS, MAIL, title="Mail per day", mono=mono, ascii=ascii)
        self.plot = None
        self.attribute = Attribute("yellow", "blue", bold=True)

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([
            SubMenu("~F~ile", item(Command.QUIT)),
            SubMenu("~C~hart", item(CM_LINES), item(CM_SCATTER), item(CM_BARS)),
            SubMenu("~O~ptions", item(CM_COLOURS)),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_COLOURS, Command.QUIT)])]

    def on_mount(self) -> None:
        self.bars_window = Holder("Bars", self.bars)
        self.insert_window(self.bars_window)
        if charts_available():
            from turboframe.ui.charts import Chart

            self.plot = Chart(mono=self.mono)
            self.insert_window(Holder("Plot", self.plot))
            self.plot.lines(range(1, 9), LATENCY, title="Latency (ms)", xlabel="hour")
        else:
            self.insert_window(Holder("Plot", Static('The plot needs the extra "charts"')))
        preview = ImagePreview(self.image)
        if self.mono:
            preview.choose = lambda: "text"  # as a monochrome terminal shows it
        self.insert_window(Holder("Image", preview))
        self.call_after_refresh(self.desktop.tile)
        self.call_after_refresh(lambda: self.hint(f"image: {preview.mode} (terminal: {images.capability()})"))

    @work(group="dialog", exclusive=True)
    async def colours(self) -> None:
        attribute = await pick_attribute(self, self.attribute, title="The bars' colours")
        if attribute is None:
            return
        self.attribute = attribute
        style = attribute.style()
        self.bars.styles.color = style.color.triplet.hex if style.color else None
        self.bars.styles.background = style.bgcolor.triplet.hex if style.bgcolor else None
        flags = [name for name in ("bold", "italic", "underline", "reverse") if getattr(attribute, name)]
        self.bars.styles.text_style = " ".join(flags) or "none"
        self.hint(f"colours: {attribute}")

    def on_command_message(self, message) -> None:
        command = message.command
        if command == CM_COLOURS:
            self.colours()
        elif command in (CM_LINES, CM_SCATTER, CM_BARS) and self.plot is not None:
            if command == CM_LINES:
                self.plot.lines(range(1, 9), LATENCY, title="Latency (ms)", xlabel="hour")
            elif command == CM_SCATTER:
                self.plot.scatter(range(1, 9), LATENCY, title="Latency (ms)", xlabel="hour")
            else:
                self.plot.bars(DAYS, MAIL, title="Mail per day")
        else:
            return
        message.prevent_default()


def main() -> None:
    parser = argparse.ArgumentParser(description="Charts")
    parser.add_argument("image", nargs="?", type=Path)
    parser.add_argument("--mono", action="store_true", help="as a monochrome terminal shows them")
    parser.add_argument("--ascii", action="store_true", help="bars without block characters")
    args, _ = parser.parse_known_args()
    image = args.image or gradient(Path(tempfile.mkdtemp(prefix="charts-")) / "gradient.png")
    if not web.launch(title="Charts"):
        images.prepare()  # before Textual reads the keyboard: what the terminal can draw
        ChartsDesk(image, mono=args.mono or None, ascii=args.ascii).run()


if __name__ == "__main__":
    sys.exit(main())
