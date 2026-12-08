# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbops, prototypes/embedded/vt.py, 0e6e883aa0051a7fa9e671f55d2a99c0b7fca896;
# changes: a state machine that survives between reads instead of regular expressions and a held tail, with
# bounded strings and CSI parameters, CAN/SUB, ESC inside a sequence, the C1 controls as UTF-8, RIS clearing the
# modes; feed() also returns the rows the emulator changed; the answers about the terminal from Answers; the
# Emulator protocol. The answers, the key, paste and mouse encodings are the prototype's.
"""The VT adapter: what programs ask, and how keys, mouse and paste reach them (docs/console.md, 4.3).

Emulators draw; they do not answer. Programs ask where the cursor is, what the terminal is, which modes are set and
which colours it uses, and some wait for the answer (vim on Windows stays blank without it). The adapter answers
those questions with values it holds, never with text the program wrote. It also follows the modes the emulator
does not report (the mouse, bracketed paste), keeps titles and every string sequence (OSC, DCS, APC, PM, SOS) off
the screen, refuses the clipboard (OSC 52), and turns Textual's keys, the mouse and pastes into the bytes an xterm
would send.

The program's output is read by a state machine whose state survives between reads, so a sequence split anywhere
stays whole. What it holds is bounded whatever the program writes: a string past ``MAX_STRING`` bytes is discarded
as it arrives, a CSI past ``MAX_PARAMS`` parameters or ``MAX_DIGITS`` digits in one is discarded whole.

It knows no engine, no channel and no Textual.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from turboframe.console.emulator import Emulator

__all__ = ["MAX_DIGITS", "MAX_PARAMS", "MAX_STRING", "MOUSE_MODES", "Answers", "VtAdapter"]

MAX_STRING = 4096
"""The most bytes of a string sequence (OSC, DCS, ...) kept; the rest of a longer one is discarded as it comes."""
MAX_PARAMS = 32
"""A CSI with more numbers than this (separated by ``;`` or ``:``) is discarded; xterm keeps 30."""
MAX_DIGITS = 9
"""A CSI with a parameter longer than this many digits is discarded."""
MOUSE_MODES = frozenset({1000, 1002, 1003})
"""The modes in which a program asks for the mouse: clicks, drags, every movement."""

_ARROWS = {"up": b"A", "down": b"B", "right": b"C", "left": b"D", "home": b"H", "end": b"F"}
_TILDE = {"insert": 2, "delete": 3, "pageup": 5, "pagedown": 6, "f5": 15, "f6": 17, "f7": 18, "f8": 19,
          "f9": 20, "f10": 21, "f11": 23, "f12": 24}
_SS3 = {"f1": b"P", "f2": b"Q", "f3": b"R", "f4": b"S"}
_PLAIN = {"enter": b"\r", "tab": b"\t", "escape": b"\x1b", "backspace": b"\x7f", "space": b" ",
          "shift+tab": b"\x1b[Z", "ctrl+space": b"\0", "ctrl+@": b"\0"}
_CTRL = {"left_square_bracket": 27, "backslash": 28, "right_square_bracket": 29, "circumflex_accent": 30,
         "underscore": 31}

ESC, CAN, SUB, BEL = 0x1B, 0x18, 0x1A, 0x07
_STRING_INTRO = {ord("]"): "osc", ord("P"): "dcs", ord("_"): "apc", ord("^"): "pm", ord("X"): "sos", ord("k"): "title"}
_GROUND, _ESCAPE, _CSI, _STRING, _STRING_ESC, _C2 = range(6)
_STRING_STOP = re.compile(rb"[\x07\x1b\x18\x1a]")  # BEL, ESC, CAN, SUB: what can end or abort a string
# What the state machine must read byte by byte; the rest (text, and the CSIs the adapter does not watch, whole and
# within the limits) goes to the emulator in one piece: a watched CSI (modes, queries), a CSI long enough to pass a
# limit, an ESC that does not start a whole, plain CSI here (strings, RIS, a sequence cut by the read, a control
# inside), CAN, SUB, and a C1 control written as UTF-8 (or its first byte at the end of the read).
_EVENT = re.compile(
    rb"\x1b\[[0-?]{%d}"
    rb"|\x1b\[[0-?]*?[0-9]{%d}"
    rb"|(?P<watched>\x1b\[[0-?]*[ -/]*[hlncp])"
    rb"|\x1b(?!\[[0-?]*[ -/]*[@-~])"
    rb"|[\x18\x1a]"
    rb"|\xc2(?:[\x80-\x9f]|\Z)" % (2 * MAX_PARAMS, MAX_DIGITS + 1))
_NUMBERS = re.compile(rb"[;:]")
_DIGITS = re.compile(rb"[0-9]")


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
        self.refused_clipboard = 0
        """Times the program tried to set or read the clipboard."""
        self._reset_parser()

    def _reset_parser(self) -> None:
        self._state = _GROUND
        self._seq = bytearray()  # the CSI in progress, from its ESC
        self._seq_bad = False  # too many parameters or digits: discarded at its final byte
        self._string = bytearray()
        self._string_kind = ""
        self._string_over = False

    @property
    def modes(self) -> frozenset[int]:
        """The private modes (``CSI ? n h``) the program has set."""
        return frozenset(self._modes)

    @property
    def held(self) -> int:
        """Bytes of the program's output held for a sequence not finished yet (bounded)."""
        return len(self._seq) + len(self._string) + (1 if self._state in (_ESCAPE, _STRING_ESC, _C2) else 0)

    # ---------------------------------------------------------------- the program's output
    def feed(self, data: bytes) -> tuple[set[int], bytes]:
        """Give the program's output to the emulator: the rows it changed, and the answers to send back."""
        self._changed: set[int] = set()
        self._pending = bytearray()  # for the emulator, sent in one piece unless an answer needs the cursor first
        out = bytearray()
        i, n = 0, len(data)
        while i < n:
            state = self._state
            if state == _GROUND:
                found = _EVENT.search(data, i)
                j = found.start() if found else n
                if j > i:
                    self._pending += data[i:j]
                if j == n:
                    break
                if found["watched"]:  # whole and short (the limits' alternatives come first): handled at once
                    i = found.end()
                    self._finish_csi(found["watched"], out)
                    continue
                b = data[j]
                i = j + 1
                if b == ESC:
                    self._state = _ESCAPE
                elif b == 0xC2:
                    self._state = _C2
                else:  # CAN and SUB, outside a sequence, are the emulator's
                    self._pending.append(b)
                continue
            if state == _STRING:  # the string's bytes up to the next one that matters, in one step
                found = _STRING_STOP.search(data, i)
                j = found.start() if found else n
                if j > i and not self._string_over:
                    room = MAX_STRING - len(self._string)
                    self._string += data[i:min(j, i + room)]
                    self._string_over = j - i > room
                i = j
                if j == n:
                    break
            b = data[i]
            i += 1
            if state == _C2:  # U+0080 to U+009F, the C1 controls written as UTF-8, are dropped
                self._state = _GROUND
                if not 0x80 <= b <= 0x9F:
                    i -= 1
                    self._pending.append(0xC2)
            elif state == _ESCAPE:
                if b >= 0x80:  # not an escape sequence: the ESC is dropped and the byte read again as text
                    self._state = _GROUND
                    i -= 1
                else:
                    self._escape(b, out)
            elif state == _CSI:
                self._csi(b, out)
            elif state == _STRING:
                if b == BEL:
                    self._end_string(out)
                elif b == ESC:
                    self._state = _STRING_ESC
                else:  # CAN or SUB: the string is aborted
                    self._drop_string()
            elif state == _STRING_ESC:
                if b == ord("\\"):
                    self._end_string(out)
                else:  # ESC and another byte: the string is abandoned, a new sequence starts
                    self._drop_string()
                    self._state = _ESCAPE
                    i -= 1
        self._flush()
        return self._changed, bytes(out)

    def _flush(self) -> None:
        if self._pending:
            self._changed |= self.emulator.feed(bytes(self._pending))
            self._pending.clear()

    def _escape(self, b: int, out: bytearray) -> None:
        if b == ord("["):
            self._state, self._seq, self._seq_bad = _CSI, bytearray(b"\x1b["), False
        elif b in _STRING_INTRO:
            self._state, self._string, self._string_kind, self._string_over = _STRING, bytearray(), _STRING_INTRO[b], False
        elif b in (CAN, SUB):
            self._state = _GROUND
        elif b == ESC:
            self._state = _ESCAPE  # ESC ESC: the first one is abandoned
        elif b < 0x20:  # a C0 control inside an escape sequence is executed
            self._pending.append(b)
        elif b == ord("c"):  # RIS: the terminal resets, and so do the modes the adapter follows
            self._modes.clear()
            self._pending += b"\x1bc"
            self._state = _GROUND
        else:
            self._pending += bytes((ESC, b))
            # an intermediate (0x20-0x2F) waits for its final byte in the emulator's own parser
            self._state = _GROUND

    def _csi(self, b: int, out: bytearray) -> None:
        if 0x40 <= b <= 0x7E:  # the final byte
            self._seq.append(b)
            self._state = _GROUND
            if not self._seq_bad:
                self._finish_csi(bytes(self._seq), out)
            self._seq = bytearray()
        elif b == ESC:  # abandoned: a new sequence starts
            self._seq, self._state = bytearray(), _ESCAPE
        elif b in (CAN, SUB):
            self._seq, self._state = bytearray(), _GROUND
        elif b < 0x20:  # a C0 control inside a CSI is executed, and the CSI goes on
            self._pending.append(b)
        elif 0x20 <= b <= 0x3F:  # parameters and intermediates
            if not self._seq_bad:
                self._seq.append(b)
                numbers = _NUMBERS.split(self._seq[2:])
                digits = (len(p) - len(_DIGITS.sub(b"", p)) for p in numbers)
                if len(numbers) > MAX_PARAMS or max(digits) > MAX_DIGITS:
                    self._seq_bad, self._seq = True, bytearray(b"\x1b[")
        else:  # DEL and bytes past 0x7E are ignored inside a CSI
            pass

    def _finish_csi(self, seq: bytes, out: bytearray) -> None:
        end = seq[-1:]
        if end not in b"hlncp":  # most of them (colours, movement, erasing): the emulator's, as they are
            self._pending += seq
            return
        body = seq[2:-1]
        pre = body[:1] if body[:1] in (b"?", b">", b"=") else b""
        rest = body[len(pre):]
        mid = b"$" if rest.endswith(b"$") else b""
        num = rest[:-1] if mid else rest
        if any(c not in b"0123456789;" for c in num):  # another kind of CSI: the emulator's
            self._pending += seq
            return
        if end in (b"h", b"l"):
            if pre == b"?" and not mid:
                for n in filter(None, num.split(b";")):
                    (self._modes.add if end == b"h" else self._modes.discard)(int(n))
            self._pending += seq  # the emulator follows the modes too
            return
        if end in (b"n", b"c") or (end == b"p" and mid):
            if end == b"n" and num == b"6":
                self._flush()  # the cursor where the program asked, after what came before
            out += self._answer(pre, num, mid, end)
            return
        self._pending += seq

    def _answer(self, pre: bytes, num: bytes, mid: bytes, end: bytes) -> bytes:
        if end == b"n" and num == b"6":
            x, y, _ = self.emulator.cursor
            return b"\x1b[%s%d;%dR" % (b"?" if pre == b"?" else b"", y + 1, x + 1)
        if end == b"n" and num == b"5" and not pre:
            return b"\x1b[0n"
        if end == b"c" and num in (b"", b"0"):
            return {b"": self.answers.primary, b">": self.answers.secondary}.get(pre, b"")
        if end == b"p" and mid and pre == b"?" and num.split(b";")[0]:
            n = int(num.split(b";")[0])
            known = n in MOUSE_MODES or n in (1006, 2004)
            return b"\x1b[?%d;%d$y" % (n, 1 if n in self._modes else 2 if known else 0)
        return b""

    def _end_string(self, out: bytearray) -> None:
        text, kind = bytes(self._string), self._string_kind
        if kind == "osc":
            if text.startswith(b"52;"):  # any length: refused
                self.refused_clipboard += 1
            elif not self._string_over:
                out += self._osc(text)
        self._drop_string()

    def _drop_string(self) -> None:
        self._string, self._string_kind, self._string_over = bytearray(), "", False
        self._state = _GROUND

    def _osc(self, text: bytes) -> bytes:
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
