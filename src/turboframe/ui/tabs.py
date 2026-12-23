# SPDX-License-Identifier: GPL-3.0-or-later
"""Tabbed documents: several documents in one window, a strip of tabs above them, one shown at a time. The
documents are held by Textual's ``ContentSwitcher``; the strip is drawn in the window's own colours (the active
tab in reverse), and scrolls to keep the active tab in sight when they do not fit.

    window = TabbedWindow("Documents")
    app.insert_window(window)
    await window.tabs.add(TextArea(text), "notes.txt")
    window.tabs.activate("notes.txt")       # or a click on its tab, or Ctrl+PgDn and Ctrl+PgUp
"""

from __future__ import annotations

import asyncio

from collections.abc import Iterator

from rich.segment import Segment
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import ContentSwitcher

from turboframe.ui.windows import TVWindow

__all__ = ["DocumentTabs", "TabStrip", "TabbedWindow"]

SEPARATOR = "│"


class TabStrip(Widget):
    """One row: a tab for each document, the active one in reverse; a click picks one."""

    DEFAULT_CSS = "TabStrip { height: 1; width: 1fr; }"

    def __init__(self) -> None:
        super().__init__()
        self.titles: list[str] = []
        self.active = -1

    def _spans(self) -> list[tuple[int, int]]:
        spans, x = [], 0
        for title in self.titles:
            spans.append((x, x + len(title) + 2))
            x += len(title) + 3  # the title, a space on each side, the separator
        return spans

    def _scroll(self) -> int:
        """The first column shown: where the first tab starts, or a later tab's start that keeps the active tab
        whole in sight (no tab is cut at the left)."""
        spans = self._spans()
        if not (0 <= self.active < len(spans)):
            return 0
        end = spans[self.active][1]
        for start, _end in spans[: self.active + 1]:
            if end - start <= self.size.width:
                return start
        return spans[self.active][0]

    def render_line(self, y: int) -> Strip:
        style = self.rich_style
        active = style + style.__class__(reverse=True)
        segments: list[Segment] = []
        for n, title in enumerate(self.titles):
            segments.append(Segment(f" {title} ", active if n == self.active else style))
            segments.append(Segment(SEPARATOR, style))
        strip = Strip(segments).crop(self._scroll(), self._scroll() + self.size.width)
        return strip.extend_cell_length(self.size.width, style)

    def on_click(self, event: events.Click) -> None:
        x = event.x + self._scroll()
        for n, (start, end) in enumerate(self._spans()):
            if start <= x < end and isinstance(self.parent, DocumentTabs):
                self.parent.activate(self.parent.keys()[n])
                event.stop()
                return


class DocumentTabs(Container):
    """Documents under a strip of tabs, one shown. ``add`` a widget under a title (and a ``key``, by default the
    title), ``activate``, ``close``, ``next`` and ``previous`` (Ctrl+PgDn, Ctrl+PgUp); ``Activated`` is posted
    when another document comes up, ``Closed`` when one goes."""

    DEFAULT_CSS = """
    DocumentTabs { layout: vertical; width: 1fr; height: 1fr; }
    DocumentTabs > ContentSwitcher { width: 1fr; height: 1fr; }
    DocumentTabs > ContentSwitcher > * { width: 1fr; height: 1fr; }
    """

    BINDINGS = [Binding("ctrl+pagedown", "next", show=False), Binding("ctrl+pageup", "previous", show=False)]

    class Activated(Message):
        def __init__(self, tabs: DocumentTabs, key: str) -> None:
            super().__init__()
            self.tabs, self.key = tabs, key

        @property
        def control(self) -> DocumentTabs:
            return self.tabs

    class Closed(Message):
        def __init__(self, tabs: DocumentTabs, key: str, widget: Widget) -> None:
            super().__init__()
            self.tabs, self.key, self.widget = tabs, key, widget

        @property
        def control(self) -> DocumentTabs:
            return self.tabs

    def __init__(self, *, id: str | None = None, classes: str | None = None) -> None:
        super().__init__(id=id, classes=classes)
        self.strip = TabStrip()
        self.switcher = ContentSwitcher()
        self._docs: dict[str, tuple[str, Widget]] = {}  # key -> (title, widget), in tab order
        self._serial = 0

    def compose(self) -> ComposeResult:
        yield self.strip
        yield self.switcher

    # ---------------------------------------------------------------- reading
    def keys(self) -> list[str]:
        """The documents' keys, in tab order."""
        return list(self._docs)

    def __len__(self) -> int:
        return len(self._docs)

    def __iter__(self) -> Iterator[str]:
        return iter(list(self._docs))

    def __contains__(self, key: object) -> bool:
        return key in self._docs

    def widget(self, key: str) -> Widget:
        return self._docs[key][1]

    def title(self, key: str) -> str:
        return self._docs[key][0]

    @property
    def active(self) -> str | None:
        """The key of the document shown, or None without documents."""
        for key, (_title, widget) in self._docs.items():
            if widget.id == self.switcher.current:
                return key
        return None

    # ---------------------------------------------------------------- changing
    async def add(self, widget: Widget, title: str, key: str | None = None, *, activate: bool = True) -> str:
        """Add ``widget`` as a document under ``title`` (its tab) and ``key`` (by default the title), after the
        others; shown when ``activate`` or when it is the first. Returns the key."""
        key = title if key is None else key
        if key in self._docs:
            raise ValueError(f"a document is already there under {key!r}")
        self._serial += 1
        if widget.id is None:  # the switcher shows documents by id
            widget.id = f"document-{self._serial}"
        self._docs[key] = (title, widget)
        await self.switcher.add_content(widget, set_current=activate or len(self._docs) == 1)
        self._update_strip()
        if activate or len(self._docs) == 1:
            self._shown(key)
        return key

    def activate(self, key: str) -> None:
        """Show document ``key``, with the focus in it."""
        widget = self._docs[key][1]
        if self.switcher.current != widget.id:
            self.switcher.current = widget.id
            self._shown(key)
        else:
            self._focus(widget)

    def set_title(self, key: str, title: str) -> None:
        """Change the tab of document ``key`` (a file saved under another name, a mark for unsaved changes)."""
        self._docs[key] = (title, self._docs[key][1])
        self._update_strip()

    async def close(self, key: str) -> None:
        """Take document ``key`` away; the one after it (or before, if it was the last) is shown."""
        keys = self.keys()
        index = keys.index(key)
        was_active = self.active == key
        _title, widget = self._docs.pop(key)
        rest = self.keys()
        if was_active:
            self.switcher.current = None
        # Hidden first, and gone from the screen's map after a refresh: removed at once, a render planned with
        # the old map could still draw it after Textual dropped its styles (a TextArea's KeyError, #138).
        widget.display = False
        if self.is_attached:
            refreshed = asyncio.Event()
            self.call_after_refresh(refreshed.set)
            await refreshed.wait()
        await widget.remove()
        if was_active and rest:
            self.activate(rest[min(index, len(rest) - 1)])
        self._update_strip()
        self.post_message(self.Closed(self, key, widget))

    def next(self, step: int = 1) -> None:
        """Show the next document (``step`` -1: the previous one), round."""
        keys, active = self.keys(), self.active
        if keys and active is not None:
            self.activate(keys[(keys.index(active) + step) % len(keys)])

    def previous(self) -> None:
        self.next(-1)

    def action_next(self) -> None:
        self.next()

    def action_previous(self) -> None:
        self.previous()

    # ---------------------------------------------------------------- inside
    def _update_strip(self) -> None:
        self.strip.titles = [title for title, _widget in self._docs.values()]
        active = self.active
        self.strip.active = self.keys().index(active) if active is not None else -1
        self.strip.refresh()

    def _shown(self, key: str) -> None:
        self._update_strip()
        self.call_after_refresh(self._focus, self._docs[key][1])
        self.post_message(self.Activated(self, key))

    def _focus(self, widget: Widget) -> None:
        if not widget.is_attached:
            return
        if widget.focusable:
            widget.focus()
            return
        for child in widget.query("*"):
            if child.focusable:
                child.focus()
                return


class TabbedWindow(TVWindow):
    """A window holding tabbed documents (``tabs``, a ``DocumentTabs``)."""

    def __init__(self, title: str = "", **kwargs) -> None:
        super().__init__(title, **kwargs)
        self.tabs = DocumentTabs()

    def compose_content(self) -> ComposeResult:
        yield self.tabs
