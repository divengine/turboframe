# SPDX-License-Identifier: GPL-3.0-or-later
"""The notifications already gone: a history of ``App.notify`` and a window that lists it (#20).

Textual's ``notify`` shows a toast for a few seconds; what it said is then lost, and a user who looked away never
reads that a background task failed. ``NoticesMixin`` keeps each one (time, severity, title, message; the last
``NoticesMixin.KEEP``), and ``NoticesWindow`` lists them, the newest first::

    class MyApp(NoticesMixin, DesktopApp): ...

    app.insert_window(NoticesWindow())       # Window > Notifications, say
    app.notices                              # [Notice(...), ...], oldest first
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field

from rich.text import Text
from textual.app import ComposeResult

from turboframe.i18n import _
from turboframe.ui.windows import MessageList, TVWindow

__all__ = ["Notice", "NoticesMixin", "NoticesWindow"]

MARKS = {"information": " ", "warning": "?", "error": "!"}


@dataclass(frozen=True)
class Notice:
    message: str
    title: str = ""
    severity: str = "information"
    when: float = field(default_factory=time.time)

    def line(self) -> str:
        clock = time.strftime("%H:%M:%S", time.localtime(self.when))
        title = f"{self.title}: " if self.title else ""
        return f"{MARKS.get(self.severity, ' ')} {clock}  {title}{self.message}".replace("\n", " ")


class NoticesMixin:
    """Keeps what ``notify`` showed, in ``notices``. Put it before the app's base class."""

    KEEP = 200

    def notify(self, message: str, *, title: str = "", severity="information", timeout: float | None = None,
               markup: bool = True) -> None:
        notices = self.__dict__.setdefault("_notices", deque(maxlen=self.KEEP))
        text = message
        if markup:
            try:
                text = Text.from_markup(message).plain
            except Exception:  # not markup after all: keep it as written
                text = message
        notices.append(Notice(text, title, severity))
        super().notify(message, title=title, severity=severity, timeout=timeout, markup=markup)  # type: ignore[misc]
        for window in self.query(NoticesWindow) if self.is_running else ():  # type: ignore[attr-defined]
            window.refresh_list()

    @property
    def notices(self) -> list[Notice]:
        return list(self.__dict__.get("_notices", ()))


class NoticesWindow(TVWindow):
    """The notifications shown so far, the newest first."""

    def __init__(self, title: str = "", *, number: int = 0) -> None:
        super().__init__(title or _("Notifications"), number=number)
        self.list = MessageList([])

    def compose_content(self) -> ComposeResult:
        yield self.list

    def on_mount(self) -> None:
        self.refresh_list()

    def refresh_list(self) -> None:
        notices = list(reversed(getattr(self.app, "notices", [])))
        self.list.set_list([notice.line() for notice in notices] or [_("(no notifications)")])
