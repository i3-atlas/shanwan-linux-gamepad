"""System report: everything needed to debug the receiver in one text."""

from __future__ import annotations

import os
import platform
from pathlib import Path

from .device import PRODUCT_ID, VENDOR_ID, find_receiver_nodes
from .hid_descriptor import describe, parse_descriptor
from .protocol import GamepadLayout, NotAGamepadError


def _access(path: Path) -> str:
    if not path.exists():
        return "missing"
    try:
        st = path.stat()
        mode = oct(st.st_mode & 0o777)
        owner = f"uid={st.st_uid} gid={st.st_gid}"
    except OSError as exc:
        return f"stat failed: {exc}"
    r = "r" if os.access(path, os.R_OK) else "-"
    w = "w" if os.access(path, os.W_OK) else "-"
    return f"{mode} {owner} (you: {r}{w})"


def _input_nodes_for(sysfs: Path, vendor: int, product: int) -> list[str]:
    out = []
    base = sysfs / "class" / "input"
    if not base.is_dir():
        return out
    for dev in sorted(base.glob("input*")):
        try:
            v = int((dev / "id" / "vendor").read_text(), 16)
            p = int((dev / "id" / "product").read_text(), 16)
            name = (dev / "name").read_text().strip()
            phys = (dev / "phys").read_text().strip() if (dev / "phys").exists() else ""
        except (OSError, ValueError):
            continue
        if (v, p) != (vendor, product):
            continue
        handlers = sorted(c.name for c in dev.iterdir() if c.name.startswith(("event", "js")))
        out.append(f"{dev.name}: {name!r} phys={phys} nodes={handlers}")
    return out


def report(sysfs_root: str = "/sys", dev_root: str = "/dev", vendor: int = VENDOR_ID, product: int = PRODUCT_ID) -> str:
    sysfs = Path(sysfs_root)
    lines = [
        f"kernel: {platform.release()}",
        f"python: {platform.python_version()}",
        f"uid/gid: {os.getuid() if hasattr(os, 'getuid') else '?'}/{os.getgid() if hasattr(os, 'getgid') else '?'}",
        f"/dev/uinput: {_access(Path(dev_root) / 'uinput')}",
    ]
    try:
        mods = Path("/proc/modules").read_text().split("\n")
        loaded = {m.split()[0] for m in mods if m}
        for m in ("uinput", "hid_betopff", "usbhid", "hid_generic"):
            lines.append(f"module {m}: {'loaded' if m in loaded else 'not loaded (or built-in)'}")
    except OSError:
        lines.append("/proc/modules: unavailable")
    groups = find_receiver_nodes(sysfs_root, dev_root, vendor, product)
    lines.append("")
    if not groups:
        lines.append(f"no hidraw node for {vendor:04x}:{product:04x} found")
    for key, nodes in groups.items():
        lines.append(f"receiver {key}: {len(nodes)} hidraw interface(s)")
        for n in nodes:
            lines.append(f"- {n.name}: interface {n.interface} driver={n.driver} name={n.hid_name!r}")
            lines.append(f"  {n.devnode}: {_access(n.devnode)}")
            try:
                desc = n.read_descriptor()
            except OSError as exc:
                lines.append(f"  descriptor: unreadable ({exc})")
                continue
            lines.append(f"  descriptor ({len(desc)} bytes): {desc.hex(' ')}")
            try:
                lines.extend("  " + ln for ln in describe(parse_descriptor(desc)).splitlines())
                layout = GamepadLayout.from_descriptor(desc)
                lines.append(
                    f"  -> gamepad interface: {layout.report_length}-byte reports, "
                    f"{len(layout.buttons)} buttons, hat={layout.hat is not None}, axes={layout.axis_names}"
                )
            except NotAGamepadError:
                lines.append("  -> not a gamepad interface")
            except ValueError as exc:
                lines.append(f"  -> descriptor parse error: {exc}")
    lines.append("")
    lines.append("kernel input devices with the same IDs:")
    lines.extend("  " + s for s in _input_nodes_for(sysfs, vendor, product) or ["  none"])
    return "\n".join(lines)
