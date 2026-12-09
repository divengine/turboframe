# SPDX-License-Identifier: GPL-3.0-or-later
"""turboframe.web.driver: what TurboFrame's web driver adds to Textual's (docs/multiuser-web.md, 8.4)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from turboframe.web import driver
from turboframe.web.driver import HostedMeta, TurboFrameWebDriver


class Recorder:
    def __init__(self) -> None:
        self.posted = []
        self.size = SimpleNamespace(width=80, height=24)

    def post_message(self, message) -> bool:
        self.posted.append(message)
        return True


def made() -> tuple[TurboFrameWebDriver, Recorder, list]:
    app = Recorder()
    found = TurboFrameWebDriver.__new__(TurboFrameWebDriver)  # no stdout, no input thread
    found._app = app
    found._size = (100, 30)
    written: list = []
    found.write_meta = written.append
    return found, app, written


def test_send_writes_turboframe_meta_only():
    found, _app, written = made()
    found.send({"type": "turboframe-login", "username": "ana"})
    assert written == [{"type": "turboframe-login", "username": "ana"}]
    for bad in ({"type": "quit"}, {"type": None}, {}):
        with pytest.raises(ValueError):
            found.send(bad)


def test_server_meta_becomes_a_message():
    found, app, _written = made()
    found.on_meta("turboframe-notice", {"type": "turboframe-notice", "ends": 1.0})
    found.on_meta("turboframe-tick", {"type": "turboframe-tick"})  # ignored
    [message] = app.posted
    assert isinstance(message, HostedMeta) and message.kind == "turboframe-notice" and message.data["ends"] == 1.0


def test_redraw_is_a_resize_to_the_same_size():
    from textual import events

    found, app, _written = made()
    found.on_meta("turboframe-redraw", {"type": "turboframe-redraw"})
    [message] = app.posted
    assert isinstance(message, events.Resize) and (message.size.width, message.size.height) == (100, 30)


def test_send_outside_the_hosted_mode_does_nothing():
    assert driver.send(SimpleNamespace(_driver=object()), {"type": "turboframe-login"}) is False
    found, _app, written = made()
    assert driver.send(SimpleNamespace(_driver=found), {"type": "turboframe-logout"}) is True
    assert written == [{"type": "turboframe-logout"}]
