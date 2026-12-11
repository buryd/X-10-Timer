"""Small status board for this PC. The stick stays on the shack PC.

The lamp is the one the shack timer last sent. On and Off are written
next to that timer's schedule, and the shack timer sends them.
"""

from __future__ import annotations

import os
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

from x10timer.store import Store

DEFAULT_FOLDER = r"\\192.168.0.18\Users\buryd\AppData\Roaming\X10ShackTimer"


def remote_folder() -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pointer = os.path.join(root, "remote.path")
    try:
        with open(pointer, "r", encoding="utf-8") as handle:
            line = handle.readline().strip()
    except OSError:
        line = ""
    return line or DEFAULT_FOLDER


class Board:
    def __init__(self, folder: str | None = None):
        self.folder = folder or remote_folder()
        self.store = Store(os.path.join(self.folder, "schedule.json"))
        self.ui_queue: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._rows: list[tuple[str, str | None]] = []
        self._signature = None
        self._geom = ""
        self._sending: set[tuple] = set()
        self._shown: dict[tuple, tuple[str, float]] = {}
        self._last = None
        self._after_id = None

        self.root = tk.Tk()
        self.root.title("X10 Timer")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.shutdown)

        self.outer = ttk.Frame(self.root, padding=(12, 8, 16, 10))
        self.outer.pack(fill="both", expand=True)
        ttk.Label(self.outer, text="X10 Timer", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        self.rows = ttk.Frame(self.outer)
        self.rows.pack(anchor="w", pady=(8, 4))
        self.status_var = tk.StringVar(value="Looking for the shack timer…")
        self.status_label = ttk.Label(self.outer, textvariable=self.status_var)
        self.status_label.pack(anchor="w")

        self._thread = threading.Thread(target=self._poll, name="x10-status-board", daemon=True)
        self._thread.start()
        self._after_id = self.root.after(200, self._drain)

    def shutdown(self) -> None:
        self._stop.set()
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def _poll(self) -> None:
        while not self._stop.is_set():
            devices = None
            pending: list[dict] = []
            error = ""
            try:
                if not os.path.isdir(self.folder):
                    error = "Can't reach the shack timer"
                else:
                    self.store.load(fresh=True)
                    devices = self.store.devices()
                    pending = self.store.remote_pending()
            except OSError as exc:
                error = f"Can't reach the shack timer: {exc}"
            except Exception as exc:
                error = str(exc)
            self.ui_queue.put(("state", devices, pending, error))
            self._stop.wait(1.0)

    def _drain(self) -> None:
        if self._stop.is_set():
            return
        while True:
            try:
                item = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            if item[0] == "state":
                _, devices, pending, error = item
                self.apply_snapshot(devices, pending, error)
            elif item[0] == "optimistic":
                _, house, unit, function = item
                self._shown[(house, unit)] = ("on" if function == "on" else "off", time.monotonic())
                if self._last is not None and self._last[0] is not None:
                    self.apply_snapshot(*self._last)
            elif item[0] == "error":
                self.status_var.set(item[1])
        if not self._stop.is_set():
            self._after_id = self.root.after(200, self._drain)

    def apply_snapshot(self, devices, pending, error: str) -> None:
        self._last = (devices, pending, error)
        if devices is None:
            self._signature = None
            self._rows = []
            for child in self.rows.winfo_children():
                child.destroy()
            self.status_var.set(error or "Can't reach the shack timer")
            self._place()
            return
        devices = [dict(device) for device in devices]
        now = time.monotonic()
        pending_ids = {(item.get("house"), int(item.get("unit")), item.get("function")) for item in pending if item.get("unit") is not None}
        for device in devices:
            key = (device["house"], int(device["unit"]))
            shown = self._shown.get(key)
            if shown is None:
                continue
            power, shown_at = shown
            waiting = (key[0], key[1], "on" if power == "on" else "off") in pending_ids
            if device.get("power") == power or (not waiting and now - shown_at > 8):
                self._shown.pop(key, None)
            else:
                device["power"] = power
        still = set()
        by_code = {(device["house"], int(device["unit"])): device.get("power") for device in devices}
        for house, unit, function in self._sending:
            wanted = "on" if function == "on" else "off"
            if (house, unit, function) in pending_ids or by_code.get((house, unit)) != wanted:
                still.add((house, unit, function))
        self._sending = still
        signature = tuple(
            (device["id"], device["name"], device["house"], int(device["unit"]), device.get("power"))
            for device in devices
        )
        if signature != self._signature:
            self._signature = signature
            self._draw(devices)
        if error:
            self.status_var.set(error)
        elif not devices:
            self.status_var.set("No modules on the shack timer")
        elif self._sending or pending:
            self.status_var.set("Sending to the shack timer")
        else:
            self.status_var.set("Shack timer")
        self._place()

    def _draw(self, devices: list[dict]) -> None:
        for child in self.rows.winfo_children():
            child.destroy()
        self._rows = []
        bg = ttk.Style().lookup("TFrame", "background") or self.root.cget("bg")
        for device in devices:
            power = device.get("power")
            if power == "on":
                fill, word, word_color = "#ffe14a", "ON", "#8a6400"
            elif power == "off":
                fill, word, word_color = "#4e4e4e", "OFF", "#555555"
            else:
                fill, word, word_color = "#c8c8c8", "", "#666666"
            self._rows.append((device["name"], power if power in ("on", "off") else None))
            holder = tk.Frame(self.rows, bg=bg)
            holder.pack(anchor="w", pady=2)
            lamp = tk.Canvas(holder, width=28, height=28, highlightthickness=0, bg=bg)
            lamp.pack(side="left")
            if power == "on":
                lamp.create_oval(1, 1, 27, 27, fill="#fff3a8", outline="#fff3a8")
            lamp.create_oval(5, 5, 23, 23, fill=fill, outline="#222222")
            tk.Label(holder, text=device["name"], bg=bg, font=("Segoe UI", 10)).pack(side="left", padx=(6, 8))
            if word:
                tk.Label(holder, text=word, bg=bg, fg=word_color, font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 8))
            ttk.Button(holder, text="ON", width=6, command=lambda d=device: self._press(d, "on")).pack(side="left")
            ttk.Button(holder, text="OFF", width=6, command=lambda d=device: self._press(d, "off")).pack(side="left", padx=(6, 4))

    def _press(self, device: dict, function: str) -> None:
        house = device["house"]
        unit = int(device["unit"])
        self._sending.add((house, unit, function))
        self.status_var.set("Sending to the shack timer")

        def work() -> None:
            try:
                self.store.enqueue_remote(house, unit, function, device.get("name") or "")
            except Exception as exc:
                self._sending.discard((house, unit, function))
                self.ui_queue.put(("error", f"Not sent: {exc}"))
                return
            self.ui_queue.put(("optimistic", house, unit, function))

        threading.Thread(target=work, name="x10-status-send", daemon=True).start()

    def _place(self) -> None:
        """Size the window to the buttons, and keep its right edge on the screen.

        The first look only has the title. Locking that width clips Off once
        the module row appears, because Off is the last thing on the right.
        """
        self.root.update_idletasks()
        content = max(
            self.rows.winfo_reqwidth(),
            self.status_label.winfo_reqwidth(),
            self.outer.winfo_reqwidth(),
        )
        width = max(360, content + 8)
        height = max(self.outer.winfo_reqheight() + 8, self.root.winfo_reqheight())
        screen_w = self.root.winfo_screenwidth()
        x = max(0, screen_w - width - 24)
        spec = f"{width}x{height}+{x}+48"
        if spec != self._geom:
            self._geom = spec
            self.root.geometry(spec)


def _dpi() -> None:
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def main() -> None:
    _dpi()
    board = Board()
    board.root.mainloop()


if __name__ == "__main__":
    main()
