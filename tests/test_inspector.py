# SPDX-License-Identifier: GPL-3.0-or-later
"""The UI inspector (#21): the tree as data, a widget's details, the window, Ctrl+F12 under
TURBOFRAME_INSPECTOR=1."""

from __future__ import annotations

from textual.app import ComposeResult
from textual_vision.button import Button
from textual_vision.input_line import InputLine

from turboframe.testing import wait_for
from turboframe.ui import inspector
from turboframe.ui.app import DesktopApp
from turboframe.ui.inspector import INSPECTED, InspectorWindow, open_inspector, widget_details, widget_tree
from turboframe.ui.windows import TVWindow

SIZE = (110, 34)


class FormWindow(TVWindow):
    def __init__(self) -> None:
        super().__init__("Contact", number=1)
        self.name_line = InputLine(id="name")
        self.ok = Button("~O~K", id="ok", classes="primary")

    def compose_content(self) -> ComposeResult:
        yield self.name_line
        yield self.ok


class Desk(DesktopApp):
    def on_mount(self) -> None:
        self.form = FormWindow()
        self.insert_window(self.form)


def labels(nodes) -> list[str]:
    return [node.label for node in nodes]


async def test_the_tree_names_widgets_as_selectors_and_marks_the_focus():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.form.is_mounted, what="the window")
        app.form.name_line.focus()
        await pilot.pause()
        nodes = widget_tree(app.form)
        assert nodes[0].label == "FormWindow" and nodes[0].depth == 0
        assert "InputLine#name" in labels(nodes)
        ok = next(node for node in nodes if node.widget is app.form.ok)
        assert ok.label == "Button#ok.primary" and ok.depth > 0
        name = next(node for node in nodes if node.widget is app.form.name_line)
        assert name.focused and not ok.focused
        assert name.line().startswith("* ") and "InputLine#name" in name.line()


async def test_hidden_widgets_and_skipped_subtrees():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.form.is_mounted, what="the window")
        app.form.ok.display = False
        await pilot.pause()
        ok = next(node for node in widget_tree(app.form) if node.widget is app.form.ok)
        assert ok.hidden and ok.line().endswith("(hidden)")
        assert app.form not in [node.widget for node in widget_tree(app.screen, skip=(app.form,))]


async def test_the_details_of_a_widget():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.form.is_mounted, what="the window")
        details = dict(widget_details(app.form.ok))
        assert details["Type"] == "textual_vision.button.Button"
        assert details["Id"] == "ok" and details["Classes"] == "primary"
        assert details["Shown"] == "yes" and details["Focus"] in ("can take it", "has it")
        assert "selectable" in details["TV options"]
        path = details["CSS path"].split(" > ")
        assert path[0] == "ShadowScreen#_default" and "FormWindow" in path and path[-1] == "Button#ok.primary"
        x, y = details["Region"].split()[0].split(",")
        assert int(x) >= 0 and int(y) >= 0


async def test_the_window_follows_the_bar_outlines_the_widget_and_goes_to_the_focus():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.form.is_mounted, what="the window")
        app.form.name_line.focus()
        await pilot.pause()
        window = open_inspector(app)
        await wait_for(pilot, lambda: window.is_mounted and window.nodes, what="the inspector")
        assert window not in [node.widget for node in window.nodes]  # it leaves itself out
        assert window.last_focus is app.form.name_line
        window.widgets.focus()
        await pilot.press("ctrl+f")
        await wait_for(pilot, lambda: window.chosen is app.form.name_line, what="the widget with the focus")
        assert app.form.name_line.has_class(INSPECTED)
        assert any(line.startswith("Id") and line.endswith("name") for line in window.details.items)
        await pilot.press("down")
        await wait_for(pilot, lambda: window.chosen is not app.form.name_line, what="the next widget")
        assert not app.form.name_line.has_class(INSPECTED) and window.chosen.has_class(INSPECTED)
        assert open_inspector(app) is window  # a second time: the same window, in front
        window.close()
        await wait_for(pilot, lambda: not window.is_attached, what="closed")
        assert not any(w.has_class(INSPECTED) for w in app.screen.walk_children())


async def test_f5_reads_the_tree_again():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.form.is_mounted, what="the window")
        window = open_inspector(app)
        await wait_for(pilot, lambda: window.nodes, what="the inspector")
        await app.form.content.mount(Button("~E~xtra", id="extra"))
        assert "Button#extra" not in labels(window.nodes)
        window.widgets.focus()
        await pilot.press("f5")
        await wait_for(pilot, lambda: "Button#extra" in labels(window.nodes), what="the tree read again")


async def test_inspect_text_lists_every_screen():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.form.is_mounted, what="the window")
        text = inspector.inspect_text(app)
        assert text.splitlines()[0].startswith("Screen 0: ")
        assert "Button#ok.primary" in text


async def test_ctrl_f12_only_when_the_environment_asks(monkeypatch):
    monkeypatch.delenv(inspector.ENV, raising=False)
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.form.is_mounted, what="the window")
        await pilot.press("ctrl+f12")
        await pilot.pause()
        assert not app.screen.query(InspectorWindow)
    monkeypatch.setenv(inspector.ENV, "1")
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.form.is_mounted, what="the window")
        await pilot.press("ctrl+f12")
        await wait_for(pilot, lambda: app.screen.query(InspectorWindow), what="the inspector")


def test_inspector_enabled():
    assert inspector.inspector_enabled({inspector.ENV: "1"})
    assert not inspector.inspector_enabled({inspector.ENV: "0"}) and not inspector.inspector_enabled({})
