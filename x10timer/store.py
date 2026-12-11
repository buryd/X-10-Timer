"""JSON schedule stored under %APPDATA%\\X10ShackTimer."""

from __future__ import annotations

import copy
import json
import os
import threading
import time
import uuid

DEFAULT_SETTINGS = {
    "interface": "demo",
    "port": "",
    "repeats": 1,
    "keep_awake": True,
    "run_at_logon": False,
    "latitude": "",
    "longitude": "",
    "grace_seconds": 180,
    "house_for_all": "A",
}


def default_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "X10ShackTimer")


def default_path() -> str:
    return os.path.join(default_dir(), "schedule.json")


def read_shared(path: str) -> str:
    """Read a file another PC may have just replaced.

    A normal open of a network file can keep showing the old copy after the
    shack PC saves a new one. This asks Windows not to use that cached copy.
    """
    if os.name != "nt":
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()
    try:
        return _read_uncached_windows(path)
    except OSError:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()


def _read_uncached_windows(path: str) -> str:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.ReadFile.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ]
    kernel32.ReadFile.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetFileSizeEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_longlong)]
    kernel32.GetFileSizeEx.restype = wintypes.BOOL
    kernel32.GetDiskFreeSpaceW.argtypes = [
        wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.GetDiskFreeSpaceW.restype = wintypes.BOOL
    kernel32.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
    kernel32.VirtualAlloc.restype = ctypes.c_void_p
    kernel32.VirtualFree.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
    kernel32.VirtualFree.restype = wintypes.BOOL

    sector = 4096
    root = path
    if path.startswith("\\\\"):
        parts = path.split("\\")
        if len(parts) >= 4:
            root = "\\\\" + parts[2] + "\\" + parts[3] + "\\"
    else:
        drive = os.path.splitdrive(path)[0]
        if drive:
            root = drive + "\\"
    sectors_per = wintypes.DWORD()
    bytes_per = wintypes.DWORD()
    free_clusters = wintypes.DWORD()
    total_clusters = wintypes.DWORD()
    if kernel32.GetDiskFreeSpaceW(
        root, ctypes.byref(sectors_per), ctypes.byref(bytes_per),
        ctypes.byref(free_clusters), ctypes.byref(total_clusters),
    ) and bytes_per.value:
        sector = int(bytes_per.value)

    generic_read = 0x80000000
    share_all = 0x1 | 0x2 | 0x4
    open_existing = 3
    no_buffering = 0x20000000
    invalid = ctypes.c_void_p(-1).value
    handle = kernel32.CreateFileW(path, generic_read, share_all, None, open_existing, no_buffering, None)
    if not handle or handle == invalid:
        raise OSError(ctypes.get_last_error(), "Could not open the schedule for a fresh read")
    try:
        size = ctypes.c_longlong()
        if not kernel32.GetFileSizeEx(handle, ctypes.byref(size)):
            raise OSError(ctypes.get_last_error(), "Could not read the schedule size")
        nbytes = int(size.value)
        if nbytes <= 0:
            return ""
        alloc = ((nbytes + sector - 1) // sector) * sector
        mem_commit = 0x1000
        mem_reserve = 0x2000
        page_readwrite = 0x04
        mem_release = 0x8000
        buffer = kernel32.VirtualAlloc(None, alloc, mem_commit | mem_reserve, page_readwrite)
        if not buffer:
            raise OSError(ctypes.get_last_error(), "Could not allocate a read buffer")
        try:
            got = wintypes.DWORD()
            if not kernel32.ReadFile(handle, ctypes.c_void_p(buffer), alloc, ctypes.byref(got), None):
                raise OSError(ctypes.get_last_error(), "Could not read the schedule")
            count = min(int(got.value), nbytes)
            raw = ctypes.string_at(buffer, count)
        finally:
            kernel32.VirtualFree(ctypes.c_void_p(buffer), 0, mem_release)
    finally:
        kernel32.CloseHandle(handle)
    return raw.decode("utf-8")


def _blank() -> dict:
    return {"settings": dict(DEFAULT_SETTINGS), "devices": [], "events": []}


class Store:
    def __init__(self, path: str | None = None):
        self.path = path or default_path()
        self.lock = threading.RLock()
        self.data = _blank()
        self.load()

    def load(self, fresh: bool = False) -> None:
        with self.lock:
            if not os.path.exists(self.path):
                self.data = _blank()
                return
            try:
                if fresh:
                    raw = json.loads(read_shared(self.path))
                else:
                    with open(self.path, "r", encoding="utf-8") as handle:
                        raw = json.load(handle)
            except (OSError, json.JSONDecodeError):
                if fresh:
                    raise
                backup = self.path + ".bad"
                try:
                    os.replace(self.path, backup)
                except OSError:
                    pass
                self.data = _blank()
                return
            settings = dict(DEFAULT_SETTINGS)
            if isinstance(raw.get("settings"), dict):
                settings.update(raw["settings"])
            self.data = {
                "settings": settings,
                "devices": list(raw.get("devices") or []),
                "events": list(raw.get("events") or []),
            }

    def snapshot(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.data)

    def settings(self) -> dict:
        with self.lock:
            return dict(self.data["settings"])

    def update_settings(self, values: dict) -> None:
        with self.lock:
            self.data["settings"].update(values)
            self._save()

    def devices(self) -> list[dict]:
        with self.lock:
            return copy.deepcopy(self.data["devices"])

    def events(self) -> list[dict]:
        with self.lock:
            return copy.deepcopy(self.data["events"])

    def upsert_device(self, device: dict) -> dict:
        with self.lock:
            item = {
                "id": device.get("id") or uuid.uuid4().hex[:8],
                "name": str(device["name"]).strip(),
                "house": str(device["house"]).strip().upper(),
                "unit": int(device["unit"]),
            }
            existing = next((row for row in self.data["devices"] if row.get("id") == item["id"]), None)
            if (
                existing
                and existing.get("house") == item["house"]
                and int(existing.get("unit")) == item["unit"]
                and existing.get("power") in ("on", "off")
            ):
                item["power"] = existing["power"]
            if not item["name"]:
                raise ValueError("Give the module a name")
            for other in self.data["devices"]:
                if other["id"] != item["id"] and other["name"].lower() == item["name"].lower():
                    raise ValueError("A module with that name already exists")
            self._replace(self.data["devices"], item)
            self._save()
            return dict(item)

    def delete_device(self, device_id: str) -> None:
        with self.lock:
            self.data["devices"] = [item for item in self.data["devices"] if item["id"] != device_id]
            self.data["events"] = [item for item in self.data["events"] if item["device_id"] != device_id]
            self._save()

    def upsert_event(self, event: dict) -> dict:
        with self.lock:
            item = dict(event)
            item["id"] = event.get("id") or uuid.uuid4().hex[:8]
            item["enabled"] = bool(event.get("enabled", True))
            item["offset_minutes"] = int(event.get("offset_minutes") or 0)
            item["security_minutes"] = int(event.get("security_minutes") or 0)
            self._replace(self.data["events"], item)
            self._save()
            return dict(item)

    def delete_event(self, event_id: str) -> None:
        with self.lock:
            self.data["events"] = [item for item in self.data["events"] if item["id"] != event_id]
            self._save()

    def set_power(self, house: str, unit: int | None, function: str) -> bool:
        """Remember the last On or Off this timer sent. Returns True if a lamp changed."""
        with self.lock:
            changed = self._note_power(house, unit, function)
            if changed:
                self._save()
            return changed

    def enqueue_remote(self, house: str, unit: int, function: str, name: str = "") -> dict:
        """Queue an On or Off for the timer that owns this schedule folder."""
        if function not in ("on", "off"):
            raise ValueError("The status board only sends on or off")
        command = {
            "id": uuid.uuid4().hex[:8],
            "house": str(house).strip().upper(),
            "unit": int(unit),
            "function": function,
            "name": str(name or ""),
        }
        fd, lock_path = self._acquire_queue_lock()
        try:
            items = self._read_queue()
            items.append(command)
            self._write_queue(items)
        finally:
            self._release_queue_lock(fd, lock_path)
        return command

    def take_remote_commands(self) -> list[dict]:
        """Claim queued status-board commands. The caller sends them."""
        fd, lock_path = self._acquire_queue_lock()
        try:
            items = self._read_queue()
            if items:
                self._write_queue([])
            return items
        finally:
            self._release_queue_lock(fd, lock_path)

    def remote_pending(self) -> list[dict]:
        try:
            return self._read_queue()
        except OSError:
            return []

    def _queue_path(self) -> str:
        return os.path.splitext(self.path)[0] + "-remote.json"

    def _acquire_queue_lock(self):
        folder = os.path.dirname(self.path) or "."
        os.makedirs(folder, exist_ok=True)
        lock_path = self._queue_path() + ".lock"
        deadline = time.time() + 2.0
        while True:
            try:
                return os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY), lock_path
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(lock_path) > 5:
                        os.remove(lock_path)
                        continue
                except OSError:
                    pass
                if time.time() > deadline:
                    raise TimeoutError("The status board file is busy")
                time.sleep(0.05)

    def _release_queue_lock(self, fd, lock_path: str) -> None:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.remove(lock_path)
        except OSError:
            pass

    def _read_queue(self) -> list[dict]:
        path = self._queue_path()
        if not os.path.exists(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(raw, list):
            return []
        commands = []
        for item in raw:
            if not isinstance(item, dict) or item.get("function") not in ("on", "off"):
                continue
            try:
                unit = int(item.get("unit"))
            except (TypeError, ValueError):
                continue
            house = str(item.get("house") or "").strip().upper()
            if not house:
                continue
            commands.append({
                "id": str(item.get("id") or ""),
                "house": house,
                "unit": unit,
                "function": item["function"],
                "name": str(item.get("name") or ""),
            })
        return commands

    def _write_queue(self, items: list) -> None:
        path = self._queue_path()
        temporary = path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(items, handle)
            handle.write("\n")
        os.replace(temporary, path)

    def replay_commands(self, commands) -> None:
        """Apply older commands, then save once. Used to restore lamps from the log."""
        with self.lock:
            changed = False
            for house, unit, function in commands:
                changed = self._note_power(house, unit, function) or changed
            if changed:
                self._save()

    def _note_power(self, house: str, unit: int | None, function: str) -> bool:
        house = str(house or "").strip().upper()
        if function in ("on", "dim", "bright"):
            power, whole_house = "on", False
        elif function == "off":
            power, whole_house = "off", False
        elif function == "all_lights_on":
            power, whole_house = "on", True
        elif function in ("all_lights_off", "all_units_off"):
            power, whole_house = "off", True
        else:
            return False
        if not whole_house and unit is None:
            return False
        changed = False
        for device in self.data["devices"]:
            if str(device.get("house", "")).upper() != house:
                continue
            if not whole_house and int(device.get("unit")) != int(unit):
                continue
            if device.get("power") != power:
                device["power"] = power
                changed = True
        return changed

    def set_event_enabled(self, event_id: str, enabled: bool) -> None:
        with self.lock:
            for event in self.data["events"]:
                if event["id"] == event_id:
                    event["enabled"] = bool(enabled)
            self._save()

    def _replace(self, rows: list[dict], item: dict) -> None:
        for index, row in enumerate(rows):
            if row.get("id") == item["id"]:
                rows[index] = item
                return
        rows.append(item)

    def _save(self) -> None:
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        temporary = self.path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(self.data, handle, indent=2)
            handle.write("\n")
        os.replace(temporary, self.path)
