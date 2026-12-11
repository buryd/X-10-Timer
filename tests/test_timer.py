"""Protocol examples from the CM11A spec, plus the schedule rules."""

import os
import tempfile
import unittest
from datetime import date, datetime, timezone

from x10timer.codes import (
    address_byte,
    build_clock_packet,
    cm11_header,
    cm17_frame,
    cm19_packet,
    decode_upload,
    function_byte,
)
from x10timer.cm11a import CM11A
from x10timer.engine import DemoInterface, Engine
from x10timer.schedule import due_events, format_upcoming, resolve_target, security_offset_minutes, upcoming
from x10timer.store import Store
from x10timer.sun import sun_local, sun_ut_hours


class ScriptedPort:
    def __init__(self):
        self.written = []
        self.inbox = bytearray()
        self.timeout = 0.2

    def write(self, data):
        data = bytes(data)
        self.written.append(data)
        if data == b"\x00":
            self.inbox += b"\x55"
        elif data == b"\xc3":
            self.inbox += bytes((0x05, 0x04, 0xE9, 0xE5, 0xE5, 0x58))
        elif data[:1] == b"\x9b":
            self.inbox += bytes((sum(data[1:]) & 0xFF,))
        else:
            self.inbox += bytes((sum(data) & 0xFF,))
        return len(data)

    def read(self, count=1):
        if not self.inbox:
            return b""
        out = self.inbox[:count]
        del self.inbox[:count]
        return bytes(out)

    @property
    def in_waiting(self):
        return len(self.inbox)

    def flush(self):
        pass

    def close(self):
        pass


class ProtocolTests(unittest.TestCase):
    def test_spec_address_and_dim_bytes(self):
        # CM11A protocol section 3.1.4.
        self.assertEqual(address_byte("A", 1), 0x66)
        self.assertEqual(cm11_header(), 0x04)
        self.assertEqual((0x04 + 0x66) & 0xFF, 0x6A)
        self.assertEqual(address_byte("A", 2), 0x6E)
        self.assertEqual((0x04 + 0x6E) & 0xFF, 0x72)
        self.assertEqual(cm11_header(16, function=True), 0x86)
        self.assertEqual(function_byte("A", "dim"), 0x64)
        self.assertEqual((0x86 + 0x64) & 0xFF, 0xEA)
        self.assertEqual(function_byte("A", "on"), 0x62)
        self.assertEqual(cm11_header(function=True), 0x06)

    def test_cm11a_sends_a1_on(self):
        port = ScriptedPort()
        CM11A(port, house="A", port="COM3").send("A", 1, "on")
        self.assertEqual(port.written, [bytes((0x04, 0x66)), b"\x00", bytes((0x06, 0x62)), b"\x00"])

    def test_cm11a_sets_clock_and_reads_power_fail(self):
        when = datetime(2026, 12, 6, 11, 15, 33)
        packet = build_clock_packet(when, "A")
        self.assertEqual(when.timetuple().tm_yday, 340)
        self.assertEqual(when.weekday(), 6)  # Sunday
        self.assertEqual(packet, bytes((0x9B, 33, 75, 5, 0x53, 0x81, 0x65)))

        port = ScriptedPort()
        device = CM11A(port, house="A")
        self.assertTrue(device.set_clock("A", when))
        self.assertEqual(port.written[0], packet)
        self.assertEqual(port.written[1], b"\x00")

        port.inbox += b"\x5a"
        notes = device.poll()
        self.assertIn("Heard B6", notes)
        self.assertIn("Heard B7", notes)
        self.assertIn("Heard B BRIGHT 42%", notes)

    def test_upload_decode_matches_spec_example(self):
        notes = decode_upload(bytes((0x04, 0xE9, 0xE5, 0xE5, 0x58)))
        self.assertEqual(notes, ["Heard B6", "Heard B7", "Heard B BRIGHT 42%"])

    def test_cm17_frames_match_the_data_table(self):
        self.assertEqual(cm17_frame("A", 1, "on"), bytes.fromhex("D5AA6000AD"))
        self.assertEqual(cm17_frame("A", 1, "off"), bytes.fromhex("D5AA6020AD"))
        self.assertEqual(cm17_frame("A", 9, "on"), bytes.fromhex("D5AA6400AD"))
        self.assertEqual(cm17_frame("A", 16, "on"), bytes.fromhex("D5AA6458AD"))
        self.assertEqual(cm17_frame("A", None, "dim"), bytes.fromhex("D5AA6098AD"))
        self.assertEqual(cm17_frame("A", None, "bright"), bytes.fromhex("D5AA6088AD"))
        self.assertEqual(cm17_frame("P", 16, "off"), bytes.fromhex("D5AA3478AD"))

    def test_cm19_packets_match_the_usb_table(self):
        self.assertEqual(cm19_packet("A", 1, "on"), bytes.fromhex("20609F00FF"))
        self.assertEqual(cm19_packet("A", 1, "off"), bytes.fromhex("20609F20DF"))
        self.assertEqual(cm19_packet("A", 9, "on"), bytes.fromhex("20649B00FF"))
        self.assertEqual(cm19_packet("A", None, "all_lights_on"), bytes.fromhex("20609F906F"))
        self.assertEqual(cm19_packet("A", None, "all_units_off"), bytes.fromhex("20609F807F"))
        self.assertEqual(cm19_packet("A", None, "bright"), bytes.fromhex("20609F8877"))
        self.assertEqual(cm19_packet("A", None, "dim"), bytes.fromhex("20609F9867"))
        from x10timer.cm19a import RADIO_SETUP
        self.assertTrue(RADIO_SETUP)
        radio = [packet for packet in RADIO_SETUP if packet[0] == 0x20]
        self.assertEqual(radio, [bytes((0x20, 0x34, 0xCB, 0x58, 0xA7))])


class SunTests(unittest.TestCase):
    def test_philadelphia_summer_and_winter(self):
        # 40N, 75W. June sunrise is about 09:32 UTC. Sunset is about 00:32 UTC
        # the next date, which is evening local time in the US.
        summer = sun_ut_hours(40.0, -75.0, date(2026, 6, 21), True)
        winter = sun_ut_hours(40.0, -75.0, date(2026, 12, 21), True)
        self.assertGreater(summer, 9.2)
        self.assertLess(summer, 10.2)
        self.assertGreater(winter, summer + 1.5)

        sunrise = sun_local(40.0, -75.0, date(2026, 6, 21), True)
        sunset = sun_local(40.0, -75.0, date(2026, 6, 21), False)
        self.assertLess(sunrise, sunset)
        sunrise_utc = sunrise.astimezone(timezone.utc)
        sunset_utc = sunset.astimezone(timezone.utc)
        self.assertEqual(sunrise_utc.date(), date(2026, 6, 21))
        self.assertGreater(sunrise_utc.hour + sunrise_utc.minute / 60, 9.2)
        self.assertLess(sunrise_utc.hour + sunrise_utc.minute / 60, 10.2)
        self.assertEqual(sunset_utc.date(), date(2026, 6, 22))
        self.assertLess(sunset_utc.hour + sunset_utc.minute / 60, 1.2)


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.directory.name, "schedule.json"))
        self.store.update_settings({"repeats": 0, "grace_seconds": 180, "latitude": "", "longitude": ""})
        self.device = self.store.upsert_device({"name": "Bench lights", "house": "A", "unit": 1})

    def tearDown(self):
        self.directory.cleanup()

    def _event(self, **overrides):
        event = {
            "device_id": self.device["id"],
            "action": "on",
            "when": "clock",
            "time": "07:30",
            "offset_minutes": 0,
            "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
            "mode": "daily",
            "security_minutes": 30,
            "enabled": True,
        }
        event.update(overrides)
        return self.store.upsert_event(event)

    def _at(self, hour, minute, second=0):
        return datetime(2026, 12, 6, hour, minute, second).astimezone()

    def test_fires_inside_grace_only(self):
        self._event()
        data = self.store.snapshot()
        self.assertEqual(len(due_events(data, self._at(7, 30, 10))), 1)
        self.assertEqual(len(due_events(data, self._at(7, 32, 50))), 1)
        self.assertEqual(due_events(data, self._at(7, 29, 59)), [])
        self.assertEqual(due_events(data, self._at(8, 30, 0)), [])

    def test_respects_weekday(self):
        # 6 December 2026 is a Sunday.
        event = self._event(days=["sun"])
        self.assertEqual(len(due_events(self.store.snapshot(), self._at(7, 30, 5))), 1)
        event["days"] = ["mon"]
        self.store.upsert_event(event)
        self.assertEqual(due_events(self.store.snapshot(), self._at(7, 30, 5)), [])

    def test_disabled_and_missing_sun_coordinates(self):
        self._event(enabled=False)
        self.assertEqual(due_events(self.store.snapshot(), self._at(7, 30, 5)), [])
        self._event(enabled=True, when="sunset", id=None)
        # upsert with id None creates a second event. Disable the clock one.
        for event in self.store.events():
            if event["when"] == "clock":
                self.store.set_event_enabled(event["id"], False)
        self.assertEqual(due_events(self.store.snapshot(), self._at(16, 0, 0)), [])

    def test_security_offset_is_stable_and_stays_on_that_day(self):
        first = security_offset_minutes("abc", date(2026, 12, 6), 30)
        second = security_offset_minutes("abc", date(2026, 12, 6), 30)
        self.assertEqual(first, second)
        self.assertGreaterEqual(first, -30)
        self.assertLessEqual(first, 30)
        event = self._event(mode="security", time="00:10")
        target = resolve_target(event, date(2026, 12, 6), None)
        self.assertEqual(target.date(), date(2026, 12, 6))

    def test_upcoming_skips_disabled(self):
        self._event(time="07:30", enabled=False)
        self._event(time="09:00", action="off")
        item = upcoming(self.store.snapshot(), self._at(7, 0, 0))
        self.assertEqual(item["event"]["time"], "09:00")
        self.assertIn("OFF", format_upcoming(self._at(7, 0, 0), item))

    def test_engine_sends_once_then_stops(self):
        event = self._event(mode="once")
        sent = []

        class Fake:
            live = True
            label = "fake"

            def send(self, house, unit, function, steps=0):
                sent.append((house, unit, function, steps))

            def poll(self):
                return []

            def close(self):
                pass

        logs = []
        engine = Engine(self.store, on_log=logs.append, now_fn=lambda: self._at(7, 30, 5))
        engine.iface = Fake()
        engine._run_due()
        self.assertEqual(sent, [("A", 1, "on", 0)])
        self.assertFalse(self.store.events()[0]["enabled"])
        engine._run_due()
        self.assertEqual(len(sent), 1)
        self.assertTrue(any("Once event finished" in line for line in logs))
        self.assertEqual(event["mode"], "once")

    def test_engine_does_not_consume_a_missed_send(self):
        self._event(mode="once")
        logs = []
        engine = Engine(self.store, on_log=logs.append, now_fn=lambda: self._at(7, 30, 5))
        engine.iface = DemoInterface()
        engine._run_due()
        engine._run_due()
        self.assertTrue(self.store.events()[0]["enabled"])
        self.assertEqual(sum("no X10 interface" in line for line in logs), 1)

    def test_extra_send_repeats_the_command(self):
        self.store.update_settings({"repeats": 1})
        sent = []

        class Fake:
            live = True

            def send(self, house, unit, function, steps=0):
                sent.append(function)

            def close(self):
                pass

        engine = Engine(self.store, on_log=lambda _line: None)
        engine.iface = Fake()
        self.assertTrue(engine._send_and_log("A", 1, "off", 0, "Sent OFF A1"))
        self.assertEqual(sent, ["off", "off"])
        self.assertEqual(self.store.devices()[0]["power"], "off")

    def test_lamp_follows_on_off_and_keeps_it_when_renamed(self):
        self.assertTrue(self.store.set_power("A", 1, "on"))
        self.assertEqual(self.store.devices()[0]["power"], "on")
        self.store.upsert_device(dict(self.device))
        self.assertEqual(self.store.devices()[0]["power"], "on")
        self.assertTrue(self.store.set_power("A", None, "all_units_off"))
        self.assertEqual(self.store.devices()[0]["power"], "off")
        self.assertFalse(self.store.set_power("B", 1, "on"))

    def test_status_board_commands_reach_the_timer(self):
        self.store.enqueue_remote("A", 1, "on", "Bench lights")
        self.store.enqueue_remote("A", 1, "off", "Bench lights")
        waiting = self.store.take_remote_commands()
        self.assertEqual([item["function"] for item in waiting], ["on", "off"])
        self.assertEqual(self.store.take_remote_commands(), [])

        sent = []

        class Fake:
            live = True

            def send(self, house, unit, function, steps=0):
                sent.append((house, unit, function))

            def close(self):
                pass

        logs = []
        engine = Engine(self.store, on_log=logs.append)
        engine.iface = Fake()
        self.store.enqueue_remote("A", 1, "on", "Bench lights")
        engine._remote_at = 0
        engine._drain_remote()
        self.assertEqual(sent, [("A", 1, "on")])
        self.assertEqual(self.store.devices()[0]["power"], "on")
        self.assertTrue(any("status board" in line for line in logs))
        self.assertEqual(self.store.remote_pending(), [])

    def test_fresh_read_matches_the_saved_schedule(self):
        from x10timer.store import read_shared
        text = read_shared(self.store.path)
        self.assertIn("Bench lights", text)
        self.store.load(fresh=True)
        self.assertEqual(self.store.devices()[0]["name"], "Bench lights")


class WindowTests(unittest.TestCase):
    def test_window_builds(self):
        import tkinter as tk

        try:
            probe = tk.Tk()
            probe.withdraw()
            probe.update()
            probe.destroy()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")

        from x10timer.app import App

        path = os.path.join(tempfile.mkdtemp(), "schedule.json")
        app = None
        try:
            app = App(store_path=path)
            app.root.update()
            self.assertIn("nothing scheduled", app.next_var.get())
            app.store.upsert_device({"name": "Porch", "house": "B", "unit": 3})
            app.store.set_power("B", 3, "on")
            app.refresh()
            self.assertEqual(app.device_list.size(), 1)
            self.assertIn("Porch", app.device_list.get(0))
            self.assertEqual(app._lamp_rows, [("Porch", "on")])

            from x10timer.remoteboard import Board

            board = Board(os.path.dirname(path))
            board.apply_snapshot(
                [{"id": "1", "name": "Porch", "house": "B", "unit": 3, "power": "on"}],
                [],
                "",
            )
            board.root.update()
            self.assertEqual(board._rows, [("Porch", "on")])
            self.assertEqual(board.status_var.get(), "Shack timer")
            self.assertGreaterEqual(board.root.winfo_width(), board.rows.winfo_reqwidth())
            import time
            porch_off = [{"id": "1", "name": "Porch", "house": "B", "unit": 3, "power": "off"}]
            board._shown[("B", 3)] = ("on", time.monotonic())
            board.apply_snapshot(porch_off, [], "")
            self.assertEqual(board._rows, [("Porch", "on")])
            board.shutdown()

            from x10timer.app import DeviceDialog

            def save_dialog():
                for child in app.root.winfo_children():
                    if isinstance(child, DeviceDialog):
                        child.name_var.set("Rig fan")
                        child.house_var.set("C")
                        child.unit_var.set("4")
                        child._save()

            app.root.after(200, save_dialog)
            dialog = DeviceDialog(app.root, None)
            self.assertEqual(dialog.result["name"], "Rig fan")
            self.assertEqual(dialog.result["house"], "C")
            self.assertEqual(dialog.result["unit"], 4)
        finally:
            if app is not None:
                app.shutdown()
                app.root.destroy()


class PhoneTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.directory.name, "schedule.json"))
        self.store.upsert_device({"name": "Porch", "house": "B", "unit": 3})
        self.store.set_power("B", 3, "on")
        from x10timer.phoneserver import start_phone_server
        self.hub = start_phone_server(self.directory.name, tunnel=False, port=0)

    def tearDown(self):
        self.hub.shutdown()
        self.directory.cleanup()

    def _request(self, method, path, body=None, cookie=False):
        import json
        import urllib.error
        import urllib.request
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.hub.port}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        if cookie:
            request.add_header("Cookie", "x10phone=" + self.hub.token)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                raw = response.read().decode("utf-8")
                return response.status, json.loads(raw) if raw.startswith("{") else raw
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                payload = json.loads(raw) if raw.startswith("{") else raw
            except json.JSONDecodeError:
                payload = raw
            return exc.code, payload

    def test_phone_page_requires_the_code_before_it_sends(self):
        status, page = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("X10 Timer", page)
        self.assertNotIn(self.hub.token, page)

        status, payload = self._request("GET", "/api/status")
        self.assertEqual(status, 401)

        status, payload = self._request("POST", "/api/login", {"token": "nope"})
        self.assertEqual(status, 401)

        status, payload = self._request("POST", "/api/login", {"token": self.hub.token})
        self.assertEqual(status, 200)

        status, payload = self._request("GET", "/api/status", cookie=True)
        self.assertEqual(payload["devices"][0]["name"], "Porch")
        self.assertEqual(payload["devices"][0]["power"], "on")

        status, payload = self._request("POST", "/api/command", {"house": "B", "unit": 3, "function": "off"}, cookie=True)
        self.assertEqual(status, 200)
        waiting = self.store.take_remote_commands()
        self.assertEqual(waiting[0]["function"], "off")
        self.assertEqual(waiting[0]["name"], "Porch")

        status, payload = self._request("POST", "/api/command", {"house": "C", "unit": 1, "function": "on"}, cookie=True)
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
