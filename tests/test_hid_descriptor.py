import pytest

from twin_gamepad.hid_descriptor import (
    DescriptorError,
    ReportType,
    Usage,
    parse_descriptor,
    parse_hex,
)

from .conftest import CONSUMER_DESC, GAMEPAD_DESC


def test_real_descriptor_size():
    assert len(GAMEPAD_DESC) == 123


def test_real_descriptor_layout():
    p = parse_descriptor(GAMEPAD_DESC)
    assert not p.uses_report_ids
    assert p.applications == [Usage(0x01, 0x05)]
    assert p.report_length(ReportType.INPUT) == 9
    assert p.report_length(ReportType.OUTPUT) == 4
    inputs = p.fields_of(ReportType.INPUT)
    buttons, pad1, hat, pad2, axes, sim = inputs
    assert (buttons.bit_offset, buttons.bit_size, buttons.count) == (0, 1, 15)
    assert buttons.usages[0] == Usage(0x09, 1) and buttons.usages[-1] == Usage(0x09, 15)
    assert pad1.is_constant and pad1.bit_offset == 15
    assert hat.bit_offset == 16 and hat.bit_size == 4 and hat.has_null_state
    assert (hat.logical_min, hat.logical_max, hat.physical_max) == (0, 7, 315)
    assert pad2.is_constant
    assert axes.bit_offset == 24 and axes.count == 4
    assert [u.id for u in axes.usages] == [0x30, 0x31, 0x32, 0x35]
    assert (axes.logical_min, axes.logical_max) == (0, 255)
    assert sim.bit_offset == 56 and [u.id for u in sim.usages] == [0xC5, 0xC4]
    assert all(u.page == 0x02 for u in sim.usages)


def test_report_ids_add_length_byte():
    p = parse_descriptor(CONSUMER_DESC)
    assert p.uses_report_ids
    assert p.report_length(ReportType.INPUT, 1) == 3


def test_signed_logical_min():
    desc = parse_hex("05 01 09 04 a1 01 15 81 25 7f 75 08 95 01 09 30 81 02 c0")
    (f,) = parse_descriptor(desc).fields_of(ReportType.INPUT)
    assert (f.logical_min, f.logical_max, f.is_signed) == (-127, 127, True)


def test_unsigned_fallback_for_short_max():
    desc = parse_hex("05 01 09 04 a1 01 15 00 25 ff 75 08 95 01 09 30 81 02 c0")
    (f,) = parse_descriptor(desc).fields_of(ReportType.INPUT)
    assert f.logical_max == 255


def test_push_pop_and_extended_usage():
    # push; size=4; 32-bit usage 0x0001:0x0030; input; pop (size back to 8); const input
    desc = parse_hex("05 01 09 05 a1 01 75 08 95 01 a4 75 04 0b 30 00 01 00 81 02 b4 81 01 c0")
    fields = parse_descriptor(desc).fields_of(ReportType.INPUT)
    assert fields[0].usages == (Usage(0x01, 0x30),) and fields[0].bit_size == 4
    assert fields[1].bit_offset == 4 and fields[1].bit_size == 8


def test_long_item_skipped():
    desc = parse_hex("fe 02 aa bb cc") + GAMEPAD_DESC
    assert parse_descriptor(desc).report_length(ReportType.INPUT) == 9


@pytest.mark.parametrize("bad", ["05", "a1 01", "c0", "05 01 a4 b4 b4"])
def test_malformed(bad):
    with pytest.raises(DescriptorError):
        parse_descriptor(parse_hex(bad))
