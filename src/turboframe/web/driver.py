# SPDX-License-Identifier: GPL-3.0-or-later
"""TurboFrame's web driver for the hosted mode (docs/multiuser-web.md, 8.4).

``TurboFrameWebDriver`` is Textual's ``WebDriver`` with what the hosted mode adds; the hosted server starts both the
login context and the application's sessions with it (``TEXTUAL_DRIVER=turboframe.web.driver:TurboFrameWebDriver``).
The local ``--web`` mode keeps Textual's driver.

- ``send(meta)``: a public way for TurboFrame (the login desktop, Logout) to write a meta packet to the server,
  instead of reaching the App's private ``_driver``. Only ``turboframe-*`` types.
- Meta packets from the server: ``turboframe-redraw`` (after a reconnection: the whole screen again) is handled
  here; ``turboframe-login-result``, ``turboframe-login-setup``, ``turboframe-notice``, ``turboframe-unsaved?`` and
  ``turboframe-logout-check-result`` become a ``HostedMeta`` message to the App. ``turboframe-tick`` (the server's nudge after an Escape) is ignored,
  as Textual's driver ignores any type it does not know. Everything else is Textual's.
"""

from __future__ import annotations

__all__ = ["DRIVER", "FROM_SERVER", "HostedMeta", "TurboFrameWebDriver", "driver_of", "send"]

from typing import Any

from textual import events
from textual.drivers.web_driver import WebDriver
from textual.geometry import Size
from textual.message import Message

DRIVER = "turboframe.web.driver:TurboFrameWebDriver"
FROM_SERVER = frozenset({"turboframe-login-result", "turboframe-login-setup", "turboframe-notice",
                         "turboframe-unsaved?", "turboframe-logout-check-result"})


class HostedMeta(Message):
    """A meta packet of the hosted mode, for the App (``on_hosted_meta``): ``kind`` is its type, ``data`` the
    whole packet."""

    def __init__(self, kind: str, data: dict[str, Any]) -> None:
        super().__init__()
        self.kind = kind
        self.data = data


class TurboFrameWebDriver(WebDriver):
    def send(self, meta: dict[str, Any]) -> None:
        """Write ``meta`` (a ``turboframe-*`` type) to the server."""
        kind = meta.get("type")
        if not isinstance(kind, str) or not kind.startswith("turboframe-"):
            raise ValueError("only turboframe-* meta packets")
        self.write_meta(meta)

    def on_meta(self, packet_type: str, payload: dict[str, object]) -> None:
        if packet_type == "turboframe-redraw":
            size = Size(*self._size) if self._size else self._app.size
            self._app.post_message(events.Resize(size, size))  # the whole screen, drawn again
        elif packet_type in FROM_SERVER:
            self._app.post_message(HostedMeta(packet_type, dict(payload)))
        else:
            super().on_meta(packet_type, payload)


def driver_of(app) -> TurboFrameWebDriver | None:
    """The app's driver when it is TurboFrame's web driver (the hosted mode), else None."""
    driver = getattr(app, "_driver", None)
    return driver if isinstance(driver, TurboFrameWebDriver) else None


def send(app, meta: dict[str, Any]) -> bool:
    """Send ``meta`` to the server when ``app`` runs in the hosted mode; False (nothing sent) otherwise."""
    driver = driver_of(app)
    if driver is None:
        return False
    driver.send(meta)
    return True
