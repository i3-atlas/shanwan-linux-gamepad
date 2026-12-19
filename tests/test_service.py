"""Service tests with a fake sysfs tree, fake hidraw readers and recording sinks.

These exercise discovery, controller separation, simultaneous use,
disconnection and reconnection logic. They do NOT involve real hardware.
"""

import pytest

from twin_gamepad import ecodes as E
from twin_gamepad.service import ServiceConfig, TwinGamepadService
from twin_gamepad.virtual_gamepad import RecordingGamepad

from .conftest import CONSUMER_DESC, FakeReader, fake_wait, make_report

KEY = E.EV_KEY
P = "usb-0000:00:14.0-2"


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


@pytest.fixture
def setup(tree):
    tree.add("hidraw4", phys=f"{P}/input0")
    tree.add("hidraw5", phys=f"{P}/input1")
    tree.add("hidraw6", phys=f"{P}/input2", desc=CONSUMER_DESC, hid_name="Twin USB Joystick")
    sinks = {}

    def make_sink(identity, caps):
        s = RecordingGamepad(identity, caps)
        sinks[identity.name] = s
        return s

    clock = Clock()
    svc = TwinGamepadService(
        ServiceConfig(sysfs_root=str(tree.sys), dev_root=str(tree.dev), rescan_interval=1.0),
        open_reader=FakeReader, make_sink=make_sink, wait=fake_wait, clock=clock,
    )
    return svc, sinks, tree, clock


def reader(tree, name):
    return FakeReader.registry[str(tree.dev / name)]


def test_two_players_created_interface2_drained(setup):
    """Interface 2 is not a player, but must be kept open: the real receiver
    sends no gamepad reports while its endpoint is not read."""
    svc, sinks, tree, _ = setup
    svc.poll_once(0)
    assert sorted(sinks) == ["Twin Gamepad P1", "Twin Gamepad P2"]
    aux = reader(tree, "hidraw6")
    aux.queue.append(bytes([2, 0, 0, 0]))
    svc.poll_once(0)
    assert not aux.queue and svc.stats["aux"] == 1
    assert all(s.frames == [] for s in sinks.values())
    aux.gone = True
    svc.poll_once(0)
    assert svc.slots == {} and aux.closed and reader(tree, "hidraw4").closed
    ident = sinks["Twin Gamepad P1"].identity
    assert (ident.vendor, ident.product, ident.phys) == (0x20BC, 0x5500, "twin-gamepad/player1")


def test_controllers_are_separated_and_simultaneous(setup):
    svc, sinks, tree, _ = setup
    svc.poll_once(0)
    reader(tree, "hidraw4").queue.append(make_report(buttons=[1]))
    reader(tree, "hidraw5").queue.append(make_report(buttons=[2], x=0))
    svc.poll_once(0)
    p1 = [e for f in sinks["Twin Gamepad P1"].frames for e in f]
    p2 = [e for f in sinks["Twin Gamepad P2"].frames for e in f]
    assert (KEY, 0x130, 1) in p1 and (KEY, 0x131, 1) not in p1
    assert (KEY, 0x131, 1) in p2 and (KEY, 0x130, 1) not in p2
    assert (E.EV_ABS, E.ABS["ABS_X"], 0) in p2


def test_invalid_report_counted_not_emitted(setup):
    svc, sinks, tree, _ = setup
    svc.poll_once(0)
    reader(tree, "hidraw4").queue.append(b"\x01\x02")
    svc.poll_once(0)
    assert svc.stats["invalid"] == 1
    assert sinks["Twin Gamepad P1"].frames == []


def test_disconnect_releases_and_reconnect_reuses(setup):
    svc, sinks, tree, clock = setup
    svc.poll_once(0)
    p1 = sinks["Twin Gamepad P1"]
    reader(tree, "hidraw4").queue.append(make_report(buttons=[1]))
    svc.poll_once(0)
    # unplug
    reader(tree, "hidraw4").gone = True
    tree.remove("hidraw4"); tree.remove("hidraw5"); tree.remove("hidraw6")
    svc.poll_once(0)
    assert (KEY, 0x130, 0) in p1.frames[-1]
    assert svc.slots == {}
    assert not p1.closed  # virtual pad survives
    # replug with new hidraw numbers
    tree.add("hidraw7", phys=f"{P}/input0")
    tree.add("hidraw8", phys=f"{P}/input1")
    clock.t += 5
    svc.poll_once(0)
    assert sorted(sinks) == ["Twin Gamepad P1", "Twin Gamepad P2"]
    assert sinks["Twin Gamepad P1"] is p1
    reader(tree, "hidraw7").queue.append(make_report(buttons=[3]))
    svc.poll_once(0)
    assert (KEY, 0x132, 1) in p1.frames[-1]


def test_no_keep_virtual(setup):
    svc, sinks, tree, _ = setup
    svc.config.keep_virtual = False
    svc.poll_once(0)
    reader(tree, "hidraw4").gone = True
    svc.poll_once(0)
    assert sinks["Twin Gamepad P1"].closed and svc.sinks == {}


def test_close(setup):
    svc, sinks, _, _ = setup
    svc.poll_once(0)
    svc.close()
    assert all(s.closed for s in sinks.values())
