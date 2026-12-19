"""Minimal HID report descriptor parser.

The report layout is derived from the descriptor the device itself publishes
(``/sys/class/hidraw/hidrawN/device/report_descriptor``) instead of being
hard-coded. Only the subset of the HID 1.11 item set needed to compute field
positions is implemented (main/global/local short items, push/pop, usage
ranges, extended 32-bit usages). Long items are skipped.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class DescriptorError(ValueError):
    """Raised when a report descriptor cannot be parsed."""


class ReportType(str, Enum):
    INPUT = "input"
    OUTPUT = "output"
    FEATURE = "feature"


# Main item flag bits (HID 1.11, 6.2.2.5)
FLAG_CONSTANT = 0x01
FLAG_VARIABLE = 0x02
FLAG_RELATIVE = 0x04
FLAG_NULL_STATE = 0x40

# Usage pages / usages used across the project
PAGE_GENERIC_DESKTOP = 0x01
PAGE_SIMULATION = 0x02
PAGE_LED = 0x08
PAGE_BUTTON = 0x09
PAGE_CONSUMER = 0x0C

USAGE_JOYSTICK = 0x04
USAGE_GAMEPAD = 0x05
USAGE_HAT_SWITCH = 0x39

_MAIN_INPUT, _MAIN_OUTPUT, _MAIN_COLLECTION, _MAIN_FEATURE, _MAIN_END = 0x8, 0x9, 0xA, 0xB, 0xC


@dataclass(frozen=True)
class Usage:
    page: int
    id: int

    def __str__(self) -> str:
        return f"{self.page:#04x}:{self.id:#04x}"


@dataclass(frozen=True)
class ReportField:
    """One main item (Input/Output/Feature) expanded with its global state."""

    report_type: ReportType
    report_id: int  # 0 when the descriptor declares no report IDs
    bit_offset: int  # offset inside the report payload (report ID byte excluded)
    bit_size: int
    count: int
    flags: int
    usages: tuple[Usage, ...]  # one per element (count) for variable fields
    logical_min: int
    logical_max: int
    physical_min: int
    physical_max: int
    unit: int
    application: Usage | None

    @property
    def is_constant(self) -> bool:
        return bool(self.flags & FLAG_CONSTANT)

    @property
    def is_variable(self) -> bool:
        return bool(self.flags & FLAG_VARIABLE)

    @property
    def has_null_state(self) -> bool:
        return bool(self.flags & FLAG_NULL_STATE)

    @property
    def is_signed(self) -> bool:
        return self.logical_min < 0

    def element_offset(self, index: int) -> int:
        return self.bit_offset + index * self.bit_size


@dataclass
class _Globals:
    usage_page: int = 0
    logical_min: int = 0
    logical_max: int = 0
    logical_max_unsigned: int = 0
    physical_min: int = 0
    physical_max: int = 0
    physical_max_unsigned: int = 0
    unit_exponent: int = 0
    unit: int = 0
    report_size: int = 0
    report_id: int = 0
    report_count: int = 0

    def copy(self) -> "_Globals":
        return _Globals(**self.__dict__)


@dataclass
class ParsedDescriptor:
    fields: list[ReportField] = field(default_factory=list)
    report_ids: set[int] = field(default_factory=set)
    applications: list[Usage] = field(default_factory=list)

    @property
    def uses_report_ids(self) -> bool:
        return bool(self.report_ids - {0})

    def fields_of(self, report_type: ReportType, report_id: int | None = None) -> list[ReportField]:
        return [
            f
            for f in self.fields
            if f.report_type is report_type and (report_id is None or f.report_id == report_id)
        ]

    def report_length(self, report_type: ReportType, report_id: int = 0) -> int:
        """Length in bytes of a report as transmitted (including the report ID byte)."""
        bits = sum(f.bit_size * f.count for f in self.fields_of(report_type, report_id))
        return (bits + 7) // 8 + (1 if report_id else 0)


def _unsigned(data: bytes) -> int:
    return int.from_bytes(data, "little", signed=False)


def _signed(data: bytes) -> int:
    return int.from_bytes(data, "little", signed=True) if data else 0


def parse_descriptor(desc: bytes) -> ParsedDescriptor:
    result = ParsedDescriptor()
    g = _Globals()
    stack: list[_Globals] = []
    usages: list[Usage] = []
    usage_min: tuple[int, int] | None = None  # (raw value, item size)
    collection_depth = 0
    current_app: Usage | None = None
    offsets: dict[tuple[ReportType, int], int] = {}

    def make_usage(raw: int, size: int) -> Usage:
        if size == 4:
            return Usage(raw >> 16, raw & 0xFFFF)
        return Usage(g.usage_page, raw)

    i = 0
    n = len(desc)
    while i < n:
        prefix = desc[i]
        if prefix == 0xFE:  # long item
            if i + 2 >= n:
                raise DescriptorError(f"truncated long item at offset {i}")
            i += 3 + desc[i + 1]
            continue
        size = (0, 1, 2, 4)[prefix & 0x3]
        item_type = (prefix >> 2) & 0x3
        tag = prefix >> 4
        if i + 1 + size > n:
            raise DescriptorError(f"truncated item {prefix:#04x} at offset {i}")
        data = desc[i + 1 : i + 1 + size]
        value = _unsigned(data)
        i += 1 + size

        if item_type == 1:  # global
            if tag == 0x0:
                g.usage_page = value
            elif tag == 0x1:
                g.logical_min = _signed(data)
            elif tag == 0x2:
                g.logical_max = _signed(data)
                g.logical_max_unsigned = value
            elif tag == 0x3:
                g.physical_min = _signed(data)
            elif tag == 0x4:
                g.physical_max = _signed(data)
                g.physical_max_unsigned = value
            elif tag == 0x5:
                g.unit_exponent = value
            elif tag == 0x6:
                g.unit = value
            elif tag == 0x7:
                g.report_size = value
            elif tag == 0x8:
                if value == 0:
                    raise DescriptorError("report ID 0 is reserved")
                g.report_id = value
                result.report_ids.add(value)
            elif tag == 0x9:
                g.report_count = value
            elif tag == 0xA:
                stack.append(g.copy())
            elif tag == 0xB:
                if not stack:
                    raise DescriptorError("pop without push")
                g = stack.pop()
        elif item_type == 2:  # local
            if tag == 0x0:
                usages.append(make_usage(value, size))
            elif tag == 0x1:
                usage_min = (value, size)
            elif tag == 0x2:
                if usage_min is None:
                    raise DescriptorError("usage maximum without usage minimum")
                lo = make_usage(*usage_min)
                hi = make_usage(value, size)
                usages.extend(Usage(lo.page, u) for u in range(lo.id, hi.id + 1))
                usage_min = None
        elif item_type == 0:  # main
            if tag in (_MAIN_INPUT, _MAIN_OUTPUT, _MAIN_FEATURE):
                rtype = {
                    _MAIN_INPUT: ReportType.INPUT,
                    _MAIN_OUTPUT: ReportType.OUTPUT,
                    _MAIN_FEATURE: ReportType.FEATURE,
                }[tag]
                key = (rtype, g.report_id)
                offset = offsets.get(key, 0)
                count = g.report_count
                lmin, lmax = g.logical_min, g.logical_max
                # Maxima are often encoded too short to be read as signed
                # (e.g. "25 ff" meaning 255); fall back to unsigned then.
                if lmax < lmin:
                    lmax = g.logical_max_unsigned
                pmax = g.physical_max
                if pmax < g.physical_min:
                    pmax = g.physical_max_unsigned
                if usages and (value & FLAG_VARIABLE):
                    expanded = tuple(usages[k] if k < len(usages) else usages[-1] for k in range(count))
                else:
                    expanded = tuple(usages)
                result.fields.append(
                    ReportField(
                        report_type=rtype,
                        report_id=g.report_id,
                        bit_offset=offset,
                        bit_size=g.report_size,
                        count=count,
                        flags=value,
                        usages=expanded,
                        logical_min=lmin,
                        logical_max=lmax,
                        physical_min=g.physical_min,
                        physical_max=pmax,
                        unit=g.unit,
                        application=current_app,
                    )
                )
                offsets[key] = offset + g.report_size * count
            elif tag == _MAIN_COLLECTION:
                if collection_depth == 0 and value == 0x01:  # application collection
                    current_app = usages[0] if usages else None
                    if current_app is not None:
                        result.applications.append(current_app)
                collection_depth += 1
            elif tag == _MAIN_END:
                if collection_depth == 0:
                    raise DescriptorError("end collection without collection")
                collection_depth -= 1
                if collection_depth == 0:
                    current_app = None
            usages = []
            usage_min = None
        # item_type 3 = reserved, ignored
    if collection_depth != 0:
        raise DescriptorError("unbalanced collections")
    return result


def parse_hex(text: str) -> bytes:
    """Parse whitespace/comma separated hex bytes (as printed by usbhid-dump etc.)."""
    cleaned = text.replace(",", " ").replace("0x", " ").split()
    return bytes(int(tok, 16) for tok in cleaned)


def describe(parsed: ParsedDescriptor) -> str:
    """Human-readable dump of the parsed layout."""
    lines = []
    for rtype in ReportType:
        ids = sorted({f.report_id for f in parsed.fields_of(rtype)})
        for rid in ids:
            lines.append(
                f"{rtype.value} report id={rid} length={parsed.report_length(rtype, rid)} bytes"
            )
            for f in parsed.fields_of(rtype, rid):
                kind = "const" if f.is_constant else ("var" if f.is_variable else "array")
                us = ",".join(str(u) for u in dict.fromkeys(f.usages)) or "-"
                lines.append(
                    f"  bits {f.bit_offset:3d}..{f.bit_offset + f.bit_size * f.count - 1:3d}"
                    f" size={f.bit_size} count={f.count} {kind:5s}"
                    f" logical=[{f.logical_min},{f.logical_max}]"
                    f"{' null' if f.has_null_state else ''} usages={us}"
                )
    return "\n".join(lines)
