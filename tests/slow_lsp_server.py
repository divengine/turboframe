# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turboframe#69 (slow_server.py, by turbodoo's investigation of its AT-030); changes: the
# input is read on a thread of its own, as a real server reads it, so a $/cancelRequest that arrives while a
# completion is computed is known before the next one starts; the log goes to stderr and to an optional file.
"""A language server that answers completions one at a time, each after DELAY seconds (as a server busy with its
first analysis does), with the standard library only.

It logs ``request <id>`` as a completion arrives, ``compute <id>``, ``computed <id>``, ``skip <id>`` (a request
cancelled before its turn) and ``cancel <id>`` for every ``$/cancelRequest``. With a GATE file, each completion
waits until that file exists before its DELAY: a test decides when the server may answer, whatever the machine.
Usage: ``slow_lsp_server.py DELAY [LOG] [GATE]``."""

import json
import os
import queue
import sys
import threading
import time

DELAY = float(sys.argv[1]) if len(sys.argv) > 1 else 4.0
LOG = open(sys.argv[2], "a", encoding="utf-8") if len(sys.argv) > 2 else None
GATE = sys.argv[3] if len(sys.argv) > 3 else None
inp, out = sys.stdin.buffer, sys.stdout.buffer
cancelled: set = set()
requests: "queue.Queue[dict | None]" = queue.Queue()
lock = threading.Lock()


def log(text: str) -> None:
    line = f"{time.monotonic():.2f} {text}"
    print(line, file=sys.stderr, flush=True)
    if LOG is not None:
        LOG.write(line + "\n")
        LOG.flush()


def send(msg: dict) -> None:
    data = json.dumps(msg).encode()
    with lock:
        out.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
        out.flush()


def read() -> dict | None:
    length = 0
    while True:
        line = inp.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":")[1])
    return json.loads(inp.read(length))


def reader() -> None:
    """Every message as it arrives: a cancel is known at once, the rest waits its turn."""
    while True:
        msg = read()
        if msg is None:
            requests.put(None)
            return
        if msg.get("method") == "$/cancelRequest":
            cancelled.add(msg["params"]["id"])
            log(f"cancel {msg['params']['id']}")
        else:
            if msg.get("method") == "textDocument/completion":
                log(f"request {msg['id']}")
            requests.put(msg)


threading.Thread(target=reader, daemon=True).start()
while True:
    msg = requests.get()
    if msg is None:
        sys.exit(0)
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": mid, "result": {"capabilities": {
            "textDocumentSync": 1, "completionProvider": {"triggerCharacters": ["."]}}}})
    elif method == "shutdown":
        send({"jsonrpc": "2.0", "id": mid, "result": None})
    elif method == "exit":
        sys.exit(0)
    elif method == "textDocument/completion":
        if mid in cancelled:
            log(f"skip {mid}")
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32800, "message": "cancelled"}})
            continue
        log(f"compute {mid}")
        while GATE is not None and not os.path.exists(GATE):
            time.sleep(0.02)
        time.sleep(DELAY)  # one at a time: the next request waits for this one
        log(f"computed {mid}")
        send({"jsonrpc": "2.0", "id": mid, "result": {"isIncomplete": False,
              "items": [{"label": "Char"}, {"label": "Chars"}]}})
    elif mid is not None:
        send({"jsonrpc": "2.0", "id": mid, "result": None})
