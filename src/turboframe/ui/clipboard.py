# SPDX-License-Identifier: GPL-3.0-or-later
"""The system's clipboard, besides the terminal's (#18).

Textual copies with ``App.copy_to_clipboard``: it keeps the text for its own pastes and asks the terminal to put
it on the clipboard (OSC 52). Many terminals ignore that request (the Windows console host, most terminals
over SSH by default, several Linux ones), and Textual's paste only knows what Textual itself copied. This module
adds the computer's own clipboard, with what the system already has and no new dependency:

- Windows: the clipboard API (``ctypes``);
- macOS: ``pbcopy`` and ``pbpaste``;
- Linux and the BSDs: ``wl-copy``/``wl-paste`` under Wayland, else ``xclip`` or ``xsel`` under X.

``system_copy(text)`` and ``system_paste()`` use it directly (False and None when there is none).
``ClipboardMixin``, before ``DesktopApp`` in an application's bases, makes every copy (a ``TextArea``'s Ctrl+C,
the hex viewer's, ``copy_to_clipboard``) also reach the system's clipboard, and every paste in a ``TextArea``
read it, so text goes to and comes from other programs. In the web mode and the hosted web mode it does
nothing more than Textual: the clipboard of the computer serving the application is not the user's.

``ClipboardMixin.clipboard_route()`` says which way a copy goes, for a status line or a message (#22):
``system`` (the computer's clipboard), ``terminal`` (OSC 52 only: a terminal may ignore it, and a paste gives
back what was copied in the application) or ``browser`` (the web modes, through the browser's clipboard).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from turboframe import workspace

__all__ = ["ROUTES", "ClipboardMixin", "system_copy", "system_paste", "system_tools"]

TIMEOUT = 2.0  # seconds a clipboard program may take
ROUTES = ("system", "terminal", "browser")  # where a copy goes: see ClipboardMixin.clipboard_route


def system_tools() -> tuple[list[str], list[str]] | None:
    """The programs that copy and paste here, as (copy command, paste command), or None. On Windows: None (the
    API is used instead)."""
    if sys.platform == "darwin":
        if shutil.which("pbcopy") and shutil.which("pbpaste"):
            return ["pbcopy"], ["pbpaste"]
        return None
    if os.name == "nt":
        return None
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy") and shutil.which("wl-paste"):
        return ["wl-copy"], ["wl-paste", "--no-newline"]
    if os.environ.get("DISPLAY"):
        if shutil.which("xclip"):
            return ["xclip", "-selection", "clipboard", "-in"], ["xclip", "-selection", "clipboard", "-out"]
        if shutil.which("xsel"):
            return ["xsel", "--clipboard", "--input"], ["xsel", "--clipboard", "--output"]
    return None


def system_copy(text: str) -> bool:
    """Put ``text`` on the computer's clipboard; False when there is no way to (or it failed)."""
    if os.name == "nt":
        return _windows_copy(text)
    tools = system_tools()
    if tools is None:
        return False
    try:
        subprocess.run(tools[0], input=text.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=TIMEOUT, check=True)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def system_paste() -> str | None:
    """The text on the computer's clipboard, or None when there is none or no way to read it."""
    if os.name == "nt":
        return _windows_paste()
    tools = system_tools()
    if tools is None:
        return None
    try:
        result = subprocess.run(tools[1], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=TIMEOUT,
                                check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------- Windows
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def _user32():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    return ctypes, user32, kernel32


def _open(user32) -> bool:
    import time

    for _attempt in range(10):  # another program may hold it for a moment
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def _windows_copy(text: str) -> bool:
    try:
        ctypes, user32, kernel32 = _user32()
    except (OSError, AttributeError):
        return False
    data = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0"
    if not _open(user32):
        return False
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle)
            return False
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            return False
        return True  # the system owns the memory now
    finally:
        user32.CloseClipboard()


def _windows_paste() -> str | None:
    try:
        ctypes, user32, kernel32 = _user32()
    except (OSError, AttributeError):
        return None
    if not _open(user32):
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            return ctypes.wstring_at(pointer).replace("\r\n", "\n")
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


# ---------------------------------------------------------------------- the application's side
class ClipboardMixin:
    """Copies also go to the system's clipboard, and a ``TextArea``'s paste reads it (not in the web modes)."""

    def uses_system_clipboard(self) -> bool:
        """Whether the computer's clipboard is the user's: not in the web mode nor the hosted one."""
        return not getattr(self, "is_web", False) and not workspace.hosted()

    def clipboard_route(self) -> str:
        """Where a copy goes (one of ``ROUTES``): ``browser`` in the web modes; ``system`` where the computer's
        clipboard can be used (Windows, or a copy and a paste program found); else ``terminal``, OSC 52 alone."""
        if not self.uses_system_clipboard():
            return "browser"
        return "system" if os.name == "nt" or system_tools() is not None else "terminal"

    def copy_to_clipboard(self, text: str) -> None:
        super().copy_to_clipboard(text)  # type: ignore[misc]
        if self.uses_system_clipboard():
            system_copy(text)

    @property
    def clipboard(self) -> str:
        """What a paste inserts: the system's clipboard when it can be read, else what was last copied here."""
        if self.uses_system_clipboard():
            text = system_paste()
            if text is not None:
                return text
        return self._clipboard  # type: ignore[attr-defined]
