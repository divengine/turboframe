# SPDX-License-Identifier: GPL-3.0-or-later
"""Charts, colours and images (#19): the colour dialog and attributes, the theme editor's Pick..., bar charts in
colour, monochrome and ASCII, plots through the extra ``charts``, image previews and their fallbacks."""

from __future__ import annotations

import struct
import zlib

import pytest

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import charts, images, themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.charts import ASCII_FILLS, FILLS, BarChart, charts_available
from turboframe.ui.colorpicker import DEFAULT, Attribute, ColorDialog, ColorGrid, pick_attribute, pick_colour
from turboframe.ui.images import ImagePreview, image_info
from turboframe.ui.windows import TVWindow

SIZE = (100, 32)


# ---------------------------------------------------------------- attributes

def test_an_attribute_reads_and_writes_rich_styles():
    palette = themes.get("turbo-pascal")
    attribute = Attribute("yellow", "blue", bold=True)
    style = attribute.style(palette)
    assert style.bold and style.color.triplet.hex.upper() == palette.hex("yellow").upper()
    assert style.bgcolor.triplet.hex.upper() == palette.hex("blue").upper()
    assert Attribute.parse("bold yellow on blue") == attribute
    assert Attribute.parse("#336699 underline") == Attribute("#336699", underline=True)
    assert Attribute.parse("none") == Attribute()
    assert Attribute().style().color is None and str(Attribute()) == "none"
    with pytest.raises(ValueError):
        Attribute("chartreuse")
    with pytest.raises(ValueError):
        Attribute.parse("bold on #12345")


# ---------------------------------------------------------------- the colour dialog

class Desk(DesktopApp):
    def __init__(self, widget=None) -> None:
        super().__init__()
        self.widget = widget
        self.result = "unset"

    def on_mount(self) -> None:
        if self.widget is not None:
            widget = self.widget

            class Holder(TVWindow):
                def compose_content(self):
                    yield widget

            self.window = Holder("Holder")
            self.insert_window(self.window)
            self.window.zoom()


async def test_the_grid_and_the_line_choose_a_colour():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        async def ask():
            app.result = await pick_colour(app, "blue")

        app.run_worker(ask())
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, ColorDialog), what="dialog")
        dialog = app.screen.dialog
        await wait_for(pilot, lambda: dialog.fg_grid.has_focus, what="the grid")
        assert dialog.fg_grid.value == "blue" and not dialog.background and not dialog.with_attributes
        await pilot.press("right", "down", "down")  # blue -> green -> brown (a row is four) -> light green
        assert dialog.fg_grid.value == "lightgreen" and dialog.fg_line.data == "lightgreen"
        assert "light green" in "".join(s.text for s in dialog.fg_grid.render_line(4))  # its name, for monochrome
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.result != "unset", what="the answer")
        assert app.result == "lightgreen"


async def test_attributes_and_a_colour_typed():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        async def ask():
            app.result = await pick_attribute(app, Attribute("yellow", "blue"))

        app.run_worker(ask())
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, ColorDialog), what="dialog")
        dialog = app.screen.dialog
        dialog.fg_line.data = "#336699"
        dialog._typed()
        assert dialog.fg_grid.value is None  # not one of the 16
        dialog.flags.value = 0b0101  # bold, underline
        dialog._show()
        assert dialog.shown == Attribute("#336699", "blue", bold=True, underline=True)
        dialog.bg_line.data = "nonsense"
        assert dialog.read() is None
        assert not dialog.valid(dialog_ok())  # refused while a line is not a colour
        dialog.bg_line.data = "default"
        dialog.end_modal(dialog_ok())
        await wait_for(pilot, lambda: app.result != "unset", what="the answer")
        assert app.result == Attribute("#336699", DEFAULT, bold=True, underline=True)


def dialog_ok():
    from textual_vision.constants import Command

    return Command.OK


async def test_the_theme_editor_picks_a_colour(monkeypatch):
    from turboframe.ui.themeeditor import CM_THEME_PICK, ThemeEditorDialog, edit_theme
    from textual_vision.events import CommandMessage

    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        async def edit():
            app.result = await edit_theme(app)

        app.run_worker(edit())
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, ThemeEditorDialog),
                       what="the theme editor")
        editor = app.screen.dialog
        editor.pick(editor.roles.index(("ui", "dialog-frame")))
        editor.post_message(CommandMessage(CM_THEME_PICK))
        await wait_for(pilot, lambda: isinstance(app.screen.dialog, ColorDialog), what="the colour dialog")
        await wait_for(pilot, lambda: app.screen.dialog.fg_grid.has_focus, what="its grid")
        app.screen.dialog.fg_line.data = "lightred"
        await pilot.press("enter")
        await wait_for(pilot, lambda: isinstance(app.screen.dialog, ThemeEditorDialog)
                       and editor.colours["ui"]["dialog-frame"] == "lightred", what="the colour applied")
        editor.pick(editor.roles.index(("ansi", "blue")))
        editor.post_message(CommandMessage(CM_THEME_PICK))
        await wait_for(pilot, lambda: isinstance(app.screen.dialog, ColorDialog), what="the colour dialog again")
        await wait_for(pilot, lambda: app.screen.dialog.fg_grid.has_focus, what="its grid")
        await pilot.press("right", "enter")  # a slot, for an ansi slot: its #RRGGBB
        await wait_for(pilot, lambda: isinstance(app.screen.dialog, ThemeEditorDialog)
                       and editor.colours["ansi"]["blue"].startswith("#"), what="a #RRGGBB")
        editor.end_modal(dialog_cancel())
        await wait_for(pilot, lambda: app.result != "unset", what="cancelled")
    for name in [n for n in themes.THEMES if n not in themes.BUILT_IN]:
        themes.unregister(name)


def dialog_cancel():
    from textual_vision.constants import Command

    return Command.CANCEL


# ---------------------------------------------------------------- bar charts

def text_of(widget, y: int) -> str:
    return "".join(s.text for s in widget.render_line(y))


def test_bar_charts_refuse_what_they_cannot_draw():
    with pytest.raises(ValueError):
        BarChart(["a", "b"], {"x": [1]})
    with pytest.raises(ValueError):
        BarChart(["a"], {"x": [-1]})


@pytest.mark.parametrize("mono, ascii", [(False, False), (True, False), (True, True)])
async def test_bar_charts_in_colour_monochrome_and_ascii(mono, ascii):
    chart = BarChart(["Mon", "Tuesday"], {"Sent": [10, 40], "Failed": [5, 0]}, title="Mail", mono=mono,
                     ascii=ascii)
    app = Desk(chart)
    async with app.run_test(size=(60, 16)) as pilot:
        await wait_for(pilot, lambda: chart.size.width > 40, what="the chart")
        fills = ASCII_FILLS if ascii else FILLS
        rows = [text_of(chart, y) for y in range(len(chart.lines()))]
        assert "Mail" in rows[0]
        assert rows[1].startswith("Mon     ") and rows[1].rstrip().endswith(" 10")
        assert rows[4].startswith("Tuesday ") and fills[0] * 10 in rows[4] and rows[4].rstrip().endswith(" 40")
        assert rows[5].rstrip().endswith(" 0") and fills[1] not in rows[5]
        assert f"{fills[0] * 2} Sent" in rows[-1] and f"{fills[1] * 2} Failed" in rows[-1]
        bar_style = chart.render_line(4)._segments[1].style
        assert (bar_style == chart.rich_style) == mono  # monochrome: the window's own colours, nothing added
        assert chart.is_mono == mono


async def test_a_monochrome_terminal_is_seen(monkeypatch):
    chart = BarChart(["a"], {"x": [1]})
    app = Desk(chart)
    async with app.run_test(size=(60, 10)) as pilot:
        await wait_for(pilot, lambda: chart.is_mounted, what="the chart")
        assert not chart.is_mono
        app.no_color = True
        assert chart.is_mono and charts.monochrome(app)


# ---------------------------------------------------------------- plots (the extra "charts")

@pytest.mark.skipif(not charts_available(), reason="the extra charts")
@pytest.mark.parametrize("mono", [False, True])
async def test_plots_draw_lines_scatter_and_bars_with_a_legend(mono):
    from turboframe.ui.charts import Chart

    plot = Chart(mono=mono)
    app = Desk(plot)
    async with app.run_test(size=(80, 24)) as pilot:
        await wait_for(pilot, lambda: plot.size.height > 10, what="the plot")
        plot.lines([1, 2, 3, 4], {"p50": [10, 12, 11, 15], "p99": [40, 55, 38, 61]}, title="Latency")
        await pilot.pause()
        from textual.geometry import Region

        text = "\n".join(s.text for s in plot.render_lines(Region(0, 0, plot.size.width, plot.size.height)))
        assert "Latency" in text and "p50" in text and "p99" in text
        assert plot.theme == ("clear" if mono else f"turboframe-{themes.current().name}")
        plot.scatter([1, 2], {"points": [3, 4]})
        plot.bars(["a", "b"], {"one": [1, 2], "two": [2, 1]}, title="Bars")
        await pilot.pause()
        text = "\n".join(s.text for s in plot.render_lines(Region(0, 0, plot.size.width, plot.size.height)))
        assert "Bars" in text and "one" in text


def test_without_the_extra_a_chart_says_what_to_install(monkeypatch):
    if charts_available():
        pytest.skip("the extra is installed")
    from turboframe.ui.charts import Chart

    with pytest.raises(ImportError, match="turboframe\\[charts\\]"):
        Chart()


# ---------------------------------------------------------------- images

def png(path, width=3, height=2, colour=(200, 30, 30)):
    raw = b"".join(b"\x00" + bytes(colour) * width for _ in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return path


def test_image_info_reads_the_first_bytes(tmp_path):
    assert image_info(png(tmp_path / "a.png", 30, 20)) == images.ImageInfo("PNG", 30, 20)
    (tmp_path / "a.gif").write_bytes(b"GIF89a" + struct.pack("<HH", 7, 9) + b"\0" * 10)
    assert image_info(tmp_path / "a.gif") == images.ImageInfo("GIF", 7, 9)
    (tmp_path / "a.bmp").write_bytes(b"BM" + b"\0" * 16 + struct.pack("<ii", 5, -4) + b"\0" * 30)
    assert image_info(tmp_path / "a.bmp") == images.ImageInfo("BMP", 5, 4)
    jpeg = b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0" + b"\0" * 9 + b"\xff\xc0" + struct.pack(
        ">HBHH", 17, 8, 48, 64) + b"\0" * 20
    (tmp_path / "a.jpg").write_bytes(jpeg)
    assert image_info(tmp_path / "a.jpg") == images.ImageInfo("JPEG", 64, 48)
    (tmp_path / "a.txt").write_text("not an image")
    assert image_info(tmp_path / "a.txt") is None and image_info(tmp_path / "missing.png") is None


async def test_a_preview_in_words_when_it_cannot_draw(tmp_path, monkeypatch):
    path = png(tmp_path / "photo.png", 40, 30)
    monkeypatch.setattr(images, "images_available", lambda: False)
    preview = ImagePreview(path)
    app = Desk(preview)
    async with app.run_test(size=(60, 16)) as pilot:
        await wait_for(pilot, lambda: preview.is_mounted and preview.children, what="the preview")
        assert preview.mode == "text"
        assert "photo.png" in str(preview.words()) and "PNG, 40 x 30 pixels" in str(preview.words())


async def test_a_monochrome_terminal_gets_words_too(tmp_path, monkeypatch):
    path = png(tmp_path / "photo.png")
    preview = ImagePreview(path)
    app = Desk(preview)
    app.no_color = True
    async with app.run_test(size=(60, 16)) as pilot:
        await wait_for(pilot, lambda: preview.is_mounted and preview.children, what="the preview")
        assert preview.mode == "text"


@pytest.mark.skipif(not images.images_available(), reason="the extra images")
async def test_cells_where_nothing_was_asked_of_the_terminal(tmp_path):
    path = png(tmp_path / "photo.png", 8, 8)
    preview = ImagePreview(path)
    app = Desk(preview)
    async with app.run_test(size=(60, 16)) as pilot:
        await wait_for(pilot, lambda: preview.is_mounted and preview.children, what="the preview")
        assert preview.mode == "halfcell"  # a test's output is not a terminal: half cells, nothing asked
        assert type(preview.children[0]).__name__ == "HalfcellImage"


def test_prepare_says_what_was_found(monkeypatch):
    monkeypatch.setattr(images, "_found", None)
    monkeypatch.setattr(images, "images_available", lambda: False)
    assert images.capability() == "unknown"
    assert images.prepare() == "text" and images.capability() == "text"


@pytest.mark.skipif(not images.images_available(), reason="the extra images")
def test_nothing_is_asked_of_the_terminal_once_textual_runs(monkeypatch):
    from textual_image import _terminal

    monkeypatch.setattr(images, "_found", None)
    saved = getattr(_terminal.probe_terminal, "_result", None)
    if saved is not None:
        delattr(_terminal.probe_terminal, "_result")
    try:
        images._ask_nothing()
        answer = _terminal.probe_terminal()  # the cached answer: no question written
        assert not answer.sixel and not answer.tgp
    finally:
        if saved is not None:
            setattr(_terminal.probe_terminal, "_result", saved)
