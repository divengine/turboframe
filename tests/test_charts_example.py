# SPDX-License-Identifier: GPL-3.0-or-later
"""examples/charts: what its docstring says to try."""

from __future__ import annotations

import sys
from pathlib import Path

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui.charts import BarChart, charts_available
from turboframe.ui.colorpicker import ColorDialog
from turboframe.ui.images import ImagePreview, image_info

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "charts"))

import charts_desk as desk  # noqa: E402

SIZE = (120, 36)


async def test_the_three_windows_and_the_colours(tmp_path):
    image = desk.gradient(tmp_path / "g.png")
    assert image_info(image).width == 96
    app = desk.ChartsDesk(image)
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: len(app.query(BarChart)) == 1 and len(app.query(ImagePreview)) == 1
                       and app.query_one(ImagePreview).children, what="the windows")
        assert (app.plot is not None) == charts_available()
        if app.plot is not None:
            from textual.geometry import Region
            from textual_vision.events import CommandMessage

            # drawn before it was mounted: drawn, in the theme's colours, once it is
            await wait_for(pilot, lambda: "Latency" in "".join(
                s.text for s in app.plot.render_lines(Region(0, 0, *app.plot.size))), what="the first plot")
            assert app.plot.theme.startswith("turboframe-")
            for command, word in ((desk.CM_BARS, "Mail per day"), (desk.CM_LINES, "Latency")):
                app.post_message(CommandMessage(command))
                await pilot.pause()
                await wait_for(pilot, lambda: word in "".join(
                    s.text for s in app.plot.render_lines(Region(0, 0, *app.plot.size))), what=word)
        await pilot.press("f9")
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, ColorDialog),
                       what="the colour dialog")
        dialog = app.screen.dialog
        await wait_for(pilot, lambda: dialog.fg_grid.has_focus, what="its grid")
        await pilot.press("right", "enter")  # yellow -> white
        await wait_for(pilot, lambda: app.attribute.fg == "white", what="the colours chosen")
        assert app.attribute.bold and app.bars.styles.text_style.bold


async def test_monochrome_and_ascii(tmp_path):
    app = desk.ChartsDesk(desk.gradient(tmp_path / "g.png"), mono=True, ascii=True)
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.bars.size.width > 20 and app.query_one(ImagePreview).children,
                       what="the windows")
        assert app.query_one(ImagePreview).mode == "text"
        rows = ["".join(s.text for s in app.bars.render_line(y)) for y in range(len(app.bars.lines()))]
        assert any("#" in row for row in rows) and not any("█" in row for row in rows)
