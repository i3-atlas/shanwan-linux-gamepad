"""Raw report capture (JSON Lines) and offline analysis.

Capture file format, one JSON object per line:
  {"type": "header", "version": 1, "created": ..., "kernel": ..., "nodes": [
      {"name", "interface", "phys", "driver", "hid_name", "descriptor": "05 01 ..."}]}
  {"type": "report", "t": 0.0123, "node": "hidraw3", "iface": 0, "hex": "00 00 0f ..."}
  {"type": "marker", "t": 1.5, "text": "pressing A on pad 1"}
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import platform
import select
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Iterable, Sequence

from .device import HidrawNode
from .hid_reader import DeviceGone, HidrawReader
from .protocol import GamepadLayout, NotAGamepadError, ReportError

FORMAT_VERSION = 1


def _hex(b: bytes) -> str:
    return b.hex(" ")


def _diff_markup(prev: bytes | None, cur: bytes) -> str:
    out = []
    for i, byte in enumerate(cur):
        changed = prev is None or i >= len(prev) or prev[i] != byte
        out.append(f"[{byte:02x}]" if changed and prev is not None else f" {byte:02x} ")
    return "".join(out)


def capture(
    nodes: Sequence[HidrawNode],
    duration: float | None,
    output: IO[str] | None,
    *,
    console: IO[str] = sys.stdout,
    print_all: bool = False,
    markers: bool = False,
    label: str = "",
    drains: Sequence[HidrawNode] = (),
) -> dict[str, int]:
    """Record reports of ``nodes`` for ``duration`` seconds (None = until Ctrl+C).

    Changed bytes are shown in [brackets] on the console. With ``markers``,
    each line typed on stdin is stored as an annotation. ``drains`` are other
    interfaces of the receiver that are read but not recorded: the 20bc:5500
    sends nothing on any interface unless all of them are being read.
    """
    header = {
        "type": "header",
        "version": FORMAT_VERSION,
        "created": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "kernel": platform.release(),
        "label": label,
        "nodes": [],
    }
    readers: dict[int, tuple[HidrawNode, HidrawReader]] = {}
    for n in nodes:
        try:
            desc = _hex(n.read_descriptor())
        except OSError:
            desc = None
        header["nodes"].append(
            {"name": n.name, "interface": n.interface, "phys": n.phys, "driver": n.driver,
             "hid_name": n.hid_name, "descriptor": desc}
        )
        r = HidrawReader(n.devnode)
        readers[r.fileno()] = (n, r)
    aux: dict[int, HidrawReader] = {}
    for n in drains:
        r = HidrawReader(n.devnode)
        aux[r.fileno()] = r
    if output:
        output.write(json.dumps(header) + "\n")
    counts: Counter[str] = Counter()
    last: dict[str, bytes] = {}
    start = time.monotonic()
    fds: list[int] = list(readers) + list(aux)
    if markers:
        fds.append(sys.stdin.fileno())
    console.write(
        f"capturing {', '.join(n.label() for n, _ in readers.values())}"
        f" for {'unlimited' if duration is None else f'{duration:g}s'} (Ctrl+C to stop)\n"
    )
    try:
        while readers:
            elapsed = time.monotonic() - start
            if duration is not None and elapsed >= duration:
                break
            timeout = 0.25 if duration is None else max(0.0, min(0.25, duration - elapsed))
            ready, _, _ = select.select(fds, [], [], timeout)
            t = time.monotonic() - start
            for fd in ready:
                if markers and fd == sys.stdin.fileno():
                    text = sys.stdin.readline().strip()
                    if text:
                        if output:
                            output.write(json.dumps({"type": "marker", "t": round(t, 6), "text": text}) + "\n")
                        console.write(f"--- marker @ {t:8.3f}s: {text}\n")
                    continue
                if fd in aux:
                    try:
                        aux[fd].drain()
                    except DeviceGone:
                        aux.pop(fd).close()
                        fds.remove(fd)
                    continue
                node, reader = readers[fd]
                try:
                    reports = reader.read_reports()
                except DeviceGone as exc:
                    console.write(f"!!! {node.name} disconnected: {exc}\n")
                    reader.close()
                    del readers[fd]
                    fds.remove(fd)
                    continue
                for rep in reports:
                    counts[node.name] += 1
                    if output:
                        output.write(json.dumps(
                            {"type": "report", "t": round(t, 6), "node": node.name,
                             "iface": node.interface, "hex": _hex(rep)}) + "\n")
                    prev = last.get(node.name)
                    if print_all or prev != rep:
                        console.write(
                            f"{t:9.3f} if{node.interface} {node.name:9s} len={len(rep):<3d}"
                            f"{_diff_markup(prev, rep)}\n"
                        )
                    last[node.name] = rep
    except KeyboardInterrupt:
        pass
    finally:
        for _, r in readers.values():
            r.close()
        for r in aux.values():
            r.close()
        if output:
            output.flush()
    for n in nodes:
        console.write(f"{n.name} (if{n.interface}): {counts[n.name]} reports\n")
    return dict(counts)


# ---------------------------------------------------------------- analysis
@dataclass
class NodeAnalysis:
    name: str
    interface: int | None
    count: int = 0
    first_t: float = 0.0
    last_t: float = 0.0
    lengths: Counter = field(default_factory=Counter)
    baseline: bytes = b""
    distinct: int = 0
    byte_values: dict[int, Counter] = field(default_factory=dict)
    changed_bits: dict[int, int] = field(default_factory=dict)  # byte index -> OR of bits that differ from baseline
    decode_ok: int = 0
    decode_errors: Counter = field(default_factory=Counter)
    buttons_seen: set[int] = field(default_factory=set)
    hat_seen: Counter = field(default_factory=Counter)
    axis_range: dict[str, tuple[int, int]] = field(default_factory=dict)
    changes: list[tuple[float, bytes, list[int]]] = field(default_factory=list)

    @property
    def rate(self) -> float:
        span = self.last_t - self.first_t
        return (self.count - 1) / span if span > 0 else 0.0


def load_capture(path: Path | str) -> tuple[dict, list[dict]]:
    header: dict = {}
    records: list[dict] = []
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno}: invalid JSON: {exc}") from exc
            if rec.get("type") == "header":
                header = rec
            else:
                records.append(rec)
    return header, records


def analyze_records(header: dict, records: Iterable[dict]) -> tuple[dict[str, NodeAnalysis], list[dict]]:
    meta = {n["name"]: n for n in header.get("nodes", [])}
    layouts: dict[str, GamepadLayout | None] = {}
    for name, n in meta.items():
        layout = None
        if n.get("descriptor"):
            try:
                layout = GamepadLayout.from_descriptor(bytes.fromhex(n["descriptor"].replace(" ", "")))
            except (NotAGamepadError, ValueError):
                layout = None
        layouts[name] = layout

    reports_by_node: dict[str, list[tuple[float, bytes]]] = {}
    markers = []
    for rec in records:
        if rec.get("type") == "marker":
            markers.append(rec)
        elif rec.get("type") == "report":
            reports_by_node.setdefault(rec["node"], []).append(
                (float(rec["t"]), bytes.fromhex(rec["hex"].replace(" ", "")))
            )

    result: dict[str, NodeAnalysis] = {}
    for name, reps in reports_by_node.items():
        a = NodeAnalysis(name=name, interface=meta.get(name, {}).get("interface"))
        a.count = len(reps)
        a.first_t, a.last_t = reps[0][0], reps[-1][0]
        payloads = Counter(r for _, r in reps)
        a.distinct = len(payloads)
        a.baseline = payloads.most_common(1)[0][0]
        prev = None
        layout = layouts.get(name)
        for t, r in reps:
            a.lengths[len(r)] += 1
            for i, b in enumerate(r):
                a.byte_values.setdefault(i, Counter())[b] += 1
                base = a.baseline[i] if i < len(a.baseline) else 0
                if b != base:
                    a.changed_bits[i] = a.changed_bits.get(i, 0) | (b ^ base)
            if r != prev:
                diff = [i for i in range(max(len(r), len(prev or b""))) if prev is None or i >= len(prev) or i >= len(r) or prev[i] != r[i]]
                a.changes.append((t, r, diff if prev is not None else []))
            prev = r
            if layout is not None:
                try:
                    st = layout.decode(r)
                except ReportError as exc:
                    a.decode_errors[str(exc)] += 1
                    continue
                a.decode_ok += 1
                a.buttons_seen.update(st.pressed())
                a.hat_seen[st.hat] += 1
                for axis, v in st.axes:
                    lo, hi = a.axis_range.get(axis, (v, v))
                    a.axis_range[axis] = (min(lo, v), max(hi, v))
        result[name] = a
    return result, markers


def format_analysis(header: dict, analyses: dict[str, NodeAnalysis], markers: list[dict], max_changes: int = 40) -> str:
    out = []
    if header:
        out.append(f"capture created {header.get('created')} kernel {header.get('kernel')} label={header.get('label')!r}")
        silent = [n["name"] for n in header.get("nodes", []) if n["name"] not in analyses]
        for name in silent:
            out.append(f"{name}: NO REPORTS RECEIVED")
    for a in analyses.values():
        out.append("")
        out.append(f"== {a.name} (interface {a.interface}) ==")
        out.append(f"reports: {a.count}  distinct: {a.distinct}  rate: {a.rate:.1f}/s  lengths: {dict(a.lengths)}")
        out.append(f"baseline (most common): {a.baseline.hex(' ')}")
        varying = sorted(a.changed_bits)
        out.append("constant bytes: " + (", ".join(str(i) for i in sorted(a.byte_values) if i not in a.changed_bits) or "-"))
        for i in varying:
            vals = a.byte_values[i]
            out.append(
                f"  byte {i:2d}: bits changed {a.changed_bits[i]:08b}  values {len(vals)} "
                f"min {min(vals):#04x} max {max(vals):#04x}"
            )
        if 0 in a.changed_bits and len(a.byte_values[0]) <= 4:
            out.append(
                f"  NOTE byte 0 takes only {sorted(a.byte_values[0])}: possible controller/report ID "
                "(multiplexing) - compare with the descriptor before assuming"
            )
        if a.decode_ok or a.decode_errors:
            out.append(f"descriptor decode: ok={a.decode_ok} errors={dict(a.decode_errors)}")
            out.append(f"  buttons seen pressed: {sorted(a.buttons_seen) or '-'}")
            out.append(f"  hat values: {dict(a.hat_seen)}")
            for axis, (lo, hi) in a.axis_range.items():
                out.append(f"  axis {axis:12s} range {lo}..{hi}")
        out.append(f"changes ({len(a.changes)} transitions, first {max_changes}):")
        for t, r, diff in a.changes[:max_changes]:
            out.append(f"  {t:9.3f}  {r.hex(' ')}  changed bytes {diff}")
    if markers:
        out.append("")
        out.append("markers:")
        for m in markers:
            out.append(f"  {m['t']:9.3f}  {m['text']}")
    return "\n".join(out)
