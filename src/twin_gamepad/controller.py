"""Per-player state machine: decoded HID state -> minimal list of input events."""

from __future__ import annotations

from dataclasses import dataclass

from . import ecodes
from .mapping import Mapping
from .protocol import GamepadLayout, GamepadState

Event = tuple[int, int, int]  # (type, code, value)

_DPAD = ("BTN_DPAD_UP", "BTN_DPAD_DOWN", "BTN_DPAD_LEFT", "BTN_DPAD_RIGHT")


@dataclass(frozen=True)
class AbsSpec:
    code: int
    minimum: int
    maximum: int
    fuzz: int = 0
    flat: int = 0


@dataclass(frozen=True)
class Capabilities:
    keys: tuple[int, ...]
    abs: tuple[AbsSpec, ...]


class Controller:
    """Translates successive GamepadStates of one physical pad into events.

    Only changes are emitted, so repeated identical reports (the receiver
    sends reports periodically even when idle) generate no events.
    """

    def __init__(self, layout: GamepadLayout, mapping: Mapping, player: int):
        self.layout = layout
        self.mapping = mapping
        self.player = player
        self._last: dict[tuple[int, int], int] = {}
        self._axis_maps = [(a, mapping.axes[a.name]) for a in layout.axes if a.name in mapping.axes]
        self._button_codes = [mapping.button_code(i + 1) for i in range(len(layout.buttons))]

    def capabilities(self) -> Capabilities:
        keys = list(self._button_codes)
        abs_specs = [
            AbsSpec(m.code, a.minimum, a.maximum, flat=self.mapping.deadzone) for a, m in self._axis_maps
        ]
        if self.layout.hat is not None:
            if self.mapping.hat_mode == "buttons":
                keys += [ecodes.KEYS[n] for n in _DPAD]
            else:
                abs_specs += [AbsSpec(ecodes.ABS["ABS_HAT0X"], -1, 1), AbsSpec(ecodes.ABS["ABS_HAT0Y"], -1, 1)]
        return Capabilities(tuple(dict.fromkeys(keys)), tuple(abs_specs))

    def _target(self, state: GamepadState) -> dict[tuple[int, int], int]:
        out: dict[tuple[int, int], int] = {}
        for code, pressed in zip(self._button_codes, state.buttons):
            key = (ecodes.EV_KEY, code)
            out[key] = max(out.get(key, 0), int(pressed))
        values = dict(state.axes)
        dz = self.mapping.deadzone
        for a, m in self._axis_maps:
            v = values[a.name]
            centre = (a.minimum + a.maximum + 1) // 2
            if dz and abs(v - centre) <= dz:
                v = centre
            if m.invert:
                v = a.maximum + a.minimum - v
            out[(ecodes.EV_ABS, m.code)] = v
        if self.layout.hat is not None:
            x, y = state.hat_vector
            if self.mapping.hat_mode == "buttons":
                up, down, left, right = (ecodes.KEYS[n] for n in _DPAD)
                out[(ecodes.EV_KEY, up)] = int(y < 0)
                out[(ecodes.EV_KEY, down)] = int(y > 0)
                out[(ecodes.EV_KEY, left)] = int(x < 0)
                out[(ecodes.EV_KEY, right)] = int(x > 0)
            else:
                out[(ecodes.EV_ABS, ecodes.ABS["ABS_HAT0X"])] = x
                out[(ecodes.EV_ABS, ecodes.ABS["ABS_HAT0Y"])] = y
        return out

    def update(self, state: GamepadState) -> list[Event]:
        target = self._target(state)
        events = [(t, c, v) for (t, c), v in target.items() if self._last.get((t, c)) != v]
        self._last = target
        return events

    def neutral(self) -> list[Event]:
        """Events that release everything (used on disconnect)."""
        return self.update(self.layout.neutral_state())

    def initial_events(self) -> list[Event]:
        """Seed internal state with neutral values without emitting them."""
        self._last = self._target(self.layout.neutral_state())
        return []
