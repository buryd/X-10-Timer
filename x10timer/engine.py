"""Scheduler thread. The window posts manual commands; this thread owns the serial port."""

from __future__ import annotations

import queue
import threading
import time
from datetime import datetime

from x10timer.codes import FUNCTION_LABELS, address_code
from x10timer.schedule import due_events
from x10timer.store import Store


class DemoInterface:
    """Schedule still runs. Nothing is put on the power line."""

    kind = "demo"
    live = False
    port = ""
    label = "Not connected"

    def send(self, house, unit, function, steps=0):
        raise RuntimeError("No X10 interface is connected")

    def poll(self):
        return []

    def close(self):
        pass


class Engine:
    def __init__(self, store: Store, on_log, on_status=None, on_change=None, now_fn=None, opener=None):
        self.store = store
        self.on_log = on_log
        self.on_status = on_status or (lambda _text: None)
        self.on_change = on_change or (lambda: None)
        self.now_fn = now_fn or (lambda: datetime.now().astimezone())
        self.opener = opener or open_interface
        self.queue: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.iface = None
        self._signature = None
        self._retry_at = 0.0
        self._last_error = None
        self.fired: set[tuple[str, object]] = set()
        self._skip_logged: set[tuple[str, object]] = set()
        self._fail_logged: dict[tuple, float] = {}
        self._remote_at = 0.0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="x10-timer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._close_interface()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    def poke(self) -> None:
        """Settings changed. Reconnect on the engine thread."""
        self.queue.put(("poke",))

    def request_send(self, house: str, unit: int | None, function: str, steps: int = 0, success_message: str = "") -> None:
        self.queue.put(("send", house, unit, function, steps, success_message))

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._ensure()
                self._drain_queue()
                self._drain_remote()
                if self.iface is not None:
                    for note in self.iface.poll():
                        self.on_log(note)
                self._run_due()
            except Exception as exc:
                self.on_log(f"Interface error: {exc}")
                self._close_interface()
                self._retry_at = time.monotonic() + 5.0
            self._stop.wait(0.25)

    def _ensure(self) -> None:
        settings = self.store.settings()
        kind = settings.get("interface") or "demo"
        port = (settings.get("port") or "").strip()
        signature = (kind, port, settings.get("house_for_all") or "A")
        if self.iface is not None and self._signature == signature:
            if kind == "demo" or getattr(self.iface, "live", False):
                return
        if kind != "demo" and time.monotonic() < self._retry_at and self.iface is None:
            return
        self._close_interface()
        try:
            self.iface = self.opener(settings)
        except Exception as exc:
            self.iface = None
            self._signature = None
            self._retry_at = time.monotonic() + 10.0
            message = f"No connection to {kind} on {port or '(no port)'}: {exc}"
            if message != self._last_error:
                self._last_error = message
                self.on_log(message)
            self.on_status("Not connected")
            return
        self._signature = signature
        self._last_error = None
        self._retry_at = 0.0
        self.on_status(self.iface.label)
        if getattr(self.iface, "live", False):
            self.on_log("Connected to " + self.iface.label)

    def _close_interface(self) -> None:
        iface = self.iface
        self.iface = None
        self._signature = None
        if iface is not None:
            try:
                iface.close()
            except Exception:
                pass

    def _drain_queue(self) -> None:
        while not self._stop.is_set():
            try:
                item = self.queue.get_nowait()
            except queue.Empty:
                return
            if item[0] == "poke":
                self._signature = None
                self._retry_at = 0.0
                self._ensure()
                continue
            if item[0] == "send":
                _, house, unit, function, steps, prefix = item
                self._send_and_log(house, unit, function, steps, prefix)

    def _drain_remote(self) -> None:
        """On and Off pressed on the status board on another PC."""
        now = time.monotonic()
        if now < self._remote_at:
            return
        self._remote_at = now + 1.0
        try:
            commands = self.store.take_remote_commands()
        except Exception as exc:
            self._log_fail(("remote",), f"Status board command was not read: {exc}")
            return
        for command in commands:
            house = command["house"]
            unit = int(command["unit"])
            function = command["function"]
            name = command["name"] or f"{house}{unit}"
            label = FUNCTION_LABELS.get(function, function)
            self._send_and_log(
                house,
                unit,
                function,
                0,
                f"Sent {label} {name} ({house}{unit}) from the status board",
            )

    def _run_due(self) -> None:
        now = self.now_fn()
        data = self.store.snapshot()
        for item in due_events(data, now):
            event = item["event"]
            device = item["device"]
            key = (event["id"], now.date())
            if key in self.fired:
                continue
            label = _label(device, event["action"])
            if self.iface is None or not getattr(self.iface, "live", False):
                if key not in self._skip_logged:
                    self._skip_logged.add(key)
                    self.on_log(f"Would send {label}, but no X10 interface is connected")
                continue
            message = f"Sent {label}"
            if self._send_and_log(device["house"], int(device["unit"]), event["action"], 0, message):
                self.fired.add(key)
                if event.get("mode") == "once":
                    self.store.set_event_enabled(event["id"], False)
                    self.on_log(f"Once event finished and was turned off: {label}")
                    self.on_change()

    def _send_and_log(self, house, unit, function, steps, success_message: str) -> bool:
        if self.iface is None or not getattr(self.iface, "live", False):
            self._log_fail(
                ("down", house, unit, function),
                f"Not sent. No X10 interface is connected ({_short(house, unit, function)})",
            )
            return False
        repeats = int(self.store.settings().get("repeats") or 0)
        repeats = max(0, min(3, repeats))
        sent = False
        for attempt in range(repeats + 1):
            try:
                self.iface.send(house, unit, function, steps)
                sent = True
            except Exception as exc:
                self._log_fail(
                    ("fail", house, unit, function),
                    f"Send failed ({_short(house, unit, function)}): {exc}",
                )
                self._close_interface()
                self._retry_at = time.monotonic() + 5.0
                break
            if attempt < repeats:
                # The CM19A answers as soon as it accepts the USB bytes.
                # The RR501 is still copying that command onto the power
                # line for about a second, so a closer repeat cancels OFF.
                pause = 2.0 if getattr(self.iface, "kind", "") == "cm19a" else 0.5
                time.sleep(pause)
        if sent and success_message:
            self.on_log(success_message)
        if sent and self.store.set_power(house, unit, function):
            self.on_change()
        return sent

    def _log_fail(self, key, message: str) -> None:
        now = time.monotonic()
        if now - self._fail_logged.get(key, 0) < 15:
            return
        self._fail_logged[key] = now
        self.on_log(message)

    def transmit_for_test(self, house, unit, function, steps=0) -> bool:
        """Used by tests. The running thread is the only other caller of send."""
        return self._send_and_log(house, unit, function, steps, "Sent")


def _label(device: dict, action: str) -> str:
    return f"{FUNCTION_LABELS.get(action, action)} {device.get('name')} ({address_code(device['house'], device['unit'])})"


def _short(house, unit, function) -> str:
    name = FUNCTION_LABELS.get(function, str(function).upper())
    if unit is None or function in ("all_units_off", "all_lights_on", "all_lights_off"):
        return f"{name} {house}"
    return f"{name} {address_code(house, unit)}"


def open_interface(settings: dict):
    kind = settings.get("interface") or "demo"
    port = (settings.get("port") or "").strip()
    house = settings.get("house_for_all") or "A"
    if kind == "demo":
        return DemoInterface()
    if kind == "cm19a":
        from x10timer.cm19a import open_cm19a
        return open_cm19a()
    if not port:
        raise RuntimeError("choose a COM port first")
    if kind == "cm11a":
        from x10timer.cm11a import open_cm11a
        return open_cm11a(port, house=house)
    if kind == "cm17a":
        from x10timer.cm17a import open_cm17a
        return open_cm17a(port)
    raise RuntimeError(f"unknown interface {kind}")


def list_com_ports() -> list[tuple[str, str]]:
    """(port name, label) pairs. The label includes the adapter description."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    found = []
    for item in list_ports.comports():
        description = (item.description or "").strip()
        label = f"{item.device}  {description}".strip() if description else item.device
        found.append((item.device, label))
    return found
