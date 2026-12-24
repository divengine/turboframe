# SPDX-License-Identifier: GPL-3.0-or-later
"""The catalog's scenarios: one function each, which is also the code the catalog shows (F4).

A scenario either yields widgets, shown in a window, or is an action that runs on the application (a dialog,
some windows) and returns what to say in the status line. ``source`` says whose component it is: Textual's
and textual-vision's are used as they are (native, docs/capability-matrix.md); TurboFrame's are composed
from them.

Adding one: write a function under ``@scenario(...)``, and the catalog lists it; tests/test_catalog.py opens
every scenario.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal
from pathlib import Path
from typing import Literal

import textual.widgets as tw
from textual.app import App
from textual.suggester import SuggestFromList
from textual.validation import Integer
from textual.widget import Widget
from textual_vision.cluster import CheckBoxes, RadioButtons
from textual_vision.combo_box import ComboBox
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.input_line import InputLine
from textual_vision.label import Label as TVLabel

from turboframe.text import cell_width, fit_cells
from turboframe.ui import themes
from turboframe.ui.data import Column, ListSource, RecordTable
from turboframe.ui.designer import FieldDraft, Kind, dataclass_source
from turboframe.ui.hexview import HexDocument, HexView
from turboframe.ui.charts import BarChart
from turboframe.ui.tasks import run_task
from turboframe.ui.colorpicker import Attribute, pick_attribute
from turboframe.ui.dialogs import FileDialog, InputDialog, confirm, open_files
from turboframe.ui.diffview import DiffView
from turboframe.ui.fields import DateField, NumberField, TimeField, pick_date
from turboframe.ui.forms import FormStep, form_field, prompt, run_wizard
from turboframe.ui.filter import Filtered
from turboframe.ui.history import HistoryInput
from turboframe.ui.keymap import edit_keys
from turboframe.ui.localmenu import pop_local_menu
from turboframe.ui.progress import ProgressDialog, run_with_progress
from turboframe.ui.themeeditor import edit_theme
from turboframe.ui.themes import WINDOW_PALETTES
from turboframe.ui.windowlist import choose_window
from turboframe.ui.windows import MessageList, TVWindow

TEXTUAL = "Textual"
VISION = "textual-vision"
TURBOFRAME = "TurboFrame"

INPUT = "Input"
LISTS = "Lists"
TEXT = "Text"
DIALOGS = "Dialogs"
WINDOWS = "Windows"
DATA = "Data"
COMMANDS = "Commands"


@dataclass(frozen=True)
class Scenario:
    title: str
    category: str
    source: str  # TEXTUAL, VISION or TURBOFRAME
    about: str
    keys: str
    run: Callable[..., Iterable[Widget]] | Callable[[App], Awaitable[str]]
    action: bool  # run(app) is awaited; otherwise run() yields the widgets of the scenario's window
    palette: str | None = None  # the window's (turboframe.ui.themes.WINDOW_PALETTES); blue by default

    @property
    def kind(self) -> str:
        """The class of docs/capability-matrix.md: used as it is, or composed by TurboFrame."""
        return "composed" if self.source == TURBOFRAME else "native"

    @property
    def label(self) -> str:
        return f"{self.category}: {self.title} [{self.source}]"

    @property
    def code(self) -> str:
        return inspect.getsource(self.run)


SCENARIOS: list[Scenario] = []


def scenario(title: str, category: str, source: str, about: str, keys: str = "", *, action: bool = False,
             palette: str | None = None):
    def add(run):
        SCENARIOS.append(Scenario(title, category, source, about, keys, run, action, palette))
        return run
    return add


# ------------------------------------------------------------------ input and selection

@scenario("Input with validation and suggestions", INPUT, TEXTUAL,
          "Input checks what is typed (here a whole number from 1 to 100) and can suggest a completion.",
          "Type; Right accepts the suggestion; Tab moves on")
def validated_input():
    yield tw.Label("A number from 1 to 100:")
    yield tw.Input(placeholder="42", validators=[Integer(minimum=1, maximum=100)], id="number")
    yield tw.Label("A colour:")
    yield tw.Input(placeholder="red, green, blue...", id="colour",
                   suggester=SuggestFromList(["red", "green", "blue", "yellow"], case_sensitive=False))


@scenario("A date in a masked input", INPUT, TEXTUAL,
          "MaskedInput takes only what its template allows: here a date as year, month and day.",
          "Type the digits; the dashes are already there")
def masked_date():
    yield tw.Label("Date (YYYY-MM-DD):")
    yield tw.MaskedInput(template="9999-99-99", id="date")


@scenario("Select and SelectionList", INPUT, TEXTUAL,
          "Choose one from a drop-down, or several from a list.",
          "Enter opens the drop-down; Space marks a line")
def selections():
    yield tw.Select([("Linux", "linux"), ("Windows", "windows"), ("macOS", "macos")], prompt="Platform")
    yield tw.SelectionList(("Watch folders", "watch", True), ("Language servers", "lsp", True),
                           ("Web mode", "web", False), ("Consoles", "console", False))


@scenario("Check boxes, radio buttons and a switch", INPUT, TEXTUAL,
          "Textual's own: a RadioSet, a Checkbox and a Switch.",
          "Arrows move; Space or Enter changes")
def toggles():
    yield tw.RadioSet("Unified diff", "Side by side")
    yield tw.Checkbox("Keep the file's newlines", True)
    yield tw.Switch(value=True)


@scenario("Turbo Vision controls", INPUT, VISION,
          "textual-vision's input line, clusters and combo box, with hotkeys: Alt and the marked letter "
          "reaches the control a label is linked to.",
          "Alt+N, Alt+O, Alt+P; Space marks a box", palette="gray")  # the dialogs' colours
def vision_controls():
    name = InputLine(max_len=40)
    name.data = "notes.md"
    options = CheckBoxes(["~C~ase sensitive", "~W~hole words"])
    scope = RadioButtons(["~A~ll files", "~O~pen files"])
    yield TVLabel("~N~ame", link=name)
    yield name
    yield TVLabel("~O~ptions", link=options)
    yield options
    yield TVLabel("Sco~p~e", link=scope)
    yield scope
    yield ComboBox(["UTF-8", "Latin-1", "CP437"], editable=False)


@scenario("An input line with a history", INPUT, TURBOFRAME,
          "HistoryInput keeps what was entered in its history (here 'catalog'), offered again with Down.",
          "Enter adds the line to the history; Down shows it", palette="gray")
def history_input():
    line = InputLine(max_len=60)
    yield TVLabel("~S~earch for", link=line)
    yield HistoryInput(line, "catalog")


@scenario("Numbers, dates and times", INPUT, TURBOFRAME,
          "Typed input lines (turboframe.ui.fields): each takes only what its type can hold, reads it as an "
          "int, a Decimal, a date or a time, and says what is wrong with the text.",
          "Up and Down change the value; Page Up and Page Down by more; Ctrl+Down opens the calendar",
          palette="gray")
def typed_fields():
    count = NumberField(3, minimum=1, maximum=10)
    price = NumberField(Decimal("9.95"), decimals=2, step=Decimal("0.05"))
    day = DateField(date(2026, 12, 22))
    hour = TimeField(time(9, 30))
    yield TVLabel("~C~opies (1 to 10)", link=count)
    yield count
    yield TVLabel("~P~rice", link=price)
    yield price
    yield TVLabel("~D~ate", link=day)
    yield day
    yield TVLabel("~T~ime", link=hour)
    yield hour


# ------------------------------------------------------------------ lists, tables and trees

@scenario("A data table", LISTS, TEXTUAL,
          "DataTable: columns, rows, a cursor; sorting is one call (sort()).",
          "Arrows move the cursor")
def data_table():
    table = tw.DataTable(id="table")
    table.add_columns("Release", "Date", "What")
    table.add_rows([("v0.3.0", "2026-12-04", "the web mode"), ("v0.4.0", "2026-12-07", "the console"),
                    ("v0.5.0", "2026-12-10", "the hosted web mode"), ("v0.5.3", "2026-12-18", "console signals")])
    yield table


@scenario("A tree", LISTS, TEXTUAL,
          "Tree: nodes that fold and unfold.",
          "Arrows move; Enter or Space folds")
def tree():
    root = tw.Tree("turboframe", id="tree")
    root.root.expand()
    ui = root.root.add("ui", expand=True)
    for name in ("app", "dialogs", "windows", "console"):
        ui.add_leaf(name)
    root.root.add("web").add_leaf("hosted")
    yield root


@scenario("A list filtered by typing", LISTS, TURBOFRAME,
          "Filtered(MessageList): with the list focused, letters go to the filter line above it; only the "
          "lines that hold it stay.",
          "Type to filter; Backspace; Escape empties it")
def filtered_list():
    yield Filtered(MessageList(["app.py", "dialogs.py", "diffview.py", "editor.py", "explorer.py", "filter.py",
                                "history.py", "palette.py", "progress.py", "themes.py", "windows.py"]))


# ------------------------------------------------------------------ text
@scenario("Text in cells", TEXT, TURBOFRAME,
          "turboframe.text measures and cuts text in cells, as the screen draws it, by grapheme: an accent stays "
          "on its letter, a CJK character takes two cells, an emoji joined with ZWJ is one. fit_cells() cuts to "
          "a width and pads, so the bar after each sample stays in one column (#22).",
          "Up and Down move; the bars do not")
def text_in_cells():
    samples = ["Plain ASCII text", "Cafe\u0301 cre\u0300me", "\u65e5\u672c\u8a9e\u306e\u30c6\u30ad\u30b9\u30c8",
               "\U0001f469\u200d\U0001f4bb at work", "\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd"]
    yield MessageList([f"{cell_width(text):>3} cells |{fit_cells(text, 12, pad=True)}|" for text in samples])

@scenario("A code editor", TEXT, TEXTUAL,
          "TextArea with line numbers, undo and, with textual[syntax], syntax colours. TurboFrame's "
          "CodeEditor builds on it (atomic saves, language servers).",
          "Type; Ctrl+Z undoes")
def code_area():
    area = tw.TextArea('def hello(name):\n    return f"Hello, {name}"\n', show_line_numbers=True, id="code")
    if "python" in area.available_languages:
        area.language = "python"
    yield area


@scenario("Markdown", TEXT, TEXTUAL,
          "Markdown renders headings, lists, tables and code.",
          "")
def markdown():
    yield tw.Markdown("# TurboFrame\n\n- **native**: Textual's widgets, as they are\n- **composed**: TurboFrame's\n\n"
                      "| Release | What |\n|---|---|\n| v0.4.0 | the console |\n| v0.5.0 | the hosted web mode |\n")


@scenario("A diff", TEXT, TURBOFRAME,
          "DiffView draws git's diff: unified or side by side, the words that changed in a stronger shade.",
          "S switches unified and side by side; N and P go to the hunks")
def diff():
    class SampleDiff(DiffView):
        def on_mount(self) -> None:  # Textual calls DiffView's on_mount too
            self.show("diff --git a/hello.py b/hello.py\n--- a/hello.py\n+++ b/hello.py\n@@ -1,2 +1,2 @@\n"
                      " def hello(name):\n-    return 'Hello ' + name\n+    return f\"Hello, {name}\"\n")

    yield SampleDiff()


@scenario("Bytes in hexadecimal", TEXT, TURBOFRAME,
          "HexView: a file's bytes in hexadecimal and as text, read a page at a time. It changes nothing until "
          "Editing (Ctrl+E); then a digit changes half a byte, Ctrl+Z undoes, and the changes show in another "
          "colour. TextFileView (ui.textview) shows a text file of any size the same way.",
          "Arrows; Tab to the text column; Ctrl+E, then type 4 1")
def hex_bytes():
    yield HexView(HexDocument(data="TurboFrame\n".encode() + bytes(range(256))), id="bytes")


# ------------------------------------------------------------------ data

@scenario("Progress and a sparkline", DATA, TEXTUAL,
          "ProgressBar and Sparkline, for a value and for a series.",
          "")
def progress_and_sparkline():
    class Bar(tw.ProgressBar):
        def on_mount(self) -> None:
            self.update(progress=60)

    yield Bar(total=100, show_eta=False, id="bar")
    yield tw.Sparkline([1, 3, 2, 5, 8, 6, 9, 4, 7], summary_function=max)


@scenario("A table fed a page at a time", DATA, TURBOFRAME,
          "RecordTable: a DataTable fed by a data source, a page at a time (100,000 records here, 100 rows held "
          "at first): a click on a header sorts, Space marks, F2 edits the Qty. RecordTree: a Tree whose "
          "children come when a node is opened.",
          "Click a header; Space marks; F2 edits")
def record_table():
    @dataclass(frozen=True)
    class Item:
        id: int
        name: str
        qty: int

    source = ListSource([Item(n, f"item {n:06}", n * 7 % 100) for n in range(100_000)], key="id")
    yield RecordTable(source, [Column("id", "Id", width=7), Column("name", "Name", width=12),
                               Column("qty", "Qty", width=5, editable=True, parse=int)], page_size=100,
                      id="records")


@scenario("Bars with a legend", DATA, TURBOFRAME,
          "BarChart (ui.charts): a bar for each label and series, the value at its end and a legend, in the theme's "
          "colours. Each series has a fill of its own, so a monochrome terminal still tells them apart. Plots on "
          "axes are Chart, through textual-plotext (the extra charts); images are ImagePreview (ui.images).",
          "")
def bars_with_a_legend():
    yield BarChart(["Mon", "Tue", "Wed"], {"Sent": [120, 340, 210], "Failed": [8, 30, 12]}, title="Mail per day")


@scenario("Tabs", DATA, TEXTUAL,
          "TabbedContent: one pane at a time.",
          "Left and Right on the tabs")
def tabs():
    with tw.TabbedContent("Native", "Composed"):
        yield tw.Static("Textual's and textual-vision's widgets, used as they are.")
        yield tw.Static("TurboFrame's components, made from them.")


# ------------------------------------------------------------------ dialogs and windows

@scenario("A question", DIALOGS, TURBOFRAME,
          "confirm() is a MessageBox with Yes and No; run_dialog() returns the command it ended with.",
          "Y or N; Escape cancels", action=True)
async def question(app) -> str:
    answer = await app.run_dialog(confirm("Delete", "Delete notes.md?"))
    return {Command.YES: "Yes", Command.NO: "No"}.get(answer, "Cancelled")


@scenario("An input dialog", DIALOGS, TURBOFRAME,
          "InputDialog: one line, its history, OK and Cancel.",
          "Type; Enter is OK", action=True)
async def input_dialog(app) -> str:
    dialog = InputDialog("Rename", "~N~ew name", "notes.md")
    if await app.run_dialog(dialog) == Command.OK:
        return f"New name: {dialog.value}"
    return "Cancelled"


@scenario("A calendar", DIALOGS, TURBOFRAME,
          "pick_date() runs a CalendarDialog: one month, the days outside the range greyed.",
          "Arrows move the day; Page Up and Page Down the month; Enter chooses", action=True)
async def calendar_dialog(app) -> str:
    chosen = await pick_date(app, date(2026, 12, 22), maximum=date(2027, 12, 31))
    return f"Chosen: {chosen.isoformat()}" if chosen is not None else "Cancelled"


@scenario("A task to wait for", DIALOGS, TURBOFRAME,
          "run_task() runs a job under a TaskDialog: what it says, a bar and the time. Background closes the dialog "
          "and the job goes on, in the task list (TaskListWindow); Cancel stops it and kills its processes; a "
          "failure opens an ErrorDialog with the traceback and Copy (ui.tasks).",
          "Wait for it to end; or Enter (Background); or Esc (Cancel)", action=True)
async def task_dialog(app) -> str:
    async def count(task):
        for n in range(40):
            task.progress(n / 40, f"{n} of 40")
            await asyncio.sleep(0.05)
        return 40

    task = await run_task(app, "Count to 40", count)
    return f"The task is {task.state}" + (f": {task.result}" if task.state == "done" else "")


@scenario("A colour and attributes", DIALOGS, TURBOFRAME,
          "pick_attribute() runs a ColorDialog: the theme's 16 colours for the text and the background, a "
          "#RRGGBB typed in their lines, bold, italic, underline and reverse, and a sample. pick_colour() asks "
          "for one colour.",
          "Arrows choose a colour; Tab to the next control; Enter accepts", action=True)
async def colour_dialog(app) -> str:
    chosen = await pick_attribute(app, Attribute("yellow", "blue", bold=True))
    return f"Chosen: {chosen}" if chosen is not None else "Cancelled"


@dataclass
class Meeting:
    """The form of the "A form dialog" scenario: each field's type chooses its control."""

    subject: str = form_field("~S~ubject", required=True, width=30)
    day: date = form_field("~D~ay", default=date(2026, 12, 22))
    starts: time = form_field("S~t~arts", default=time(10, 0))
    minutes: int = form_field("~M~inutes", default=30, minimum=15, maximum=240, step=15)
    online: bool = form_field("~O~nline", default=True)


@scenario("A form dialog", DIALOGS, TURBOFRAME,
          "prompt() builds a form from a dataclass (turboframe.ui.forms) and returns an instance of it; OK with "
          "something wrong stays, says what under the fields and goes to the first wrong control.",
          "Tab moves; Up and Down change a number, a date or a time; Enter is OK", action=True)
async def form_dialog(app) -> str:
    meeting = await prompt(app, Meeting, "New meeting")
    return f"{meeting.subject}: {meeting.day} {meeting.starts:%H:%M}, {meeting.minutes} minutes" if meeting \
        else "Cancelled"


@scenario("A form written out", DIALOGS, TURBOFRAME,
          "The form designer (turboframe.ui.designer) turns a list of FieldDraft into the dataclass a person "
          "would write: dataclass_source() gives the module, build_model() the class for a preview, and nothing "
          "is executed. examples/designer edits the fields in a window (#21).",
          "Up and Down move through the source")
def form_written_out():
    drafts = [FieldDraft("name", Kind.TEXT, "~N~ame", required=True), FieldDraft("born", Kind.DATE, "~B~orn"),
              FieldDraft("kind", Kind.CHOICE, "~P~erson or company", choices="person, company")]
    yield MessageList(dataclass_source("Contact", drafts).splitlines())


@dataclass
class Project:
    name: str = form_field("~N~ame", required=True, width=24)
    kind: Literal["Application", "Library"] = form_field("~K~ind", default="Application", columns=2)


@dataclass
class Licence:
    licence: Literal["GPL-3.0-or-later", "MIT", "Apache-2.0"] = form_field("~L~icence", default="MIT")


@scenario("A wizard", DIALOGS, TURBOFRAME,
          "run_wizard(): steps with Back, Next and Finish; each step checked before the next, what was typed "
          "kept on Back. FormStep makes a step of a form.",
          "Enter is Next; Alt+B goes back; Escape cancels", action=True)
async def wizard(app) -> str:
    values = await run_wizard(app, "New project", [FormStep("Project", Project, text="What it is called."),
                                                   FormStep("Licence", Licence)], width=56, height=16)
    return f"{values[0].name} ({values[0].kind}), {values[1].licence}" if values else "Cancelled"


@scenario("Change the keys", COMMANDS, TURBOFRAME,
          "edit_keys(): the commands of COMMAND_DEFS and their keys; Enter, then the new key pressed. A key another "
          "command has is refused and the dialog says whose. OK puts them in force (this catalog's own); the "
          "application keeps what it returns.",
          "Enter, then press the key; Alt+R removes, Alt+D gives the default back", action=True)
async def change_keys(app) -> str:
    keys = await edit_keys(app)
    return "Cancelled" if keys is None else f"Keys changed: {keys or 'none'}"


@scenario("Edit a theme", WINDOWS, TURBOFRAME,
          "edit_theme(): every colour of a theme (the 16 slots, the $tf-* roles, the syntax roles), the desktop "
          "painted as each one changes; OK keeps it as a theme of the user's (themes.theme_data() to keep it).",
          "Enter on a colour, type blue or #RRGGBB, Enter", action=True)
async def theme_editor(app) -> str:
    palette = await edit_theme(app)
    return "Cancelled" if palette is None else f"Theme {palette.name}: {themes.theme_data(palette)}"


@scenario("The file dialog", DIALOGS, TURBOFRAME,
          "FileDialog: folders, wildcards and a name line; in a hosted session, the workspace's files only.",
          "Tab moves between the name, the list and the buttons", action=True)
async def file_dialog(app) -> str:
    dialog = FileDialog("Open", Path(__file__).parent, pattern="*.py")
    if await app.run_dialog(dialog) == Command.OK and dialog.chosen is not None:
        return f"Chosen: {dialog.chosen.name}"
    return "Cancelled"


@scenario("Open several files", DIALOGS, TURBOFRAME,
          "open_files(): file types, Ins to mark several, Alt+F10 to sort or show hidden files, the folder as "
          "breadcrumbs (a click goes up), Backspace up a folder. save_file() asks before replacing a file; "
          "choose_folder() picks a folder.",
          "Ins marks; Alt+F10 sorts; Backspace goes up", action=True)
async def open_several(app) -> str:
    chosen = await open_files(app, "Open", Path(__file__).parent,
                              filters=[("Python files", "*.py"), ("All files", "*")])
    return f"Chosen: {', '.join(p.name for p in chosen)}" if chosen else "Cancelled"


@scenario("A progress box", DIALOGS, TURBOFRAME,
          "run_with_progress() runs a job under a progress box; Esc stops it.",
          "Esc stops the job", action=True)
async def progress_box(app) -> str:
    dialog = ProgressDialog("Count", [("Step", "")])

    async def job() -> int:
        for n in range(1, 11):
            dialog.set("Step", f"{n} of 10")
            dialog.progress(n / 10)
            await asyncio.sleep(0.05)
        return 10

    done = await run_with_progress(app, dialog, job(), lambda steps: ("Done", True, [("Steps", str(steps))]))
    return f"Steps: {done}" if done is not None else "Stopped"


@scenario("Window palettes", WINDOWS, TURBOFRAME,
          "TVWindow(palette=...): each window in one of the six palettes, whatever the theme. Window > Tile "
          "arranges them; F6 goes to the next.",
          "F6 next window; Alt+number brings one up", action=True)
async def window_palettes(app) -> str:
    for palette in WINDOW_PALETTES:
        window = TVWindow(palette.capitalize(), number=app.free_number(), palette=palette)
        app.insert_window(window)
    app.desktop.tile()
    return f"{len(WINDOW_PALETTES)} windows"


@scenario("The window list", WINDOWS, TURBOFRAME,
          "choose_window() (turboframe.ui.windowlist): Borland's Window > List, every window with its number, "
          "the one on top first. The catalog offers it as Window > List, Alt+0.",
          "Type to filter; Enter brings one up; Escape closes", action=True)
async def window_list(app) -> str:
    chosen = await choose_window(app)
    return f"{chosen.title} on top" if chosen is not None else "Cancelled"


@scenario("Commands defined once", COMMANDS, TURBOFRAME,
          "COMMAND_DEFS (turboframe.ui.commands) defines each command once: its menu item, key, status line item "
          "and hint come from it, and whether it can run now and is checked. This local menu (command_menu) "
          "holds the catalog's own: the theme in use is checked; the menus grey what cannot run, and the status "
          "line shows the hint of the item under the bar.",
          "Arrows, Enter chooses; Escape closes", action=True)
async def commands_defined_once(app) -> str:
    menu = app.command_menu(*app.command_defs())
    chosen = await pop_local_menu(app, menu, (4, 3))
    if chosen is None:
        return "Closed"
    app.post_message(CommandMessage(chosen))
    return f"Chose {app.command_defs()[chosen].plain_title}"
