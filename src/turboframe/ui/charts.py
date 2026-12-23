# SPDX-License-Identifier: GPL-3.0-or-later
"""Charts with a legend, in the theme's colours or none (#19).

Textual has ``Sparkline`` (one series, no axes). The capability matrix chose not to write a plotting library:

- ``BarChart``: TurboFrame's own, with no dependency. Horizontal bars, one row per label and series, the value
  at the end, a legend below. Each series has a colour of the theme and a fill of its own (``█``, ``▓``, ``▒``,
  ``░``...), so on a monochrome terminal (``NO_COLOR``, or a phosphor theme) the series are still told apart;
  ``ascii=True`` draws them with ``#``, ``=``, ``+``... for a terminal without block characters.
- ``Chart``: lines, scatter and bars on axes, through textual-plotext (the extra ``charts``:
  ``pip install "turboframe[charts]"``). It takes the theme's colours, follows a change of theme, and on a
  monochrome terminal draws every series without colour and with a marker of its own. ``charts_available()``
  says whether the extra is installed; without it, ``Chart(...)`` raises ``ImportError`` with what to install.

::

    chart = BarChart(["Mon", "Tue", "Wed"], {"Sent": [12, 30, 7], "Failed": [1, 4, 0]}, title="Mail")
    plot = Chart()
    plot.lines([1, 2, 3, 4], {"p50": [10, 12, 11, 15], "p99": [40, 55, 38, 61]}, title="Latency (ms)")
"""

from __future__ import annotations

import importlib.util
import math
from collections.abc import Mapping, Sequence

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from textual.strip import Strip
from textual.widget import Widget

from turboframe.i18n import _
from turboframe.ui import themes

__all__ = ["FILLS", "ASCII_FILLS", "SERIES_SLOTS", "BarChart", "Chart", "charts_available", "monochrome"]

SERIES_SLOTS = ("lightcyan", "yellow", "lightgreen", "lightmagenta", "lightred", "white", "lightblue", "brown")
FILLS = ("█", "▓", "▒", "░", "■", "≡", "═", "∙")  # CP437's, as all TurboFrame draws (text.check_glyphs)
ASCII_FILLS = ("#", "=", "+", "*", "o", "x", "%", "@")
MARKERS = ("hd", "dot", "+", "x", "*", "o", "@", "#")  # Plotext's markers, a series each without colour


def monochrome(app) -> bool:
    """No colours to tell series apart: ``NO_COLOR`` is set, or the theme is a monochrome one (phosphor)."""
    return bool(getattr(app, "no_color", False)) or themes.current().monochrome


def charts_available() -> bool:
    """Whether textual-plotext (the extra ``charts``) is installed."""
    return importlib.util.find_spec("textual_plotext") is not None


def _number(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


class BarChart(Widget):
    """Horizontal bars of ``series`` (a name and a value per label) for ``labels``, with a legend."""

    DEFAULT_CSS = """
    BarChart { height: auto; background: $tf-editor-bg; color: $tf-editor-text; }
    """

    def __init__(self, labels: Sequence[str], series: Mapping[str, Sequence[float]], *, title: str = "",
                 ascii: bool = False, mono: bool | None = None, name: str | None = None, id: str | None = None,
                 classes: str | None = None) -> None:
        super().__init__(name=name, id=id, classes=classes)
        self.ascii = ascii
        self.mono = mono
        self.set_data(labels, series, title=title)

    def set_data(self, labels: Sequence[str], series: Mapping[str, Sequence[float]], *, title: str = "") -> None:
        """New labels and series (each as long as ``labels``; ValueError otherwise, or for a negative value)."""
        for name, values in series.items():
            if len(values) != len(labels):
                raise ValueError(f"{name}: {len(values)} values for {len(labels)} labels")
            if any(v < 0 or not math.isfinite(v) for v in values):
                raise ValueError(f"{name}: bars are for values of 0 or more")
        self.labels = list(labels)
        self.series = {name: list(values) for name, values in series.items()}
        self.title = title
        self.refresh(layout=True)

    # ---------------------------------------------------------------- layout
    @property
    def is_mono(self) -> bool:
        return monochrome(self.app) if self.mono is None else self.mono

    def lines(self) -> list[tuple[str, int | None, float | None]]:
        """The rows to draw, as (label, series index, value): a title, a row per label and series, the legend."""
        rows: list[tuple[str, int | None, float | None]] = []
        if self.title:
            rows.append((self.title, None, None))
        many = len(self.series) > 1
        for index, label in enumerate(self.labels):
            for number, values in enumerate(self.series.values()):
                rows.append((label if number == 0 else "", number, values[index]))
            if many and index < len(self.labels) - 1:
                rows.append(("", None, None))
        rows.append(("", -1, None))  # the legend
        return rows

    def get_content_height(self, container, viewport, width: int) -> int:
        return len(self.lines())

    def fill(self, number: int) -> str:
        return (ASCII_FILLS if self.ascii else FILLS)[number % len(FILLS)]

    def series_style(self, number: int) -> Style:
        if self.is_mono:
            return Style()
        return Style(color=themes.current().hex(SERIES_SLOTS[number % len(SERIES_SLOTS)]))

    def bar(self, value: float, top: float, room: int, number: int) -> str:
        """A bar of ``value`` out of ``top`` in ``room`` cells."""
        if top <= 0 or room <= 0:
            return ""
        length = value / top * room
        whole = int(length)
        fill = self.fill(number)
        text = fill * whole
        if length - whole >= 0.5 and whole < room:
            text += "▌" if fill == "█" else fill  # half a cell: a half block for the full one
        return text

    def render_line(self, y: int) -> Strip:
        width = self.size.width
        base = self.rich_style
        rows = self.lines()
        if y >= len(rows):
            return Strip.blank(width, base)
        label, number, value = rows[y]
        label_width = max([cell_len(l) for l in self.labels] + [1])
        if number is None:  # the title or a gap
            return Strip([Segment(label.center(width) if label else "", base + Style(bold=True))]).crop_extend(
                0, width, base)
        if number == -1:  # the legend
            segments: list[Segment] = [Segment(" " * (label_width + 1), base)]
            for n, name in enumerate(self.series):
                segments += [Segment(self.fill(n) * 2, base + self.series_style(n)), Segment(f" {name}   ", base)]
            return Strip(segments).crop_extend(0, width, base)
        assert value is not None
        top = max((v for values in self.series.values() for v in values), default=0)
        numbers = max(cell_len(_number(v)) for values in self.series.values() for v in values)
        room = max(0, width - label_width - numbers - 3)
        text = self.bar(value, top, room, number)
        segments = [Segment(label + " " * (label_width - cell_len(label)) + " ", base),
                    Segment(text, base + self.series_style(number)),
                    Segment(" " + _number(value), base)]
        return Strip(segments).crop_extend(0, width, base)


def _rgb(colour: str) -> tuple[int, int, int]:
    value = themes.current().hex(colour)
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


try:  # the extra "charts"
    from textual_plotext import PlotextPlot as _PlotBase
except ImportError:  # pragma: no cover - depends on what is installed
    _PlotBase = None


if _PlotBase is not None:

    class Chart(_PlotBase):
        """A plot on axes (lines, scatter, bars) through textual-plotext, in the theme's colours; without
        colour and with a marker per series on a monochrome terminal (``mono`` None: decided by the app)."""

        DEFAULT_CSS = "Chart { background: $tf-editor-bg; color: $tf-editor-text; }"

        def __init__(self, *, mono: bool | None = None, name: str | None = None, id: str | None = None,
                     classes: str | None = None) -> None:
            super().__init__(name=name, id=id, classes=classes)
            self.mono = mono
            self._draw = None  # the last chart asked for, drawn again after a change of theme
            self._ready = False  # mounted: the app's theme can be read

        @property
        def is_mono(self) -> bool:
            return monochrome(self.app) if self.mono is None else self.mono

        def on_mount(self) -> None:
            self._ready = True
            self.app.theme_changed_signal.subscribe(self, lambda theme: self._redraw())
            self._redraw()

        def _use_theme(self) -> None:
            from plotext._dict import themes as plotext_themes

            if self.is_mono:
                self.theme = "clear"
                return
            palette = themes.current()
            name = f"turboframe-{palette.name}"
            if name not in plotext_themes:
                bg, fg = palette.ui.get("editor-bg", "black"), palette.ui.get("editor-text", "white")
                plotext_themes[name] = [_rgb(bg), _rgb(bg), _rgb(fg), "default",
                                        [_rgb(slot) for slot in SERIES_SLOTS]]
            self.theme = name

        def _redraw(self) -> None:
            if not self._ready:
                return
            self._use_theme()
            if self._draw is not None:
                self._draw()
            self.refresh()

        def _set(self, draw) -> None:
            self._draw = draw
            self._redraw()

        def _series(self, kind: str, x, series: Mapping[str, Sequence[float]], title: str, xlabel: str,
                    ylabel: str) -> None:
            def draw() -> None:
                plt = self.plt
                plt.clear_data()
                plt.clear_figure()
                for number, (label, values) in enumerate(series.items()):
                    options = {"label": label}
                    if self.is_mono:
                        options["marker"] = MARKERS[number % len(MARKERS)]
                    getattr(plt, kind)(list(x), list(values), **options)
                plt.title(title)
                plt.xlabel(xlabel)
                plt.ylabel(ylabel)

            self._set(draw)

        def lines(self, x: Sequence[float], series: Mapping[str, Sequence[float]], *, title: str = "",
                  xlabel: str = "", ylabel: str = "") -> None:
            """A line for each series over ``x``, with a legend."""
            self._series("plot", x, series, title, xlabel, ylabel)

        def scatter(self, x: Sequence[float], series: Mapping[str, Sequence[float]], *, title: str = "",
                    xlabel: str = "", ylabel: str = "") -> None:
            """The points of each series over ``x``, with a legend."""
            self._series("scatter", x, series, title, xlabel, ylabel)

        def bars(self, labels: Sequence[str], series: Mapping[str, Sequence[float]], *, title: str = "",
                 xlabel: str = "", ylabel: str = "") -> None:
            """Vertical bars of each series for ``labels``, side by side, with a legend."""
            def draw() -> None:
                plt = self.plt
                plt.clear_data()
                plt.clear_figure()
                if len(series) == 1:
                    label, values = next(iter(series.items()))
                    plt.bar(list(labels), list(values), label=label, **({"marker": "#"} if self.is_mono else {}))
                else:
                    plt.multiple_bar(list(labels), [list(v) for v in series.values()], labels=list(series))
                plt.title(title)
                plt.xlabel(xlabel)
                plt.ylabel(ylabel)

            self._set(draw)

else:

    class Chart(Widget):  # type: ignore[no-redef]
        """Charts on axes need the extra ``charts``."""

        def __init__(self, *args, **kwargs) -> None:
            raise ImportError(_('Charts need the extra "charts": pip install "turboframe[charts]"'))
