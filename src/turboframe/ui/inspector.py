# SPDX-License-Identifier: GPL-3.0-or-later
"""The UI inspector: the running application's widgets, as a tree, and what each one is (#21).

It reads the widgets Textual already keeps; it adds no dependency, changes nothing in the application but a
class on the widget it points at (a tint over it), and is opened only when the application, or the person running
it, asks for it.

- ``widget_tree(root)`` is the tree as data: one ``Node`` per widget, depth first, with its depth, its label
  (``Type#id.class``) and whether it has the focus, is hidden or is the one under the mouse.
- ``widget_details(widget)`` is what the inspector shows about one widget: its type and module, id and
  classes, where it is on the screen, whether it can take the focus or has it, whether it is shown, its Turbo
  Vision state and options, a few of its styles, and its CSS path.
- ``inspect_text(app)`` is every screen of the app as an indented text, to log or copy (a bug report, a test
  that fails).
- ``InspectorWindow`` is the window: the tree of the screen in front (the window itself left out) above, the
  chosen widget's details below. The widget under the bar is tinted. F5 reads the tree again, Ctrl+F
  goes to the widget that had the focus, Ctrl+C copies ``inspect_text``.
- ``open_inspector(app)`` puts the window on the desktop (or brings it to the front).

``DesktopApp`` binds Ctrl+F12 to ``open_inspector`` when the environment has ``TURBOFRAME_INSPECTOR=1``, so
any application can be inspected without a change to it; an application may also give it a menu item.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widget import Widget
from textual_vision.constants import OptionFlag, StateFlag
from textual_vision.group import TVViewMixin

from turboframe.i18n import _
from turboframe.ui.windows import HRule, MessageList, TVWindow

__all__ = ["ENV", "INSPECTED", "InspectorWindow", "Node", "inspect_text", "inspector_enabled", "open_inspector",
           "widget_details", "widget_label", "widget_tree"]

ENV = "TURBOFRAME_INSPECTOR"  # "1": DesktopApp binds Ctrl+F12 to open_inspector
INSPECTED = "-tf-inspected"  # the class the inspector gives the widget it points at
STYLES = ("display", "visibility", "layout", "dock", "layer", "width", "height", "color", "background", "border")


def inspector_enabled(environ=None) -> bool:
    """Whether the environment asks for the inspector (``TURBOFRAME_INSPECTOR=1``)."""
    return (os.environ if environ is None else environ).get(ENV, "") == "1"


def widget_label(widget: Widget) -> str:
    """``Type#id.class.class``: the widget as a CSS selector would name it (the inspector's own class left out)."""
    label = type(widget).__name__
    if widget.id:
        label += f"#{widget.id}"
    classes = sorted(c for c in widget.classes if c != INSPECTED)
    if classes:
        label += "".join(f".{c}" for c in classes)
    return label


def shown(widget: Widget) -> bool:
    """Whether the widget and every one of its ancestors are displayed and visible."""
    node: Widget | None = widget
    while isinstance(node, Widget):
        if not node.display or not node.visible:
            return False
        node = node.parent  # type: ignore[assignment]
    return True


@dataclass
class Node:
    """One widget of the tree."""

    widget: Widget
    depth: int
    label: str
    focused: bool = False
    hidden: bool = False
    hovered: bool = False

    def line(self) -> str:
        """The node as a line of the inspector: indented, with ``*`` for the focus, ``~`` for the mouse and
        ``(hidden)``."""
        marks = ("*" if self.focused else " ") + ("~" if self.hovered else " ")
        hidden = " " + _("(hidden)") if self.hidden else ""
        return f"{marks}{'  ' * self.depth}{self.label}{hidden}"


def widget_tree(root: Widget, *, skip: tuple[Widget, ...] = ()) -> list[Node]:
    """``root`` and the widgets under it, depth first; the widgets in ``skip`` and what is under them are left
    out."""
    focused = root.screen.focused if root.is_attached else None
    hovered = getattr(root.app, "mouse_over", None) if root.is_attached else None
    nodes: list[Node] = []

    def walk(widget: Widget, depth: int) -> None:
        if widget in skip:
            return
        nodes.append(Node(widget, depth, widget_label(widget), widget is focused, not shown(widget),
                          widget is hovered))
        for child in widget.children:
            if isinstance(child, Widget):
                walk(child, depth + 1)

    walk(root, 0)
    return nodes


def _flags(value: int, kind) -> str:
    names = [flag.name.lower() for flag in kind if flag.value and bin(flag.value).count("1") == 1 and value & flag]
    return ", ".join(names) or "-"


def widget_details(widget: Widget) -> list[tuple[str, str]]:
    """What the inspector says about ``widget``, as (name, value) pairs."""
    kind = type(widget)
    region = widget.region
    details = [
        (_("Type"), f"{kind.__module__}.{kind.__qualname__}"),
        (_("Id"), widget.id or "-"),
        (_("Classes"), " ".join(sorted(c for c in widget.classes if c != INSPECTED)) or "-"),
        (_("Region"), f"{region.x},{region.y} {region.width}x{region.height}"),
        (_("Shown"), _("yes") if shown(widget) else _("no")),
        (_("Focus"), _("has it") if widget.has_focus else (_("can take it") if widget.focusable else _("no"))),
        (_("Disabled"), _("yes") if widget.disabled else _("no")),
    ]
    if isinstance(widget, TVViewMixin):
        details.append((_("TV state"), _flags(int(widget.tv_state), StateFlag)))
        details.append((_("TV options"), _flags(int(widget.tv_options), OptionFlag)))
    for name in STYLES:
        if widget.styles.has_rule(name):
            details.append((name, str(getattr(widget.styles, name))))
    details.append((_("CSS path"), " > ".join(widget_label(node) for node in widget.ancestors_with_self[::-1]
                                              if isinstance(node, Widget))))
    return details


def inspect_text(app, *, skip: tuple[Widget, ...] = ()) -> str:
    """Every screen of the app, bottom first, as the inspector's lines."""
    out: list[str] = []
    for number, screen in enumerate(app.screen_stack):
        out.append(f"{_('Screen')} {number}: {widget_label(screen)}")
        out.extend(node.line() for node in widget_tree(screen, skip=skip)[1:])
    return "\n".join(out)


class _TreeList(MessageList):
    """The tree; the window shows the details of the line under the bar."""

    def focus_item(self, item: int) -> None:
        super().focus_item(item)
        window = next((a for a in self.ancestors if isinstance(a, InspectorWindow)), None)
        if window is not None:
            window.point_at(self.original(item))


class InspectorWindow(TVWindow):
    """The screen's widgets above, the chosen one's details below."""

    BINDINGS = [
        Binding("f5", "reread", show=False),
        Binding("ctrl+f", "to_focus", show=False),
        Binding("ctrl+c", "copy_tree", show=False),
    ]
    SCOPED_CSS = False  # the tint is for a widget outside the window
    DEFAULT_CSS = f"""
    InspectorWindow .inspector-tree {{ height: 1fr; }}
    InspectorWindow .inspector-details {{ height: 12; }}
    .{INSPECTED} {{ tint: $accent 35%; }}
    """

    def __init__(self, title: str = "", *, number: int = 0) -> None:
        super().__init__(title or _("Inspector"), number=number)
        self.widgets = _TreeList([])
        self.details = MessageList([])
        self.nodes: list[Node] = []
        self.chosen: Widget | None = None
        self.last_focus: Widget | None = None

    def compose_content(self) -> ComposeResult:
        with Vertical():
            with Vertical(classes="inspector-tree"):
                yield self.widgets
            yield HRule()
            with Vertical(classes="inspector-details"):
                yield self.details

    def on_mount(self) -> None:
        self.reread()

    def on_unmount(self) -> None:
        self._unmark()

    # ------------------------------------------------------------------ the tree
    def root(self) -> Widget:
        return self.screen if self.is_attached else self.app.screen

    def reread(self) -> None:
        """Read the tree again; the bar stays on the same widget when it is still there."""
        focused = self.app.focused
        if focused is not None and self not in focused.ancestors_with_self:
            self.last_focus = focused
        keep = self.chosen
        self.nodes = widget_tree(self.root(), skip=(self,))
        self.widgets.set_list([node.line() for node in self.nodes])
        index = next((i for i, node in enumerate(self.nodes) if node.widget is keep), 0)
        self.select(index)

    def select(self, index: int) -> None:
        if 0 <= index < len(self.nodes):
            self.widgets.focus_original(index)
            self.point_at(index)

    def point_at(self, index: int) -> None:
        """Show the details of the node ``index`` and tint its widget (an outline would cover what
        textual-vision draws)."""
        if not 0 <= index < len(self.nodes):
            return
        widget = self.nodes[index].widget
        if widget is not self.chosen:
            self._unmark()
            self.chosen = widget
            if widget.is_attached and not isinstance(widget, Screen):
                widget.add_class(INSPECTED)
        width = max((len(name) for name, _value in widget_details(widget)), default=0)
        self.details.set_list([f"{name:<{width}}  {value}" for name, value in widget_details(widget)])

    def _unmark(self) -> None:
        if self.chosen is not None:
            self.chosen.remove_class(INSPECTED)

    def node_of(self, widget: Widget) -> int:
        return next((i for i, node in enumerate(self.nodes) if node.widget is widget), -1)

    # ------------------------------------------------------------------ the keys
    def action_reread(self) -> None:
        self.reread()

    def action_to_focus(self) -> None:
        if self.last_focus is not None:
            self.select(self.node_of(self.last_focus))

    def action_copy_tree(self) -> None:
        text = inspect_text(self.app, skip=(self,))
        copy = getattr(self.app, "copy_to_clipboard", None)
        if copy is not None:
            copy(text)
        hint = getattr(self.app, "hint", None)
        if hint is not None:
            hint(_("The widget tree is in the clipboard"))


def open_inspector(app) -> InspectorWindow:
    """The app's inspector window, put on the desktop the first time and brought to the front."""
    window = next(iter(app.screen.query(InspectorWindow)), None)
    focused = app.focused
    if window is None:
        window = InspectorWindow()
        window.last_focus = focused
        app.insert_window(window)
    else:
        if focused is not None and window not in focused.ancestors_with_self:
            window.last_focus = focused
        app.raise_window(window)
        window.reread()
    return window
