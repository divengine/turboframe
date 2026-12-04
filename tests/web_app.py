# SPDX-License-Identifier: GPL-3.0-or-later
"""A small TurboFrame application for the web tests: ``python web_app.py [--web ...] [RECORD]``.

With RECORD (a folder), it writes its process id to ``RECORD/pid-<pid>``, the size it has to ``RECORD/size`` each
time it changes, and each key and mouse press it gets to ``RECORD/keys``, so a test sees what the application itself
was given."""

import os
import sys
from pathlib import Path

from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import web
from turboframe.ui.app import DesktopApp
from turboframe.ui.windows import TVWindow


class WebDesk(DesktopApp):
    def __init__(self, record: Path | None) -> None:
        super().__init__()
        self.record = record

    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "Alt+X"))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        if self.record is not None:
            (self.record / f"pid-{os.getpid()}").write_text(str(os.getpid()), encoding="utf-8")
        self.insert_window(TVWindow("Hello web", number=1))

    def on_event(self, event):
        """Every mouse event as it reaches the application, before any widget (the web tests read it: #73)."""
        if self.record is not None and type(event).__name__ in ("MouseDown", "MouseUp", "Click"):
            import time

            try:
                under = type(self.screen.get_widget_at(event.screen_x, event.screen_y)[0]).__name__
            except Exception:  # noqa: BLE001 - outside every widget
                under = "-"
            with (self.record / "mouse").open("a", encoding="utf-8") as log:
                log.write(f"{time.monotonic():.3f} {type(event).__name__} {event.screen_x},{event.screen_y} "
                          f"button={getattr(event, 'button', '')} under={under}\n")
        return super().on_event(event)

    def on_key(self, event) -> None:
        if self.record is not None:  # what reached the application, for a test to read
            with (self.record / "keys").open("a", encoding="utf-8") as keys:
                keys.write(event.key + "\n")

    def on_mouse_down(self, event) -> None:
        if self.record is not None:
            with (self.record / "keys").open("a", encoding="utf-8") as keys:
                keys.write(f"mouse {event.x},{event.y}\n")

    def on_resize(self, event) -> None:
        if self.record is not None:
            (self.record / "size").write_text(f"{event.size.width}x{event.size.height}", encoding="utf-8")

    def on_command_message(self, message) -> None:
        if message.command == Command.QUIT:
            self.exit()


def main() -> None:
    if web.launch(title="Web test"):
        return
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    WebDesk(Path(args[0]) if args else None).run()


if __name__ == "__main__":
    main()
