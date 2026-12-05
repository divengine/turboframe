# The embedded terminal (console): design

Issue [#21](https://github.com/divengine/turboframe/issues/21), planned for v0.4.0. This is the design, written
before the code. Each later pull request implements one part of it and updates this page when the code shows
something it got wrong.

In TurboFrame the embedded terminal is called **the console**: the package is `turboframe.console`, the window
`ConsoleWindow`, the extra `console`. The word "terminal" already names the real-terminal test plugin
(`turboframe.testing.terminal`) and its `terminal` extra, and the terminal TurboFrame itself runs in.

## 1. What it is, and what it is not

A window of a TurboFrame application in which another program runs as if in a terminal: a shell, `vim`, `htop`,
`git log`, a REPL. The application chooses where the bytes come from:

- a **local** program, started by TurboFrame on a pseudo-terminal (PTY on Linux, ConPTY on Windows);
- **any other source** that the application provides as a channel: Turbops gives an SSH session, a test gives a
  fake.

It works:

- in native mode (the application in the user's terminal) and in web mode (the application in a browser, `--web`);
- on Linux and Windows, both required in CI, as for the rest of TurboFrame. macOS is not tested.

It is not:

- **SSH.** SSH, its connections, keys and host checks belong to Turbops. TurboFrame never depends on an SSH
  library, and nothing in it knows what is behind a channel.
- **A terminal multiplexer or a session manager.** A console window lives as long as its window. Nothing is kept
  after the application ends.
- **A replacement for `turboframe.process`.** Running a command and reading its output lines stays there. The
  console is for interactive programs that need a screen.
- **The web mode.** The web mode serves the whole application to a browser. The console is a window inside an
  application, in either mode.

## 2. Starting point: the Turbops prototype

Turbops built a prototype and wrote a handover for this issue: [terminal-handover.md at
`0e6e883`](https://github.com/divengine/turbops/blob/0e6e883aa0051a7fa9e671f55d2a99c0b7fca896/docs/terminal-handover.md),
code in `prototypes/embedded/`. Its automatic tests pass on Linux and Windows; no person has accepted it.

| Prototype file | What TurboFrame does with it |
|---|---|
| `emulator.py` (68 lines, the only file that knows pyavt) | Adapted into `console.avt`, behind the `Emulator` protocol (section 4.2), with the changed rows (section 5.3) |
| `vt.py` (125 lines, answers and input encoding) | Adapted into `console.vt` with its tests |
| `view.py` (227 lines) | Rewritten as `ui.console`, with the changes the handover lists in its section 6 |
| `channels.py`: `FakeChannel` | Adapted into `console.channel` for tests |
| `channels.py`: `SshChannel`, `hostkeys.py` | Stay in Turbops |
| `demo.py` | Not taken: it uses TurboFrame's private `_menu_bar` and `_focus_when_active` |
| `test_parts.py`, `test_windows.py`, `test_start.py` | Adapted where they test the parts above; the SSH ones stay |

Both projects are GPL-3.0-or-later. Each adapted file names its source and commit in its header and in
[third-party.md](third-party.md), as every adapted file in TurboFrame does ([licensing.md](licensing.md)).

The handover's rules are kept (section 6), and its open questions are answered in section 9.

## 3. Architecture

```text
             native terminal or browser
                       |
                 Textual (keys, mouse, paste, drawing)
                       |
 ui.console      ConsoleView  <->  ConsoleWindow (TVWindow)          Textual; no pyavt; no channel type
                       |
 console.session  ConsoleSession: the pump                           asyncio only
                 /         |            \
 console.channel  Channel   console.vt  VtAdapter   console.emulator  Emulator (protocol)
   (protocol)      |                                      |
 console.local  LocalChannel                      console.avt  AvtEmulator  (the only module importing avt)
   PTY (stdlib) | ConPTY (pywinpty)
```

Three parts kept apart, as asked:

1. **The channel** carries bytes, both ways, and a size. It knows nothing about screens or keys.
2. **The emulation**, in two pieces:
   - the **emulator**, which turns bytes into a screen of cells, a cursor and a history;
   - the **VT adapter**, which answers what programs ask (cursor position, device attributes, modes, colours),
     follows the modes the emulator does not (mouse, bracketed paste) and turns keys, mouse and paste into bytes.
3. **The view**, a Textual widget, which draws cells and turns Textual's events into calls to the adapter.

Between them, `ConsoleSession` moves the bytes: channel to adapter to emulator, answers back to the channel,
input from the view to the channel. It has no Textual in it, so it is tested without a screen.

### 3.1 Import rules

Enforced by `tests/test_package.py`, as the existing layer rules are:

| Module | May import | Must not import |
|---|---|---|
| `console.channel`, `console.vt`, `console.emulator`, `console.session` | the standard library | Textual, Rich, `turboframe.ui`, `avt`, `winpty`, any SSH library |
| `console.avt` | `avt` (pyavt), `console.emulator` | Textual, Rich, `turboframe.ui` |
| `console.local` | the standard library; `winpty` on Windows, inside the Windows code path | Textual, Rich, `turboframe.ui`, `avt` |
| `ui.console` | Textual, textual-vision, `turboframe.ui`, the `console` core | `avt` (it gets an emulator from a factory), `winpty` |
| everything in `src/` | | `asyncssh`, `paramiko` or any SSH library |

The core modules join rule 1 of [architecture.md](architecture.md) (core imports no UI library). `console.avt` and
`console.local` join rule 5 (an extra is imported only by the modules that need it).

## 4. Public interfaces

Signatures are the target; names may still change in review of this page, not after v0.4.0.

### 4.1 Channel

```python
class Channel(Protocol):
    async def read(self) -> bytes: ...        # the next bytes; b"" means the channel ended
    def write(self, data: bytes) -> None: ... # never blocks; the channel queues
    def resize(self, cols: int, rows: int) -> None: ...
    async def close(self) -> None: ...        # idempotent; ends the program behind it
    @property
    def exit_status(self) -> int | None: ...  # once ended, if the channel knows one
```

This is the handover's contract, plus `exit_status` so a window can say how the program ended. Turbops's
`SshChannel` fits it without changes.

- `FakeChannel` (in `console.channel`): bytes given by the test, writes recorded, sizes recorded, `end(status)`.
- `LocalChannel` (in `console.local`):

```python
async def open_local(argv: Sequence[str] | None = None, *, cwd: str | Path | None = None,
                     env: Mapping[str, str] | None = None, cols: int = 80, rows: int = 24) -> LocalChannel
def default_shell() -> list[str]   # $SHELL or /bin/sh on Linux; %COMSPEC% or cmd.exe on Windows
```

  - Linux: `os.openpty()`, the child started with `start_new_session=True` and the PTY as its controlling
    terminal, the size set with `TIOCSWINSZ` (which sends `SIGWINCH`), reads through the event loop's reader on
    the master. `TERM=xterm-256color` unless `env` says otherwise.
  - Windows: ConPTY through pywinpty's `PtyProcess`; its blocking read runs in a thread, its resize is
    `setwinsize`.
  - `close()`: on Linux `SIGHUP` to the session's process group, then `SIGKILL` after a grace period; on Windows
    the ConPTY is closed and the process tree is ended. Either way nothing is left behind. The child is also
    registered with `turboframe.process`, so it ends with the application even if a window was never closed.
  - The argv is never given to a shell to parse. The application decides what runs; nothing typed by the user
    becomes the command line of `open_local`.

### 4.2 Emulator

```python
class Emulator(Protocol):
    cols: int
    rows: int
    def feed(self, data: bytes) -> set[int]: ...    # rows of the view that changed
    def resize(self, cols: int, rows: int) -> None: ...
    @property
    def cursor(self) -> Cursor: ...                 # Cursor(col, row, visible)
    @property
    def app_cursor_keys(self) -> bool: ...
    @property
    def alternate_screen(self) -> bool: ...
    def history_size(self) -> int: ...              # rows above the view
    def row(self, index: int, back: int = 0) -> Sequence[Cell]: ...   # one row, `back` rows into the history
    def text(self, back: int = 0) -> str: ...

class Cell(NamedTuple):
    char: str          # "" for the second half of a wide character
    width: int         # 1 or 2 (0 for that second half)
    style: Style       # fg, bg (None, a 0-255 index or (r, g, b)), bold, faint, italic, underline, strike, inverse
```

- `AvtEmulator(cols, rows, scrollback=1000)` (in `console.avt`) is the one implementation in v0.4.0.
- `row()` replaces the prototype's `rows_view()`, which copied the whole history on every look (handover section
  6): the view asks only for the rows it shows.
- The bytes are decoded as UTF-8 incrementally (a character split between two reads stays whole); invalid bytes
  become U+FFFD.
- A shared conformance suite (section 10.1) runs against the protocol, so another engine can replace pyavt by
  passing it.

### 4.3 VT adapter

```python
class VtAdapter:
    def __init__(self, emulator: Emulator, *, answers: Answers = Answers()) -> None
    def feed(self, data: bytes) -> tuple[set[int], bytes]   # changed rows, answers to send back
    def key(self, key: str, character: str | None) -> bytes  # a Textual key name
    def paste(self, text: str) -> bytes
    def paste_runs(self, text: str) -> bool                  # would it press Enter by itself?
    def mouse(self, kind: str, button: int, x: int, y: int, *, shift=False, alt=False, ctrl=False) -> bytes
    wants_mouse: bool
    modes: frozenset[int]
    refused_clipboard: int
```

`Answers` holds what the adapter says about the terminal: the device attributes, and the default foreground and
background colours (from the theme, section 6). The adapter keeps the prototype's behaviour and tests.

### 4.4 Session

```python
class ConsoleSession:
    def __init__(self, channel: Channel, emulator: Emulator, *, chunk: int = 16384, fps: float = 20) -> None
    async def run(self, changed: Callable[[set[int]], None]) -> int | None   # until the channel ends; its status
    def send_key(self, key: str, character: str | None) -> None
    def send_paste(self, text: str) -> None
    def send_mouse(self, ...) -> None
    def resize(self, cols: int, rows: int) -> None
    async def close(self) -> None
```

- Output is fed in pieces of at most `chunk` bytes, and `changed` is called at most `fps` times a second with the
  rows changed since the last call (handover rule 4).
- Between two pieces it yields to the event loop, so keys are read while a program floods the screen.
- `close()` cancels `run()` and closes the channel; a closed session never writes again.

### 4.5 The view and the window

```python
class ConsoleView(Widget):                  # in ui.console
    def __init__(self, session_factory: Callable[[int, int], Awaitable[ConsoleSession]], **kwargs) -> None
    class Ended(Message): status: int | None
    class Release(Message): ...             # the user pressed the desktop key (section 9.1)
    def selected_text(self) -> str
    async def confirm_paste(self, text: str) -> bool   # asks, awaited

class ConsoleWindow(TVWindow):
    def __init__(self, title: str, session_factory: ..., *, close_when_ended: bool = False, **kwargs) -> None

class ConsoleMixin:                         # for a DesktopApp: a New console command and its menu entry
    def console_argv(self) -> list[str] | None: ...   # hook: what a new console runs (default_shell())
    def console_cwd(self) -> Path | None: ...         # hook: where (the project folder)
    async def open_console(self, title: str | None = None) -> ConsoleWindow: ...
```

- The view creates its session once it knows its size, so the program starts with the right size.
- `session_factory` keeps the view free of channel types: Turbops passes one that opens SSH, `ConsoleMixin`
  one that opens a local channel.
- Closing the window always closes the session, whatever state it is in (handover rule 5).
- `ConsoleMixin` follows the existing mixins' pattern (hooks with defaults, a reserved command in
  `FRAMEWORK_COMMANDS`, its texts in the `turboframe` domain).

## 5. Behaviour

### 5.1 Input

- Every key goes to the program, except the desktop key (section 9.1). Keys are encoded by the adapter as xterm
  does, including modifiers on arrows, function keys, Home, End, Page Up and Down, Insert and Delete.
- Paste is bracketed when the program asks (mode 2004). Otherwise, a paste with a line break asks the user first,
  and the question is awaited before anything is sent (the prototype answered at once: handover section 6).
- The mouse goes to the program only when it asks (modes 1000, 1002, 1003, SGR 1006). With Shift, the mouse always
  selects text. The view captures the mouse while a button is down, so a release outside the window still reaches
  the program.

### 5.2 Output

- Titles, OSC strings and device control strings never reach the screen (handover rule 2).
- The program cannot set or read the clipboard: OSC 52 is refused and counted (handover rule 1). The user copies
  with the selection, through the application's own copy (which reaches the system clipboard in native mode
  through OSC 52 to the user's terminal, and in web mode through the browser, since v0.3.0).

### 5.3 Drawing

- Only the changed rows are drawn again (`Emulator.feed` returns them; the prototype redrew the whole window).
- Wide characters take two cells; the second half is skipped. Joined emoji may take more cells than in other
  terminals (a known pyavt limit, documented, not hidden).
- History: the wheel and Shift+Page Up/Down scroll back; new output returns to the bottom. Dragging a selection
  past an edge scrolls.
- Colours: the 16 ANSI colours come from the TurboFrame theme (roles `$tf-console-*`, section 9.4), not from the
  user's terminal; 256 colours and RGB are drawn as given, reduced by Textual to the colour depth in use.

### 5.4 Lifecycle

- When the program ends, the view says so with its status and stays open to read; `close_when_ended=True` closes
  the window instead.
- Closing the window, quitting the application, or the end of a web session ends the program and everything it
  started (on Linux its process group; on Windows its process tree). Tests check that no process is left.

## 6. Security

- **The program is the application's choice.** `open_local` takes an argv; there is no shell parsing of input.
- **The program cannot reach the clipboard** (OSC 52 refused) **or the title** (OSC strings dropped).
- **Answers never echo the program's own input.** The adapter answers a fixed set of queries with values it holds
  (cursor position, attributes, modes, colours); it never sends back text the program wrote, which is how
  terminal escape injection usually works.
- **Web mode.** A console in web mode gives a shell to whoever is in the browser session. That is the user who
  opened the token's address on this machine (loopback only, single-use token, per-port cookie:
  [web.md](web.md)), the same user who could open a terminal. It adds no new reach, but an application that
  serves itself on the web should open consoles only when its user asks, and `ConsoleMixin` does not open one
  by itself. This is written in the docs and in the wiki.
- **Paste with line breaks asks first** unless the program asked for bracketed paste.
- **Resources:** output is read in bounded pieces and drawn at a bounded rate; the history is bounded
  (`scrollback`, 1000 rows by default).

## 7. Dependencies

The console is an optional extra. Without it, nothing imports pyavt or pywinpty and nothing changes for an
application that does not use it (rule 5 of [architecture.md](architecture.md)).

```toml
console = ["pyavt==0.1.2", "pywinpty>=3.1,<4; sys_platform == 'win32'"]
```

| Package | Version | License | Used by | Why |
|---|---|---|---|---|
| pyavt | 0.1.2, exact | Apache-2.0 (engine: asciinema's avt 0.17.0, Apache-2.0) | `console.avt` | The emulator (section 8) |
| pywinpty | `>=3.1,<4`, Windows only | MIT | `console.local` on Windows | ConPTY |
| (standard library `pty`, `os`, `termios`, `fcntl`) | | | `console.local` on Linux | PTY |

Textual and textual-vision are already required. No SSH library.

### 7.1 Verified here (2026-12-05)

- pyavt 0.1.2 publishes wheels for CPython 3.8 to 3.14 (and free-threaded 3.13 and 3.14) on Linux (x86-64,
  aarch64, armv7, i686, ppc64le, s390x, glibc and musl), Windows (x86-64, x86, arm64) and macOS, and an sdist (Rust
  and maturin to build). Python 3.11 and 3.12 on Linux x86-64 and Windows x86-64, TurboFrame's CI, are covered.
  The Turbops handover pinned only the x86-64 files, by hash; the package covers more.
- On Linux x86-64 with Python 3.14, from the wheel: wide characters, combining marks, colours, the alternate
  screen, application cursor keys and resize behaved; 20 MB of coloured output fed at about 87 MB/s, the slowest
  20 KB piece took 2.7 ms; reading a 100x30 view took 0.5 ms and the whole 1030-row history 0.7 ms; `feed_str`
  returns the changed rows. A PTY child saw `24 80`, then `30 100` after `TIOCSWINSZ`, and ended with status 0.
  One run on one machine, not a benchmark.
- The wheel carries pyavt's own license text and an SBOM; it does not carry the texts of the MIT, Zlib and
  Unicode-licensed Rust crates compiled into it (Turbops listed them: its
  [third-party.md](https://github.com/divengine/turbops/blob/0e6e883aa0051a7fa9e671f55d2a99c0b7fca896/docs/third-party.md),
  issue divengine/turbops#13). TurboFrame does not redistribute pyavt (pip installs it), so this concerns
  applications that freeze it into a binary. TurboFrame will document the texts such a binary must carry, in the
  release that ships the console.

## 8. The emulator: pyavt, its upkeep, its license and the alternatives

| Candidate | License | Linux | Windows | State (2026-12-05) | Verdict |
|---|---|---|---|---|---|
| **pyavt 0.1.2** (bindings to asciinema's avt) | Apache-2.0 | wheels | wheels | 3 releases, last 2026-05-05; one author; 2 stars; a question about avt 0.21 ([pyavt#2](https://github.com/abel1502/pyavt/issues/2), 2026-12-03) has no answer. The engine, avt, is active: 0.21.0 on 2026-11-17, 236 stars | **Chosen**, behind the `Emulator` protocol, with the mitigations below |
| pyte 0.8.2 | LGPL-3.0 | pure Python | pure Python | last release 2023-11-12 | No: Turbops measured errors with vim, tmux and byobu and 353 ms per key |
| bittty 0.3.1 | not a standard license (no SPDX identifier in its metadata) | pure Python | pure Python | active (2026-10-27) | No, unless its author states a standard license; it passed most of Turbops's checks |
| pyghostty 0.1.4 | Apache-2.0 | wheels | none | active (2026-10-28) | No: no Windows package, no sdist |
| textual-terminal 0.3.0 | LGPL-3.0-or-later | | | last release 2023-01-29; built on pyte | No |
| An emulator written in TurboFrame | | | | | No: a large, specialised piece to maintain; against "reuse what holds" |

**Why pyavt despite one author.** It is a thin binding (four Rust files, about 28 KB) over an engine that is
maintained, used by asciinema, and licensed Apache-2.0. Turbops's tests found it the only candidate that worked on
both systems once the adapter answers programs. Its risk is the binding's upkeep, not the engine's quality.

**Mitigations, in this order:**

1. **The protocol.** Only `console.avt` imports pyavt. The conformance suite (section 10.1) is written against
   `Emulator`, so a replacement is judged by the same tests.
2. **Exact pin.** `pyavt==0.1.2`. A new version is adopted in its own pull request, after the conformance suite.
3. **Upstream first.** Help pyavt move to avt 0.21 (which also tracks bracketed paste), through its issue tracker.
4. **Our own build if it stays still.** Apache-2.0 allows a fork. A build of the same binding against a newer avt
   would need Rust and maturin in a release workflow for Linux and Windows wheels; it would be a separate package
   and decision, not part of v0.4.0.
5. **Another engine** that passes the conformance suite, if one appears with Linux and Windows packages and a
   standard license.

A Python version or platform pyavt has no wheel for is a documented limit of the extra, not of TurboFrame.

## 9. Decisions on the handover's open questions

### 9.1 The desktop key

`Ctrl+]` belongs to the desktop by default, as in the prototype: in a console it gives the keyboard back to the
application (the menu bar opens, F10 works again) until the console is focused again. It is a class attribute
(`ConsoleView.DESKTOP_KEY`), so an application can choose another; the user cannot change it in v0.4.0. F10 and
Alt+letters go to the program while the console has the keyboard, as `vim`, `mc` and `htop` need. The mouse
always reaches the menu bar.

Browsers keep some keys for themselves (Ctrl+W, Ctrl+T, Ctrl+N, Ctrl+Tab): in web mode a program in a console
does not get them. Documented with the web mode's own list.

### 9.2 Web mode

It must work, and it is tested in Chromium on Linux and Windows (section 10.4). The console draws through
Textual like any widget, so nothing changes in the web server. What the tests must show: keys and paste reach the
program through two layers (browser to application, application to program), the program's output reaches the
browser, a closed tab ends the console's program with the session, and the copy from a selection reaches the
system clipboard.

### 9.3 Which tests become TurboFrame's

The prototype's adapter and emulator tests, adapted; the view's tests, rewritten for the new view; the SSH tests
stay in Turbops. Section 10 lists the suites.

### 9.4 Colours 0 to 15

From the theme: new colour roles `$tf-console-black` to `$tf-console-bright-white`, set by each of the nine
palettes (classic Turbo Vision colours for the Borland themes), and the default foreground and background. The
adapter answers OSC 10 and 11 with the theme's values instead of fixed grey on black.

## 10. Tests

Every suite runs on Linux and Windows in CI. Tests wait for conditions (`wait_for`, `until`), never for fixed
times; a key is sent only after the console is ready and focused (a lesson of the prototype: a key pressed the
instant a dialog opens is lost).

### 10.1 Unit (no screen, no process)

- `console.vt`: every answer, every key encoding (with modifiers, application cursor mode), paste (bracketed or
  not, control characters removed), mouse in X10 and SGR, mode tracking, sequences split between two reads, the
  tail limit, OSC 52 refused, titles dropped.
- Emulator conformance, against the protocol and run for `AvtEmulator`: printing, wrapping, wide and combining
  characters, colours and attributes, cursor movement and visibility, erase, scroll regions, insert and delete,
  the alternate screen, resize (both ways), history, UTF-8 split between pieces and invalid bytes, changed rows.
- `ConsoleSession` with `FakeChannel`: bounded pieces, bounded drawing rate, answers sent back, input order, close
  cancels and closes, nothing written after close, the status.

### 10.2 Local channel (real processes)

- A Python child that prints its terminal size: the size given at start, then after `resize`.
- Echo through the PTY or ConPTY, UTF-8 both ways, an interactive child that reads a line.
- `close()` of a program that started children: none left (psutil). A program that ignores `SIGHUP`: killed after
  the grace period. The exit status of a program that exits by itself.
- The environment and the working folder given.

### 10.3 Component (Textual's Pilot, `FakeChannel` or a local child)

- Drawing a known screen, only changed rows drawn, the cursor, colours from the theme, wide characters.
- Keys and the desktop key, paste and its question (awaited), the mouse with and without Shift, the capture of a
  release outside the window, selection and copy, scrolling the history.
- Closing the window, quitting the application, a program that ends (`Ended`, `close_when_ended`).
- `ConsoleMixin`: the command, the menu entry, the hooks, the texts in Spanish.

### 10.4 Acceptance

- **Native (real terminal, `acceptance/terminal`):** the console example (section 11) in a real terminal: a
  shell runs a command and its output appears; `vim` (or a Python full-screen program where vim is missing)
  opens, takes keys and quits; resize; the desktop key opens the menu; exit leaves no process.
- **Web (`acceptance/web`, Chromium):** the same example served with `--web`: a command typed in the browser runs
  in the console and its output appears; paste; a full-screen program; the copy from a selection reaches the
  clipboard; closing the tab and stopping the server leave no process.
- **Frozen:** the console example built as one PyInstaller file (the `frozen` job), served to Chromium, a command
  runs; this proves pyavt's compiled module and pywinpty travel in a binary.

### 10.5 Performance (the handover's limits, measured in CI and reported, not a benchmark)

- Eight consoles, each with a program printing without pause: the slowest key from press to the program's echo
  on screen under 200 ms.
- 20 MB of output: the longest pause of the event loop under 200 ms.
- The measurements are written to the job's evidence. They fail the job only above twice the limit, because CI
  machines vary (Turbops saw 18 to 78 ms for the same test); the limit itself is checked by hand on the slow
  machine Turbops issue 11 describes, before the release.

### 10.6 Human acceptance, before the release

On Linux and Windows, native and web: accents and AltGr, a real mouse, `vim`, `htop` or Task Manager's console
equivalents, `git log` with a pager, an hour of use. Turbops's acceptance (its issue 8) is done by Turbops with
the released component.

## 11. Acceptance criteria for v0.4.0

1. `pip install "turboframe[console]"` on Linux and Windows (Python 3.11, 3.12) gives `ConsoleWindow`; without the
   extra, importing anything else in TurboFrame does not import pyavt or pywinpty.
2. An independent example, `examples/console/`, opens local consoles (the user's shell) in a TurboFrame desktop,
   in native and web mode, as issue #21 asks.
3. The import rules of section 3.1 are enforced by tests; no SSH library anywhere.
4. Turbops can plug its `SshChannel` in without changes to TurboFrame: shown by a test with a channel that is
   neither local nor fake (a TCP echo server).
5. The suites of section 10 pass in CI on Linux and Windows; the performance numbers are recorded.
6. No process is left after closing a console, quitting, ending a web session, or stopping the web server.
7. Docs: this page turned into the console's guide, the wiki page, the API reference, the boundary
   native/composed/extended that issue #21 asks for, the third-party texts a frozen binary must carry.
8. A person accepted it on Linux and Windows (section 10.6).

## 12. Plan: small pull requests, one after another

Each one is reviewed and merged before the next starts. None changes the consumers. No release is published
without the maintainer's authorization.

| PR | Content | Depends on |
|---|---|---|
| 1 | This design (docs only) | |
| 2 | `console.channel` (protocol, `FakeChannel`), `console.emulator` (the protocol and its types, no engine), `console.vt` (adapter) with their tests, which use a small emulator written for them; import rules in `test_package.py` | 1 |
| 3 | `console.avt`, the conformance suite; the `console` extra; CI installs it on Linux and Windows | 2 |
| 4 | `console.session` (the pump) with its tests | 3 |
| 5 | `console.local`: PTY on Linux, ConPTY on Windows, with real-process tests | 4 |
| 6 | `ui.console`: `ConsoleView`, `ConsoleWindow`, theme roles, component tests | 5 |
| 7 | `ConsoleMixin`, `examples/console/`, native acceptance | 6 |
| 8 | Web and frozen acceptance, performance measurements | 7 |
| 9 | Docs, wiki, third-party texts, release notes for v0.4.0 (not published) | 8 |

## 13. The boundary issue #21 asks for

- **Native in TurboFrame:** the console core and its window, the local channel.
- **Composed by an application:** which program a console runs (`console_argv`), where (`console_cwd`), when a
  console opens, any channel of its own (Turbops's SSH).
- **Extended:** another emulator engine through `Emulator`; another channel through `Channel`; the desktop key
  through `DESKTOP_KEY`.

The rest of issue #21 (UI inspector, form designer) is not part of this work and stays in the backlog.
