"""Virtual gamepads via /dev/uinput (stdlib ioctl backend in uinput.py)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Iterable, Protocol

from . import ecodes
from .controller import Capabilities, Event

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Identity:
    name: str
    vendor: int = 0x20BC
    product: int = 0x5500
    version: int = 0x0001
    bustype: int = ecodes.BUS_USB
    phys: str = "twin-gamepad"


class GamepadSink(Protocol):
    def emit(self, events: Iterable[Event]) -> None: ...
    def close(self) -> None: ...
    @property
    def device_path(self) -> str | None: ...


class UInputGamepad:
    """A uinput device exposing the given capabilities."""

    def __init__(self, identity: Identity, caps: Capabilities, uinput_path: str = "/dev/uinput"):
        from .uinput import UInputDevice

        abs_axes = []
        for a in caps.abs:
            initial = 0 if a.minimum < 0 else (a.minimum + a.maximum + 1) // 2
            abs_axes.append((a.code, initial, a.minimum, a.maximum, a.fuzz, a.flat))
        try:
            self._ui = UInputDevice(
                identity.name,
                list(caps.keys),
                abs_axes,
                vendor=identity.vendor,
                product=identity.product,
                version=identity.version,
                bustype=identity.bustype,
                phys=identity.phys,
                path=uinput_path,
            )
        except PermissionError as exc:
            raise PermissionError(f"cannot open {uinput_path} ({exc}); see README section 'Permissões'") from exc
        except FileNotFoundError as exc:
            raise FileNotFoundError(f"{uinput_path} missing; load the module: sudo modprobe uinput") from exc
        self.nodes = self._ui.event_nodes()
        log.info("created virtual gamepad %r (%s) %s", identity.name, self._ui.sysname, " ".join(self.nodes))

    @property
    def device_path(self) -> str | None:
        return next((n for n in self.nodes if "/event" in n), None)

    def emit(self, events: Iterable[Event]) -> None:
        wrote = False
        for etype, code, value in events:
            self._ui.write(etype, code, value)
            wrote = True
        if wrote:
            self._ui.syn()

    def close(self) -> None:
        try:
            self._ui.close()
        except OSError as exc:  # pragma: no cover
            log.debug("closing uinput device: %s", exc)


class RecordingGamepad:
    """In-memory sink used by tests and --dry-run."""

    def __init__(self, identity: Identity, caps: Capabilities):
        self.identity = identity
        self.caps = caps
        self.frames: list[list[Event]] = []
        self.closed = False

    @property
    def device_path(self) -> str | None:
        return None

    def emit(self, events: Iterable[Event]) -> None:
        frame = list(events)
        if frame:
            self.frames.append(frame)

    def close(self) -> None:
        self.closed = True


class LoggingGamepad(RecordingGamepad):
    """Dry-run sink: logs events instead of creating a device."""

    def emit(self, events: Iterable[Event]) -> None:
        frame = list(events)
        if frame:
            names = []
            for t, c, v in frame:
                n = ecodes.KEY_NAMES.get(c, hex(c)) if t == ecodes.EV_KEY else ecodes.ABS_NAMES.get(c, hex(c))
                names.append(f"{n}={v}")
            log.info("[%s] %s", self.identity.name, " ".join(names))
