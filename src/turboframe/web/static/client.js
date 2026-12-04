// SPDX-License-Identifier: GPL-3.0-or-later
// TurboFrame's web client: a terminal (xterm.js) that shows what the application's process draws and sends it
// the keys and the mouse, through Textual's web protocol, relayed by turboframe.web.server over a WebSocket.
// data-res="COLSxROWS" fixes the cells (the page scales them to the window); empty follows the window.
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
  socket = new WebSocket(scheme + "//" + location.host + "/ws?width=" + term.cols + "&height=" + term.rows);
  socket.binaryType = "arraybuffer";
  socket.addEventListener("message", (event) => {
    if (typeof event.data !== "string") {
      term.write(new Uint8Array(event.data));
      return;
    }
    let message;
    try { message = JSON.parse(event.data); } catch (e) { return; }
    if (message[0] === "open_url" && /^https?:\/\//.test(message[1].url)) {
      window.open(message[1].url, "_blank", "noopener,noreferrer");
    }
  });
  socket.addEventListener("close", () => {
    document.body.classList.add("ended");
    document.getElementById("ended").hidden = false;
    window.removeEventListener("beforeunload", keep);
  });
  term.onData((data) => send(["stdin", data]));
  term.onBinary((data) => send(["stdin", data]));
  term.textarea.addEventListener("focus", () => send(["focus"]));
  term.textarea.addEventListener("blur", () => send(["blur"]));

  // a reload or a closed tab ends the session: the browser asks first
  function keep(event) { event.preventDefault(); event.returnValue = ""; }
  window.addEventListener("beforeunload", keep);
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
