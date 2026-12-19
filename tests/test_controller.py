import pytest

from twin_gamepad import ecodes as E
from twin_gamepad.controller import Controller
from twin_gamepad.mapping import AxisMap, kernel_profile, standard_profile
from twin_gamepad.protocol import GamepadLayout

from .conftest import GAMEPAD_DESC, make_report

KEY, ABS = E.EV_KEY, E.EV_ABS


@pytest.fixture
def layout():
    return GamepadLayout.from_descriptor(GAMEPAD_DESC)


def ctl(layout, mapping=None):
    c = Controller(layout, mapping or kernel_profile(), 1)
    c.initial_events()
    return c


def test_kernel_capabilities(layout):
    caps = ctl(layout).capabilities()
    assert caps.keys == tuple(range(0x130, 0x13F))
    codes = [a.code for a in caps.abs]
    assert codes == [E.ABS["ABS_X"], E.ABS["ABS_Y"], E.ABS["ABS_Z"], E.ABS["ABS_RZ"],
                     E.ABS["ABS_BRAKE"], E.ABS["ABS_GAS"], E.ABS["ABS_HAT0X"], E.ABS["ABS_HAT0Y"]]
    assert caps.abs[0].minimum == 0 and caps.abs[0].maximum == 255
    assert caps.abs[-1].minimum == -1 and caps.abs[-1].maximum == 1


def test_standard_profile_axes(layout):
    caps = ctl(layout, standard_profile()).capabilities()
    codes = [a.code for a in caps.abs][:6]
    assert codes == [E.ABS["ABS_X"], E.ABS["ABS_Y"], E.ABS["ABS_RX"], E.ABS["ABS_RY"], E.ABS["ABS_Z"], E.ABS["ABS_RZ"]]


def test_no_events_for_idle_or_repeated_reports(layout):
    c = ctl(layout)
    st = layout.decode(make_report())
    first = c.update(st)
    # Brake/Accelerator rest at 0 while neutral seeds the midpoint
    assert set(first) == {(ABS, E.ABS["ABS_BRAKE"], 0), (ABS, E.ABS["ABS_GAS"], 0)}
    assert c.update(st) == []
    assert c.update(layout.decode(make_report())) == []


def test_button_press_release(layout):
    c = ctl(layout)
    c.update(layout.decode(make_report()))
    assert c.update(layout.decode(make_report(buttons=[1]))) == [(KEY, 0x130, 1)]
    assert c.update(layout.decode(make_report(buttons=[1]))) == []
    assert c.update(layout.decode(make_report())) == [(KEY, 0x130, 0)]


def test_hat_axes(layout):
    c = ctl(layout)
    c.update(layout.decode(make_report()))
    ev = c.update(layout.decode(make_report(hat=3)))
    assert set(ev) == {(ABS, E.ABS["ABS_HAT0X"], 1), (ABS, E.ABS["ABS_HAT0Y"], 1)}
    ev = c.update(layout.decode(make_report(hat=2)))
    assert ev == [(ABS, E.ABS["ABS_HAT0Y"], 0)]


def test_hat_buttons(layout):
    m = kernel_profile()
    m.hat_mode = "buttons"
    c = ctl(layout, m)
    assert E.KEYS["BTN_DPAD_UP"] in c.capabilities().keys
    c.update(layout.decode(make_report()))
    ev = c.update(layout.decode(make_report(hat=7)))
    assert set(ev) == {(KEY, E.KEYS["BTN_DPAD_UP"], 1), (KEY, E.KEYS["BTN_DPAD_LEFT"], 1)}


def test_axis_invert_and_deadzone(layout):
    m = kernel_profile()
    m.axes["Y"] = AxisMap(E.ABS["ABS_Y"], invert=True)
    m.deadzone = 5
    c = ctl(layout, m)
    c.update(layout.decode(make_report()))
    assert c.update(layout.decode(make_report(x=131))) == []  # inside dead zone
    assert c.update(layout.decode(make_report(y=0))) == [(ABS, E.ABS["ABS_Y"], 255)]


def test_neutral_releases_everything(layout):
    c = ctl(layout)
    c.update(layout.decode(make_report(buttons=[2, 5], hat=0, x=0)))
    ev = set(c.neutral())
    assert (KEY, 0x131, 0) in ev and (KEY, 0x134, 0) in ev
    assert (ABS, E.ABS["ABS_X"], 128) in ev and (ABS, E.ABS["ABS_HAT0Y"], 0) in ev
