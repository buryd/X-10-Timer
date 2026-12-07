"""X10 house, unit, and function coding for the CM11A and CM17A.

House and unit codes are not binary. The map below is the one in X10's
CM11A protocol: A and unit 1 are 0110, not 0000. The worked example in that
spec is address A1 = 0x66 with header 0x04.
"""

from __future__ import annotations

from datetime import datetime

# Column shared by house letters A-P and unit numbers 1-16.
_NIBBLES = (
    0b0110,  # A / 1
    0b1110,  # B / 2
    0b0010,  # C / 3
    0b1010,  # D / 4
    0b0001,  # E / 5
    0b1001,  # F / 6
    0b0101,  # G / 7
    0b1101,  # H / 8
    0b0111,  # I / 9
    0b1111,  # J / 10
    0b0011,  # K / 11
    0b1011,  # L / 12
    0b0000,  # M / 13
    0b1000,  # N / 14
    0b0100,  # O / 15
    0b1100,  # P / 16
)

HOUSES = tuple("ABCDEFGHIJKLMNOP")

FUNCTIONS = {
    "all_units_off": 0b0000,
    "all_lights_on": 0b0001,
    "on": 0b0010,
    "off": 0b0011,
    "dim": 0b0100,
    "bright": 0b0101,
    "all_lights_off": 0b0110,
    "extended": 0b0111,
}

FUNCTION_LABELS = {
    "all_units_off": "ALL UNITS OFF",
    "all_lights_on": "ALL LIGHTS ON",
    "on": "ON",
    "off": "OFF",
    "dim": "DIM",
    "bright": "BRIGHT",
    "all_lights_off": "ALL LIGHTS OFF",
    "extended": "EXTENDED",
}

HOUSE_ONLY = frozenset({"all_units_off", "all_lights_on", "all_lights_off"})

# CM17A Firecracker house byte for units 1-8. Units 9-16 set bit 2 (add 0x04).
# These match X10's CM17A data table (A1 ON = 0x60 0x00).
_CM17_HOUSE = {
    "A": 0x60, "B": 0x70, "C": 0x40, "D": 0x50,
    "E": 0x80, "F": 0x90, "G": 0xA0, "H": 0xB0,
    "I": 0xE0, "J": 0xF0, "K": 0xC0, "L": 0xD0,
    "M": 0x00, "N": 0x10, "O": 0x20, "P": 0x30,
}

# Second byte for ON, units 1-8. Units 9-16 reuse these. OFF is this value | 0x20.
_CM17_UNIT_ON = {
    1: 0x00, 2: 0x10, 3: 0x08, 4: 0x18,
    5: 0x40, 6: 0x50, 7: 0x48, 8: 0x58,
}

# House-wide CM17A commands. Bright/dim match the CM17A table (0x88 / 0x98).
# The three "all" commands are the Firecracker command set used by BottleRocket.
_CM17_COMMAND = {
    "bright": 0x88,
    "dim": 0x98,
    "all_units_off": 0x80,
    "all_lights_on": 0x90,
    "all_lights_off": 0xA0,
}

_NIBBLE_INDEX = {value: index for index, value in enumerate(_NIBBLES)}


def house_nibble(house: str) -> int:
    letter = str(house).strip().upper()
    if letter not in HOUSES:
        raise ValueError(f"House code must be A-P, not {house!r}")
    return _NIBBLES[ord(letter) - ord("A")]


def unit_nibble(unit: int) -> int:
    number = int(unit)
    if not 1 <= number <= 16:
        raise ValueError(f"Unit code must be 1-16, not {unit!r}")
    return _NIBBLES[number - 1]


def address_code(house: str, unit: int) -> str:
    return f"{str(house).strip().upper()}{int(unit)}"


def address_byte(house: str, unit: int) -> int:
    return (house_nibble(house) << 4) | unit_nibble(unit)


def function_byte(house: str, function: str) -> int:
    try:
        code = FUNCTIONS[function]
    except KeyError as exc:
        raise ValueError(f"Unknown X10 function {function!r}") from exc
    return (house_nibble(house) << 4) | code


def cm11_header(dims: int = 0, function: bool = False, extended: bool = False) -> int:
    """CM11A header byte.

    Top 5 bits are the dim/bright count (0-22). Bit 2 is always 1.
    Bit 1 is 1 when the following byte is a function. Bit 0 is 1 for extended.
    Address A1 uses 0x04. A Dim of 16 uses 0x86, per the CM11A spec.
    """
    count = max(0, min(22, int(dims)))
    header = (count << 3) | 0x04
    if function:
        header |= 0x02
    if extended:
        header |= 0x01
    return header


def format_address_byte(value: int) -> str:
    house_index = _NIBBLE_INDEX.get((value >> 4) & 0x0F)
    unit_index = _NIBBLE_INDEX.get(value & 0x0F)
    if house_index is None or unit_index is None:
        return f"code {value:02X}"
    return f"{HOUSES[house_index]}{unit_index + 1}"


def decode_function_byte(value: int) -> tuple[str, str]:
    house_index = _NIBBLE_INDEX.get((value >> 4) & 0x0F)
    house = HOUSES[house_index] if house_index is not None else "?"
    low = value & 0x0F
    for name, code in FUNCTIONS.items():
        if code == low:
            return house, FUNCTION_LABELS[name]
    return house, f"function {low:04b}"


def decode_upload(payload: bytes) -> list[str]:
    """Decode a CM11A upload buffer (bytes after the 0xC3 ack, excluding the length).

    Byte 0 is the function/address mask. Following bytes are address or function
    codes. A dim, bright, or extended function consumes extra level bytes that
    are not counted by the mask, matching section 4 of the CM11A protocol.
    """
    if len(payload) < 2:
        return []
    mask = payload[0]
    data = payload[1:]
    index = 0
    notes: list[str] = []
    for bit in range(8):
        if index >= len(data):
            break
        value = data[index]
        index += 1
        if not (mask & (1 << bit)):
            notes.append("Heard " + format_address_byte(value))
            continue
        house, label = decode_function_byte(value)
        if label in ("DIM", "BRIGHT") and index < len(data):
            level = data[index]
            index += 1
            percent = round(level / 210 * 100)
            notes.append(f"Heard {house} {label} {percent}%")
        elif label == "EXTENDED" and index + 1 < len(data):
            index += 2
            notes.append(f"Heard {house} EXTENDED")
        else:
            notes.append(f"Heard {house} {label}")
    return notes


def build_clock_packet(when: datetime, house: str = "A") -> bytes:
    """Seven-byte CM11A clock set, header 0x9B plus six data bytes.

    Minutes are 0-119 (the extra 60 marks an odd hour). Hours are hour//2.
    Day of year starts at 0 on January 1. Sunday is bit 0 of the day mask,
    which is the encoding Heyu and ActiveHome have used for years.

    The low flags purge EEPROM timers (bit 0) and clear the battery timer
    (bit 2). Purge matters: a CM11A previously loaded by ActiveHome would
    otherwise fire its own old schedule in addition to this program.
    """
    if when.tzinfo is not None:
        when = when.astimezone().replace(tzinfo=None)
    minute = when.minute + 60 * (when.hour % 2)
    hour = when.hour // 2
    year_day = when.timetuple().tm_yday - 1
    sunday_based = (when.weekday() + 1) % 7
    day_byte = (((year_day >> 8) & 0x01) << 7) | (1 << sunday_based)
    flags = (house_nibble(house) << 4) | 0x05
    return bytes((
        0x9B,
        when.second & 0xFF,
        minute & 0xFF,
        hour & 0xFF,
        year_day & 0xFF,
        day_byte & 0xFF,
        flags & 0xFF,
    ))


def cm19_packet(house: str, unit: int | None, function: str) -> bytes:
    """Five-byte CM19A USB radio packet.

    Byte 0 is 0x20. Bytes 1 and 3 are the CM17A house and command bytes.
    Bytes 2 and 4 are their complements. A1 ON is 20 60 9F 00 FF.
    """
    frame = cm17_frame(house, unit, function)
    house_byte = frame[2]
    data_byte = frame[3]
    return bytes((0x20, house_byte, house_byte ^ 0xFF, data_byte, data_byte ^ 0xFF))


def cm17_frame(house: str, unit: int | None, function: str) -> bytes:
    """40-bit CM17A frame: header 0xD5 0xAA, two data bytes, footer 0xAD."""
    house_byte = _CM17_HOUSE[str(house).strip().upper()]
    if function in _CM17_COMMAND and function not in ("on", "off"):
        data = _CM17_COMMAND[function]
    elif function in ("on", "off"):
        if unit is None:
            raise ValueError("ON and OFF need a unit code")
        number = int(unit)
        if not 1 <= number <= 16:
            raise ValueError(f"Unit code must be 1-16, not {unit!r}")
        if number >= 9:
            house_byte |= 0x04
        data = _CM17_UNIT_ON[((number - 1) % 8) + 1]
        if function == "off":
            data |= 0x20
    else:
        raise ValueError(f"CM17A cannot send {function!r}")
    return bytes((0xD5, 0xAA, house_byte, data, 0xAD))
