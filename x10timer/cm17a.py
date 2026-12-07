"""CM17A Firecracker. One-way 310 MHz radio, clocked on RTS and DTR.

The dongle is powered by those two handshake lines. At least one must stay
high or it resets and forgets the frame. A logical 1 is RTS high / DTR low.
A logical 0 is RTS low / DTR high. Standby is both high.

This path needs a TM751 or RR501 transceiver plugged in somewhere on the
house wiring. In a ham shack the powerline CM11A is the better choice:
310 MHz sits next to a lot of RF.
"""

from __future__ import annotations

import sys
import time

from x10timer.codes import cm17_frame


class CM17A:
    kind = "cm17a"
    live = True

    def __init__(self, ser, port: str = ""):
        self.ser = ser
        self.port = port
        self.label = f"CM17A {port}".strip()

    def send(self, house: str, unit: int | None, function: str, steps: int = 0) -> None:
        count = 1
        if function in ("dim", "bright"):
            # Each frame is about 5%. CM11A steps are 1/22 of full scale.
            count = max(1, min(22, int(steps or 1)))
        precise = _fast_timer(True)
        try:
            for index in range(count):
                self._send_frame(cm17_frame(house, unit, function))
                if index + 1 < count:
                    time.sleep(0.3)
        finally:
            if precise:
                _fast_timer(False)

    def poll(self) -> list[str]:
        return []

    def close(self) -> None:
        try:
            self.ser.rts = True
            self.ser.dtr = True
        except Exception:
            pass
        try:
            self.ser.close()
        except Exception:
            pass

    def _send_frame(self, frame: bytes) -> None:
        # Both low resets the decoder and drops its power. Bring it back and let it settle.
        self.ser.rts = False
        self.ser.dtr = False
        time.sleep(0.01)
        self.ser.rts = True
        self.ser.dtr = True
        time.sleep(0.04)
        for value in frame:
            mask = 0x80
            while mask:
                if value & mask:
                    # Logical 1. Drop only DTR so the pair never passes through both-low.
                    self.ser.dtr = False
                else:
                    self.ser.rts = False
                time.sleep(0.0012)
                self.ser.rts = True
                self.ser.dtr = True
                time.sleep(0.0012)
                mask >>= 1
        time.sleep(0.05)

    def set_clock(self, house: str = "A") -> bool:
        return True


def open_cm17a(port_name: str) -> CM17A:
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
    ser.rts = True
    ser.dtr = True
    return CM17A(ser, port=port_name)


def _fast_timer(enable: bool) -> bool:
    """Ask Windows for a 1 ms sleep. The default 15 ms tick still works, just slower."""
    if sys.platform != "win32":
        return False
    try:
        if enable:
            ctypes_windll().timeBeginPeriod(1)
        else:
            ctypes_windll().timeEndPeriod(1)
        return True
    except Exception:
        return False


def ctypes_windll():
    import ctypes
    return ctypes.windll.winmm
