# SPDX-License-Identifier: GPL-3.0-or-later
"""The form designer and the UI inspector (#21): a form put together field by field, and the widgets of the
running application.

    python examples/designer/designer_desk.py [--language es]   (or ... --web)

What to try:

- The Form designer window holds a contact form. Ins adds a field after the one under the bar, in a form dialog
  (the designer's own fields are a form too); Enter (or a double click) edits it; Del removes it; Ctrl+Up and
  Ctrl+Down move it. The line under the list says whether the design is a form yet, and why not: a name that is
  not a Python name or is used twice, a default its type cannot read, a choice without choices, a hotkey twice.
- Form > Try (F9) opens the form as the application would get it; OK shows the value it returned.
- Form > Source (F8) shows the Python module that makes the same form; Ctrl+C in it copies it, File > Save
  source as (F2) writes it. Nothing is executed: the preview is built with dataclasses.make_dataclass.
- Form > Rename (Ctrl+R) changes the class's name. File > New starts again with no fields.
- Window > Inspector (Ctrl+F12) lists the widgets of the screen, as CSS selectors, with ``*`` on the one that had
  the focus; the one under the bar is outlined, and its details are below (type, region, focus, Turbo Vision's
  flags, styles, CSS path). F5 reads the tree again, Ctrl+F goes to the widget that had the focus, Ctrl+C copies
  the tree. Any TurboFrame application gets it with TURBOFRAME_INSPECTOR=1.
- Everything by keyboard (F10, the letters, Tab, F6 between windows) and by mouse.
"""

from __future__ import annotations

import sys
from pathlib import Path

from textual import work
from textual_vision.constants import Command
from textual_vision.menus import Menu, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import i18n, web
from turboframe.ui.app import DesktopApp
from turboframe.ui.clipboard import ClipboardMixin
from turboframe.ui.commands import CommandDef
from turboframe.ui.designer import FieldDraft, FormDesigner, Kind
from turboframe.ui.dialogs import save_file
from turboframe.ui.history import MemoryStore
from turboframe.ui.inspector import open_inspector

i18n.use(i18n.choose_language(env="TURBOFRAME_LANGUAGE", program="designer_desk", setting="en"))

CM_NEW, CM_SAVE, CM_ADD, CM_EDIT, CM_REMOVE, CM_UP, CM_DOWN, CM_TRY, CM_SOURCE, CM_RENAME, CM_DESIGNER, \
    CM_INSPECTOR, CM_COLORS = (Command.USER + n for n in range(1, 14))

FILTERS = [("Python files", "*.py"), ("All files", "*")]


def contact() -> list[FieldDraft]:
    """The form the designer starts with."""
    return [
        FieldDraft("name", Kind.TEXT, "~N~ame", required=True),
        FieldDraft("email", Kind.TEXT, "~E~mail"),
        FieldDraft("born", Kind.DATE, "~B~orn"),
        FieldDraft("kind", Kind.CHOICE, "~P~erson or company", choices="person, company"),
        FieldDraft("credit", Kind.DECIMAL, "~C~redit limit", default="1000"),
        FieldDraft("active", Kind.YES_NO, "~A~ctive", default="yes"),
    ]


class DesignerDesk(ClipboardMixin, DesktopApp):
    TITLE = "Form designer"
    COMMAND_DEFS = [
        CommandDef(CM_NEW, "file.new", "~N~ew", "", "A design with no fields"),
        CommandDef(CM_SAVE, "file.save", "~S~ave source as...", "f2", "Write the form's Python module"),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave"),
        CommandDef(CM_ADD, "form.add", "~A~dd field...", "insert", "A field after the one under the bar",
                   scope=(FormDesigner,)),
        CommandDef(CM_EDIT, "form.edit", "~E~dit field...", "", "The field under the bar (Enter)"),
        CommandDef(CM_REMOVE, "form.remove", "Re~m~ove field", "delete", "Remove the field under the bar",
                   scope=(FormDesigner,)),
        CommandDef(CM_UP, "form.up", "Move ~u~p", "ctrl+up", "The field one place up", scope=(FormDesigner,)),
        CommandDef(CM_DOWN, "form.down", "Move ~d~own", "ctrl+down", "The field one place down",
                   scope=(FormDesigner,)),
        CommandDef(CM_TRY, "form.try", "~T~ry", "f9", "The form as the application gets it"),
        CommandDef(CM_SOURCE, "form.source", "~S~ource", "f8", "The Python module that makes the form"),
        CommandDef(CM_RENAME, "form.rename", "~R~ename...", "ctrl+r", "The form's class name"),
        CommandDef(CM_DESIGNER, "window.designer", "~F~orm designer", "f3", "The design's fields"),
        CommandDef(CM_INSPECTOR, "window.inspector", "~I~nspector", "ctrl+f12", "The widgets of the screen"),
        CommandDef(CM_COLORS, "options.colors", "~C~olors...", "", "The theme and the colour depth"),
    ]

    def __init__(self, **kwargs) -> None:
        self.colors_store = MemoryStore()  # Options > Colors for this session only
        super().__init__(**kwargs)
        self.designer = FormDesigner("Contact", contact(), number=1)
        self.folder = Path.cwd()

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([
            SubMenu("~F~ile", item(CM_NEW), item(CM_SAVE), Separator(), item(Command.QUIT)),
            SubMenu("Fo~r~m", item(CM_ADD), item(CM_EDIT), item(CM_REMOVE), Separator(), item(CM_UP),
                    item(CM_DOWN), Separator(), item(CM_TRY), item(CM_SOURCE), item(CM_RENAME)),
            SubMenu("~O~ptions", item(CM_COLORS)),
            SubMenu("~W~indow", item(CM_DESIGNER), item(CM_INSPECTOR)),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_ADD, CM_TRY, CM_SOURCE, Command.QUIT)])]

    def on_mount(self) -> None:
        self.insert_window(self.designer)

    # ------------------------------------------------------------------ the commands
    @work(group="dialog", exclusive=True)
    async def save_source(self) -> None:
        if self.designer.problems():
            self.designer.show_source()  # it says what is wrong
            return
        name = f"{self.designer.class_name.lower()}_form.py"
        path = await save_file(self, "Save source as", self.folder, name, filters=FILTERS)
        if path is not None:
            path.write_text(self.designer.source(), encoding="utf-8")
            self.folder = path.parent
            self.hint(f"Written: {path.name}")

    @work(group="dialog", exclusive=True)
    async def colors(self) -> None:
        await self.choose_colors()

    def show_designer(self) -> None:
        if self.designer.is_mounted:
            self.raise_window(self.designer)
        else:
            self.insert_window(self.designer)

    def on_command_message(self, message) -> None:
        command = message.command
        designer = self.designer
        if command == CM_NEW:
            designer.drafts.clear()
            designer.show(0)
        elif command == CM_SAVE:
            self.save_source()
        elif command == CM_ADD:
            designer.add_field()
        elif command == CM_EDIT:
            designer.edit_field()
        elif command == CM_REMOVE:
            designer.remove(designer.at_bar())
        elif command in (CM_UP, CM_DOWN):
            designer.move(designer.at_bar(), -1 if command == CM_UP else 1)
        elif command == CM_TRY:
            designer.preview()
        elif command == CM_SOURCE:
            designer.show_source()
        elif command == CM_RENAME:
            designer.rename()
        elif command == CM_DESIGNER:
            self.show_designer()
        elif command == CM_INSPECTOR:
            open_inspector(self)
        elif command == CM_COLORS:
            self.colors()
        else:
            return
        message.prevent_default()


def main() -> None:
    if not web.launch(title="Form designer"):
        DesignerDesk().run()


if __name__ == "__main__":
    sys.exit(main())
