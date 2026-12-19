"""Minimal /dev/uinput client using only the standard library.

Implements the "new" uinput API (UI_DEV_SETUP / UI_ABS_SETUP, kernel >= 4.5)
from <linux/uinput.h>. ioctl numbers use the generic _IOC encoding (x86,
x86_64, ARM, AArch64, RISC-V); architectures with a different encoding
(PowerPC, MIPS, SPARC) are not supported.
"""

from __future__ import annotations

import errno
import os
import struct
import time
from pathlib import Path

from . import ecodes

_IOC_WRITE, _IOC_READ = 1, 2


def _ioc(direction: int, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord("U") << 8) | nr


_UINPUT_SETUP = struct.Struct("HHHH80sI")  # input_id + name + ff_effects_max
_ABS_SETUP = struct.Struct("Hxxiiiiii")  # code + input_absinfo
INPUT_EVENT = struct.Struct("llHHi")  # struct timeval + type + code + value

UI_DEV_CREATE = _ioc(0, 1, 0)
UI_DEV_DESTROY = _ioc(0, 2, 0)
UI_DEV_SETUP = _ioc(_IOC_WRITE, 3, _UINPUT_SETUP.size)
UI_ABS_SETUP = _ioc(_IOC_WRITE, 4, _ABS_SETUP.size)
UI_SET_EVBIT = _ioc(_IOC_WRITE, 100, 4)
UI_SET_KEYBIT = _ioc(_IOC_WRITE, 101, 4)
UI_SET_ABSBIT = _ioc(_IOC_WRITE, 103, 4)
UI_SET_PHYS = _ioc(_IOC_WRITE, 108, struct.calcsize("P"))


def UI_GET_SYSNAME(length: int) -> int:  # noqa: N802 - kernel macro name
    return _ioc(_IOC_READ, 44, length)


class UInputDevice:
    def __init__(
        self,
        name: str,
        keys: list[int],
        abs_axes: list[tuple[int, int, int, int, int, int]],  # code, value, min, max, fuzz, flat
        *,
        vendor: int,
        product: int,
        version: int,
        bustype: int = ecodes.BUS_USB,
        phys: str = "",
        path: str = "/dev/uinput",
    ):
        import fcntl

        self._fcntl = fcntl
        self.fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            ioctl = fcntl.ioctl
            if keys:
                ioctl(self.fd, UI_SET_EVBIT, ecodes.EV_KEY)
                for k in keys:
                    ioctl(self.fd, UI_SET_KEYBIT, k)
            if abs_axes:
                ioctl(self.fd, UI_SET_EVBIT, ecodes.EV_ABS)
                for code, value, lo, hi, fuzz, flat in abs_axes:
                    ioctl(self.fd, UI_SET_ABSBIT, code)
                    ioctl(self.fd, UI_ABS_SETUP, _ABS_SETUP.pack(code, value, lo, hi, fuzz, flat, 0))
            if phys:
                ioctl(self.fd, UI_SET_PHYS, phys.encode()[:63] + b"\0")
            ioctl(
                self.fd,
                UI_DEV_SETUP,
                _UINPUT_SETUP.pack(bustype, vendor, product, version, name.encode()[:79], 0),
            )
            ioctl(self.fd, UI_DEV_CREATE)
        except OSError:
            os.close(self.fd)
            raise
        self.sysname = self._sysname()

    def _sysname(self) -> str | None:
        try:
            buf = self._fcntl.ioctl(self.fd, UI_GET_SYSNAME(64), bytes(64))
        except OSError:
            return None
        return buf.split(b"\0", 1)[0].decode() or None

    def event_nodes(self, sysfs_root: str = "/sys", timeout: float = 1.0) -> list[str]:
        """/dev/input nodes of the created device (waits for the kernel to register them)."""
        if not self.sysname:
            return []
        base = Path(sysfs_root) / "devices" / "virtual" / "input" / self.sysname
        end = time.monotonic() + timeout
        while True:
            nodes = sorted(f"/dev/input/{p.name}" for p in base.glob("event*")) + sorted(
                f"/dev/input/{p.name}" for p in base.glob("js*")
            )
            if nodes or time.monotonic() >= end:
                return nodes
            time.sleep(0.02)

    def write(self, etype: int, code: int, value: int) -> None:
        try:
            os.write(self.fd, INPUT_EVENT.pack(0, 0, etype, code, value))
        except BlockingIOError:  # pragma: no cover - kernel buffer full, drop
            pass

    def syn(self) -> None:
        self.write(ecodes.EV_SYN, ecodes.SYN_REPORT, 0)

    def close(self) -> None:
        if self.fd < 0:
            return
        try:
            self._fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        except OSError as exc:
            if exc.errno not in (errno.EBADF, errno.ENODEV):
                raise
        finally:
            os.close(self.fd)
            self.fd = -1
