"""Discovery of the receiver's hidraw nodes through sysfs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

VENDOR_ID = 0x20BC
PRODUCT_ID = 0x5500

_HID_ID = re.compile(r"^(?P<bus>[0-9A-Fa-f]{4}):(?P<vid>[0-9A-Fa-f]{8}):(?P<pid>[0-9A-Fa-f]{8})$")
_IFACE = re.compile(r"/input(\d+)$")


@dataclass(frozen=True)
class HidrawNode:
    name: str  # e.g. "hidraw3"
    devnode: Path  # /dev/hidraw3
    sys_dir: Path  # /sys/class/hidraw/hidraw3
    bus: int
    vendor_id: int
    product_id: int
    hid_name: str
    phys: str  # e.g. "usb-0000:00:14.0-2/input0"
    driver: str | None

    @property
    def interface(self) -> int | None:
        m = _IFACE.search(self.phys)
        return int(m.group(1)) if m else None

    @property
    def receiver_key(self) -> str:
        """Identifies the physical receiver (phys without the /inputN suffix)."""
        return _IFACE.sub("", self.phys) or self.name

    def read_descriptor(self) -> bytes:
        return (self.sys_dir / "device" / "report_descriptor").read_bytes()

    def label(self) -> str:
        return f"{self.name} (if{self.interface}, {self.driver or 'no driver'})"


def parse_uevent(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def enumerate_hidraw(sysfs_root: Path | str = "/sys", dev_root: Path | str = "/dev") -> list[HidrawNode]:
    base = Path(sysfs_root) / "class" / "hidraw"
    if not base.is_dir():
        return []
    nodes = []
    for entry in sorted(base.iterdir(), key=lambda p: _natural(p.name)):
        try:
            info = parse_uevent((entry / "device" / "uevent").read_text())
        except OSError:
            continue
        m = _HID_ID.match(info.get("HID_ID", ""))
        if not m:
            continue
        nodes.append(
            HidrawNode(
                name=entry.name,
                devnode=Path(dev_root) / entry.name,
                sys_dir=entry,
                bus=int(m["bus"], 16),
                vendor_id=int(m["vid"], 16),
                product_id=int(m["pid"], 16),
                hid_name=info.get("HID_NAME", ""),
                phys=info.get("HID_PHYS", ""),
                driver=info.get("DRIVER"),
            )
        )
    return nodes


def find_receiver_nodes(
    sysfs_root: Path | str = "/sys",
    dev_root: Path | str = "/dev",
    vendor_id: int = VENDOR_ID,
    product_id: int = PRODUCT_ID,
) -> dict[str, list[HidrawNode]]:
    """hidraw nodes of matching receivers, grouped per receiver, sorted by interface."""
    groups: dict[str, list[HidrawNode]] = {}
    for n in enumerate_hidraw(sysfs_root, dev_root):
        if n.vendor_id == vendor_id and n.product_id == product_id:
            groups.setdefault(n.receiver_key, []).append(n)
    for nodes in groups.values():
        nodes.sort(key=lambda n: (n.interface is None, n.interface or 0))
    return dict(sorted(groups.items()))


def _natural(s: str) -> tuple:
    return tuple(int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s))
