"""Phone page for the shack timer.

The page is what you open on a cell phone. It shows the same status light
as the timer and sends On and Off into the timer's queue. A Cloudflare
tunnel, when cloudflared.exe is next to the program, gives the phone an
https address that works away from home. The page asks for a code so the
address alone cannot switch the lights.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from x10timer.store import Store

_LINK_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
_MAX_BODY = 4000
_FAILS = 8
_LOCK_SECONDS = 300


def cloudflared_path() -> str | None:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidate = os.path.join(root, "tools", "cloudflared.exe")
    if os.path.isfile(candidate):
        return candidate
    return None


def load_token(folder: str) -> str:
    path = os.path.join(folder, "phone-token.txt")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            token = handle.read().strip().lower()
    except OSError:
        token = ""
    if len(token) >= 8:
        return token
    groups = []
    for _ in range(4):
        groups.append("".join(secrets.choice(_ALPHABET) for _ in range(4)))
    token = "-".join(groups)
    temporary = path + ".tmp"
    os.makedirs(folder, exist_ok=True)
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(token + "\n")
    os.replace(temporary, path)
    return token


def _png(size: int = 180) -> bytes:
    import struct
    import zlib

    raw = bytearray()
    center = (size - 1) / 2
    radius = size * 0.34
    for y in range(size):
        raw.append(0)
        for x in range(size):
            inside = (x - center) ** 2 + (y - center) ** 2 <= radius ** 2
            raw.extend((255, 214, 60, 255) if inside else (28, 32, 24, 255))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")


_ICON = _png()

_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="theme-color" content="#1c2118">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/icon.png">
<title>X10 Timer</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; background: #1c2118; color: #f3f0e4;
    font-family: "Segoe UI", system-ui, sans-serif;
    padding: calc(20px + env(safe-area-inset-top)) 18px calc(24px + env(safe-area-inset-bottom));
  }
  h1 { font-size: 1.35rem; font-weight: 650; margin: 0 0 6px; }
  .sub { color: #b7b29f; margin: 0 0 22px; min-height: 1.2em; }
  .card {
    background: #262b21; border-radius: 18px; padding: 22px 18px 18px;
    margin-bottom: 14px; box-shadow: 0 8px 24px rgba(0,0,0,.25);
  }
  .lamp-row { display: flex; align-items: center; gap: 14px; }
  .lamp {
    width: 54px; height: 54px; border-radius: 50%; flex: none;
    background: #3a3a3a; box-shadow: inset 0 0 0 2px #111;
  }
  .lamp.on { background: #ffe14a; box-shadow: 0 0 22px 6px rgba(255, 214, 60, .55), inset 0 0 0 2px #8a6a10; }
  .lamp.off { background: #2a2a2a; }
  .name { font-size: 1.25rem; }
  .state { color: #c8c2ae; letter-spacing: .08em; font-size: .85rem; margin-top: 2px; }
  .buttons { display: flex; gap: 10px; margin-top: 18px; }
  button {
    flex: 1; min-height: 58px; border: 0; border-radius: 14px;
    font-size: 1.15rem; font-weight: 700; letter-spacing: .04em;
  }
  button.on { background: #ffe14a; color: #2a2308; }
  button.off { background: #3d4338; color: #f3f0e4; }
  button:active { transform: translateY(1px); }
  button:disabled { opacity: .55; }
  label { display: block; color: #b7b29f; margin-bottom: 8px; }
  input {
    width: 100%; font-size: 1.35rem; letter-spacing: .08em; text-align: center;
    padding: 14px 10px; border-radius: 12px; border: 0; background: #11140f; color: #fff;
  }
  .go { width: 100%; margin-top: 14px; background: #ffe14a; color: #2a2308; }
  .err { color: #ffb4a8; min-height: 1.2em; margin-top: 10px; }
  .hidden { display: none; }
</style>
</head>
<body>
  <h1>X10 Timer</h1>
  <p class="sub" id="status">Checking the shack timer…</p>
  <section id="login" class="card hidden">
    <label for="code">Code for this phone</label>
    <input id="code" autocapitalize="none" autocorrect="off" spellcheck="false" autocomplete="one-time-code" inputmode="text">
    <button class="go" id="enter" type="button">Open</button>
    <p class="err" id="login-err"></p>
  </section>
  <section id="modules"></section>
<script>
const statusEl = document.getElementById("status");
const loginEl = document.getElementById("login");
const modulesEl = document.getElementById("modules");
let devices = [];
let painting = false;

function lampClass(power) {
  if (power === "on") return "lamp on";
  if (power === "off") return "lamp off";
  return "lamp";
}
function word(power) {
  if (power === "on") return "ON";
  if (power === "off") return "OFF";
  return "";
}
function paint() {
  modulesEl.innerHTML = "";
  devices.forEach((device) => {
    const card = document.createElement("article");
    card.className = "card";
    const row = document.createElement("div");
    row.className = "lamp-row";
    const lamp = document.createElement("div");
    lamp.className = lampClass(device.power);
    const text = document.createElement("div");
    const name = document.createElement("div");
    name.className = "name";
    name.textContent = device.name;
    const state = document.createElement("div");
    state.className = "state";
    state.textContent = device.pending ? "Sending" : word(device.power);
    text.append(name, state);
    row.append(lamp, text);
    const buttons = document.createElement("div");
    buttons.className = "buttons";
    [["ON", "on"], ["OFF", "off"]].forEach(([label, fn]) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = fn;
      button.textContent = label;
      button.addEventListener("click", () => send(device, fn, button));
      buttons.append(button);
    });
    card.append(row, buttons);
    modulesEl.append(card);
  });
}
async function refresh() {
  let response;
  try {
    response = await fetch("/api/status", {cache: "no-store"});
  } catch (err) {
    statusEl.textContent = "No connection";
    return;
  }
  if (response.status === 401) {
    loginEl.classList.remove("hidden");
    modulesEl.innerHTML = "";
    statusEl.textContent = "Enter the code to use this phone";
    return;
  }
  if (!response.ok) {
    statusEl.textContent = "The shack timer did not answer";
    return;
  }
  const data = await response.json();
  loginEl.classList.add("hidden");
  devices = data.devices || [];
  if (!painting) paint();
  if (!devices.length) statusEl.textContent = "No modules on the shack timer";
  else if (devices.some((device) => device.pending)) statusEl.textContent = "Sending to the shack timer";
  else statusEl.textContent = "Shack timer";
}
async function send(device, fn, button) {
  painting = true;
  device.power = fn;
  device.pending = fn;
  paint();
  statusEl.textContent = "Sending to the shack timer";
  button.disabled = true;
  try {
    const response = await fetch("/api/command", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({house: device.house, unit: device.unit, function: fn})
    });
    if (response.status === 401) {
      loginEl.classList.remove("hidden");
      statusEl.textContent = "Enter the code to use this phone";
    } else if (!response.ok) {
      statusEl.textContent = "Not sent";
    }
  } catch (err) {
    statusEl.textContent = "No connection";
  } finally {
    button.disabled = false;
    painting = false;
    refresh();
  }
}
document.getElementById("enter").addEventListener("click", async () => {
  const err = document.getElementById("login-err");
  err.textContent = "";
  const response = await fetch("/api/login", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({token: document.getElementById("code").value})
  });
  if (!response.ok) {
    err.textContent = "That code was not accepted";
    return;
  }
  refresh();
});
document.getElementById("code").addEventListener("keydown", (event) => {
  if (event.key === "Enter") document.getElementById("enter").click();
});
refresh();
setInterval(refresh, 2000);
</script>
</body>
</html>
"""


class PhoneHub:
    def __init__(self, folder: str, host: str = "127.0.0.1", port: int = 8765):
        self.folder = folder
        self.token = load_token(folder)
        self.public_url = ""
        self._fails: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()
        handler = self._handler_type()
        self.httpd = ThreadingHTTPServer((host, port), handler)
        self.port = int(self.httpd.server_address[1])
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="x10-phone", daemon=True)
        self.thread.start()
        self.tunnel = None

    def shutdown(self) -> None:
        tunnel = self.tunnel
        self.tunnel = None
        if tunnel is not None:
            tunnel.terminate()
        self.httpd.shutdown()
        self.httpd.server_close()

    def _client_key(self, handler: BaseHTTPRequestHandler) -> str:
        forwarded = handler.headers.get("CF-Connecting-IP") or ""
        return forwarded.strip() or (handler.client_address[0] if handler.client_address else "")

    def _locked(self, key: str) -> bool:
        with self._lock:
            count, until = self._fails.get(key, (0, 0.0))
            return count >= _FAILS and time.monotonic() < until

    def _note_failure(self, key: str) -> None:
        with self._lock:
            count, until = self._fails.get(key, (0, 0.0))
            if time.monotonic() > until:
                count = 0
            count += 1
            until = time.monotonic() + _LOCK_SECONDS if count >= _FAILS else 0.0
            self._fails[key] = (count, until)

    def _clear_failures(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)

    def _authorized(self, handler: BaseHTTPRequestHandler) -> bool:
        cookie = handler.headers.get("Cookie") or ""
        sent = ""
        for part in cookie.split(";"):
            name, _, value = part.strip().partition("=")
            if name == "x10phone":
                sent = value.strip()
                break
        if len(sent) != len(self.token):
            return False
        return secrets.compare_digest(sent.lower(), self.token)

    def _handler_type(self):
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args) -> None:
                return

            def _send(self, code: int, body: bytes, content_type: str, extra: list[tuple[str, str]] | None = None) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                for name, value in extra or []:
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def _json(self, code: int, payload: dict, extra: list[tuple[str, str]] | None = None) -> None:
                self._send(code, json.dumps(payload).encode("utf-8"), "application/json", extra)

            def _read_json(self) -> dict:
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > _MAX_BODY:
                    return {}
                raw = self.rfile.read(length)
                try:
                    data = json.loads(raw.decode("utf-8"))
                except (UnicodeError, json.JSONDecodeError):
                    return {}
                return data if isinstance(data, dict) else {}

            def _cookie(self, secure: bool) -> str:
                flags = "HttpOnly; Path=/; Max-Age=7776000; SameSite=Lax"
                if secure:
                    flags += "; Secure"
                return f"x10phone={hub.token}; {flags}"

            def _secure(self) -> bool:
                proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
                return proto == "https"

            def do_GET(self) -> None:
                path = self.path.split("?", 1)[0]
                if path == "/":
                    self._send(200, _PAGE.encode("utf-8"), "text/html; charset=utf-8")
                    return
                if path == "/manifest.webmanifest":
                    manifest = {
                        "name": "X10 Timer",
                        "short_name": "X10 Timer",
                        "start_url": "/",
                        "display": "standalone",
                        "background_color": "#1c2118",
                        "theme_color": "#1c2118",
                        "icons": [{"src": "/icon.png", "sizes": "180x180", "type": "image/png"}],
                    }
                    self._send(200, json.dumps(manifest).encode("utf-8"), "application/manifest+json")
                    return
                if path == "/icon.png":
                    self._send(200, _ICON, "image/png")
                    return
                if path == "/api/status":
                    if not hub._authorized(self):
                        self._json(401, {"ok": False})
                        return
                    self._json(200, {"ok": True, "devices": hub.status_devices()})
                    return
                self._send(404, b"", "text/plain")

            def do_POST(self) -> None:
                path = self.path.split("?", 1)[0]
                key = hub._client_key(self)
                if path == "/api/login":
                    if hub._locked(key):
                        self._json(429, {"ok": False})
                        return
                    data = self._read_json()
                    given = str(data.get("token") or "").strip().lower().replace(" ", "")
                    if len(given) != len(hub.token) or not secrets.compare_digest(given, hub.token):
                        hub._note_failure(key)
                        self._json(401, {"ok": False})
                        return
                    hub._clear_failures(key)
                    self._json(200, {"ok": True}, [("Set-Cookie", self._cookie(self._secure()))])
                    return
                if not hub._authorized(self):
                    self._json(401, {"ok": False})
                    return
                if path == "/api/command":
                    data = self._read_json()
                    try:
                        hub.command(str(data.get("house") or ""), data.get("unit"), str(data.get("function") or ""))
                    except ValueError as exc:
                        self._json(400, {"ok": False, "error": str(exc)})
                        return
                    except OSError as exc:
                        self._json(503, {"ok": False, "error": str(exc)})
                        return
                    self._json(200, {"ok": True, "devices": hub.status_devices()})
                    return
                self._send(404, b"", "text/plain")

        return Handler

    def _store(self) -> Store:
        store = Store(os.path.join(self.folder, "schedule.json"))
        store.load(fresh=True)
        return store

    def status_devices(self) -> list[dict]:
        store = self._store()
        pending = {}
        for item in store.remote_pending():
            pending[(item["house"], int(item["unit"]))] = item["function"]
        rows = []
        for device in store.devices():
            key = (device["house"], int(device["unit"]))
            rows.append({
                "name": device["name"],
                "house": device["house"],
                "unit": int(device["unit"]),
                "power": device.get("power") if device.get("power") in ("on", "off") else "",
                "pending": pending.get(key, ""),
            })
        return rows

    def command(self, house: str, unit, function: str) -> None:
        house = house.strip().upper()
        function = function.strip().lower()
        if function not in ("on", "off"):
            raise ValueError("Choose on or off")
        try:
            number = int(unit)
        except (TypeError, ValueError):
            raise ValueError("That module is not on the timer")
        store = self._store()
        match = next(
            (device for device in store.devices() if device["house"] == house and int(device["unit"]) == number),
            None,
        )
        if match is None:
            raise ValueError("That module is not on the timer")
        store.enqueue_remote(house, number, function, match["name"])


def start_phone_server(folder: str, tunnel: bool = False, host: str = "127.0.0.1", port: int = 8765, on_log=None) -> PhoneHub:
    hub = PhoneHub(folder, host=host, port=port)
    if on_log is not None:
        on_log(f"Phone app is ready on this PC at port {hub.port}")
    if tunnel:
        _start_tunnel(hub, on_log)
    return hub


def _start_tunnel(hub: PhoneHub, on_log) -> None:
    exe = cloudflared_path()
    if exe is None:
        if on_log is not None:
            on_log("Phone app has no internet link on this PC. cloudflared.exe is not installed.")
        return
    import subprocess
    process = subprocess.Popen(
        [exe, "tunnel", "--url", f"http://127.0.0.1:{hub.port}", "--protocol", "http2", "--no-autoupdate"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    hub.tunnel = process

    def watch() -> None:
        if process.stdout is None:
            return
        for line in process.stdout:
            lowered = line.lower()
            if "err" in lowered or "fail" in lowered:
                print("tunnel " + line.strip(), flush=True)
            match = _LINK_RE.search(line)
            if not match or hub.public_url:
                continue
            hub.public_url = match.group(0)
            print("public " + hub.public_url, flush=True)
            path = os.path.join(hub.folder, "phone-link.txt")
            try:
                temporary = path + ".tmp"
                with open(temporary, "w", encoding="utf-8") as handle:
                    handle.write(hub.public_url + "\n")
                os.replace(temporary, path)
            except OSError:
                pass
            if on_log is not None:
                on_log("Phone app internet address: " + hub.public_url)

    threading.Thread(target=watch, name="x10-phone-link", daemon=True).start()


def main() -> None:
    import sys

    if len(sys.argv) > 1:
        folder = sys.argv[1]
    else:
        from x10timer.remoteboard import remote_folder
        folder = remote_folder()
    hub = start_phone_server(folder, tunnel=True)
    print(f"local http://127.0.0.1:{hub.port}", flush=True)
    print("token file " + os.path.join(folder, "phone-token.txt"), flush=True)
    try:
        while hub.thread.is_alive():
            hub.thread.join(3600)
    except KeyboardInterrupt:
        hub.shutdown()


if __name__ == "__main__":
    main()
