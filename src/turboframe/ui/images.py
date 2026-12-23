# SPDX-License-Identifier: GPL-3.0-or-later
"""An image's preview: real pixels where the terminal can show them, cells otherwise, words when nothing else
works (#19).

The drawing is textual-image's (the extra ``images``: ``pip install "turboframe[images]"``; it needs Python 3.12,
so on 3.11 the extra installs nothing and the preview is always the words below): the Kitty graphics
protocol or Sixel where the terminal answers that it has them, else half cells (two pixels in each cell, by
colour). TurboFrame adds when each one is used, and what to show without it:

- ``prepare()``: call it before ``App.run()``. textual-image asks the terminal what it can draw by writing a
  query and reading the answer from the keyboard's input, which only works before Textual reads it; so the
  question is asked there, once. ``capability()`` then says what was found: ``"kitty"``, ``"sixel"``,
  ``"halfcell"`` or ``"text"``.
- ``ImagePreview(path)``: the image, through what ``prepare()`` found; in the web modes (the browser's
  terminal is asked nothing) with half cells; on a monochrome terminal, or without the extra, or before
  ``prepare()`` in a real terminal, a frame with the file's name, its format and its size in pixels, read from
  the file's first bytes (PNG, GIF, JPEG, BMP, WebP), so a preview never shows something wrong.
- ``image_info(path)``: the format and size in pixels, without any extra.
"""

from __future__ import annotations

import importlib.util
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Container
from textual.widgets import Static

from turboframe import workspace
from turboframe.i18n import _
from turboframe.ui.charts import monochrome

__all__ = ["ImageInfo", "ImagePreview", "capability", "image_info", "images_available", "prepare"]

_found: str | None = None  # what prepare() found


def images_available() -> bool:
    """Whether textual-image (the extra ``images``) is installed."""
    return importlib.util.find_spec("textual_image") is not None


def _is_tty() -> bool:
    return bool(sys.__stdout__ and sys.__stdout__.isatty())


def prepare() -> str:
    """Ask the terminal what it can draw, before ``App.run()``; returns ``capability()``. Without the extra:
    ``"text"``. Asked once."""
    global _found
    if _found is not None:
        return _found
    if not images_available():
        _found = "text"
        return _found
    from textual_image.renderable import HalfcellImage, Image, SixelImage, TGPImage

    _found = {TGPImage: "kitty", SixelImage: "sixel", HalfcellImage: "halfcell"}.get(Image, "halfcell")
    return _found


def _ask_nothing() -> None:
    """Keep textual-image from asking the terminal once Textual reads the keyboard: its question's cached answer
    (``_terminal.probe_terminal``) set to "no graphics" when ``prepare()`` did not ask. Half cells need none."""
    if _found is not None:
        return
    from textual_image import _terminal

    if not hasattr(_terminal.probe_terminal, "_result"):
        setattr(_terminal.probe_terminal, "_result",
                _terminal.TerminalCapabilities(_terminal.CellSize(10, 20), sixel=False, tgp=False))


def capability() -> str:
    """What ``prepare()`` found (``"kitty"``, ``"sixel"``, ``"halfcell"``, ``"text"``), or ``"unknown"`` before
    it."""
    return _found or "unknown"


@dataclass(frozen=True)
class ImageInfo:
    format: str
    width: int
    height: int


def image_info(path: Path) -> ImageInfo | None:
    """The format and size in pixels of an image file, from its first bytes; None when it is not one of PNG,
    GIF, JPEG, BMP or WebP (or cannot be read)."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(64 * 1024)
    except OSError:
        return None
    if head.startswith(b"\x89PNG\r\n\x1a\n") and head[12:16] == b"IHDR":
        width, height = struct.unpack(">II", head[16:24])
        return ImageInfo("PNG", width, height)
    if head[:6] in (b"GIF87a", b"GIF89a"):
        width, height = struct.unpack("<HH", head[6:10])
        return ImageInfo("GIF", width, height)
    if head.startswith(b"BM") and len(head) >= 26:
        width, height = struct.unpack("<ii", head[18:26])
        return ImageInfo("BMP", width, abs(height))
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        chunk = head[12:16]
        if chunk == b"VP8X":
            width = int.from_bytes(head[24:27], "little") + 1
            height = int.from_bytes(head[27:30], "little") + 1
            return ImageInfo("WebP", width, height)
        if chunk == b"VP8 ":
            width, height = struct.unpack("<HH", head[26:30])
            return ImageInfo("WebP", width & 0x3FFF, height & 0x3FFF)
        if chunk == b"VP8L":
            bits = int.from_bytes(head[21:25], "little")
            return ImageInfo("WebP", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
    if head.startswith(b"\xff\xd8"):
        at = 2
        while at + 9 < len(head):
            if head[at] != 0xFF:
                at += 1
                continue
            marker = head[at + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                height, width = struct.unpack(">HH", head[at + 5:at + 9])
                return ImageInfo("JPEG", width, height)
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                at += 2
                continue
            at += 2 + struct.unpack(">H", head[at + 2:at + 4])[0]
    return None


class ImagePreview(Container):
    """``path`` drawn as well as the terminal allows (``mode`` says how: ``"kitty"``, ``"sixel"``,
    ``"halfcell"`` or ``"text"``)."""

    DEFAULT_CSS = """
    ImagePreview { background: $tf-editor-bg; color: $tf-editor-text; }
    ImagePreview > .image-words { width: 1fr; height: 1fr; content-align: center middle; text-align: center; }
    ImagePreview > .image-pixels { width: 1fr; height: 1fr; }
    """

    def __init__(self, path: Path, *, name: str | None = None, id: str | None = None,
                 classes: str | None = None) -> None:
        super().__init__(name=name, id=id, classes=classes)
        self.path = path
        self.info = image_info(path)
        self.mode = "text"

    def choose(self) -> str:
        """How to draw: the words when there are no colours, no extra or no question asked in a real terminal."""
        if self.info is None or not images_available() or monochrome(self.app):
            return "text"
        if isinstance(self.path, workspace.WorkspacePath):
            return "text"  # textual-image opens the file itself
        if getattr(self.app, "is_web", False) or not _is_tty():
            return "halfcell"  # nothing is asked of the browser's terminal (nor of a test's)
        return _found if _found in ("kitty", "sixel", "halfcell") else "text"

    def words(self) -> Text:
        if self.info is None:
            return Text(_("{name}\nnot an image this preview knows").format(name=self.path.name))
        text = _("{name}\n{format}, {width} x {height} pixels").format(
            name=self.path.name, format=self.info.format, width=self.info.width, height=self.info.height)
        return Text(text)

    def compose(self) -> ComposeResult:
        self.mode = self.choose()
        if self.mode == "text":
            yield Static(self.words(), classes="image-words")
            return
        if self.mode == "halfcell":
            _ask_nothing()
            from textual_image.widget import HalfcellImage as Pixels
        else:
            from textual_image.widget import Image as Pixels  # what prepare() found
        yield Pixels(self.path, classes="image-pixels")
