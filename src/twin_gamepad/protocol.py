"""Gamepad input report decoding.

The layout (bit positions, ranges, null states) is built from the HID report
descriptor of each interface, so nothing about the byte format is hard-coded.
For the 20bc:5500 receiver, interfaces 0 and 1 declare (see docs/protocol.md):

    byte 0-1  buttons 1..15 (bit 15 = padding)
    byte 2    hat switch (low nibble, 0..7, null state) + padding
    byte 3-6  X, Y, Z, Rz (0..255)
    byte 7-8  Simulation Brake (0xC5), Accelerator (0xC4) (0..255)

Total: 9 bytes, no report ID.
"""

from __future__ import annotations

from dataclasses import dataclass

from .hid_descriptor import (
    PAGE_BUTTON,
    PAGE_GENERIC_DESKTOP,
    PAGE_SIMULATION,
    USAGE_GAMEPAD,
    USAGE_HAT_SWITCH,
    USAGE_JOYSTICK,
    ParsedDescriptor,
    ReportField,
    ReportType,
    Usage,
    parse_descriptor,
)


class ReportError(ValueError):
    """Raised for reports that do not match the expected layout."""


class NotAGamepadError(ValueError):
    """Raised when a descriptor has no gamepad/joystick input fields."""


AXIS_NAMES: dict[tuple[int, int], str] = {
    (PAGE_GENERIC_DESKTOP, 0x30): "X",
    (PAGE_GENERIC_DESKTOP, 0x31): "Y",
    (PAGE_GENERIC_DESKTOP, 0x32): "Z",
    (PAGE_GENERIC_DESKTOP, 0x33): "Rx",
    (PAGE_GENERIC_DESKTOP, 0x34): "Ry",
    (PAGE_GENERIC_DESKTOP, 0x35): "Rz",
    (PAGE_GENERIC_DESKTOP, 0x36): "Slider",
    (PAGE_GENERIC_DESKTOP, 0x37): "Dial",
    (PAGE_GENERIC_DESKTOP, 0x38): "Wheel",
    (PAGE_SIMULATION, 0xBA): "Rudder",
    (PAGE_SIMULATION, 0xBB): "Throttle",
    (PAGE_SIMULATION, 0xC4): "Accelerator",
    (PAGE_SIMULATION, 0xC5): "Brake",
}

# HID hat switch: 0 = north, values increase clockwise in 45 degree steps
# (descriptor declares logical 0..7, physical 0..315, unit = degrees).
HAT_VECTORS: tuple[tuple[int, int], ...] = (
    (0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1),
)


def axis_name(usage: Usage) -> str:
    return AXIS_NAMES.get((usage.page, usage.id), f"{usage.page:02x}:{usage.id:02x}")


@dataclass(frozen=True)
class FieldRef:
    bit_offset: int
    bit_size: int
    logical_min: int
    logical_max: int
    signed: bool

    def extract(self, value: int) -> int:
        raw = (value >> self.bit_offset) & ((1 << self.bit_size) - 1)
        if self.signed and raw & (1 << (self.bit_size - 1)):
            raw -= 1 << self.bit_size
        return raw


@dataclass(frozen=True)
class AxisInfo:
    name: str
    ref: FieldRef

    @property
    def minimum(self) -> int:
        return self.ref.logical_min

    @property
    def maximum(self) -> int:
        return self.ref.logical_max


@dataclass(frozen=True)
class GamepadState:
    buttons: tuple[bool, ...]
    hat: int | None  # 0..7 clockwise from north, None = centred / null
    axes: tuple[tuple[str, int], ...]

    def axis(self, name: str) -> int:
        return dict(self.axes)[name]

    @property
    def hat_vector(self) -> tuple[int, int]:
        return (0, 0) if self.hat is None else HAT_VECTORS[self.hat]

    def pressed(self) -> list[int]:
        """1-based indices of pressed buttons."""
        return [i + 1 for i, b in enumerate(self.buttons) if b]


@dataclass(frozen=True)
class GamepadLayout:
    report_id: int
    report_length: int  # bytes on the wire, including report ID byte if any
    buttons: tuple[FieldRef, ...]
    hat: FieldRef | None
    axes: tuple[AxisInfo, ...]
    application: Usage | None

    @classmethod
    def from_descriptor(cls, descriptor: bytes | ParsedDescriptor) -> "GamepadLayout":
        parsed = parse_descriptor(descriptor) if isinstance(descriptor, (bytes, bytearray)) else descriptor
        candidates = [
            f
            for f in parsed.fields_of(ReportType.INPUT)
            if f.application in (Usage(PAGE_GENERIC_DESKTOP, USAGE_GAMEPAD), Usage(PAGE_GENERIC_DESKTOP, USAGE_JOYSTICK))
        ]
        if not candidates:
            raise NotAGamepadError("descriptor has no Gamepad/Joystick application collection with inputs")
        report_id = candidates[0].report_id
        fields = [f for f in candidates if f.report_id == report_id]

        buttons: dict[int, FieldRef] = {}
        hat: FieldRef | None = None
        axes: list[AxisInfo] = []
        for f in fields:
            if f.is_constant or not f.is_variable:
                continue
            for idx in range(f.count):
                usage = f.usages[idx] if idx < len(f.usages) else None
                if usage is None:
                    continue
                ref = _ref(f, idx)
                if usage.page == PAGE_BUTTON:
                    buttons[usage.id] = ref
                elif usage == Usage(PAGE_GENERIC_DESKTOP, USAGE_HAT_SWITCH):
                    hat = ref
                else:
                    axes.append(AxisInfo(axis_name(usage), ref))
        ordered_buttons = tuple(buttons[k] for k in sorted(buttons))
        if not ordered_buttons and not axes:
            raise NotAGamepadError("gamepad collection has no buttons or axes")
        return cls(
            report_id=report_id,
            report_length=parsed.report_length(ReportType.INPUT, report_id),
            buttons=ordered_buttons,
            hat=hat,
            axes=tuple(axes),
            application=fields[0].application,
        )

    @property
    def axis_names(self) -> tuple[str, ...]:
        return tuple(a.name for a in self.axes)

    def neutral_state(self) -> GamepadState:
        return GamepadState(
            buttons=(False,) * len(self.buttons),
            hat=None,
            axes=tuple((a.name, (a.minimum + a.maximum + 1) // 2) for a in self.axes),
        )

    def decode(self, report: bytes, *, strict: bool = False) -> GamepadState:
        """Decode one raw input report as read from hidraw.

        ``strict`` rejects reports longer than declared; otherwise trailing
        bytes are ignored (some receivers pad interrupt transfers).
        """
        if self.report_id:
            if not report or report[0] != self.report_id:
                got = report[0] if report else None
                raise ReportError(f"unexpected report id {got}, expected {self.report_id}")
        if len(report) < self.report_length:
            raise ReportError(f"report too short: {len(report)} < {self.report_length} bytes")
        if strict and len(report) != self.report_length:
            raise ReportError(f"report length {len(report)} != {self.report_length} bytes")
        payload = report[1 : self.report_length] if self.report_id else report[: self.report_length]
        value = int.from_bytes(payload, "little")

        buttons = tuple(bool(b.extract(value)) for b in self.buttons)
        hat = None
        if self.hat is not None:
            raw = self.hat.extract(value)
            if self.hat.logical_min <= raw <= self.hat.logical_max:
                hat = raw - self.hat.logical_min
                if hat >= len(HAT_VECTORS):
                    hat = None
        axes = tuple((a.name, a.ref.extract(value)) for a in self.axes)
        return GamepadState(buttons=buttons, hat=hat, axes=axes)


def _ref(f: ReportField, idx: int) -> FieldRef:
    return FieldRef(
        bit_offset=f.element_offset(idx),
        bit_size=f.bit_size,
        logical_min=f.logical_min,
        logical_max=f.logical_max,
        signed=f.is_signed,
    )
