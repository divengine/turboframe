// SPDX-License-Identifier: GPL-3.0-or-later
// TurboFrame's web client: a terminal (xterm.js) that shows what the application's process draws and sends it
// the keys and the mouse, through Textual's web protocol, relayed by turboframe.web.server over a WebSocket.
// data-res="COLSxROWS" fixes the cells (the page scales them to the window); empty follows the window.
// data-mode="hosted" on the body: the hosted mode's login, ticket and reconnection (docs/multiuser-web.md, 6.3, 6.4).
(function () {
  "use strict";
  const el = document.getElementById("terminal");
  const fixed = /^(\d+)x(\d+)$/.exec(el.dataset.res || "");
  const options = { scrollback: 0, fontSize: 16, allowProposedApi: false,
                    fontFamily: "'DejaVu Sans Mono', 'Cascadia Mono', Consolas, Menlo, 'Liberation Mono', monospace" };
  if (fixed) {
    options.cols = Number(fixed[1]);
    options.rows = Number(fixed[2]);
  }
  const term = new Terminal(options);
  term.open(el);
  let socket = null;

  function send(message) {
    if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
  }

  if (fixed) {
    // the cells stay COLSxROWS: the font grows or shrinks until they fit the window (drawn sharp, never scaled)
    // xterm measures a new font on its next frame: one step per frame, until the cells fit and fill the window
    let steps = 0;
    const step = () => {
      const screen = el.querySelector(".xterm-screen");
      if (!screen || !screen.offsetWidth || !screen.offsetHeight) {
        if (steps++ < 60) requestAnimationFrame(step);
        return;
      }
      const size = term.options.fontSize;
      const ratio = Math.min(window.innerWidth / screen.offsetWidth, window.innerHeight / screen.offsetHeight);
      let next = Math.max(4, Math.floor(size * ratio * 4) / 4);  // quarter points
      if (ratio < 1 && next >= size) next = size - 0.25;  // still too large: a quarter smaller
      if (next === size || steps++ >= 60) return;  // fitted (or given up)
      if (ratio >= 1 && next > size && next - size < 0.5) return;  // fits; a larger font would not
      term.options.fontSize = next;
      requestAnimationFrame(step);
    };
    const fitFont = () => { steps = 0; requestAnimationFrame(step); };
    fitFont();
    window.addEventListener("resize", fitFont);
  } else {
    const fit = new FitAddon.FitAddon();
    term.loadAddon(fit);
    fit.fit();
    window.addEventListener("resize", () => fit.fit());
    term.onResize((size) => send(["resize", { width: size.cols, height: size.rows }]));
  }

  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  const hosted = document.body.dataset.mode === "hosted";
  const size = () => "width=" + term.cols + "&height=" + term.rows;

  function ended(text) {
    if (text) document.getElementById("ended-why").textContent = text;
    document.body.classList.add("ended");
    document.getElementById("ended").hidden = false;
    window.removeEventListener("beforeunload", keep);
  }

  // One WebSocket at a time; ``onText`` gets the JSON messages the terminal does not draw.
  function open(path, onText, onClose) {
    const opened = new WebSocket(scheme + "//" + location.host + path);
    opened.binaryType = "arraybuffer";
    let wasOpen = false;
    opened.addEventListener("open", () => { wasOpen = true; });
    opened.addEventListener("message", (event) => {
      if (typeof event.data !== "string") {
        term.write(new Uint8Array(event.data));
        return;
      }
      let message;
      try { message = JSON.parse(event.data); } catch (e) { return; }
      if (message[0] === "open_url" && /^https?:\/\//.test(message[1].url)) {
        window.open(message[1].url, "_blank", "noopener,noreferrer");
      } else if (onText) {
        onText(message);
      }
    });
    opened.addEventListener("close", () => { if (socket === opened) onClose(wasOpen); });
    socket = opened;
    return opened;
  }

  if (!hosted) {
    // the local mode: one session, ended with its tab
    open("/ws?" + size(), null, () => ended(""));
  } else {
    // the hosted mode (docs/multiuser-web.md, 6.3 and 6.4): the login desktop, a ticket for the cookie, then the
    // application's session; the tab's session id stays in sessionStorage, so a reload or a dropped connection
    // takes that session back instead of starting the application again
    const KEY = "turboframe-session";
    let signedOut = false;
    let tries = 0;

    const login = (reason) => {
      term.reset();
      document.body.dataset.state = "login";
      let signingIn = false;  // the server closes the login context once it gave the ticket
      open("/ws/login?" + size() + (reason ? "&reason=" + encodeURIComponent(reason) : ""), (message) => {
        if (message[0] === "turboframe-signed-in" && typeof message[1] === "string") {
          signingIn = true;
          fetch("/auth", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
                           body: JSON.stringify({ ticket: message[1] }) })
            .then((response) => { if (response.ok) { sessionStorage.removeItem(KEY); application(); } else { login(""); } })
            .catch(() => ended(""));
        }
      }, (wasOpen) => {
        // refused before it opened: the server's limit (429); else idle for 2 minutes
        if (!signingIn) ended(wasOpen ? "" : document.body.dataset.busy);
      });
    };

    const application = () => {
      term.reset();
      document.body.dataset.state = "app";
      signedOut = false;
      const id = sessionStorage.getItem(KEY);
      open("/ws?" + size() + (id ? "&session=" + encodeURIComponent(id) : ""), (message) => {
        if (message[0] === "turboframe-session" && typeof message[1] === "string") {
          sessionStorage.setItem(KEY, message[1]);
          tries = 0;
        } else if (message[0] === "turboframe-signed-out") {
          signedOut = true;
          sessionStorage.removeItem(KEY);
          // the cookie no longer opens anything; it is cleared all the same
          fetch("/logout", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
                             body: "{}" }).catch(() => {}).finally(() => login(String(message[1] || "")));
        }
      }, (wasOpen) => {
        if (signedOut) return;
        if (!wasOpen && tries === 0) {  // refused at once (429): the server's or the account's session limit
          ended(document.body.dataset.busy);
          return;
        }
        // a dropped connection: the session waits on the server; take it back, a little later each time
        if (tries++ < 20) {
          setTimeout(() => {
            fetch("/", { credentials: "same-origin", cache: "no-store" })
              .then((response) => response.text())
              .then((page) => (/data-state="app"/.test(page) ? application() : login("")))
              .catch(() => setTimeout(application, 2000));
          }, Math.min(10000, 500 * tries));
        } else {
          ended("");
        }
      });
    };

    if (document.body.dataset.state === "app") application(); else login("");
  }
  term.onData((data) => send(["stdin", data]));
  term.onBinary((data) => send(["stdin", data]));
  term.textarea.addEventListener("focus", () => send(["focus"]));
  term.textarea.addEventListener("blur", () => send(["blur"]));

  // a reload or a closed tab ends the local mode's session: the browser asks first (a hosted session waits instead)
  function keep(event) { event.preventDefault(); event.returnValue = ""; }
  if (!hosted) window.addEventListener("beforeunload", keep);
  // The application's copy (Textual's copy_to_clipboard: OSC 52 "c;<base64>") goes to the system clipboard through
  // the browser's API, which needs a secure context (localhost is one) and, in some browsers, a recent key or click.
  // Only writes: a read ("?") is never answered, so the application cannot see what the clipboard holds.
  const MAX_COPY = 1 << 20;  // characters of base64
  term.parser.registerOscHandler(52, (data) => {
    const at = data.indexOf(";");
    const payload = at < 0 ? "" : data.slice(at + 1);
    if (!payload || payload === "?" || payload.length > MAX_COPY) return true;
    let text;
    try {
      text = new TextDecoder().decode(Uint8Array.from(atob(payload), (c) => c.charCodeAt(0)));
    } catch (e) {
      return true;  // not base64: ignored
    }
    if (window.isSecureContext && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).catch(() => {});  // refused by the browser: nothing else to do
    }
    return true;
  });

  // back to this tab or window: the keys go to the terminal again, not to the page
  window.addEventListener("focus", () => term.focus());
  document.addEventListener("visibilitychange", () => { if (!document.hidden) term.focus(); });
  window.__turboframe = { term: term, socket: () => socket };  // for the browser tests
  term.focus();
})();
