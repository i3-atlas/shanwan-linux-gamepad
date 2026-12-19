import json

from twin_gamepad.capture import analyze_records, format_analysis, load_capture

from .conftest import CONSUMER_DESC, GAMEPAD_DESC, make_report


def write_capture(path, reports, markers=()):
    header = {
        "type": "header", "version": 1, "created": "x", "kernel": "test", "label": "",
        "nodes": [
            {"name": "hidraw4", "interface": 0, "phys": "p/input0", "driver": "d", "hid_name": "h",
             "descriptor": GAMEPAD_DESC.hex(" ")},
            {"name": "hidraw6", "interface": 2, "phys": "p/input2", "driver": "d", "hid_name": "h",
             "descriptor": CONSUMER_DESC.hex(" ")},
        ],
    }
    with open(path, "w") as fh:
        fh.write(json.dumps(header) + "\n")
        for t, node, rep in reports:
            fh.write(json.dumps({"type": "report", "t": t, "node": node, "iface": 0, "hex": rep.hex(" ")}) + "\n")
        for t, text in markers:
            fh.write(json.dumps({"type": "marker", "t": t, "text": text}) + "\n")


def test_analysis(tmp_path):
    f = tmp_path / "c.jsonl"
    reps = [(i * 0.01, "hidraw4", make_report()) for i in range(10)]
    reps += [(0.2, "hidraw4", make_report(buttons=[4])), (0.3, "hidraw4", make_report(hat=2, x=255))]
    write_capture(f, reps, markers=[(0.19, "pressing 4")])
    header, records = load_capture(f)
    analyses, markers = analyze_records(header, records)
    a = analyses["hidraw4"]
    assert a.count == 12 and a.lengths == {9: 12}
    assert a.baseline == make_report()
    assert a.changed_bits == {0: 0b1000, 2: 0x0F ^ 0x02, 3: 0x80 ^ 0xFF}
    assert a.buttons_seen == {4}
    assert a.axis_range["X"] == (128, 255)
    assert a.decode_ok == 12
    text = format_analysis(header, analyses, markers)
    assert "hidraw6: NO REPORTS RECEIVED" in text
    assert "pressing 4" in text


def test_multiplex_hint(tmp_path):
    f = tmp_path / "c.jsonl"
    reps = [(i * 0.01, "hidraw4", bytes([1 + i % 2]) + bytes(8)) for i in range(6)]
    write_capture(f, reps)
    header, records = load_capture(f)
    text = format_analysis(header, *analyze_records(header, records))
    assert "possible controller/report ID" in text
