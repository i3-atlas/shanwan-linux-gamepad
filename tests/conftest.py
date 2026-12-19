from __future__ import annotations

import collections
import errno
from pathlib import Path

import pytest

from twin_gamepad.hid_descriptor import parse_hex
from twin_gamepad.hid_reader import DeviceGone

FIXTURES = Path(__file__).parent / "fixtures"

# Real descriptor of interfaces 0 and 1 of the 20bc:5500 receiver (123 bytes).
GAMEPAD_DESC = parse_hex((FIXTURES / "descriptor_if0.hex").read_text())

# SYNTHETIC stand-in for interface 2 (the real 101-byte descriptor was not
# captured yet): a consumer-control collection with a report ID.
CONSUMER_DESC = parse_hex("05 0c 09 01 a1 01 85 01 19 00 2a 3c 02 15 00 26 3c 02 75 10 95 01 81 00 c0")


def make_report(buttons=(), hat=None, x=0x80, y=0x80, z=0x80, rz=0x80, brake=0, accel=0, pad_bit=0, hat_null=0x0F) -> bytes:
    """Build a report following the *descriptor* layout (synthetic, not captured)."""
    bits = 0
    for b in buttons:
        bits |= 1 << (b - 1)
    bits |= pad_bit << 15
    hat_val = hat_null if hat is None else hat
    return bytes([bits & 0xFF, bits >> 8, hat_val & 0x0F, x, y, z, rz, brake, accel])


class FakeHidrawTree:
    """Creates a fake /sys/class/hidraw tree."""

    def __init__(self, root: Path):
        self.sys = root / "sys"
        self.dev = root / "dev"
        (self.sys / "class" / "hidraw").mkdir(parents=True)
        self.dev.mkdir()

    def add(self, name: str, *, vid=0x20BC, pid=0x5500, phys="usb-0000:00:14.0-2/input0",
            desc=GAMEPAD_DESC, driver="hid-betopff", hid_name="Twin USB Joystick"):
        d = self.sys / "class" / "hidraw" / name / "device"
        d.mkdir(parents=True)
        (d / "uevent").write_text(
            f"DRIVER={driver}\nHID_ID=0003:{vid:08X}:{pid:08X}\nHID_NAME={hid_name}\n"
            f"HID_PHYS={phys}\nHID_UNIQ=\nMODALIAS=hid:b0003g0001v{vid:08X}p{pid:08X}\n"
        )
        (d / "report_descriptor").write_bytes(desc)
        (self.dev / name).touch()

    def remove(self, name: str):
        import shutil

        shutil.rmtree(self.sys / "class" / "hidraw" / name)
        (self.dev / name).unlink()


class FakeReader:
    """Stands in for HidrawReader; reports are queued per device path."""

    registry: dict[str, "FakeReader"] = {}

    def __init__(self, path: str, **_):
        self.path = path
        self.queue: collections.deque[bytes] = collections.deque()
        self.gone = False
        self.closed = False
        FakeReader.registry[path] = self

    def fileno(self):
        return id(self)

    def read_reports(self, limit=256):
        if self.gone:
            raise DeviceGone(errno.ENODEV, f"{self.path}: gone")
        out = list(self.queue)
        self.queue.clear()
        return out

    def close(self):
        self.closed = True


def fake_wait(readers, timeout):
    return [r for r in readers if r.queue or r.gone]


@pytest.fixture
def tree(tmp_path):
    return FakeHidrawTree(tmp_path)


@pytest.fixture(autouse=True)
def _reset_registry():
    FakeReader.registry.clear()
    yield
