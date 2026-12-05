# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbops, prototypes/embedded/vt.py, 0e6e883aa0051a7fa9e671f55d2a99c0b7fca896;
# changes: feed() also returns the rows the emulator changed; the answers about the terminal (attributes,
# colours) come from Answers; modes is a frozenset; the Emulator protocol instead of the prototype's class.
"""The VT adapter: what programs ask, and how keys, mouse and paste reach them (docs/console.md, 4.3).

Emulators draw; they do not answer. Programs ask where the cursor is, what the terminal is, which modes are set and
which colours it uses, and some wait for the answer (vim on Windows stays blank without it). The adapter answers
those questions with values it holds, never with text the program wrote. It also follows the modes the emulator
does not report (the mouse, bracketed paste), keeps titles, OSC strings and device strings off the screen, refuses
the clipboard (OSC 52), and turns Textual's keys, the mouse and pastes into the bytes an xterm would send.

It knows no engine, no channel and no Textual.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from turboframe.console.emulator import Emulator

__all__ = ["MAX_TAIL", "MOUSE_MODES", "Answers", "VtAdapter"]

_WATCH = re.compile(
    rb"\x1b\[(?P<pre>[?>=]?)(?P<num>[0-9;]*)(?P<mid>\$?)(?P<end>[hlncp])"
    rb"|\x1b\](?P<osc>[^\x07\x1b]*)(?:\x07|\x1b\\)"
    rb"|\x1bk[^\x07\x1b]*(?:\x1b\\|\x07)"
    rb"|\x1bP[^\x1b]*\x1b\\")
_TAIL = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*|[\]Pk][^\x07\x1b]*\x1b?)?\Z")
MAX_TAIL = 65536
"""An unfinished sequence at the end of a read is kept for the next one, up to this many bytes; a longer one is
not a sequence a terminal would wait for, and goes to the emulator."""

_ARROWS = {"up": b"A", "down": b"B", "right": b"C", "left": b"D", "home": b"H", "end": b"F"}
_TILDE = {"insert": 2, "delete": 3, "pageup": 5, "pagedown": 6, "f5": 15, "f6": 17, "f7": 18, "f8": 19,
          "f9": 20, "f10": 21, "f11": 23, "f12": 24}
_SS3 = {"f1": b"P", "f2": b"Q", "f3": b"R", "f4": b"S"}
_PLAIN = {"enter": b"\r", "tab": b"\t", "escape": b"\x1b", "backspace": b"\x7f", "space": b" ",
          "shift+tab": b"\x1b[Z", "ctrl+space": b"\0", "ctrl+@": b"\0"}
_CTRL = {"left_square_bracket": 27, "backslash": 28, "right_square_bracket": 29, "circumflex_accent": 30,
         "underscore": 31}
MOUSE_MODES = frozenset({1000, 1002, 1003})
"""The modes in which a program asks for the mouse: clicks, drags, every movement."""


def _osc_color(rgb: tuple[int, int, int]) -> bytes:
    return b"rgb:%02x%02x/%02x%02x/%02x%02x" % (rgb[0], rgb[0], rgb[1], rgb[1], rgb[2], rgb[2])


@dataclass(frozen=True)
class Answers:
    """What the adapter says about the terminal: the primary and secondary device attributes, and the default
    foreground and background colours (OSC 10 and 11), which the console's view takes from the theme."""

    primary: bytes = b"\x1b[?62;22c"
    secondary: bytes = b"\x1b[>0;1;0c"
    foreground: tuple[int, int, int] = (0xCC, 0xCC, 0xCC)
    background: tuple[int, int, int] = (0x00, 0x00, 0x00)


class VtAdapter:
    """Between the program and the emulator: ``feed`` the program's output, send back what it returns; turn the
    user's keys, mouse and pastes into bytes for the program."""

    def __init__(self, emulator: Emulator, *, answers: Answers = Answers()) -> None:
        self.emulator = emulator
        self.answers = answers
        self._modes: set[int] = set()
        self._tail = b""
        self.refused_clipboard = 0
        """Times the program tried to set or read the clipboard."""

    @property
    def modes(self) -> frozenset[int]:
        """The private modes (``CSI ? n h``) the program has set."""
        return frozenset(self._modes)

    def feed(self, data: bytes) -> tuple[set[int], bytes]:
        """Give the program's output to the emulator: the rows it changed, and the answers to send back."""
        data, self._tail = self._tail + data, b""
        tail = _TAIL.search(data)
        if tail and len(data) - tail.start() <= MAX_TAIL:
            data, self._tail = data[:tail.start()], data[tail.start():]
        changed: set[int] = set()
        out, at = bytearray(), 0
        for m in _WATCH.finditer(data):
            if m["end"] is None:  # titles, clipboard and device strings never reach the screen
                changed |= self.emulator.feed(data[at:m.start()])
                at = m.end()
                if m["osc"] is not None:
                    out += self._osc(m["osc"])
            elif m["end"] in b"hl":
                if m["pre"] == b"?" and not m["mid"]:
                    for n in filter(None, m["num"].split(b";")):
                        (self._modes.add if m["end"] == b"h" else self._modes.discard)(int(n[:9]))
                # the emulator gets it too, with the bytes around it
            else:
                changed |= self.emulator.feed(data[at:m.start()])
                at = m.end()
                out += self._answer(m["pre"], m["num"], m["mid"], m["end"])
        changed |= self.emulator.feed(data[at:])
        return changed, bytes(out)

    def _answer(self, pre: bytes, num: bytes, mid: bytes, end: bytes) -> bytes:
        if end == b"n" and num == b"6":
            x, y, _ = self.emulator.cursor
            return b"\x1b[%s%d;%dR" % (b"?" if pre == b"?" else b"", y + 1, x + 1)
        if end == b"n" and num == b"5" and not pre:
            return b"\x1b[0n"
        if end == b"c" and num in (b"", b"0"):
            return {b"": self.answers.primary, b">": self.answers.secondary}.get(pre, b"")
        if end == b"p" and mid and pre == b"?" and num.split(b";")[0]:
            n = int(num.split(b";")[0][:9])
            known = n in MOUSE_MODES or n in (1006, 2004)
            return b"\x1b[?%d;%d$y" % (n, 1 if n in self._modes else 2 if known else 0)
        return b""

    def _osc(self, text: bytes) -> bytes:
        if text.startswith(b"52;"):
            self.refused_clipboard += 1
        if text == b"10;?":
            return b"\x1b]10;" + _osc_color(self.answers.foreground) + b"\x1b\\"
        if text == b"11;?":
            return b"\x1b]11;" + _osc_color(self.answers.background) + b"\x1b\\"
        return b""

    # ---------------------------------------------------------------- what the user does
    def key(self, key: str, character: str | None) -> bytes:
        """The bytes for a Textual key (``"ctrl+left"``, ``"f5"``, ``"a"``) and its character, or ``b""`` for a key
        a terminal does not send."""
        if key in _PLAIN:
            return _PLAIN[key]
        *mods, base = key.split("+")
        mod = 1 + ("shift" in mods) + 2 * ("alt" in mods) + 4 * ("ctrl" in mods)
        if base in _ARROWS:
            if mod > 1:
                return b"\x1b[1;%d%s" % (mod, _ARROWS[base])
            return (b"\x1bO" if self.emulator.app_cursor_keys else b"\x1b[") + _ARROWS[base]
        if base in _SS3:
            return b"\x1b[1;%d%s" % (mod, _SS3[base]) if mod > 1 else b"\x1bO" + _SS3[base]
        if base in _TILDE:
            return b"\x1b[%d%s~" % (_TILDE[base], b";%d" % mod if mod > 1 else b"")
        if "ctrl" in mods:
            code = ord(base) & 31 if len(base) == 1 and base.isascii() and base.isalpha() else _CTRL.get(base)
            return b"" if code is None else (b"\x1b" if "alt" in mods else b"") + bytes([code])
        if "alt" in mods and len(base) == 1:
            return b"\x1b" + base.encode()
        return character.encode() if character and character.isprintable() else b""

    def paste(self, text: str) -> bytes:
        """The bytes of a paste: line breaks as Enter, control characters removed, bracketed when the program asked
        (mode 2004), so a pasted ``ESC [201~`` cannot end the bracket early."""
        text = text.replace("\r\n", "\n").replace("\n", "\r")
        text = "".join(c for c in text if c in "\r\t" or (ord(c) >= 32 and not 127 <= ord(c) < 160))
        return b"\x1b[200~" + text.encode() + b"\x1b[201~" if 2004 in self._modes else text.encode()

    def paste_runs(self, text: str) -> bool:
        """Would this paste press Enter by itself? Then the user is asked first."""
        return 2004 not in self._modes and ("\n" in text or "\r" in text)

    @property
    def wants_mouse(self) -> bool:
        """Whether the program asked for the mouse."""
        return bool(self._modes & MOUSE_MODES)

    def mouse(self, kind: str, button: int, x: int, y: int, *, shift: bool = False, alt: bool = False,
              ctrl: bool = False) -> bytes:
        """The bytes for a mouse event, or ``b""`` when the program did not ask for it. ``kind``: down, up, move,
        wheel_up or wheel_down; ``button`` 1 to 3, 0 for none; ``x`` and ``y`` from 0. SGR (1006) when asked, else
        X10, which cannot say a place past column or row 223."""
        if not self.wants_mouse:
            return b""
        if kind == "move" and not (1003 in self._modes or (1002 in self._modes and button)):
            return b""
        code = {"wheel_up": 64, "wheel_down": 65}.get(kind, button - 1 if button else 3)
        code += 32 * (kind == "move") + 4 * shift + 8 * alt + 16 * ctrl
        if 1006 in self._modes:
            return b"\x1b[<%d;%d;%d%s" % (code, x + 1, y + 1, b"m" if kind == "up" else b"M")
        if x > 222 or y > 222:
            return b""
        return b"\x1b[M" + bytes([32 + ((code & ~3) | 3 if kind == "up" else code), 33 + x, 33 + y])
