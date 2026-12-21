# SPDX-License-Identifier: GPL-3.0-or-later
"""Split panes: two widgets side by side (or one above the other) in a window, a divider between them that the
mouse drags. ``Split`` is a Textual container: it goes in a window's ``compose_content``, and a ``Split`` may
hold another one.

    def compose_content(self):
        yield Split(Outline(), TextArea(), size=24)                          # side by side, the first 24 wide
        yield Split(TextArea(), Log(), vertical=True, ratio=0.7)            # one above the other, 70 % on top
"""

from __future__ import annotations

from rich.segment import Segment
from textual import events
from textual.app import ComposeResult
from textual.containers import Container
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget

__all__ = ["Divider", "Split"]


class Divider(Widget):
    """The line between the panes, drawn in the window's text colour; the mouse drags it."""

    DEFAULT_CSS = """
    Divider { width: 1; height: 1fr; }
    Divider.-vertical { width: 1fr; height: 1; }
    Divider:hover, Divider.-dragging { text-style: reverse; }
    """

    def __init__(self, vertical: bool) -> None:
        super().__init__()
        self.vertical = vertical
        self.set_class(vertical, "-vertical")
        self._dragging = False

    def render_line(self, y: int) -> Strip:
        style = self.rich_style
        if self.vertical:
            return Strip([Segment("─" * self.size.width, style)])
        return Strip([Segment("│", style)])

    def on_mouse_down(self, event: events.MouseDown) -> None:
        self._dragging = True
        self.add_class("-dragging")
        self.capture_mouse()
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if self._dragging and isinstance(self.parent, Split):
            self.parent.drag_to(event.screen_y if self.vertical else event.screen_x)

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if self._dragging:
            self._dragging = False
            self.remove_class("-dragging")
            self.release_mouse()
            event.stop()


class Split(Container):
    """``first`` and ``second`` side by side (``vertical``: one above the other), a divider between them.

    The first pane is ``size`` cells wide (rows tall when vertical) when given, else ``ratio`` of the room;
    neither pane gets fewer than ``minimum`` cells while there is room. Dragging the divider, ``set_size`` and
    ``move_divider`` change it and post ``Split.Moved``; a larger or smaller window keeps the first pane's
    share (its ``ratio``)."""

    DEFAULT_CSS = """
    Split { layout: horizontal; width: 1fr; height: 1fr; }
    Split.-vertical { layout: vertical; }
    Split > .split--pane { width: 1fr; height: 1fr; }
    """

    class Moved(Message):
        """The divider moved: ``split.first_size`` is the first pane's size now."""

        def __init__(self, split: Split) -> None:
            super().__init__()
            self.split = split

        @property
        def control(self) -> Split:
            return self.split

    def __init__(self, first: Widget, second: Widget, *, vertical: bool = False, ratio: float = 0.5,
                 size: int | None = None, minimum: int = 3, id: str | None = None,
                 classes: str | None = None) -> None:
        super().__init__(id=id, classes=classes)
        if not 0.0 < ratio < 1.0:
            raise ValueError(f"the first pane's share is between 0 and 1: {ratio}")
        self.first, self.second = first, second
        self.vertical = vertical
        self.ratio = ratio
        self.minimum = max(1, minimum)
        self._wanted = size  # cells, until the split has a size and turns it into a ratio
        self.divider = Divider(vertical)
        self.set_class(vertical, "-vertical")

    def compose(self) -> ComposeResult:
        self.first.add_class("split--pane")
        self.second.add_class("split--pane")
        yield self.first
        yield self.divider
        yield self.second

    # ---------------------------------------------------------------- sizes
    @property
    def room(self) -> int:
        """The cells the two panes share (the split's width, or height when vertical, less the divider)."""
        return max(0, (self.size.height if self.vertical else self.size.width) - 1)

    @property
    def first_size(self) -> int:
        """The first pane's size in cells, as laid out now."""
        return self.first.outer_size.height if self.vertical else self.first.outer_size.width

    def _clamp(self, cells: int) -> int:
        room = self.room
        low, high = min(self.minimum, room // 2), max(0, room - min(self.minimum, room // 2))
        return max(low, min(cells, high))

    def _apply(self) -> None:
        room = self.room
        if room <= 0:
            return
        if self._wanted is not None:
            cells = self._clamp(self._wanted)
            self.ratio = min(max(cells / room, 0.001), 0.999)
            self._wanted = None
        else:
            cells = self._clamp(round(room * self.ratio))
        if self.vertical:
            self.first.styles.height = cells
        else:
            self.first.styles.width = cells

    def on_resize(self, event: events.Resize) -> None:
        self._apply()

    def set_size(self, cells: int) -> None:
        """Make the first pane ``cells`` wide (tall when vertical), within the room and ``minimum``."""
        room = self.room
        if room <= 0:
            self._wanted = cells
            return
        cells = self._clamp(cells)
        self.ratio = min(max(cells / room, 0.001), 0.999)
        self._apply()
        self.post_message(self.Moved(self))

    def move_divider(self, cells: int) -> None:
        """Move the divider ``cells`` to the right (down when vertical; negative: the other way): Borland's
        keyboard way, for a command (Ctrl+arrows would take the editors' own keys)."""
        self.set_size(self.first_size + cells)

    def drag_to(self, screen_offset: int) -> None:
        """The divider dragged to column ``screen_offset`` (row when vertical) of the screen."""
        start = self.region.y if self.vertical else self.region.x
        self.set_size(screen_offset - start)
