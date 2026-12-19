from twin_gamepad import ecodes as E
from twin_gamepad.mapping import dump_mapping, load_mapping
from twin_gamepad.protocol import GamepadLayout
from twin_gamepad.tools import Detection, StepDetector, build_mapping

from .conftest import GAMEPAD_DESC, make_report

L = GamepadLayout.from_descriptor(GAMEPAD_DESC)


def st(**kw):
    return L.decode(make_report(**kw))


def test_detect_button():
    d = StepDetector(L, "button", st())
    assert d.feed(st(x=140)) is None
    assert d.feed(st(buttons=[7])) == Detection(button=7)
    assert not d.released(st(buttons=[7]))
    assert d.released(st())


def test_detect_axis_and_inversion():
    d = StepDetector(L, "axis", st())
    assert d.feed(st(buttons=[1])) is None
    assert d.feed(st(z=250)) == Detection(axis="Z", invert=False)
    assert d.feed(st(rz=0)) == Detection(axis="Rz", invert=True)


def test_detect_trigger_as_axis_or_button():
    d = StepDetector(L, "trigger", st())
    assert d.feed(st(brake=255)) == Detection(axis="Brake")
    assert d.feed(st(buttons=[7])) == Detection(button=7)


def test_build_mapping_roundtrip(tmp_path):
    results = {
        "BTN_SOUTH": Detection(button=3),
        "BTN_TL2|ABS_Z": Detection(axis="Brake"),
        "ABS_RX": Detection(axis="Z"),
        "ABS_RY": Detection(axis="Rz", invert=True),
    }
    m = build_mapping(L, results)
    assert m.buttons[3] == E.KEYS["BTN_SOUTH"]
    assert m.buttons[1] == E.KEYS["BTN_TRIGGER_HAPPY1"]
    assert m.axes["Brake"].code == E.ABS["ABS_Z"]
    assert m.axes["Rz"].code == E.ABS["ABS_RY"] and m.axes["Rz"].invert
    assert m.axes["X"].code == E.ABS["ABS_X"]  # default kept
    f = tmp_path / "w.toml"
    f.write_text(dump_mapping(m, all_axes=L.axis_names))
    m2 = load_mapping(str(f))
    assert m2.buttons == m.buttons and m2.axes == m.axes
