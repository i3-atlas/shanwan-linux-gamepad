"""Linux input event codes (subset of <linux/input-event-codes.h>).

Kept local: the project talks to uinput directly (see uinput.py) and has
no third-party dependency.
"""

EV_SYN = 0x00
EV_KEY = 0x01
EV_ABS = 0x03
SYN_REPORT = 0

BUS_USB = 0x03
BUS_VIRTUAL = 0x06

KEYS: dict[str, int] = {
    # BTN_GAMEPAD block (what hid-input assigns to buttons 1..15 of a Gamepad)
    "BTN_SOUTH": 0x130, "BTN_A": 0x130,
    "BTN_EAST": 0x131, "BTN_B": 0x131,
    "BTN_C": 0x132,
    "BTN_NORTH": 0x133, "BTN_X": 0x133,
    "BTN_WEST": 0x134, "BTN_Y": 0x134,
    "BTN_Z": 0x135,
    "BTN_TL": 0x136,
    "BTN_TR": 0x137,
    "BTN_TL2": 0x138,
    "BTN_TR2": 0x139,
    "BTN_SELECT": 0x13A,
    "BTN_START": 0x13B,
    "BTN_MODE": 0x13C,
    "BTN_THUMBL": 0x13D,
    "BTN_THUMBR": 0x13E,
    # BTN_JOYSTICK block
    "BTN_TRIGGER": 0x120,
    "BTN_THUMB": 0x121,
    "BTN_THUMB2": 0x122,
    "BTN_TOP": 0x123,
    "BTN_TOP2": 0x124,
    "BTN_PINKIE": 0x125,
    "BTN_BASE": 0x126,
    "BTN_BASE2": 0x127,
    "BTN_BASE3": 0x128,
    "BTN_BASE4": 0x129,
    "BTN_BASE5": 0x12A,
    "BTN_BASE6": 0x12B,
    # D-pad as buttons
    "BTN_DPAD_UP": 0x220,
    "BTN_DPAD_DOWN": 0x221,
    "BTN_DPAD_LEFT": 0x222,
    "BTN_DPAD_RIGHT": 0x223,
}
KEYS.update({f"BTN_TRIGGER_HAPPY{i}": 0x2C0 + i - 1 for i in range(1, 41)})

ABS: dict[str, int] = {
    "ABS_X": 0x00,
    "ABS_Y": 0x01,
    "ABS_Z": 0x02,
    "ABS_RX": 0x03,
    "ABS_RY": 0x04,
    "ABS_RZ": 0x05,
    "ABS_THROTTLE": 0x06,
    "ABS_RUDDER": 0x07,
    "ABS_WHEEL": 0x08,
    "ABS_GAS": 0x09,
    "ABS_BRAKE": 0x0A,
    "ABS_HAT0X": 0x10,
    "ABS_HAT0Y": 0x11,
}

KEY_NAMES: dict[int, str] = {}
for _n, _c in KEYS.items():
    KEY_NAMES.setdefault(_c, _n)
ABS_NAMES: dict[int, str] = {c: n for n, c in ABS.items()}


def key_code(name: str) -> int:
    try:
        return KEYS[name.upper()]
    except KeyError:
        raise ValueError(f"unknown key/button code: {name}") from None


def abs_code(name: str) -> int:
    try:
        return ABS[name.upper()]
    except KeyError:
        raise ValueError(f"unknown absolute axis code: {name}") from None
