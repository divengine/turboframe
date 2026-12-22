# SPDX-License-Identifier: GPL-3.0-or-later
"""The catalog (examples/catalog): every scenario opens, the list filters by typing, F4 shows a scenario's
code, Options switches the theme, and the actions end with what they say in the status line."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import textual.widgets as tw
from textual_vision.events import CommandMessage

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import history, themes
from turboframe.ui.dialogs import FileDialog, InputDialog, MessageBox
from turboframe.ui.fields import CalendarDialog
from turboframe.ui.forms import FormDialog, Wizard
from turboframe.ui.history import MemoryStore
from turboframe.ui.progress import ProgressDialog
from turboframe.ui.windows import TVWindow

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "catalog"))
import catalog  # noqa: E402
import scenarios  # noqa: E402

SIZE = (120, 40)
WIDGETS = [s for s in scenarios.SCENARIOS if not s.action]
ACTIONS = {s.run.__name__: s for s in scenarios.SCENARIOS if s.action}


@pytest.fixture(autouse=True)
def fresh():
    history.set_store(MemoryStore())


def said(app: catalog.Catalog) -> list[str]:
    """What the app says in its status line from now on."""
    hints: list[str] = []
    shown = app.hint
    app.hint = lambda text: (hints.append(text), shown(text))[1]  # type: ignore[method-assign]
    return hints


def test_every_scenario_says_what_it_is():
    titles = [s.title for s in scenarios.SCENARIOS]
    assert len(set(titles)) == len(titles)
    for s in scenarios.SCENARIOS:
        assert s.about and s.category and s.source in (scenarios.TEXTUAL, scenarios.VISION, scenarios.TURBOFRAME)
        assert s.kind == ("composed" if s.source == scenarios.TURBOFRAME else "native")
        assert s.code.startswith("@scenario(") and f"def {s.run.__name__}(" in s.code
    assert {s.source for s in scenarios.SCENARIOS} == {scenarios.TEXTUAL, scenarios.VISION, scenarios.TURBOFRAME}


@pytest.mark.parametrize("scenario", WIDGETS, ids=lambda s: s.run.__name__)
async def test_a_scenario_opens_in_its_window(scenario):
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        app.open_scenario(scenario)
        await wait_for(pilot, lambda: app.query(catalog.ScenarioWindow), what="its window")
        window = app.query_one(catalog.ScenarioWindow)
        assert window.scenario is scenario
        await wait_for(pilot, lambda: len(window.query("VerticalScroll > *")) > 0, what="its widgets")
        app.open_scenario(scenario)  # again: the same window comes up, no second one
        await pilot.pause()
        assert len(app.query(catalog.ScenarioWindow)) == 1


async def test_the_list_filters_and_enter_opens_a_scenario():
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        window = app.query_one(catalog.ScenariosWindow)
        await wait_for(pilot, lambda: len(window.items) == len(scenarios.SCENARIOS), what="the list")
        window.list.focus()
        await pilot.press(*"sparkline")  # only one scenario says it
        await wait_for(pilot, lambda: window.list.filter_counts()[0] == 1, what="the filter")
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.query(catalog.ScenarioWindow), what="the scenario")
        assert app.query_one(catalog.ScenarioWindow).scenario.run is scenarios.progress_and_sparkline
        await wait_for(pilot, lambda: app.query_one("#bar", tw.ProgressBar).progress == 60, what="its bar")


async def test_f4_shows_the_code_of_the_scenario_opened_last():
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.query(catalog.ScenariosWindow), what="the list")
        assert not app.command_enabled(catalog.CM_SOURCE)  # greyed: no scenario opened yet
        await pilot.press("f4")
        await pilot.pause()
        assert not app.query(catalog.SourceWindow)
        app.open_scenario(scenarios.SCENARIOS[0])
        assert app.command_enabled(catalog.CM_SOURCE) and app.command_problems() == []
        await pilot.press("f4")
        await wait_for(pilot, lambda: app.query(catalog.SourceWindow), what="the source")
        code = app.query_one(catalog.SourceWindow).query_one(tw.TextArea)
        assert code.text == scenarios.SCENARIOS[0].code and code.read_only


async def test_options_switch_the_theme():
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        green = catalog.CM_THEME + catalog.THEME_NAMES.index("phosphor-green")
        app.post_message(CommandMessage(green))
        await wait_for(pilot, lambda: themes.current().name == "phosphor-green", what="the theme")
        assert app.is_checked(green) and not app.is_checked(catalog.CM_THEME)  # Options checks the one in use


async def test_the_question_and_the_input_dialog():
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        hints = said(app)
        app.open_scenario(ACTIONS["question"])
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(MessageBox), what="the question")
        await pilot.press("y")
        await wait_for(pilot, lambda: "Yes" in hints, what="the answer")
        app.open_scenario(ACTIONS["input_dialog"])
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(InputDialog), what="the input dialog")
        await pilot.press(*"plan.md", "enter")
        await wait_for(pilot, lambda: "New name: plan.md" in hints, what="the new name")


async def test_the_calendar():
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        hints = said(app)
        app.open_scenario(ACTIONS["calendar_dialog"])
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(CalendarDialog), what="the calendar")
        await pilot.press("right", "pagedown", "enter")
        await wait_for(pilot, lambda: "Chosen: 2027-01-23" in hints, what="the day")


async def test_the_form_dialog_and_the_wizard():
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        hints = said(app)
        app.open_scenario(ACTIONS["form_dialog"])
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(FormDialog), what="the form")
        await pilot.press("enter")  # no subject: stays
        await pilot.pause()
        assert app.screen.query(FormDialog) and app.screen.dialog.form.errors == {"subject": "Required"}
        await pilot.press(*"Plan", "tab", "tab", "tab", "up", "enter")
        await wait_for(pilot, lambda: "Plan: 2026-12-22 10:00, 45 minutes" in hints, what="the meeting")
        app.open_scenario(ACTIONS["wizard"])
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(Wizard), what="the wizard")
        await pilot.press(*"tf", "enter", "enter")
        await wait_for(pilot, lambda: "tf (Application), MIT" in hints, what="the project")


async def test_a_table_fed_a_page_at_a_time():
    from turboframe.ui.data import RecordTable
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        app.open_scenario(next(s for s in WIDGETS if s.run is scenarios.record_table))
        await wait_for(pilot, lambda: app.query("#records") and app.query_one("#records").row_count, what="rows")
        table = app.query_one("#records", RecordTable)
        assert table.total == 100_000 and table.row_count == 100


async def test_change_the_keys_and_edit_a_theme():
    from turboframe.ui.keymap import KeymapDialog
    from turboframe.ui.themeeditor import ThemeEditorDialog
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        hints = said(app)
        app.open_scenario(ACTIONS["change_keys"])
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, KeymapDialog), what="keys")
        await pilot.press("escape")
        await wait_for(pilot, lambda: "Cancelled" in hints, what="cancelled")
        before = app.theme
        app.open_scenario(ACTIONS["theme_editor"])
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, ThemeEditorDialog),
                       what="the theme editor")
        await pilot.press("escape")
        await wait_for(pilot, lambda: hints.count("Cancelled") == 2, what="cancelled")
        assert app.theme == before


async def test_open_several_files():
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        hints = said(app)
        app.open_scenario(ACTIONS["open_several"])
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(FileDialog)
                       and app.screen.dialog._entries, what="the dialog")
        dialog = app.screen.dialog
        dialog.current = dialog.list
        dialog.list.focus()
        dialog.list.focus_original(dialog._entries.index("catalog.py"))
        await pilot.press("insert")
        dialog.list.focus_original(dialog._entries.index("scenarios.py"))
        await pilot.press("insert", "enter")
        await wait_for(pilot, lambda: "Chosen: catalog.py, scenarios.py" in hints, what="both")


async def test_the_file_dialog_and_the_progress_box():
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        hints = said(app)
        app.open_scenario(ACTIONS["file_dialog"])
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(FileDialog), what="the file dialog")
        await pilot.press("escape")
        await wait_for(pilot, lambda: "Cancelled" in hints, what="Cancel")
        app.open_scenario(ACTIONS["progress_box"])
        await wait_for(pilot, lambda: app.screen.query(ProgressDialog), what="the progress box")
        await wait_for(pilot, lambda: "Steps: 10" in hints, timeout=30, what="the job")


async def test_the_window_palettes():
    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        hints = said(app)
        app.open_scenario(ACTIONS["window_palettes"])
        await wait_for(pilot, lambda: hints and hints[-1].endswith("windows"), what="the windows")
        palettes = [w.palette for w in app.windows() if type(w) is TVWindow]
        assert sorted(palettes) == sorted(themes.WINDOW_PALETTES)


async def test_the_commands_scenario_shows_the_catalogs_commands_in_a_local_menu():
    from textual_vision.menus import MenuBox

    from turboframe.ui.localmenu import LocalMenu

    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        hints = said(app)
        app.open_scenario(next(s for s in scenarios.SCENARIOS if s.run is scenarios.commands_defined_once))
        await wait_for(pilot, lambda: isinstance(app.screen, LocalMenu), what="the local menu")
        names = [item.name for item in app.screen.query_one(MenuBox).menu.items]
        theme = themes.get(app.theme).label
        assert "~S~cenarios" in names and f"√ {theme}" in names
        await pilot.press("enter")  # Scenarios, the first
        await wait_for(pilot, lambda: "Chose Scenarios" in hints, what="the choice")


async def test_the_window_list_scenario_and_alt_0():
    from turboframe.ui.windowlist import WindowListDialog

    app = catalog.Catalog()
    async with app.run_test(size=SIZE) as pilot:
        hints = said(app)
        app.open_scenario(scenarios.SCENARIOS[0])
        await wait_for(pilot, lambda: len(app.windows()) == 2, what="two windows")
        app.open_scenario(next(s for s in scenarios.SCENARIOS if s.run is scenarios.window_list))
        await wait_for(pilot, lambda: dialog_ready(app), what="the window list")
        await pilot.press(*"scenarios", "enter")
        await wait_for(pilot, lambda: "Scenarios on top" in hints, what="the choice")
        await pilot.press("alt+0")
        await wait_for(pilot, lambda: app.screen.query(WindowListDialog), what="Alt+0")
        await pilot.press("escape")
