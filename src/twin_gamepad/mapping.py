"""Mapping from decoded HID controls to Linux input event codes.

Profiles:
  * ``kernel``   – identical to what hid-input would assign to this descriptor
                   (buttons 1..15 -> BTN_SOUTH..BTN_THUMBR, X/Y/Z/Rz -> ABS_X/Y/Z/RZ,
                   Brake -> ABS_BRAKE, Accelerator -> ABS_GAS, hat -> ABS_HAT0X/Y).
                   Community mappings (SDL gamecontrollerdb) for this receiver
                   assume this layout.
  * ``standard`` – kernel buttons, but Z/Rz exposed as the right stick
                   (ABS_RX/ABS_RY) and Brake/Accelerator as triggers
                   (ABS_Z/ABS_RZ), the layout SDL/Steam auto-detect best.
                   Which physical stick drives Z/Rz is NOT verified yet.
  * ``twin``     – derived from real captures of the 20bc:5500 (2026-12-19):
                   Z/Rz -> ABS_RX/ABS_RY, Brake/Accelerator dropped (always 0
                   on both pads, L2/R2 arrive as buttons 9/10 -> BTN_TL2/TR2),
                   so SDL/Steam do not look for analog triggers that never move.

Physical button labels are unknown until captured: use ``twin-gamepad map``
to create a TOML mapping for your controller.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import ecodes

KERNEL_BUTTONS = [
    "BTN_SOUTH", "BTN_EAST", "BTN_C", "BTN_NORTH", "BTN_WEST", "BTN_Z",
    "BTN_TL", "BTN_TR", "BTN_TL2", "BTN_TR2", "BTN_SELECT", "BTN_START",
    "BTN_MODE", "BTN_THUMBL", "BTN_THUMBR",
]


@dataclass(frozen=True)
class AxisMap:
    code: int
    invert: bool = False


@dataclass
class Mapping:
    buttons: dict[int, int] = field(default_factory=dict)  # 1-based HID button -> key code
    axes: dict[str, AxisMap] = field(default_factory=dict)  # HID axis name -> ABS code
    hat_mode: str = "axes"  # "axes" (ABS_HAT0X/Y) or "buttons" (BTN_DPAD_*)
    deadzone: int = 0  # raw units around centre reported as centre

    def button_code(self, index: int) -> int:
        """Code for 1-based button; unmapped buttons fall back to the kernel rule."""
        if index in self.buttons:
            return self.buttons[index]
        if index <= len(KERNEL_BUTTONS):
            return ecodes.key_code(KERNEL_BUTTONS[index - 1])
        return ecodes.KEYS["BTN_TRIGGER_HAPPY1"] + index - 16


def kernel_profile() -> Mapping:
    return Mapping(
        buttons={i + 1: ecodes.key_code(n) for i, n in enumerate(KERNEL_BUTTONS)},
        axes={
            "X": AxisMap(ecodes.ABS["ABS_X"]),
            "Y": AxisMap(ecodes.ABS["ABS_Y"]),
            "Z": AxisMap(ecodes.ABS["ABS_Z"]),
            "Rz": AxisMap(ecodes.ABS["ABS_RZ"]),
            "Brake": AxisMap(ecodes.ABS["ABS_BRAKE"]),
            "Accelerator": AxisMap(ecodes.ABS["ABS_GAS"]),
        },
    )


def standard_profile() -> Mapping:
    m = kernel_profile()
    m.axes.update(
        {
            "Z": AxisMap(ecodes.ABS["ABS_RX"]),
            "Rz": AxisMap(ecodes.ABS["ABS_RY"]),
            "Brake": AxisMap(ecodes.ABS["ABS_Z"]),
            "Accelerator": AxisMap(ecodes.ABS["ABS_RZ"]),
        }
    )
    return m


def twin_profile() -> Mapping:
    m = kernel_profile()
    m.axes.update({"Z": AxisMap(ecodes.ABS["ABS_RX"]), "Rz": AxisMap(ecodes.ABS["ABS_RY"])})
    del m.axes["Brake"], m.axes["Accelerator"]
    return m


PROFILES = {"kernel": kernel_profile, "standard": standard_profile, "twin": twin_profile}


def load_mapping(source: str | Path | None) -> Mapping:
    """Return a built-in profile by name or load a TOML file.

    TOML format::

        base = "kernel"            # optional, profile to start from
        hat = "axes"               # or "buttons"
        deadzone = 4
        [buttons]
        3 = "BTN_SOUTH"
        [axes]
        X = "ABS_X"
        Rz = { code = "ABS_RY", invert = true }
        Brake = "none"             # drop the axis
    """
    if source is None:
        return kernel_profile()
    if isinstance(source, str) and source in PROFILES:
        return PROFILES[source]()
    path = Path(source)
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    base = data.get("base", "kernel")
    if base not in PROFILES:
        raise ValueError(f"{path}: unknown base profile {base!r}")
    m = PROFILES[base]()
    m.hat_mode = data.get("hat", m.hat_mode)
    if m.hat_mode not in ("axes", "buttons"):
        raise ValueError(f"{path}: hat must be 'axes' or 'buttons'")
    m.deadzone = int(data.get("deadzone", m.deadzone))
    for key, name in data.get("buttons", {}).items():
        idx = int(key)
        if idx < 1:
            raise ValueError(f"{path}: button indices are 1-based")
        m.buttons[idx] = ecodes.key_code(name)
    for axis, spec in data.get("axes", {}).items():
        if isinstance(spec, str):
            spec = {"code": spec}
        if spec["code"].lower() == "none":
            m.axes.pop(axis, None)
            continue
        m.axes[axis] = AxisMap(ecodes.abs_code(spec["code"]), bool(spec.get("invert", False)))
    codes = list(m.buttons.values())
    if len(codes) != len(set(codes)):
        raise ValueError(f"{path}: two buttons map to the same code")
    return m


def dump_mapping(m: Mapping, base: str = "kernel", all_axes: tuple[str, ...] = ()) -> str:
    """Serialise to TOML. Axes listed in ``all_axes`` but unmapped are written as "none"."""
    lines = [f'base = "{base}"', f'hat = "{m.hat_mode}"', f"deadzone = {m.deadzone}", "", "[buttons]"]
    for idx in sorted(m.buttons):
        lines.append(f'{idx} = "{ecodes.KEY_NAMES[m.buttons[idx]]}"')
    lines += ["", "[axes]"]
    for name, a in m.axes.items():
        code = ecodes.ABS_NAMES[a.code]
        lines.append(f'{name} = {{ code = "{code}", invert = {str(a.invert).lower()} }}')
    for name in all_axes:
        if name not in m.axes:
            lines.append(f'{name} = "none"')
    return "\n".join(lines) + "\n"
