"""Decoder tests.

NOTE: reports here are SYNTHESISED from the real descriptor; no captured
report from the hardware was available yet. Real captures dropped into
tests/fixtures/captures/ are checked by test_real_captures.py.
"""

import pytest

from twin_gamepad.protocol import GamepadLayout, NotAGamepadError, ReportError

from .conftest import CONSUMER_DESC, GAMEPAD_DESC, make_report


@pytest.fixture(scope="module")
def layout():
    return GamepadLayout.from_descriptor(GAMEPAD_DESC)


def test_layout(layout):
    assert layout.report_length == 9
    assert layout.report_id == 0
    assert len(layout.buttons) == 15
    assert layout.hat is not None
    assert layout.axis_names == ("X", "Y", "Z", "Rz", "Brake", "Accelerator")


def test_neutral(layout):
    st = layout.decode(make_report())
    assert st.pressed() == []
    assert st.hat is None
    assert dict(st.axes) == {"X": 128, "Y": 128, "Z": 128, "Rz": 128, "Brake": 0, "Accelerator": 0}
    assert layout.neutral_state().axis("X") == 128


@pytest.mark.parametrize("button", range(1, 16))
def test_each_button(layout, button):
    assert layout.decode(make_report(buttons=[button])).pressed() == [button]


def test_multiple_buttons_and_padding_ignored(layout):
    st = layout.decode(make_report(buttons=[1, 8, 9, 15], pad_bit=1))
    assert st.pressed() == [1, 8, 9, 15]


@pytest.mark.parametrize(
    "hat,vec",
    [(0, (0, -1)), (1, (1, -1)), (2, (1, 0)), (3, (1, 1)), (4, (0, 1)), (5, (-1, 1)), (6, (-1, 0)), (7, (-1, -1))],
)
def test_hat(layout, hat, vec):
    st = layout.decode(make_report(hat=hat))
    assert st.hat == hat and st.hat_vector == vec


@pytest.mark.parametrize("null", [8, 0x0F])
def test_hat_null_state(layout, null):
    st = layout.decode(make_report(hat_null=null))
    assert st.hat is None and st.hat_vector == (0, 0)


def test_hat_ignores_upper_padding_nibble(layout):
    rep = bytearray(make_report(hat=2))
    rep[2] |= 0xF0
    assert layout.decode(bytes(rep)).hat == 2


def test_axes(layout):
    st = layout.decode(make_report(x=0, y=255, z=17, rz=200, brake=9, accel=250))
    assert dict(st.axes) == {"X": 0, "Y": 255, "Z": 17, "Rz": 200, "Brake": 9, "Accelerator": 250}


def test_short_report_rejected(layout):
    with pytest.raises(ReportError):
        layout.decode(make_report()[:8])


def test_long_report(layout):
    rep = make_report(buttons=[2]) + bytes(55)  # padded to 64 like the endpoint size
    assert layout.decode(rep).pressed() == [2]
    with pytest.raises(ReportError):
        layout.decode(rep, strict=True)


def test_consumer_interface_is_not_gamepad():
    with pytest.raises(NotAGamepadError):
        GamepadLayout.from_descriptor(CONSUMER_DESC)


def test_report_id_checked():
    desc = bytes.fromhex("05010905a10185027501950805091901290881020501750895010930810 2c0".replace(" ", ""))
    layout = GamepadLayout.from_descriptor(desc)
    assert layout.report_id == 2 and layout.report_length == 3
    assert layout.decode(bytes([2, 0b101, 7])).pressed() == [1, 3]
    with pytest.raises(ReportError):
        layout.decode(bytes([1, 0, 0]))


def test_states_are_comparable(layout):
    assert layout.decode(make_report(buttons=[3])) == layout.decode(make_report(buttons=[3]))
    assert layout.decode(make_report(buttons=[3])) != layout.decode(make_report())
