"""Non-blocking reader for /dev/hidrawN.

hidraw is packet oriented: each read() returns exactly one report.
"""

from __future__ import annotations

import errno
import os
from collections.abc import Callable
from pathlib import Path

MAX_REPORT = 4096  # HID_MAX_BUFFER_SIZE in the kernel
_GONE = {errno.ENODEV, errno.EIO, errno.ENXIO, errno.EBADF}


class DeviceGone(OSError):
    """The hidraw node disappeared (receiver unplugged)."""


class HidrawReader:
    def __init__(
        self,
        path: Path | str,
        *,
        writable: bool = False,
        opener: Callable[[str, int], int] = os.open,
        reader: Callable[[int, int], bytes] = os.read,
        writer: Callable[[int, bytes], int] = os.write,
        closer: Callable[[int], None] = os.close,
    ):
        self.path = str(path)
        self._read, self._write, self._close = reader, writer, closer
        flags = (os.O_RDWR if writable else os.O_RDONLY) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
        try:
            self.fd = opener(self.path, flags)
        except PermissionError as exc:
            raise PermissionError(f"no permission to open {self.path}; see README section 'Permissões'") from exc
        except FileNotFoundError as exc:
            raise DeviceGone(errno.ENODEV, f"{self.path} not found") from exc

    def fileno(self) -> int:
        return self.fd

    def read_reports(self, limit: int = 256) -> list[bytes]:
        """Drain all pending reports (non-blocking)."""
        out: list[bytes] = []
        while len(out) < limit:
            try:
                data = self._read(self.fd, MAX_REPORT)
            except BlockingIOError:
                break
            except OSError as exc:
                if exc.errno in _GONE:
                    raise DeviceGone(exc.errno, f"{self.path}: {exc.strerror}") from exc
                raise
            if not data:  # EOF: node removed
                raise DeviceGone(errno.ENODEV, f"{self.path}: end of file")
            out.append(bytes(data))
        return out

    def write_report(self, report: bytes) -> int:
        """Send an output report (first byte = report ID, 0 when unused)."""
        try:
            return self._write(self.fd, report)
        except OSError as exc:
            if exc.errno in _GONE:
                raise DeviceGone(exc.errno, f"{self.path}: {exc.strerror}") from exc
            raise

    def close(self) -> None:
        if self.fd >= 0:
            try:
                self._close(self.fd)
            except OSError:
                pass
            self.fd = -1

    def drain(self) -> int:
        """Read and discard pending reports; returns how many."""
        return len(self.read_reports())

    def __enter__(self) -> "HidrawReader":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
