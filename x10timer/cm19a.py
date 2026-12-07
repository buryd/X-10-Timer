"""CM19A USB radio transceiver.

The stick is USB vendor 0BC7, product 0002. It is not a COM port. Windows
has to be using WinUSB for that id before this can open it. The radio
packet is five bytes: 0x20, the CM17A house byte, its complement, the
CM17A command byte, and its complement.

The stick only transmits 310 MHz radio. A TM751 or RR501 on the house
wiring has to repeat that onto the power line for ordinary modules.
"""

from __future__ import annotations

import time

from x10timer.codes import cm19_packet

VENDOR_ID = 0x0BC7
PRODUCT_ID = 0x0002
WRITE_ENDPOINT = 0x02
READ_ENDPOINT = 0x81

# The CM19A's radio chip stays quiet until these register writes. They are
# the setup mochad uses, minus the one 0x20 frame in that list (P16 ON).
RADIO_SETUP = (
    bytes((0x80, 0x05, 0x1B, 0x14, 0x28, 0x20, 0x24, 0x29)),
    bytes((0x83, 0x03)),
    bytes((0x84, 0x37, 0x02, 0x60, 0x00, 0x00, 0x00, 0x00)),
    bytes((0x80, 0x01, 0x00, 0x14, 0x20, 0x24, 0x28, 0x29)),
    bytes((0x83, 0x02, 0x0F)),
    bytes((0x83, 0x37, 0x02, 0x60, 0x00, 0x00, 0x00, 0x00)),
    bytes((0x80, 0x05, 0x01, 0x14, 0x20, 0x24, 0x28, 0x29)),
)


class CM19A:
    kind = "cm19a"
    live = True
    port = "USB"
    label = "CM19A USB"

    def __init__(self, device):
        self.dev = device
        for payload in RADIO_SETUP:
            self._write(payload)

    def send(self, house: str, unit: int | None, function: str, steps: int = 0) -> None:
        count = 1
        # One radio burst is easy for the RR501 to miss. ON often gets
        # through and OFF does not, so each on/off goes out three times.
        bursts = 1 if function in ("dim", "bright") else 3
        if function in ("dim", "bright"):
            count = max(1, min(22, int(steps or 1)))
        packet = cm19_packet(house, unit, function)
        for index in range(count):
            for burst in range(bursts):
                self._write(packet)
                if burst + 1 < bursts:
                    time.sleep(0.5)
            if index + 1 < count:
                time.sleep(0.3)

    def _write(self, payload: bytes) -> None:
        self._drain()
        written = self.dev.write(WRITE_ENDPOINT, payload, timeout=1000)
        if written != len(payload):
            raise IOError(f"CM19A took {written} of {len(payload)} bytes")
        # The stick answers 0xFF when it has finished the radio burst.
        # The next command is dropped if that answer is still unread.
        self._wait_ack()

    def _drain(self) -> None:
        try:
            self.dev.read(READ_ENDPOINT, 8, timeout=50)
        except Exception:
            pass

    def _wait_ack(self) -> None:
        try:
            self.dev.read(READ_ENDPOINT, 8, timeout=1000)
        except Exception:
            pass

    def poll(self) -> list[str]:
        return []

    def close(self) -> None:
        try:
            import usb.util
            usb.util.dispose_resources(self.dev)
        except Exception:
            pass

    def set_clock(self, house: str = "A") -> bool:
        return True


def open_cm19a() -> CM19A:
    import usb.core

    device = usb.core.find(idVendor=VENDOR_ID, idProduct=PRODUCT_ID, backend=_backend())
    if device is None:
        raise RuntimeError(
            "CM19A not opened. Windows can see USB id 0BC7/0002, but it has no "
            "WinUSB driver yet, so this program cannot send."
        )
    try:
        if device.is_kernel_driver_active(0):
            device.detach_kernel_driver(0)
    except (NotImplementedError, ValueError, AttributeError):
        pass
    try:
        device.set_configuration()
    except usb.core.USBError:
        # Already configured. The write below is the real test.
        pass
    try:
        import usb.util
        usb.util.claim_interface(device, 0)
    except usb.core.USBError:
        pass
    return CM19A(device)


def _backend():
    try:
        import libusb_package
        import usb.backend.libusb1
        return usb.backend.libusb1.get_backend(find_library=libusb_package.find_library)
    except Exception:
        return None
