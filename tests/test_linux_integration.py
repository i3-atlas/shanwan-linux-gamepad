"""Kernel integration tests: real /dev/uinput, real select(), real evdev nodes.

The receiver itself is emulated: each hidraw node is replaced by a
SOCK_SEQPACKET socket (one read() = one packet, like hidraw) and reports are
synthesised from the real descriptor. Requires Linux with write access to
/dev/uinput and read access to /dev/input/event* (typically root);
skipped otherwise.
"""

from __future__ import annotations

import os
import socket
import struct
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or not os.access("/dev/uinput", os.W_OK),
    reason="needs Linux with writable /dev/uinput",
)

from twin_gamepad import ecodes as E  # noqa: E402
from twin_gamepad.controller import Controller  # noqa: E402
from twin_gamepad.hid_reader import HidrawReader  # noqa: E402
from twin_gamepad.mapping import kernel_profile  # noqa: E402
from twin_gamepad.protocol import GamepadLayout  # noqa: E402
from twin_gamepad.service import ServiceConfig, TwinGamepadService  # noqa: E402
from twin_gamepad.uinput import INPUT_EVENT  # noqa: E402
from twin_gamepad.virtual_gamepad import Identity, UInputGamepad  # noqa: E402

from .conftest import GAMEPAD_DESC, make_report  # noqa: E402


def read_events(fd: int, timeout: float = 1.0) -> list[tuple[int, int, int]]:
    out = []
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            data = os.read(fd, INPUT_EVENT.size * 64)
        except BlockingIOError:
            if out and out[-1][0] == E.EV_SYN:
                break
            time.sleep(0.01)
            continue
        for i in range(0, len(data), INPUT_EVENT.size):
            _, _, t, c, v = INPUT_EVENT.unpack_from(data, i)
            out.append((t, c, v))
    return [e for e in out if e[0] != E.EV_SYN]


def _bitmask(text: str) -> set[int]:
    bits = set()
    for word_idx, word in enumerate(reversed(text.split())):
        val = int(word, 16)
        for b in range(64):
            if val >> b & 1:
                bits.add(word_idx * 64 + b)
    return bits


def test_uinput_device_as_seen_by_kernel():
    layout = GamepadLayout.from_descriptor(GAMEPAD_DESC)
    caps = Controller(layout, kernel_profile(), 1).capabilities()
    pad = UInputGamepad(Identity("Twin Gamepad Test", phys="twin-gamepad/test"), caps)
    try:
        sysdir = Path("/sys/devices/virtual/input") / pad._ui.sysname
        assert (sysdir / "name").read_text().strip() == "Twin Gamepad Test"
        assert (sysdir / "id" / "vendor").read_text().strip() == "20bc"
        assert (sysdir / "id" / "product").read_text().strip() == "5500"
        assert (sysdir / "phys").read_text().strip() == "twin-gamepad/test"
        assert set(caps.keys) <= _bitmask((sysdir / "capabilities" / "key").read_text())
        assert {a.code for a in caps.abs} == _bitmask((sysdir / "capabilities" / "abs").read_text())
        assert pad.device_path and pad.device_path.startswith("/dev/input/event")
        # EVIOCGABS(ABS_X): value, min, max, fuzz, flat, resolution
        import fcntl

        fd = os.open(pad.device_path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            req = (2 << 30) | (24 << 16) | (ord("E") << 8) | (0x40 + E.ABS["ABS_X"])
            absinfo = struct.unpack("6i", fcntl.ioctl(fd, req, bytes(24)))
            assert absinfo[:3] == (128, 0, 255)
        finally:
            os.close(fd)
    finally:
        pad.close()
    assert not (Path("/sys/devices/virtual/input") / pad._ui.sysname).exists()


def test_end_to_end_two_pads_and_unplug(tmp_path):
    from .conftest import FakeHidrawTree

    tree = FakeHidrawTree(tmp_path)
    tree.add("hidraw4", phys="usb-x/input0")
    tree.add("hidraw5", phys="usb-x/input1")
    peers: dict[str, socket.socket] = {}
    locals_: list[socket.socket] = []

    def open_reader(path: str) -> HidrawReader:
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        a.setblocking(False)
        peers[Path(path).name] = b
        locals_.append(a)
        return HidrawReader(path, opener=lambda *_: os.dup(a.fileno()))

    svc = TwinGamepadService(
        ServiceConfig(sysfs_root=str(tree.sys), dev_root=str(tree.dev)), open_reader=open_reader
    )
    try:
        svc.poll_once(0)
        assert set(svc.sinks) == {1, 2}
        fds = {p: os.open(s.device_path, os.O_RDONLY | os.O_NONBLOCK) for p, s in svc.sinks.items()}
        try:
            peers["hidraw4"].send(make_report(buttons=[1]))
            peers["hidraw5"].send(make_report(buttons=[2], x=0, hat=0))
            for _ in range(3):
                svc.poll_once(0.1)
            ev1, ev2 = read_events(fds[1]), read_events(fds[2])
            assert (E.EV_KEY, 0x130, 1) in ev1 and not any(c == 0x131 for _, c, _ in ev1)
            assert (E.EV_KEY, 0x131, 1) in ev2 and (E.EV_ABS, E.ABS["ABS_X"], 0) in ev2
            assert (E.EV_ABS, E.ABS["ABS_HAT0Y"], -1) in ev2
            # duplicate report -> no events
            peers["hidraw4"].send(make_report(buttons=[1]))
            svc.poll_once(0.1)
            assert read_events(fds[1], 0.2) == []
            # unplug: peer closes -> EOF -> neutral events, virtual pads kept
            for s in peers.values():
                s.close()
            tree.remove("hidraw4")
            tree.remove("hidraw5")
            svc.poll_once(0.1)
            ev1, ev2 = read_events(fds[1]), read_events(fds[2])
            assert (E.EV_KEY, 0x130, 0) in ev1
            assert (E.EV_KEY, 0x131, 0) in ev2 and (E.EV_ABS, E.ABS["ABS_X"], 128) in ev2
            assert svc.slots == {} and set(svc.sinks) == {1, 2}
        finally:
            for fd in fds.values():
                os.close(fd)
    finally:
        svc.close()
        for s in locals_:
            s.close()


def test_capture_with_real_select(tmp_path, monkeypatch):
    import io
    import threading

    from twin_gamepad import capture as cap
    from twin_gamepad.device import find_receiver_nodes

    from .conftest import FakeHidrawTree

    tree = FakeHidrawTree(tmp_path)
    tree.add("hidraw4", phys="usb-x/input0")
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    a.setblocking(False)
    monkeypatch.setattr(cap, "HidrawReader", lambda path: HidrawReader(path, opener=lambda *_: os.dup(a.fileno())))
    nodes = [n for ns in find_receiver_nodes(tree.sys, tree.dev).values() for n in ns]

    def feed():
        time.sleep(0.1)
        b.send(make_report())
        b.send(make_report(buttons=[5]))

    threading.Thread(target=feed).start()
    out, console = io.StringIO(), io.StringIO()
    counts = cap.capture(nodes, 0.5, out, console=console)
    a.close(); b.close()
    assert counts == {"hidraw4": 2}
    header, records = cap.json.loads(out.getvalue().splitlines()[0]), [cap.json.loads(x) for x in out.getvalue().splitlines()[1:]]
    analyses, _ = cap.analyze_records(header, records)
    assert analyses["hidraw4"].buttons_seen == {5}
    assert "[10]" in console.getvalue()  # changed byte highlighted
