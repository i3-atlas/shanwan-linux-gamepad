"""Regression tests over REAL captures from the hardware.

Save captures with ``twin-gamepad capture -o tests/fixtures/captures/<name>.jsonl``.
Every report of every gamepad interface in them must decode without error.
Skipped while no capture exists (none was available when this was written).
"""

from pathlib import Path

import pytest

from twin_gamepad.capture import analyze_records, load_capture

CAPTURES = sorted((Path(__file__).parent / "fixtures" / "captures").glob("*.jsonl"))


@pytest.mark.skipif(not CAPTURES, reason="no real hardware captures in tests/fixtures/captures")
@pytest.mark.parametrize("path", CAPTURES, ids=lambda p: p.name)
def test_capture_decodes(path):
    header, records = load_capture(path)
    analyses, _ = analyze_records(header, records)
    assert analyses, "capture contains no reports"
    for a in analyses.values():
        assert not a.decode_errors, f"{a.name}: {dict(a.decode_errors)}"
