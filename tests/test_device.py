from twin_gamepad.device import enumerate_hidraw, find_receiver_nodes, parse_uevent

from .conftest import CONSUMER_DESC, GAMEPAD_DESC


def test_parse_uevent():
    d = parse_uevent("DRIVER=hid-betopff\nHID_NAME=Twin USB Joystick\nHID_PHYS=usb-x/input1\n")
    assert d["HID_NAME"] == "Twin USB Joystick" and d["HID_PHYS"] == "usb-x/input1"


def test_receiver_identified_and_grouped(tree):
    tree.add("hidraw0", vid=0x046D, pid=0xC52B, phys="usb-0000:00:14.0-1/input0")
    tree.add("hidraw12", phys="usb-0000:00:14.0-2/input2", desc=CONSUMER_DESC)
    tree.add("hidraw10", phys="usb-0000:00:14.0-2/input0")
    tree.add("hidraw11", phys="usb-0000:00:14.0-2/input1")
    assert [n.name for n in enumerate_hidraw(tree.sys, tree.dev)] == ["hidraw0", "hidraw10", "hidraw11", "hidraw12"]
    groups = find_receiver_nodes(tree.sys, tree.dev)
    assert list(groups) == ["usb-0000:00:14.0-2"]
    nodes = groups["usb-0000:00:14.0-2"]
    assert [(n.name, n.interface) for n in nodes] == [("hidraw10", 0), ("hidraw11", 1), ("hidraw12", 2)]
    assert nodes[0].driver == "hid-betopff"
    assert nodes[0].devnode == tree.dev / "hidraw10"
    assert nodes[0].read_descriptor() == GAMEPAD_DESC


def test_two_receivers(tree):
    tree.add("hidraw1", phys="usb-0000:00:14.0-2/input0")
    tree.add("hidraw2", phys="usb-0000:00:14.0-3/input0")
    assert len(find_receiver_nodes(tree.sys, tree.dev)) == 2


def test_no_sysfs(tmp_path):
    assert find_receiver_nodes(tmp_path, tmp_path) == {}
