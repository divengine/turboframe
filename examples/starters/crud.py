# SPDX-License-Identifier: GPL-3.0-or-later
"""Starter: create, read, update and delete records. Contacts in a list filtered by typing, a dialog to add
and edit one, a question before deleting, all kept in a JSON file in the user's configuration folder.

    python examples/starters/crud.py        (Ins adds, Enter edits, Del deletes; Alt+X exits)

The dialog with two lines is written here: TurboFrame has no form dialog yet (issue #14).
"""

from __future__ import annotations

from textual import work
from textual.containers import Horizontal
from textual_vision.button import Button
from textual_vision.constants import Command
from textual_vision.input_line import InputLine
from textual_vision.label import Label
from textual_vision.menus import Menu, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import web
from turboframe.config import JsonStore
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import check_commands
from turboframe.ui.dialogs import TVDialog, confirm
from turboframe.ui.windows import LocationsWindow, MessageItem

CM_NEW = Command.USER + 1
CM_EDIT = Command.USER + 2
CM_DELETE = Command.USER + 3
check_commands([CM_NEW, CM_EDIT, CM_DELETE])


class ContactDialog(TVDialog):
    """A contact's name (required) and email."""

    DEFAULT_CSS = """
    ContactDialog { width: 56; height: 13; }
    ContactDialog InputLine { width: 50; }
    """

    def __init__(self, title: str, contact: dict | None = None) -> None:
        super().__init__(title=title)
        self.name_line = InputLine(max_len=60)
        self.email_line = InputLine(max_len=80)
        self.name_line.data = (contact or {}).get("name", "")
        self.email_line.data = (contact or {}).get("email", "")
        self.contact: dict | None = None

    def compose_content(self):
        yield Label("~N~ame", link=self.name_line)
        yield self.name_line
        yield Label("~E~mail", link=self.email_line)
        yield self.email_line
        with Horizontal(classes="dlg-buttons"):
            yield Button("O~K~", Command.OK, is_default=True, id="ok")
            yield Button("Cancel", Command.CANCEL, id="cancel")

    def valid(self, command: Command) -> bool:
        if command != Command.OK:
            return True
        name = self.name_line.data.strip()
        if not name:
            self.app.notify("A contact needs a name", severity="error")
            return False
        self.contact = {"name": name, "email": self.email_line.data.strip()}
        return True


class ContactsWindow(LocationsWindow):
    def activate(self, index: int) -> None:  # Enter or a double click edits the contact
        self.app.edit(index if index < len(self.app.contacts) else None)  # type: ignore[attr-defined]


class Contacts(DesktopApp):
    TITLE = "Contacts"
    store = JsonStore("turboframe-crud", "contacts.json")

    def init_menu_bar(self) -> Menu:
        return Menu([
            SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "alt+x")),
            SubMenu("~C~ontact", MenuItem("~N~ew", CM_NEW, "Ins"), MenuItem("~E~dit", CM_EDIT, "Enter"),
                    Separator(), MenuItem("~D~elete", CM_DELETE, "Del")),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [StatusItem("~Ins~ New", "insert", CM_NEW),
                                      StatusItem("~Del~ Delete", "delete", CM_DELETE),
                                      StatusItem("~F10~ Menu", "f10", Command.MENU),
                                      StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        self.contacts: list[dict] = self.store.load().get("contacts", [])
        self.window = ContactsWindow("Contacts", number=1)
        self.insert_window(self.window)
        self.call_after_refresh(self.show_contacts)

    def on_command_message(self, message) -> None:
        if message.command == CM_NEW:
            self.edit(None)
        elif message.command == CM_EDIT:
            self.edit(self.selected())
        elif message.command == CM_DELETE:
            self.delete(self.selected())
        else:
            return
        message.prevent_default()

    def show_contacts(self) -> None:
        self.contacts.sort(key=lambda c: c["name"].lower())
        self.window.show([MessageItem(f"{c['name']}  <{c['email']}>" if c["email"] else c["name"])
                          for c in self.contacts])
        self.hint(f"{len(self.contacts)} contacts: Ins adds one, Enter edits, Del deletes")

    def selected(self) -> int | None:
        index = self.window.list.current
        return index if 0 <= index < len(self.contacts) else None

    def save(self) -> None:
        self.store.save({"contacts": self.contacts})
        self.show_contacts()

    @work
    async def edit(self, index: int | None) -> None:
        dialog = ContactDialog("New contact" if index is None else "Edit contact",
                               None if index is None else self.contacts[index])
        if await self.run_dialog(dialog) == Command.OK and dialog.contact is not None:
            if index is None:
                self.contacts.append(dialog.contact)
            else:
                self.contacts[index] = dialog.contact
            self.save()

    @work
    async def delete(self, index: int | None) -> None:
        if index is None:
            return
        name = self.contacts[index]["name"]
        if await self.run_dialog(confirm("Delete", f"Delete {name}?")) == Command.YES:
            del self.contacts[index]
            self.save()


if __name__ == "__main__":
    if not web.launch(title="Contacts"):
        Contacts().run()
