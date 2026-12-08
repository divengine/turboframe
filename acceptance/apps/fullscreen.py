# SPDX-License-Identifier: GPL-3.0-or-later
"""A full-screen program for the console's acceptance, where vim may be missing (Windows): the alternate screen,
keys read one at a time, its size, and back to the shell's screen when q is pressed."""

import os
import sys


def keys():
    if sys.platform == "win32":
        import msvcrt

        while True:
            yield msvcrt.getwch()
    else:
        import termios
        import tty

        saved = termios.tcgetattr(0)
        tty.setraw(0)
        try:
            while True:
                yield os.read(0, 1).decode(errors="replace")
        finally:
            termios.tcsetattr(0, termios.TCSADRAIN, saved)


def draw(text: str) -> None:
    cols, rows = os.get_terminal_size(1)
    sys.stdout.write(f"\x1b[2J\x1b[H FULL SCREEN {cols}x{rows}\r\n press keys, q quits\r\n {text}")
    sys.stdout.flush()


sys.stdout.write("\x1b[?1049h")
draw("")
typed = ""
for key in keys():
    if key == "q":
        break
    typed += key
    draw(f"typed: {typed}")
sys.stdout.write("\x1b[?1049l")
print("back from full screen", flush=True)
