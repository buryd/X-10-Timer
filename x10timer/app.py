"""Window for programming the shack timer. Fits a small Windows screen."""

from __future__ import annotations

import os
import queue
import re
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from x10timer.codes import FUNCTION_LABELS, HOUSES
from x10timer.engine import Engine, list_com_ports
from x10timer.schedule import (
    ALL_DAYS,
    DAY_LABELS,
    WEEKDAYS,
    WEEKENDS,
    describe_days,
    describe_mode,
    describe_when,
    format_upcoming,
    upcoming,
)
from x10timer.store import Store
from x10timer.winutil import already_running, set_keep_awake, set_run_at_logon

DIM_STEPS = 3

# Log lines written when a command actually went out.
_UNIT_SENT = re.compile(r"Sent (ON|OFF) .+ \(([A-P])(\d+)\)")
_HOUSE_SENT = re.compile(r"Manual (ALL LIGHTS ON|ALL LIGHTS OFF|ALL UNITS OFF) ([A-P])\b")
_POWER_WORD = {
    "ON": "on",
    "OFF": "off",
    "ALL LIGHTS ON": "all_lights_on",
    "ALL LIGHTS OFF": "all_lights_off",
    "ALL UNITS OFF": "all_units_off",
}

HELP = """\
The MT14A is a clock and a powerline transmitter in one box. This PC replaces
the clock and the button programming. It still needs an interface to put the
X10 signal on the house wiring:

  CM12U          USB. Shows up as a COM port. Easiest on a mini PC.
  CM11A          Same protocol, on a serial plug. Use an FTDI USB-serial
                 adapter if this PC has no COM port. Avoid no-name Prolific clones.
  CM17A          Firecracker radio dongle. Needs a TM751 or RR501 transceiver
                 plugged into the house somewhere. 310 MHz is a poor neighbor
                 for a ham transmitter. Prefer the CM11A or CM12U.
  CM19A          USB radio stick. No COM port. Same TM751 or RR501 requirement.
                 Windows must have the WinUSB driver for USB VID 0BC7 PID 0002.

Pick the interface. A CM11A or CM17A also needs the COM port. Then Apply and
connect. On the Control
tab, turn a known module on before you trust a schedule.

Windows time is the timer. If the PC clock is wrong, the modules switch at the
wrong time. This program asks Windows not to sleep while it is open. The
screen can still turn off. Closing the window stops the schedule.

A linear amplifier on the same wiring can drown the 120 kHz X10 signal. If a
module misses commands, plug the interface on a different outlet from the rig
and put an X10 filter toward the transmitter. Modules on the other leg of the
panel need a phase coupler. Extra sends repeats each command; 1 is a good start
on a noisy shack circuit.

An On and an Off are two events, the same as the mini timer. Daily runs on the
checked days. Once deletes itself after a successful send. Security uses a
different minute each day, inside the window you set, and keeps that minute
if this program is restarted the same day.
"""


def _dpi() -> None:
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


class App:
    def __init__(self, store_path: str | None = None):
        self.store = Store(store_path)
        self.ui_queue: queue.Queue = queue.Queue()
        self.log_path = os.path.splitext(self.store.path)[0] + ".log"
        self._ports: list[tuple[str, str]] = []
        self._devices: list[dict] = []
        self._lamp_rows: list[tuple[str, str | None]] = []
        self._closed = False
        self._recall_power()

        self.root = tk.Tk()
        self.root.title("X10 Shack Timer")
        self.root.minsize(900, 560)
        self._place_window()
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")

        self.clock_var = tk.StringVar()
        self.link_var = tk.StringVar(value="Starting")
        self.next_var = tk.StringVar(value="Next: nothing scheduled")
        self._build()
        self._load_previous_log()
        self._apply_startup_settings()

        self.engine = Engine(
            self.store,
            on_log=lambda line: self.ui_queue.put(("log", line)),
            on_status=lambda text: self.ui_queue.put(("status", text)),
            on_change=lambda: self.ui_queue.put(("refresh", None)),
        )
        self.engine.start()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(200, self._poll_ui)
        self.root.after(500, self._tick)
        self._log("X10 Shack Timer started. Schedule file: " + self.store.path)

    def _place_window(self) -> None:
        self.root.update_idletasks()
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(1040, max(900, screen_w - 80))
        height = min(700, max(560, screen_h - 120))
        self.root.geometry(f"{width}x{height}+16+16")

    def _build(self) -> None:
        status = ttk.Frame(self.root, padding=(8, 4))
        status.pack(side="bottom", fill="x")
        ttk.Label(status, textvariable=self.clock_var, width=20).pack(side="left")
        ttk.Label(status, textvariable=self.link_var, width=28).pack(side="left")
        ttk.Label(status, textvariable=self.next_var).pack(side="left", fill="x", expand=True)

        header = ttk.Frame(self.root, padding=(8, 6, 8, 0))
        header.pack(side="top", fill="x")
        ttk.Label(header, text="X10 Shack Timer", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(
            header,
            text="Replacement for the MT14A. The schedule lives on this PC and goes out over a CM11A, CM12U, or CM19A.",
        ).pack(anchor="w")
        self.lamp_bar = ttk.Frame(header)
        self.lamp_bar.pack(anchor="w", pady=(8, 2))
        self._lamp_rows = []

        book = ttk.Notebook(self.root)
        book.pack(side="top", fill="both", expand=True, padx=8, pady=8)
        schedule = ttk.Frame(book, padding=8)
        control = ttk.Frame(book, padding=8)
        log = ttk.Frame(book, padding=8)
        setup = ttk.Frame(book, padding=8)
        book.add(schedule, text="Schedule")
        book.add(control, text="Control")
        book.add(log, text="Log")
        book.add(setup, text="Setup")
        self._build_schedule(schedule)
        self._build_control(control)
        self._build_log(log)
        self._build_setup(setup)
        self.refresh()

    def _build_schedule(self, frame: ttk.Frame) -> None:
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(3, weight=1)
        ttk.Label(frame, text="Modules").grid(row=0, column=0, sticky="w")
        ttk.Label(frame, text="Events").grid(row=0, column=1, sticky="w")

        device_buttons = ttk.Frame(frame)
        device_buttons.grid(row=1, column=0, sticky="w", pady=(2, 6))
        ttk.Button(device_buttons, text="Add", command=self.add_device).pack(side="left")
        ttk.Button(device_buttons, text="Edit", command=self.edit_device).pack(side="left", padx=4)
        ttk.Button(device_buttons, text="Remove", command=self.remove_device).pack(side="left")
        send_row = ttk.Frame(frame)
        send_row.grid(row=2, column=0, sticky="w", pady=(0, 6))
        ttk.Button(send_row, text="ON", width=8, command=lambda: self._send_module("on")).pack(side="left")
        ttk.Button(send_row, text="OFF", width=8, command=lambda: self._send_module("off")).pack(side="left", padx=4)

        event_buttons = ttk.Frame(frame)
        event_buttons.grid(row=1, column=1, sticky="w", pady=(2, 6))
        event_row = ttk.Frame(event_buttons)
        event_row.pack(anchor="w")
        ttk.Button(event_row, text="Add event", command=self.add_event).pack(side="left")
        ttk.Button(event_row, text="Edit", command=self.edit_event).pack(side="left", padx=4)
        ttk.Button(event_row, text="Remove", command=self.remove_event).pack(side="left")
        event_row2 = ttk.Frame(event_buttons)
        event_row2.pack(anchor="w", pady=(4, 0))
        ttk.Button(event_row2, text="Enable / disable", command=self.toggle_event).pack(side="left")
        ttk.Button(event_row2, text="Send this now", command=self.send_event_now).pack(side="left", padx=4)

        self.device_list = tk.Listbox(frame, width=28, height=8, exportselection=False, activestyle="dotbox")
        self.device_list.grid(row=3, column=0, sticky="nsew", padx=(0, 8))
        self.device_list.bind("<Double-1>", lambda _e: self.edit_device())

        tree_frame = ttk.Frame(frame)
        tree_frame.grid(row=3, column=1, sticky="nsew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)
        columns = ("enabled", "device", "code", "action", "when", "days", "mode")
        self.tree = ttk.Treeview(tree_frame, columns=columns, show="headings", selectmode="browse")
        headings = {
            "enabled": ("On", 50),
            "device": ("Module", 140),
            "code": ("Code", 50),
            "action": ("Action", 60),
            "when": ("When", 130),
            "days": ("Days", 110),
            "mode": ("Mode", 110),
        }
        for name, (title, width) in headings.items():
            self.tree.heading(name, text=title)
            self.tree.column(name, width=width, stretch=(name in ("device", "when", "days")))
        scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<Double-1>", lambda _e: self.edit_event())
        self.tree.bind("<Delete>", lambda _e: self.remove_event())

        ttk.Label(
            frame,
            text="On and Off are two events. Daily repeats on the checked days. Once clears itself after it sends. Security moves the minute each day.",
            wraplength=520,
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 0))

    def _build_control(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Module").pack(anchor="w")
        self.control_var = tk.StringVar()
        self.control_box = ttk.Combobox(frame, textvariable=self.control_var, state="readonly", width=42)
        self.control_box.pack(anchor="w", pady=(2, 8))
        row = ttk.Frame(frame)
        row.pack(anchor="w")
        ttk.Button(row, text="ON", width=10, command=lambda: self._manual("on")).pack(side="left")
        ttk.Button(row, text="OFF", width=10, command=lambda: self._manual("off")).pack(side="left", padx=6)
        ttk.Button(row, text="Dim", width=10, command=lambda: self._manual("dim", DIM_STEPS)).pack(side="left")
        ttk.Button(row, text="Bright", width=10, command=lambda: self._manual("bright", DIM_STEPS)).pack(side="left", padx=6)
        ttk.Label(frame, text="Each Dim or Bright is a small step, about 15% on a lamp module.").pack(anchor="w", pady=(6, 12))

        house_row = ttk.Frame(frame)
        house_row.pack(anchor="w")
        ttk.Label(house_row, text="House code for All commands").pack(side="left")
        self.all_house = tk.StringVar(value=self.store.settings().get("house_for_all") or "A")
        ttk.Combobox(house_row, textvariable=self.all_house, values=HOUSES, state="readonly", width=4).pack(side="left", padx=6)
        all_row = ttk.Frame(frame)
        all_row.pack(anchor="w", pady=(8, 0))
        ttk.Button(all_row, text="All lights on", command=lambda: self._house_command("all_lights_on")).pack(side="left")
        ttk.Button(all_row, text="All lights off", command=lambda: self._house_command("all_lights_off")).pack(side="left", padx=6)
        ttk.Button(all_row, text="All units off", command=lambda: self._house_command("all_units_off")).pack(side="left")

    def _build_log(self, frame: ttk.Frame) -> None:
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.log_text = tk.Text(frame, height=12, wrap="word", state="disabled")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        ttk.Button(frame, text="Clear window", command=self._clear_log_view).grid(row=1, column=0, sticky="w", pady=(6, 0))

    def _build_setup(self, frame: ttk.Frame) -> None:
        settings = self.store.settings()
        self.interface_var = tk.StringVar(value=settings.get("interface") or "demo")
        ttk.Label(frame, text="Interface").pack(anchor="w")
        choices = (
            ("demo", "Not connected — build the schedule, transmit nothing"),
            ("cm11a", "CM11A or CM12U — power line, this replaces the MT14A"),
            ("cm17a", "CM17A Firecracker — radio, needs a transceiver module"),
            ("cm19a", "CM19A — USB radio stick on this PC, needs a transceiver module"),
        )
        for value, text in choices:
            ttk.Radiobutton(frame, text=text, value=value, variable=self.interface_var).pack(anchor="w")

        port_row = ttk.Frame(frame)
        port_row.pack(anchor="w", pady=(8, 0))
        ttk.Label(port_row, text="COM port").pack(side="left")
        self.port_var = tk.StringVar(value=settings.get("port") or "")
        self.port_box = ttk.Combobox(port_row, textvariable=self.port_var, width=42)
        self.port_box.pack(side="left", padx=6)
        ttk.Button(port_row, text="Refresh", command=self.refresh_ports).pack(side="left")
        ttk.Button(port_row, text="Apply and connect", command=self.apply_connection).pack(side="left", padx=6)

        opts = ttk.Frame(frame)
        opts.pack(anchor="w", pady=(8, 0))
        ttk.Label(opts, text="Extra sends").pack(side="left")
        self.repeats_var = tk.StringVar(value=str(settings.get("repeats", 1)))
        ttk.Spinbox(opts, from_=0, to=3, textvariable=self.repeats_var, width=4).pack(side="left", padx=(4, 12))
        ttk.Label(opts, text="Late window (seconds)").pack(side="left")
        self.grace_var = tk.StringVar(value=str(settings.get("grace_seconds", 180)))
        ttk.Spinbox(opts, from_=15, to=600, textvariable=self.grace_var, width=5).pack(side="left", padx=4)

        self.keep_var = tk.BooleanVar(value=bool(settings.get("keep_awake", True)))
        ttk.Checkbutton(
            frame,
            text="Keep this PC awake while the timer is open (the screen may still turn off)",
            variable=self.keep_var,
            command=self._on_keep_awake,
        ).pack(anchor="w", pady=(8, 0))
        self.logon_var = tk.BooleanVar(value=bool(settings.get("run_at_logon", False)))
        ttk.Checkbutton(
            frame,
            text="Start the timer when Windows logs on",
            variable=self.logon_var,
            command=self._on_logon,
        ).pack(anchor="w")

        loc = ttk.Frame(frame)
        loc.pack(anchor="w", pady=(8, 0))
        ttk.Label(loc, text="Latitude").pack(side="left")
        self.lat_var = tk.StringVar(value=str(settings.get("latitude") or ""))
        ttk.Entry(loc, textvariable=self.lat_var, width=10).pack(side="left", padx=(4, 12))
        ttk.Label(loc, text="Longitude").pack(side="left")
        self.lon_var = tk.StringVar(value=str(settings.get("longitude") or ""))
        ttk.Entry(loc, textvariable=self.lon_var, width=10).pack(side="left", padx=4)
        ttk.Label(frame, text="Decimal degrees for sunrise and sunset. North and east are positive. A US shack longitude is negative.").pack(anchor="w")

        self.path_var = tk.StringVar(value="Schedule file: " + self.store.path)
        ttk.Label(frame, textvariable=self.path_var).pack(anchor="w", pady=(6, 4))

        help_frame = ttk.Frame(frame)
        help_frame.pack(fill="both", expand=True)
        help_frame.rowconfigure(0, weight=1)
        help_frame.columnconfigure(0, weight=1)
        self.help_text = tk.Text(help_frame, height=8, wrap="word")
        help_scroll = ttk.Scrollbar(help_frame, orient="vertical", command=self.help_text.yview)
        self.help_text.configure(yscrollcommand=help_scroll.set)
        self.help_text.insert("1.0", HELP)
        self.help_text.configure(state="disabled")
        self.help_text.grid(row=0, column=0, sticky="nsew")
        help_scroll.grid(row=0, column=1, sticky="ns")
        self.refresh_ports()

    def refresh_ports(self) -> None:
        self._ports = list_com_ports()
        labels = [label for _device, label in self._ports]
        current = self.port_var.get().strip()
        if current and current not in labels and not any(current == device for device, _label in self._ports):
            labels.insert(0, current)
        self.port_box.configure(values=labels)

    def selected_port(self) -> str:
        text = self.port_var.get().strip()
        for device, label in self._ports:
            if text == label or text == device:
                return device
        return text.split()[0] if text else ""

    def refresh(self) -> None:
        devices = sorted(self.store.devices(), key=lambda item: (item["house"], int(item["unit"]), item["name"].lower()))
        self._devices = devices
        selected = self.device_list.curselection()
        self.device_list.delete(0, "end")
        for device in devices:
            self.device_list.insert("end", f"{device['house']}{device['unit']}   {device['name']}")
        if selected and selected[0] < len(devices):
            self.device_list.selection_set(selected[0])
        elif devices:
            self.device_list.selection_set(0)

        labels = [f"{device['name']}   ({device['house']}{device['unit']})" for device in devices]
        previous = self.control_var.get()
        self.control_box.configure(values=labels)
        if previous in labels:
            self.control_var.set(previous)
        elif labels:
            self.control_var.set(labels[0])
        else:
            self.control_var.set("")

        chosen = self.tree.selection()
        for row in self.tree.get_children():
            self.tree.delete(row)
        by_id = {device["id"]: device for device in devices}
        events = sorted(self.store.events(), key=_event_sort)
        for event in events:
            device = by_id.get(event.get("device_id"))
            if device is None:
                name, code = "(missing module)", ""
            else:
                name = device["name"]
                code = f"{device['house']}{device['unit']}"
            self.tree.insert(
                "",
                "end",
                iid=event["id"],
                values=(
                    "Yes" if event.get("enabled", True) else "No",
                    name,
                    code,
                    FUNCTION_LABELS.get(event.get("action"), event.get("action")),
                    describe_when(event),
                    describe_days(list(event.get("days") or [])),
                    describe_mode(event),
                ),
            )
        if chosen and self.tree.exists(chosen[0]):
            self.tree.selection_set(chosen[0])
        self._draw_lamps()

    def _panel_bg(self) -> str:
        bg = ttk.Style().lookup("TFrame", "background")
        return bg or self.root.cget("bg")

    def _draw_lamps(self) -> None:
        """One lamp per module. Bright means the last command this timer sent was On."""
        for child in self.lamp_bar.winfo_children():
            child.destroy()
        self._lamp_rows = []
        bg = self._panel_bg()
        if not self._devices:
            ttk.Label(self.lamp_bar, text="Lights: add a module").pack(side="left")
            return
        ttk.Label(self.lamp_bar, text="Lights").pack(side="left", padx=(0, 8))
        for device in self._devices:
            power = device.get("power")
            if power == "on":
                fill, word, word_color = "#f0c000", "ON", "#8a6400"
            elif power == "off":
                fill, word, word_color = "#4e4e4e", "OFF", "#555555"
            else:
                fill, word, word_color = "#c8c8c8", "", "#666666"
            self._lamp_rows.append((device["name"], power if power in ("on", "off") else None))
            holder = tk.Frame(self.lamp_bar, bg=bg)
            holder.pack(side="left", padx=(0, 16))
            lamp = tk.Canvas(holder, width=22, height=22, highlightthickness=0, bg=bg)
            lamp.pack(side="left")
            lamp.create_oval(2, 2, 20, 20, fill=fill, outline="#222222")
            tk.Label(holder, text=device["name"], bg=bg, font=("Segoe UI", 10)).pack(side="left", padx=(6, 0))
            if word:
                tk.Label(holder, text=word, bg=bg, fg=word_color, font=("Segoe UI", 10, "bold")).pack(side="left", padx=(4, 0))

    def _recall_power(self) -> None:
        """The modules do not report back. The log is the last On or Off this PC sent."""
        if not os.path.exists(self.log_path):
            return
        try:
            with open(self.log_path, "r", encoding="utf-8", errors="replace") as handle:
                lines = handle.readlines()
        except OSError:
            return
        commands = []
        for line in lines:
            unit_match = _UNIT_SENT.search(line)
            if unit_match:
                word, house, unit = unit_match.groups()
                commands.append((house, int(unit), _POWER_WORD[word]))
                continue
            house_match = _HOUSE_SENT.search(line)
            if house_match:
                word, house = house_match.groups()
                commands.append((house, None, _POWER_WORD[word]))
        if commands:
            self.store.replay_commands(commands)

    def add_device(self) -> None:
        result = DeviceDialog(self.root, None).result
        if not result:
            return
        self._save_device(result)

    def edit_device(self) -> None:
        device = self._selected_device()
        if device is None:
            messagebox.showinfo("X10 Shack Timer", "Select a module first.")
            return
        result = DeviceDialog(self.root, device).result
        if not result:
            return
        self._save_device(result)

    def _save_device(self, result: dict) -> None:
        try:
            self.store.upsert_device(result)
        except ValueError as exc:
            messagebox.showerror("X10 Shack Timer", str(exc))
            return
        self.refresh()

    def remove_device(self) -> None:
        device = self._selected_device()
        if device is None:
            messagebox.showinfo("X10 Shack Timer", "Select a module first.")
            return
        count = sum(1 for event in self.store.events() if event.get("device_id") == device["id"])
        extra = f" Its {count} event(s) will be removed too." if count else ""
        if not messagebox.askokcancel("Remove module", f"Remove {device['name']} ({device['house']}{device['unit']})?{extra}"):
            return
        self.store.delete_device(device["id"])
        self.refresh()

    def _selected_device(self) -> dict | None:
        selected = self.device_list.curselection()
        if not selected:
            return None
        index = selected[0]
        if index >= len(self._devices):
            return None
        return self._devices[index]

    def add_event(self) -> None:
        if not self.store.devices():
            messagebox.showinfo("X10 Shack Timer", "Add a module first. That is the lamp or appliance the MT14A used to switch.")
            return
        result = EventDialog(self.root, self.store.devices(), None).result
        if not result:
            return
        self.store.upsert_event(result)
        self.refresh()

    def edit_event(self) -> None:
        event = self._selected_event()
        if event is None:
            messagebox.showinfo("X10 Shack Timer", "Select an event first.")
            return
        result = EventDialog(self.root, self.store.devices(), event).result
        if not result:
            return
        self.store.upsert_event(result)
        self.refresh()

    def remove_event(self) -> None:
        event = self._selected_event()
        if event is None:
            messagebox.showinfo("X10 Shack Timer", "Select an event first.")
            return
        if not messagebox.askokcancel("Remove event", "Remove this event?"):
            return
        self.store.delete_event(event["id"])
        self.refresh()

    def toggle_event(self) -> None:
        event = self._selected_event()
        if event is None:
            messagebox.showinfo("X10 Shack Timer", "Select an event first.")
            return
        self.store.set_event_enabled(event["id"], not event.get("enabled", True))
        self.refresh()

    def send_event_now(self) -> None:
        event = self._selected_event()
        if event is None:
            messagebox.showinfo("X10 Shack Timer", "Select an event first.")
            return
        device = next((item for item in self.store.devices() if item["id"] == event.get("device_id")), None)
        if device is None:
            messagebox.showerror("X10 Shack Timer", "That event's module is gone.")
            return
        self._send_device(device, event["action"], 0)

    def _send_module(self, function: str) -> None:
        device = self._selected_device()
        if device is None and self._devices:
            self.device_list.selection_set(0)
            device = self._devices[0]
        if device is None:
            messagebox.showinfo("X10 Shack Timer", "Add a module on the Schedule tab first.")
            return
        self._send_device(device, function, 0)

    def _send_device(self, device: dict, function: str, steps: int) -> None:
        label = FUNCTION_LABELS.get(function, function)
        code = f"{device['house']}{device['unit']}"
        self._log(f"Sending {label} to {device['name']} ({code})")
        self.engine.request_send(
            device["house"],
            int(device["unit"]),
            function,
            steps,
            f"Sent {label} {device['name']} ({code})",
        )

    def _selected_event(self) -> dict | None:
        selected = self.tree.selection()
        if not selected:
            return None
        for event in self.store.events():
            if event["id"] == selected[0]:
                return event
        return None

    def _control_device(self) -> dict | None:
        label = self.control_var.get()
        for device, text in zip(self._devices, self.control_box.cget("values")):
            if text == label:
                return device
        return None

    def _manual(self, function: str, steps: int = 0) -> None:
        device = self._control_device()
        if device is None:
            messagebox.showinfo("X10 Shack Timer", "Add a module on the Schedule tab first.")
            return
        self._send_device(device, function, steps)

    def _house_command(self, function: str) -> None:
        house = (self.all_house.get() or "A").strip().upper()
        if house not in HOUSES:
            messagebox.showerror("X10 Shack Timer", "Pick a house code A through P.")
            return
        if function == "all_units_off":
            if not messagebox.askokcancel(
                "All units off",
                f"Turn off every X10 module on house code {house}?",
            ):
                return
        self._save_form(silent=True)
        text = f"Manual {FUNCTION_LABELS[function]} {house}"
        self.engine.request_send(house, None, function, 0, text)

    def apply_connection(self) -> None:
        if not self._save_form(silent=False):
            return
        self.engine.poke()
        self._log("Connection settings applied.")

    def _on_keep_awake(self) -> None:
        set_keep_awake(bool(self.keep_var.get()))
        self._save_form(silent=True)

    def _on_logon(self) -> None:
        enabled = bool(self.logon_var.get())
        try:
            set_run_at_logon(enabled)
        except OSError as exc:
            messagebox.showerror("X10 Shack Timer", f"Could not update the Startup folder: {exc}")
            self.logon_var.set(not enabled)
            return
        self._save_form(silent=True)
        if enabled:
            self._log("The timer will start when Windows logs on.")
        else:
            self._log("The timer will not start automatically.")

    def _apply_startup_settings(self) -> None:
        settings = self.store.settings()
        set_keep_awake(bool(settings.get("keep_awake", True)))
        if settings.get("run_at_logon"):
            try:
                set_run_at_logon(True)
            except OSError as exc:
                self._log(f"Could not refresh the Startup shortcut: {exc}")

    def _form_settings(self) -> dict:
        try:
            repeats = int(float(str(self.repeats_var.get()).strip()))
            grace = int(float(str(self.grace_var.get()).strip()))
        except ValueError as exc:
            raise ValueError("Extra sends and the late window must be whole numbers.") from exc
        repeats = max(0, min(3, repeats))
        grace = max(15, min(600, grace))
        lat_text = self.lat_var.get().strip()
        lon_text = self.lon_var.get().strip()
        if lat_text or lon_text:
            try:
                lat = float(lat_text)
                lon = float(lon_text)
            except ValueError as exc:
                raise ValueError("Latitude and longitude must both be numbers, or both be blank.") from exc
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("Latitude must be -90 to 90 and longitude -180 to 180.")
            lat_text = str(lat)
            lon_text = str(lon)
        house = (self.all_house.get() or "A").strip().upper()
        if house not in HOUSES:
            house = "A"
        return {
            "interface": self.interface_var.get() or "demo",
            "port": self.selected_port(),
            "repeats": repeats,
            "keep_awake": bool(self.keep_var.get()),
            "run_at_logon": bool(self.logon_var.get()),
            "latitude": lat_text,
            "longitude": lon_text,
            "grace_seconds": grace,
            "house_for_all": house,
        }

    def _save_form(self, silent: bool) -> bool:
        try:
            settings = self._form_settings()
        except ValueError as exc:
            if not silent:
                messagebox.showerror("X10 Shack Timer", str(exc))
            return False
        self.store.update_settings(settings)
        return True

    def _tick(self) -> None:
        if self._closed:
            return
        now = datetime.now().astimezone()
        self.clock_var.set(now.strftime("%H:%M:%S"))
        item = upcoming(self.store.snapshot(), now)
        if item is None:
            self.next_var.set("Next: nothing scheduled")
        else:
            self.next_var.set(format_upcoming(now, item))
        if self.keep_var.get():
            set_keep_awake(True)
        self.root.after(1000, self._tick)

    def _poll_ui(self) -> None:
        if self._closed:
            return
        while True:
            try:
                kind, payload = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self._write_log(payload)
            elif kind == "status":
                self.link_var.set(payload)
            elif kind == "refresh":
                self.refresh()
        self.root.after(200, self._poll_ui)

    def _log(self, line: str) -> None:
        self._write_log(line)

    def _write_log(self, line: str) -> None:
        stamped = datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + line
        self.log_text.configure(state="normal")
        self.log_text.insert("end", stamped + "\n")
        self.log_text.see("end")
        # Keep the widget from growing without limit during a long shack session.
        end_line = int(self.log_text.index("end-1c").split(".")[0])
        if end_line > 400:
            self.log_text.delete("1.0", f"{end_line - 300}.0")
        self.log_text.configure(state="disabled")
        try:
            with open(self.log_path, "a", encoding="utf-8") as handle:
                handle.write(stamped + "\n")
        except OSError:
            pass

    def _load_previous_log(self) -> None:
        if not os.path.exists(self.log_path):
            return
        try:
            if os.path.getsize(self.log_path) > 300_000:
                with open(self.log_path, "rb") as handle:
                    handle.seek(-100_000, os.SEEK_END)
                    tail = handle.read().decode("utf-8", errors="replace")
                with open(self.log_path, "w", encoding="utf-8") as handle:
                    handle.write(tail[tail.find("\n") + 1:])
            with open(self.log_path, "r", encoding="utf-8", errors="replace") as handle:
                lines = handle.readlines()[-80:]
        except OSError:
            return
        self.log_text.configure(state="normal")
        self.log_text.insert("end", "".join(lines))
        if lines and not lines[-1].endswith("\n"):
            self.log_text.insert("end", "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log_view(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _on_close(self) -> None:
        if not messagebox.askokcancel(
            "Quit X10 Shack Timer",
            "Quit the timer? Modules will not switch on schedule until you start it again.",
        ):
            return
        self.shutdown()
        self.root.destroy()

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._save_form(silent=True)
        self.engine.stop()
        set_keep_awake(False)


class DeviceDialog(tk.Toplevel):
    def __init__(self, master, device: dict | None):
        super().__init__(master)
        self.result = None
        self.device = device
        self.title("Module" if device else "Add module")
        self.resizable(False, False)
        self.transient(master)
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Name (Bench lights, Rig fan, Porch)").grid(row=0, column=0, sticky="w")
        self.name_var = tk.StringVar(value="" if device is None else device["name"])
        ttk.Entry(frame, textvariable=self.name_var, width=32).grid(row=1, column=0, columnspan=2, sticky="we", pady=(0, 8))
        ttk.Label(frame, text="House").grid(row=2, column=0, sticky="w")
        ttk.Label(frame, text="Unit").grid(row=2, column=1, sticky="w")
        self.house_var = tk.StringVar(value="A" if device is None else device["house"])
        self.unit_var = tk.StringVar(value="1" if device is None else str(device["unit"]))
        ttk.Combobox(frame, textvariable=self.house_var, values=HOUSES, state="readonly", width=6).grid(row=3, column=0, sticky="w")
        ttk.Spinbox(frame, from_=1, to=16, textvariable=self.unit_var, width=6).grid(row=3, column=1, sticky="w")
        ttk.Label(
            frame,
            text="Set the module's dials to this house and unit. The MT14A only reached units 1-8; this timer reaches 1-16.",
            wraplength=360,
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 8))
        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=0, columnspan=2, sticky="e")
        ttk.Button(buttons, text="Cancel", command=self._cancel).pack(side="right")
        ttk.Button(buttons, text="Save", command=self._save).pack(side="right", padx=(0, 6))
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Return>", lambda _e: self._save())
        self.bind("<Escape>", lambda _e: self._cancel())
        self.update_idletasks()
        self.wait_visibility()
        self.grab_set()
        self.wait_window(self)

    def _save(self) -> None:
        name = self.name_var.get().strip()
        if not name:
            messagebox.showerror("Module", "Give the module a name.", parent=self)
            return
        try:
            unit = int(float(str(self.unit_var.get()).strip()))
        except ValueError:
            messagebox.showerror("Module", "Unit must be 1 through 16.", parent=self)
            return
        if not 1 <= unit <= 16:
            messagebox.showerror("Module", "Unit must be 1 through 16.", parent=self)
            return
        house = self.house_var.get().strip().upper()
        if house not in HOUSES:
            messagebox.showerror("Module", "House code must be A through P.", parent=self)
            return
        self.result = {"name": name[:40], "house": house, "unit": unit}
        if self.device is not None:
            self.result["id"] = self.device["id"]
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()


class EventDialog(tk.Toplevel):
    def __init__(self, master, devices: list[dict], event: dict | None):
        super().__init__(master)
        self.result = None
        self.event = event
        self.devices = sorted(devices, key=lambda item: (item["house"], int(item["unit"]), item["name"].lower()))
        self.title("Event" if event else "Add event")
        self.resizable(False, False)
        self.transient(master)
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Module").grid(row=0, column=0, sticky="w")
        self.device_var = tk.StringVar()
        labels = [f"{item['name']}   ({item['house']}{item['unit']})" for item in self.devices]
        self.device_box = ttk.Combobox(frame, textvariable=self.device_var, values=labels, state="readonly", width=36)
        self.device_box.grid(row=1, column=0, columnspan=4, sticky="we", pady=(0, 6))
        if event is not None:
            for item, label in zip(self.devices, labels):
                if item["id"] == event.get("device_id"):
                    self.device_var.set(label)
                    break
        elif labels:
            self.device_var.set(labels[0])

        ttk.Label(frame, text="Action").grid(row=2, column=0, sticky="w")
        self.action_var = tk.StringVar(value="on" if event is None else event.get("action", "on"))
        action_row = ttk.Frame(frame)
        action_row.grid(row=3, column=0, columnspan=4, sticky="w", pady=(0, 6))
        ttk.Radiobutton(action_row, text="On", value="on", variable=self.action_var).pack(side="left")
        ttk.Radiobutton(action_row, text="Off", value="off", variable=self.action_var).pack(side="left", padx=8)

        self.when_var = tk.StringVar(value="clock" if event is None else event.get("when", "clock"))
        when_row = ttk.Frame(frame)
        when_row.grid(row=4, column=0, columnspan=4, sticky="w")
        ttk.Radiobutton(when_row, text="Clock", value="clock", variable=self.when_var, command=self._sync).pack(side="left")
        ttk.Radiobutton(when_row, text="Sunrise", value="sunrise", variable=self.when_var, command=self._sync).pack(side="left", padx=8)
        ttk.Radiobutton(when_row, text="Sunset", value="sunset", variable=self.when_var, command=self._sync).pack(side="left")

        time_row = ttk.Frame(frame)
        time_row.grid(row=5, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Label(time_row, text="Time").pack(side="left")
        hour, minute = _split_time(None if event is None else event.get("time"))
        self.hour_var = tk.StringVar(value=str(hour))
        self.minute_var = tk.StringVar(value=str(minute))
        self.hour_box = ttk.Spinbox(time_row, from_=0, to=23, textvariable=self.hour_var, width=4)
        self.hour_box.pack(side="left", padx=(6, 2))
        ttk.Label(time_row, text=":").pack(side="left")
        self.minute_box = ttk.Spinbox(time_row, from_=0, to=59, textvariable=self.minute_var, width=4)
        self.minute_box.pack(side="left", padx=(2, 12))
        ttk.Label(time_row, text="24-hour").pack(side="left")

        offset_row = ttk.Frame(frame)
        offset_row.grid(row=6, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Label(offset_row, text="Minutes after sunrise/sunset (negative is before)").pack(side="left")
        self.offset_var = tk.StringVar(value=str(0 if event is None else int(event.get("offset_minutes") or 0)))
        self.offset_box = ttk.Spinbox(offset_row, from_=-180, to=180, textvariable=self.offset_var, width=6)
        self.offset_box.pack(side="left", padx=6)

        ttk.Label(frame, text="Days").grid(row=7, column=0, sticky="w", pady=(8, 0))
        day_row = ttk.Frame(frame)
        day_row.grid(row=8, column=0, columnspan=4, sticky="w")
        selected = set(ALL_DAYS if event is None else (event.get("days") or []))
        self.day_vars = {}
        for name in ALL_DAYS:
            var = tk.BooleanVar(value=name in selected)
            self.day_vars[name] = var
            ttk.Checkbutton(day_row, text=DAY_LABELS[name], variable=var).pack(side="left")
        preset = ttk.Frame(frame)
        preset.grid(row=9, column=0, columnspan=4, sticky="w", pady=(2, 0))
        ttk.Button(preset, text="Every day", command=lambda: self._set_days(ALL_DAYS)).pack(side="left")
        ttk.Button(preset, text="Weekdays", command=lambda: self._set_days(WEEKDAYS)).pack(side="left", padx=4)
        ttk.Button(preset, text="Weekends", command=lambda: self._set_days(WEEKENDS)).pack(side="left")

        self.mode_var = tk.StringVar(value="daily" if event is None else event.get("mode", "daily"))
        mode_row = ttk.Frame(frame)
        mode_row.grid(row=10, column=0, columnspan=4, sticky="w", pady=(8, 0))
        ttk.Radiobutton(mode_row, text="Daily", value="daily", variable=self.mode_var, command=self._sync).pack(side="left")
        ttk.Radiobutton(mode_row, text="Once", value="once", variable=self.mode_var, command=self._sync).pack(side="left", padx=8)
        ttk.Radiobutton(mode_row, text="Security", value="security", variable=self.mode_var, command=self._sync).pack(side="left")
        ttk.Label(mode_row, text="± min").pack(side="left", padx=(8, 2))
        self.security_var = tk.StringVar(value=str(30 if event is None else int(event.get("security_minutes") or 30)))
        self.security_box = ttk.Spinbox(mode_row, from_=0, to=60, textvariable=self.security_var, width=4)
        self.security_box.pack(side="left")

        self.enabled_var = tk.BooleanVar(value=True if event is None else bool(event.get("enabled", True)))
        ttk.Checkbutton(frame, text="Enabled", variable=self.enabled_var).grid(row=11, column=0, sticky="w", pady=(6, 6))

        buttons = ttk.Frame(frame)
        buttons.grid(row=12, column=0, columnspan=4, sticky="e")
        ttk.Button(buttons, text="Cancel", command=self._cancel).pack(side="right")
        ttk.Button(buttons, text="Save", command=self._save).pack(side="right", padx=(0, 6))
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())
        self._sync()
        self.update_idletasks()
        self.wait_visibility()
        self.grab_set()
        self.wait_window(self)

    def _sync(self) -> None:
        clock = self.when_var.get() == "clock"
        state = "normal" if clock else "disabled"
        self.hour_box.configure(state=state)
        self.minute_box.configure(state=state)
        self.offset_box.configure(state="disabled" if clock else "normal")
        self.security_box.configure(state="normal" if self.mode_var.get() == "security" else "disabled")

    def _set_days(self, days) -> None:
        chosen = set(days)
        for name, var in self.day_vars.items():
            var.set(name in chosen)

    def _save(self) -> None:
        label = self.device_var.get()
        device = None
        for item, text in zip(self.devices, self.device_box.cget("values")):
            if text == label:
                device = item
                break
        if device is None:
            messagebox.showerror("Event", "Pick a module.", parent=self)
            return
        days = [name for name in ALL_DAYS if self.day_vars[name].get()]
        if not days:
            messagebox.showerror("Event", "Pick at least one day.", parent=self)
            return
        try:
            hour = int(float(str(self.hour_var.get()).strip()))
            minute = int(float(str(self.minute_var.get()).strip()))
            offset = int(float(str(self.offset_var.get()).strip() or "0"))
            security = int(float(str(self.security_var.get()).strip() or "0"))
        except ValueError:
            messagebox.showerror("Event", "Time and minute fields must be whole numbers.", parent=self)
            return
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            messagebox.showerror("Event", "Time must be a real 24-hour time.", parent=self)
            return
        offset = max(-180, min(180, offset))
        security = max(0, min(60, security))
        when = self.when_var.get()
        mode = self.mode_var.get()
        self.result = {
            "device_id": device["id"],
            "action": self.action_var.get(),
            "when": when,
            "time": f"{hour:02d}:{minute:02d}",
            "offset_minutes": offset,
            "days": days,
            "mode": mode if mode in ("daily", "once", "security") else "daily",
            "security_minutes": security,
            "enabled": bool(self.enabled_var.get()),
        }
        if self.event is not None:
            self.result["id"] = self.event["id"]
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()


def _split_time(value: str | None) -> tuple[int, int]:
    if not value or ":" not in str(value):
        return 7, 0
    hour_text, minute_text = str(value).split(":", 1)
    try:
        hour = int(hour_text)
        minute = int(minute_text)
    except ValueError:
        return 7, 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return 7, 0
    return hour, minute


def _event_sort(event: dict):
    order = {"clock": 0, "sunrise": 1, "sunset": 2}.get(event.get("when"), 9)
    return (order, str(event.get("time") or ""), int(event.get("offset_minutes") or 0), str(event.get("action") or ""))


def main() -> None:
    _dpi()
    if already_running():
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo("X10 Shack Timer", "The timer is already running.")
        root.destroy()
        return
    app = App()
    try:
        from x10timer.phoneserver import start_phone_server
        start_phone_server(
            os.path.dirname(app.store.path),
            tunnel=True,
            on_log=lambda line: app.ui_queue.put(("log", line)),
        )
    except Exception as exc:
        app._log(f"Phone app did not start: {exc}")
    app.root.mainloop()


if __name__ == "__main__":
    main()
