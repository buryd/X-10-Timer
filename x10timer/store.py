"""JSON schedule stored under %APPDATA%\\X10ShackTimer."""

from __future__ import annotations

import copy
import json
import os
import threading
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


def _blank() -> dict:
    return {"settings": dict(DEFAULT_SETTINGS), "devices": [], "events": []}


class Store:
    def __init__(self, path: str | None = None):
        self.path = path or default_path()
        self.lock = threading.RLock()
        self.data = _blank()
        self.load()

    def load(self) -> None:
        with self.lock:
            if not os.path.exists(self.path):
                self.data = _blank()
                return
            try:
                with open(self.path, "r", encoding="utf-8") as handle:
                    raw = json.load(handle)
            except (OSError, json.JSONDecodeError):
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
