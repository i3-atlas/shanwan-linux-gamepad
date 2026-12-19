import pytest

from twin_gamepad import ecodes as E
from twin_gamepad.mapping import dump_mapping, kernel_profile, load_mapping


def test_builtin_profiles():
    assert load_mapping("kernel").buttons[1] == E.KEYS["BTN_SOUTH"]
    assert load_mapping("standard").axes["Z"].code == E.ABS["ABS_RX"]
    assert load_mapping(None).axes["Brake"].code == E.ABS["ABS_BRAKE"]


def test_toml(tmp_path):
    f = tmp_path / "m.toml"
    f.write_text(
        'base = "standard"\nhat = "buttons"\ndeadzone = 3\n'
        '[buttons]\n1 = "BTN_NORTH"\n4 = "BTN_SOUTH"\n'
        '[axes]\nRz = { code = "ABS_RY", invert = true }\nBrake = "none"\n'
    )
    m = load_mapping(str(f))
    assert m.hat_mode == "buttons" and m.deadzone == 3
    assert m.buttons[1] == E.KEYS["BTN_NORTH"] and m.buttons[4] == E.KEYS["BTN_SOUTH"]
    assert m.axes["Rz"].invert and "Brake" not in m.axes


def test_duplicate_button_codes_rejected(tmp_path):
    f = tmp_path / "m.toml"
    f.write_text('[buttons]\n3 = "BTN_SOUTH"\n')  # button 1 is BTN_SOUTH by default
    with pytest.raises(ValueError, match="same code"):
        load_mapping(str(f))


def test_unknown_code(tmp_path):
    f = tmp_path / "m.toml"
    f.write_text('[buttons]\n1 = "BTN_NOPE"\n')
    with pytest.raises(ValueError):
        load_mapping(str(f))


def test_dump_roundtrip(tmp_path):
    m = kernel_profile()
    f = tmp_path / "m.toml"
    f.write_text(dump_mapping(m, all_axes=("X", "Y", "Z", "Rz", "Brake", "Accelerator", "Extra")))
    m2 = load_mapping(str(f))
    assert m2.buttons == m.buttons and m2.axes == m.axes


def test_extra_buttons_fall_back():
    m = kernel_profile()
    assert m.button_code(16) == E.KEYS["BTN_TRIGGER_HAPPY1"]


def test_example_mapping_loads():
    from pathlib import Path

    m = load_mapping(str(Path(__file__).parent.parent / "examples" / "mapping.example.toml"))
    assert m.buttons[3] == E.KEYS["BTN_SOUTH"] and "Brake" not in m.axes


def test_twin_profile():
    m = load_mapping("twin")
    assert m.axes["Z"].code == E.ABS["ABS_RX"] and m.axes["Rz"].code == E.ABS["ABS_RY"]
    assert "Brake" not in m.axes and "Accelerator" not in m.axes
    assert m.buttons[9] == E.KEYS["BTN_TL2"]


def test_verbose_flag_before_or_after_subcommand():
    from twin_gamepad.main import build_parser

    p = build_parser()
    assert p.parse_args(["run", "-v", "--mapping", "twin"]).verbose == 1
    assert p.parse_args(["-v", "run"]).verbose == 1
    assert p.parse_args(["run"]).verbose == 0
    assert p.parse_args(["capture", "-q"]).quiet is True
