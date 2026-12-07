"""CM11A / CM12U powerline interface.

Serial port is 4800 8N1. Every command is header + code, then the interface
returns the checksum. We answer 0x00 and wait for 0x55, which means the
powerline transmission finished. After a power loss the interface polls with
0xA5 and will not transmit until the clock is set.
"""

from __future__ import annotations

import time
from datetime import datetime

from x10timer.codes import (
    HOUSE_ONLY,
    address_byte,
    address_code,
    build_clock_packet,
    cm11_header,
    decode_upload,
    function_byte,
)


class CM11A:
    kind = "cm11a"
    live = True

    def __init__(self, ser, house: str = "A", port: str = ""):
        self.ser = ser
        self.house = house
        self.port = port
        self.label = f"CM11A {port}".strip()

    def set_clock(self, house: str | None = None, when: datetime | None = None) -> bool:
        packet = build_clock_packet(when or datetime.now().astimezone(), house or self.house)
        expect_data = sum(packet[1:]) & 0xFF
        expect_all = sum(packet) & 0xFF
        for _ in range(3):
            self.ser.write(packet)
            self.ser.flush()
            resp = self._read(1, 2.0)
            if not resp:
                continue
            if resp[0] == 0x5A:
                self._upload()
                continue
            if resp[0] == 0xA5:
                continue
            if resp[0] not in (expect_data, expect_all):
                continue
            self.ser.write(b"\x00")
            self.ser.flush()
            if self._read(1, 3.0) == b"\x55":
                self.house = house or self.house
                return True
        return False

    def send(self, house: str, unit: int | None, function: str, steps: int = 0) -> None:
        """Address the unit, then send the function. House-wide commands skip the address."""
        if function not in HOUSE_ONLY:
            if unit is None:
                raise ValueError(f"{function} needs a unit code")
            self._exchange(cm11_header(0, function=False), address_byte(house, unit))
        dims = 0
        if function in ("dim", "bright"):
            dims = max(1, min(22, int(steps or 1)))
        self._exchange(cm11_header(dims, function=True), function_byte(house, function))

    def poll(self) -> list[str]:
        notes: list[str] = []
        # Bound the work so a noisy line cannot stall the scheduler.
        for _ in range(8):
            if not self.ser.in_waiting:
                break
            byte = self.ser.read(1)
            if not byte:
                break
            if byte[0] == 0x5A:
                notes.extend(self._upload())
            elif byte[0] == 0xA5:
                if self.set_clock(self.house):
                    notes.append("CM11A lost power. Clock set from this PC; old interface timers cleared.")
                else:
                    notes.append("CM11A lost power and did not accept the clock. It will not transmit yet.")
            elif byte[0] == 0x5B:
                rest = self._read(2, 1.0)
                notes.append("CM11A notice " + rest.hex())
            else:
                notes.append(f"CM11A unexpected byte {byte[0]:02X}")
        return notes

    def close(self) -> None:
        try:
            self.ser.close()
        except Exception:
            pass

    def _exchange(self, header: int, code: int) -> None:
        payload = bytes((header, code))
        expect = (header + code) & 0xFF
        for _ in range(3):
            self.ser.write(payload)
            self.ser.flush()
            resp = self._read(1, 2.0)
            if not resp:
                continue
            if resp[0] == 0x5A:
                self._upload()
                continue
            if resp[0] == 0xA5:
                self.set_clock(self.house)
                continue
            if resp[0] != expect:
                continue
            self.ser.write(b"\x00")
            self.ser.flush()
            ready = self._read(1, 15.0)
            if ready == b"\x55":
                return
        where = f"{header:02X} {code:02X}"
        raise IOError(f"CM11A did not accept {where}. Check the cable and that the interface is powered.")

    def _upload(self) -> list[str]:
        self.ser.write(b"\xc3")
        self.ser.flush()
        count_byte = self._read(1, 2.0)
        if not count_byte:
            return []
        count = min(count_byte[0], 20)
        payload = self._read(count, 2.0) if count else b""
        if not payload:
            return []
        return decode_upload(payload)

    def _read(self, count: int, seconds: float) -> bytes:
        old = self.ser.timeout
        self.ser.timeout = max(0.05, seconds)
        try:
            data = bytearray()
            deadline = time.monotonic() + seconds
            while len(data) < count and time.monotonic() < deadline:
                chunk = self.ser.read(count - len(data))
                if not chunk:
                    break
                data += chunk
            return bytes(data)
        finally:
            self.ser.timeout = old


def open_cm11a(port_name: str, house: str = "A") -> CM11A:
    import serial

    ser = serial.Serial(
        port=port_name,
        baudrate=4800,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=0.2,
        write_timeout=2,
        rtscts=False,
        dsrdtr=False,
    )
    device = CM11A(ser, house=house, port=port_name)
    if not device.set_clock(house):
        # Leave the port open. The interface keeps asking with 0xA5 and poll() will retry.
        pass
    return device


def describe_send(house: str, unit: int | None, function: str) -> str:
    if unit is None:
        return f"{house} {function}"
    return f"{address_code(house, unit)} {function}"
