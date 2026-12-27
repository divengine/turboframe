# The embedded terminal (console)

Issue [#21](https://github.com/divengine/turboframe/issues/21), in v0.4.0. Section 0 says how to use it. The rest
is its design, written before the code and corrected where the code showed something it got wrong (section 14
lists what changed).

In TurboFrame the embedded terminal is called **the console**: the package is `turboframe.console`, the window
`ConsoleWindow`, the extra `console`. The word "terminal" already names the real-terminal test plugin
(`turboframe.testing.terminal`) and its `terminal` extra, and the terminal TurboFrame itself runs in.

## 0. Using the console

```bash
pip install "turboframe[console] @ git+https://github.com/divengine/turboframe@v0.4.0"
python examples/console/console_desk.py            # your shell in a desktop window
python examples/console/console_desk.py --web      # the same in a browser (and the web extra)
```

**In an application**, the shortest way is the mixin: a New console command that opens the user's shell in the
application's folder.

```python
from turboframe.ui.app import DesktopApp
from turboframe.ui.console import CM_NEW_CONSOLE, ConsoleMixin

class MyApp(ConsoleMixin, DesktopApp):
    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", *self.console_menu_items(), ...)])   # "New console"

    @work(group="command")
    async def run_command(self, command):                # from on_command_message, as the other mixins
        if await self.console_command(command):           # CM_NEW_CONSOLE: True once handled
            return
        ...
```

Hooks, each with a default: `console_argv()` (None: the user's shell, `$SHELL` or `%COMSPEC%`), `console_cwd()`
(the application's `folder`), `console_env()` (the application's environment), `console_title()`,
`place_console(window)`. `open_console()` opens one from code. In web mode the command is offered only when the
class sets `CONSOLE_IN_WEB = True`: read section 6.1 first.

**Another program or another source of bytes**: a `ConsoleWindow` takes a session factory, called with the
view's size once it is known, so the program starts with the right size.

```python
from turboframe.ui.console import ConsoleWindow, local_session

window = ConsoleWindow("Python", local_session(["python3", "-q"], cwd=folder), number=app.free_number())
app.insert_window(window)

async def my_factory(cols: int, rows: int) -> ConsoleSession:     # Turbops: an SSH channel instead
    channel = await open_my_channel(cols, rows)                    # anything with the Channel protocol
    return ConsoleSession(channel, AvtEmulator(cols, rows))
```

**What the user does**:

| Key or gesture | In a console |
|---|---|
| any key (Ctrl+C, F10, Tab, Alt+letters included) | goes to the program |
| Ctrl+] (`ConsoleView.DESKTOP_KEY`) | gives the keyboard back to the desktop (menus, F10, Alt+number) until the console is clicked or focused |
| Shift+PageUp, Shift+PageDown, the wheel | scroll the history (the wheel goes to the program when it asked for the mouse); new output returns to the bottom |
| the mouse | goes to the program when it asked for it; otherwise, or with Shift, it selects, and the selection is copied to the clipboard on release |
| paste | sent as typed; a paste with a line break asks first unless the program asked for bracketed paste; one too large is refused whole |

When the program ends the window says so ("The program ended with status 0.") and stays, to read;
`ConsoleWindow(..., close_when_ended=True)` closes instead. Closing the window ends the program and what it
started (section 4.1.1 says how far that goes). Keys typed before the program has started are kept and sent
when it has.

**Limits to know**: joined emoji and combining marks with no composed form may take more cells than in other
terminals (pyavt); on Windows in native mode Ctrl+Space (NUL) is not sent, because Textual's Windows driver
reports Shift and Ctrl pressed alone as that same NUL; in web mode the browser keeps some keys (Ctrl+W, Ctrl+T,
Ctrl+N, Ctrl+Tab). An application frozen into a binary carries pyavt's and, on Windows, pywinpty's compiled
parts, whose license texts it must ship ([third-party.md](third-party.md), "The console in a frozen binary").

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

Signatures are the target for v0.4.0. TurboFrame is alpha (`Development Status :: 3 - Alpha`, versions 0.x):
these interfaces may still change in a later minor release while it is, as any other part of TurboFrame may. A
change is made in its own pull request, named in the release notes with what an application has to do, and tried
against the consumers before the release ([coordination.md](coordination.md)). Nothing is promised stable before
1.0.

### 4.1 Channel

```python
class Channel(Protocol):
    async def read(self) -> bytes: ...        # up to MAX_READ bytes; b"" means the end
    def write(self, data: bytes) -> None: ... # never waits; ChannelFull past the input limit
    def resize(self, cols: int, rows: int) -> None: ...
    async def close(self) -> None: ...        # ends the program; idempotent; bounded in time
    @property
    def exit_status(self) -> int | None: ...  # once ended, if the channel knows one
```

This is the handover's contract, written down with the rules below, plus `exit_status` so a window can say how the
program ended.

**The rules every channel follows** (the tests of section 10.1 check them on `FakeChannel` and on `LocalChannel`):

| Topic | Rule |
|---|---|
| Output, size | `read()` returns at most `MAX_READ` (64 KiB). The console feeds it in pieces of 16 KiB (section 4.4). |
| Output, backpressure | A channel reads ahead at most `MAX_AHEAD` (256 KiB since 0.8.2, 1 MiB before). When the console does not read (it is drawing), the channel stops reading, its transport's buffer fills and the program waits on its own writes: a program that floods the screen is slowed down, never buffered without limit. Linux: the PTY's kernel buffer does it (the master is read only when `read()` is awaited). Windows: a reader thread fills a bounded queue and blocks when it is full. |
| Input, limit | `write()` never waits; it queues. Past `MAX_PENDING` (1 MiB) not yet taken by the program it raises `ChannelFull` and queues nothing of that call. A key never reaches it; a paste can, and the view says the paste is too large instead of sending part of it. |
| End (EOF) | `b""` means the program's output ended: the program closed it or ended, or the transport was lost. Every `read()` after it returns `b""` at once. The end of the output is not yet the program's status: `exit_status` is set once `close()` returned. |
| Errors | `read()` does not raise for a transport failure: it returns `b""`, and the failure is kept in `failure` (a short text, or None) for the view to show. `write()` and `resize()` on an ended or closed channel do nothing. Only misuse raises (`TypeError`, `ValueError`), and `ChannelFull`. |
| Cancellation | Cancelling a pending `read()` loses no output: the bytes stay for the next `read()`. `close()` makes a pending `read()` return `b""`. |
| Close | `close()` ends the program (section 4.1.1), waits for it at most `CLOSE_GRACE` (2 s) before forcing it, sets `exit_status`, and never raises. Calling it again, or while it runs, waits for the same close. After it, nothing is written. |

`ConsoleSession` reads `exit_status` and `failure` with `getattr(channel, name, None)`, so a channel without them
still works: it ends with an unknown status.

- `FakeChannel` (in `console.channel`): bytes given by the test, writes recorded, sizes recorded, `end(status)`,
  `fail(text)`, and the same limits, small enough for tests to reach.
- **Turbops's `SshChannel` today** has `read`, `write`, `resize` and `close`, not `exit_status`, `failure` or the
  input limit. It works as it is (the console treats the status as unknown). The adaptation is Turbops's, when it
  moves to the component: `exit_status` from AsyncSSH's `SSHClientProcess.exit_status` (and the signal from
  `exit_signal`), `failure` from the connection's error, and the input limit on the process's stdin. TurboFrame
  does not change for it, and no SSH code comes into TurboFrame.
- `LocalChannel` (in `console.local`):

```python
async def open_local(argv: Sequence[str] | None = None, *, cwd: str | Path | None = None,
                     env: Mapping[str, str] | None = None, cols: int = 80, rows: int = 24) -> LocalChannel
def default_shell() -> list[str]   # $SHELL or /bin/sh on Linux; %COMSPEC% or cmd.exe on Windows
```

  The argv is never given to a shell to parse. The application decides what runs; nothing typed by the user
  becomes the command line of `open_local`. `TERM=xterm-256color` unless `env` says otherwise.

#### 4.1.1 Local programs: the terminal, job control and cleanup

Measured on 2026-12-05 with a throwaway spike, on Linux locally (Python 3.14) and in CI on Ubuntu and Windows
(Python 3.12, run 47520291631, the spike's pull request #82, closed without merging).

**Linux.**

- A controlling terminal: `start_new_session=True` alone gives the child **none** (`/dev/tty` fails with ENXIO,
  `tty_nr` 0), so a shell has no job control. `setsid()` followed by `TIOCSCTTY`, or by opening the PTY's slave by
  its path, gives it one. `console.local` uses `os.posix_spawn(..., setsid=True)` with file actions that open the
  slave by its path as fd 0 and duplicate it to 1 and 2: no Python code runs in the child between fork and exec,
  which `preexec_fn` would do and which is unsafe in a process with threads (a Textual application has them). Seen
  working, with a thread running in the parent: the child is its session's leader, with the PTY as its controlling
  terminal and its own group in the foreground.
- A Python without `setsid` in `os.posix_spawn` (#112). CPython offers it only if it was compiled against glibc 2.26
  or later, whatever the glibc of the machine; the Pythons uv installs are built for glibc 2.17 and raise
  `NotImplementedError`. There `console.local` uses `subprocess.Popen(..., start_new_session=True)`, which makes the
  session in C, with no Python code in the child either, to start `/bin/sh`. As the session's leader it opens the
  slave by its path (so it becomes the controlling terminal) and is replaced by the program with `exec`: the same
  process, with its `argv` as given. The shell receives the slave already open: otherwise the master could be read
  while no slave is open, which looks like the program's end. `Popen` is told not to reap the process, since the
  channel does. A program that is missing or not executable is refused before the console opens, as in the first
  way; a file the system cannot execute (a bad interpreter line) is reported by the shell inside the console. The
  channel's tests run with both ways on every Python that has both, and the `console-uv` CI job runs the console's
  tests on uv's Pythons.
- Signals: Python ignores `SIGPIPE` and `SIGXFSZ`, and an ignored signal stays ignored across `exec`, so the program
  starts with both at their default action (`setsigdef`; `subprocess` does it by itself). Without it,
  `yes | head -1` printed "Broken pipe" (#115).
- Job control: an interactive bash on it reports `monitor on`, and puts a background job in its own process group.
- Size: `TIOCSWINSZ` on the master; the child sees the new size (`stty size`: `24 80`, then `30 100`).
- Cleanup, by `close()`, in this order: `SIGHUP` to the session's foreground group and the master closed (what a
  terminal does when its window closes); after `CLOSE_GRACE`, `SIGKILL` to every process still in the console's
  session (found by its session id in `/proc`). What the spike saw, with a shell that started five children:

| Child | After SIGHUP and the master closed | After the session's sweep |
|---|---|---|
| `sleep &` (a job) | ended | |
| `sleep \| cat &` (a pipeline) | ended | |
| a child that ignores SIGHUP | alive | ended |
| `nohup sleep &` | alive | ended |
| `setsid -f sleep` (left the session) | alive | **alive** |

**Windows.**

- ConPTY through pywinpty; there are no POSIX sessions, process groups or job control in a console, so a "job
  control" check does not apply. Size: `setwinsize`.
- Cleanup: the ConPTY's process is put in a **job object** with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, without
  `BREAKAWAY_OK`, right after it starts. `close()` ends the process, closes the pseudo-console, then closes the job,
  which ends every process still in it. The job's handle is held by the application only, so it closes too when
  the application ends in any way, even killed. What the spike saw, with `cmd.exe` and four children:

| Child | Only the ConPTY's process ended | Job object closed |
|---|---|---|
| `start /b ping` | ended | |
| `start /b cmd /c ping` | ended | |
| `start "" ping` (its own console) | **alive** | ended |
| PowerShell `Start-Process ping` | **alive** | ended |

Each local console is also registered with `turboframe.process`, so `kill_all()` and the application's exit
reach it when a window was never closed.

**What is promised, and what is not.** Closing a console, quitting the application or ending a web session ends
the program and what it started that stayed in its session (Linux) or job (Windows). A process that deliberately
leaves them is not reached, by design and on purpose: on Linux one that calls `setsid` or daemonizes (`setsid -f`,
`daemon`, `systemd-run`); on Windows one started outside the tree (a service, the Task Scheduler, WMI) or created
before the job was assigned (the instant between the start and the assignment; pywinpty cannot start a process
suspended). The tests check the cases in the tables, and the docs state these limits instead of a guarantee.

On Linux, an application killed with `SIGKILL` (the web server's last resort after `QUIT_GRACE`) runs no cleanup:
the kernel still hangs up the PTY when the application's master closes, which ends jobs and pipelines, but a
process that ignores `SIGHUP` survives. On Windows the job closes with the application, so this case is covered
there. The web server asks the application to quit first, so the cleanup normally runs.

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

**The parser.** The adapter reads the program's output with a state machine of the usual terminal states
(ground, escape, CSI, a string: OSC, DCS, APC, PM or SOS), byte by byte, and its state survives between two reads,
so a sequence split anywhere stays whole and the parser never loses its place:

- Bytes in the ground state, and the sequences it does not watch, go to the emulator in order. The sequences it
  watches (answers, private modes, strings) are acted on and do not.
- Strings (OSC, DCS, APC, PM, SOS) never reach the emulator. They are kept only up to `MAX_STRING` (4 KiB), enough
  for the colour queries the adapter answers; past it the string is discarded as it arrives, without buffering,
  until its terminator (BEL or ST). An OSC 52 of any length is refused.
- A CSI with more than 32 numbers (separated by `;` or `:`, as colours' sub-parameters are; xterm keeps 30), or
  a number of more than 9 digits, is discarded whole.
- Speed: text and the CSIs the adapter does not watch (colours, movement, erasing) go to the emulator in whole
  pieces, found by one search; only the watched sequences and the unusual ones are read byte by byte.
- CAN (0x18) and SUB (0x1A) abort the sequence in progress, as in VT terminals. ESC inside a CSI, or inside a
  string when the next byte is not `\` (which makes ST, the string's end), abandons it and starts a new sequence.
  A C0 control inside a CSI is executed and the CSI goes on.
- The C1 controls written as UTF-8 (U+0080 to U+009F) are not acted on and do not reach the emulator, so neither
  part treats them as sequences.
- Reset: RIS (`ESC c`) clears the adapter's modes (mouse, bracketed paste) and its parser state, and goes to the
  emulator, which resets the screen. Leaving the alternate screen does not clear them (programs set them for
  themselves); a new program in the same console starts with a new adapter.

The adapter holds at most `MAX_STRING` plus one CSI of pending bytes, whatever the program writes.

`Answers` holds what the adapter says about the terminal: the device attributes, and the default foreground and
background colours (from the theme, section 9.4). The adapter keeps the prototype's behaviour and tests.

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
- The focused console goes first: the view sets `foreground` on focus and clears it on blur. While the focused
  console has output to feed, a console without the focus waits `BACKGROUND_PACE` (50 ms) between two pieces,
  and the focused one feeds pieces for `FOREGROUND_SLICE` (10 ms) before it yields (keys are still read within
  that time); once the focused one has nothing to feed, the others go at full speed again. A key typed in a console that
  floods the screen then shows behind that console's own output only (at most `MAX_AHEAD`), not behind every
  console's: measured with eight busy consoles, it was over a second before 0.8.2.
- `close()` cancels `run()` and closes the channel; a closed session never writes again.
- It reads the channel only when it has fed what it read before, so the channel's backpressure reaches the
  program (section 4.1). A paste refused with `ChannelFull` is reported to the view, not cut.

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
    CONSOLE_IN_WEB = False                            # offer it in web mode too (section 6.1)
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

- Titles, OSC strings and device control strings never reach the screen (handover rule 2), however long or
  malformed (section 4.3).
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

- When the program ends, the view says so with its status (or "unknown", or the channel's `failure`) and stays
  open to read; `close_when_ended=True` closes the window instead.
- Closing the window, quitting the application, or the end of a web session closes the channel, which ends the
  program and what it started, within the limits of section 4.1.1. Tests check that no process is left in the
  cases listed there.

## 6. Security

- **The program is the application's choice.** `open_local` takes an argv; there is no shell parsing of input.
- **The program cannot reach the clipboard** (OSC 52 refused) **or the title** (strings dropped), and the parser
  holds a bounded amount of its output whatever it writes (section 4.3).
- **Answers never echo the program's own input.** The adapter answers a fixed set of queries with values it holds
  (cursor position, attributes, modes, colours); it never sends back text the program wrote, which is how
  terminal escape injection usually works.
- **Paste with line breaks asks first** unless the program asked for bracketed paste; a pasted end-of-bracket
  sequence cannot end the bracket early.
- **Resources:** output is read with backpressure and drawn at a bounded rate; input and history are bounded
  (section 4.1, `scrollback`).

### 6.1 The web mode gives a shell

A local console runs a shell, or another program, with the rights of the user who started the application. In
web mode the application is used from a browser, so **whoever has that browser's session has a shell on this
machine, as this user.** Concretely:

- The address the server prints (with its token) is, until it is opened or expires, a credential for a shell. So
  is the session cookie the browser then holds, for 12 hours; its expiry stops new sessions but does not end a
  console already open ([web.md](web.md), 4.1).
- The web mode serves loopback addresses only, checks `Host` and `Origin`, and asks for that token, so another
  machine, another site or another local user who does not have the address cannot get in. It does not protect
  against what can already act as this user in the browser or on this machine (malware, a shared desktop, a
  browser profile someone else uses), nor against a port forwarded to another machine with SSH: whoever uses the
  forwarded port with the address has the shell.
- It adds no reach the user did not have at a terminal, but it turns a link into a shell.

So: `ConsoleMixin` offers the New console command in web mode only when the application sets
`CONSOLE_IN_WEB = True` (default False), and never opens a console by itself; a console a program opens through
`ConsoleWindow` directly is the application's decision. The guide, the wiki's Web Mode page and the console's page
say this in these words. A console reached through a channel that is not local (Turbops's SSH) gives what that
channel gives; the same rule applies.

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
  applications that freeze it into a binary. The texts such a binary must carry, for pyavt and pywinpty, are in
  [third-party.md](third-party.md), "The console in a frozen binary" (read from both wheels' SBOMs).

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

- The channel's rules (section 4.1) on `FakeChannel` here, and on `LocalChannel` in 10.2: read size, end and
  every read after it, cancelled reads keep their bytes, `close()` idempotent and concurrent, nothing written
  after it, `ChannelFull`, `failure`.
- The parser (section 4.3): a long string discarded without growing what is held, with its terminator in a later
  read; a string split at every byte; CAN and SUB; ESC inside a sequence; too many parameters; C1 controls as
  UTF-8; RIS clearing the modes; random bytes in random pieces, checking the held bytes stay bounded and the parser
  finds plain text after.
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

### 10.5 Performance: targets, and what CI tolerates

**Targets** (what the console must do, checked by hand before the release on a reference machine of each system,
named in the results with its CPU, cores, memory and load):

| Measure | Target |
|---|---|
| Key to echo on screen, eight consoles each printing without pause | 95% within 100 ms, none over 200 ms |
| Longest stall of the event loop while one console receives 20 MB | under 200 ms |
| A console with nothing to draw | no redraw, no measurable CPU |
| Memory of one console, history full (1000 rows of 200 columns) | under 20 MB |

**CI tolerances** (CI machines vary: Turbops saw 18, 66 and 78 ms for the same test in three runs): the same
measures run on Linux and Windows on every pull request and are written to the job's evidence with the machine's
description. A job fails only above **twice** a target's limit (400 ms for a key, 400 ms for a stall), or when the
idle console redraws at all. Between that and the target the run passes and the numbers are visible; a trend of
numbers over the target is investigated before the release, not hidden by retries. The load of Turbops issue 11
(326 ms on a loaded computer) is the case the reference machine reproduces by hand.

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
6. No process is left after closing a console, quitting, ending a web session, or stopping the web server, in
   the cases of section 4.1.1; its limits are documented.
7. Docs: this page turned into the console's guide, the web mode's shell access (section 6.1), the wiki page, the API reference, the boundary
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

## 14. What building it changed

The parts were built as planned, in pull requests #81 and #83 to #88 (the design was #80). What the code showed:

- **The plan's order.** `ConsoleMixin` came with the view (part 6), so the component tests could open a console
  as an application does; part 7 kept the example and the native acceptance.
- **The VT parser** (part 2) is a state machine that survives between reads, not the prototype's regular
  expressions; CSI limits are counted as xterm counts them (32 numbers, `;` or `:`), so a colour's
  sub-parameters (`38:2::r:g:b`) are not discarded. Text and the CSIs it does not watch go to the emulator in
  whole pieces found by one search: measured 17.5 MB/s of CPU time for coloured text on the development machine,
  where byte-by-byte reading did 0.8.
- **The emulator** (part 3): pyavt reports every row as changed once, when it is created; `AvtEmulator` takes that
  report itself. It follows the alternate screen (47, 1047, 1049), which pyavt does not report, and puts the text
  in composed form (NFC), so a letter and its accent written apart take one cell, as the program counted them.
  The view and the history are read once between two feeds.
- **Local programs** (part 5): `TERM` is the console's (`xterm-256color`) even when the application runs in
  another terminal (`screen-256color`, `tmux`), unless the application's `env` sets it. A program's end is seen
  through a pidfd on Linux, so a job it left holding the terminal does not keep the console open. The working
  folder is entered by `/bin/sh` (`cd`, then `exec` of the argv: the same process), since `posix_spawn` has no
  working folder (on either way of starting a program, 4.1.1) and changing the parent's would race with its threads. A first version used
  `sys.executable -c` for it, which in a frozen application is the application itself: the frozen example ran
  a second copy of itself in its console (found by RT-WEB-9).
- **Windows, native mode** (found by the real-terminal test of part 7): Textual's Windows driver reports Shift
  and Ctrl pressed alone as NUL, so every shifted character reached `cmd.exe` with a `^@` after it. The view does
  not send that NUL on Textual's Windows driver; elsewhere Ctrl+Space still sends it.
- **The cursor's row**: pyavt reports the rows whose text changed, and the cursor can move without that (Enter in
  Python's REPL, an arrow key); the view draws again the row the cursor left and the one it is on, or the old
  cursor stayed on the screen (found taking the wiki's picture).
- **A program that cannot start** (no such program, the extra missing) left a blank window; the view says why.
- **Type-ahead**: keys typed before the program started were lost; they are kept (256 at most) and sent once it
  has.
- **The example** places the first console over the whole desktop before its program starts, and follows the
  desktop's own resize (the application's resize event comes before the screen's new size).
