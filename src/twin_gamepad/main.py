"""Command line interface: ``twin-gamepad <command>``."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from pathlib import Path

from . import __version__
from .device import PRODUCT_ID, VENDOR_ID, HidrawNode, find_receiver_nodes
from .hid_descriptor import describe, parse_descriptor, parse_hex
from .logger import setup_logging

log = logging.getLogger("twin_gamepad")


def _hexint(s: str) -> int:
    return int(s, 16)


def _vidpid(s: str) -> tuple[int, int]:
    v, _, p = s.partition(":")
    return int(v, 16), int(p, 16)


def _nodes(args) -> list[HidrawNode]:
    groups = find_receiver_nodes(args.sysfs, args.dev, args.vid, args.pid)
    nodes = [n for ns in groups.values() for n in ns]
    if getattr(args, "node", None):
        nodes = [n for n in nodes if n.name in args.node or str(n.devnode) in args.node]
    if getattr(args, "interface", None) is not None:
        wanted = set(args.interface)
        nodes = [n for n in nodes if n.interface in wanted]
    if not nodes:
        raise SystemExit(
            f"no matching hidraw node for {args.vid:04x}:{args.pid:04x} "
            "(receiver plugged in? run 'twin-gamepad list')"
        )
    return nodes


def _others(args, selected: list[HidrawNode]) -> list[HidrawNode]:
    """Interfaces of the same receivers that were not selected: they must still be read."""
    keys = {n.receiver_key for n in selected}
    names = {n.name for n in selected}
    groups = find_receiver_nodes(args.sysfs, args.dev, args.vid, args.pid)
    return [n for k, ns in groups.items() if k in keys for n in ns if n.name not in names]


def cmd_list(args) -> int:
    groups = find_receiver_nodes(args.sysfs, args.dev, args.vid, args.pid)
    if not groups:
        print(f"no receiver {args.vid:04x}:{args.pid:04x} found")
        return 1
    from .protocol import GamepadLayout, NotAGamepadError

    for key, nodes in groups.items():
        print(f"receiver {key}")
        for n in nodes:
            try:
                layout = GamepadLayout.from_descriptor(n.read_descriptor())
                kind = f"gamepad, {layout.report_length}-byte reports"
            except NotAGamepadError:
                kind = "not a gamepad"
            except (OSError, ValueError) as exc:
                kind = f"descriptor error: {exc}"
            print(f"  {n.devnode}  interface {n.interface}  driver={n.driver}  {n.hid_name!r}  [{kind}]")
    return 0


def cmd_describe(args) -> int:
    if args.hex_file:
        desc = parse_hex(Path(args.hex_file).read_text())
        print(describe(parse_descriptor(desc)))
        return 0
    for n in _nodes(args):
        print(f"# {n.label()}")
        print(describe(parse_descriptor(n.read_descriptor())))
    return 0


def cmd_diagnose(args) -> int:
    from .diagnostics import report

    text = report(args.sysfs, args.dev, args.vid, args.pid)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
        print(f"written to {args.output}")
    else:
        print(text)
    return 0


def cmd_capture(args) -> int:
    from .capture import capture

    nodes = _nodes(args)
    out = open(args.output, "w", encoding="utf-8") if args.output else None
    try:
        capture(nodes, args.duration, out, print_all=args.all, markers=args.markers,
                label=args.label or "", drains=_others(args, nodes))
    finally:
        if out:
            out.close()
            print(f"saved to {args.output}")
    return 0


def cmd_analyze(args) -> int:
    from .capture import analyze_records, format_analysis, load_capture

    header, records = load_capture(args.file)
    analyses, markers = analyze_records(header, records)
    print(format_analysis(header, analyses, markers, max_changes=args.max_changes))
    return 0


def cmd_monitor(args) -> int:
    from .tools import gamepad_nodes, monitor

    pairs = gamepad_nodes(_nodes(args))
    if not pairs:
        raise SystemExit("no gamepad interface found (see 'twin-gamepad diagnose')")
    monitor(pairs, _others(args, [n for n, _ in pairs]))
    return 0


def cmd_map(args) -> int:
    from .tools import gamepad_nodes, run_wizard

    pairs = gamepad_nodes(_nodes(args))
    if not pairs:
        raise SystemExit("no gamepad interface found")
    node, layout = pairs[0]
    toml = run_wizard(node, layout, _others(args, [node]))
    if args.output:
        Path(args.output).write_text(toml, encoding="utf-8")
        print(f"mapping saved to {args.output}; use: twin-gamepad run --mapping {args.output}")
    else:
        print(toml)
    return 0


def cmd_write(args) -> int:
    from .hid_reader import HidrawReader

    nodes = _nodes(args)
    if len(nodes) != 1:
        raise SystemExit("select exactly one node with --node or --interface")
    data = parse_hex(args.hex)
    with HidrawReader(nodes[0].devnode, writable=True) as r:
        n = r.write_report(data)
    print(f"wrote {n} bytes to {nodes[0].devnode}: {data.hex(' ')}")
    return 0


def cmd_run(args) -> int:
    from .mapping import load_mapping
    from .service import ServiceConfig, TwinGamepadService
    from .virtual_gamepad import LoggingGamepad, UInputGamepad

    cfg = ServiceConfig(
        mapping=load_mapping(args.mapping),
        vendor_id=args.vid,
        product_id=args.pid,
        name_template=args.name,
        rescan_interval=args.rescan,
        strict_length=args.strict,
        keep_virtual=not args.no_keep_virtual,
        sysfs_root=args.sysfs,
        dev_root=args.dev,
    )
    if args.virtual_id:
        cfg.virtual_vendor, cfg.virtual_product = _vidpid(args.virtual_id)
    service = TwinGamepadService(cfg, make_sink=LoggingGamepad if args.dry_run else UInputGamepad)
    stop = False

    def _stop(signum, _frame):
        nonlocal stop
        log.info("signal %d received, stopping", signum)
        stop = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        service.run(lambda: stop)
    finally:
        service.close()
        log.info("stats: %s", service.stats)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="twin-gamepad", description="Userspace driver for the ShanWan Twin receiver (20bc:5500)")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("-v", "--verbose", action="count", default=0)
    p.add_argument("-q", "--quiet", action="store_true")
    p.add_argument("--vid", type=_hexint, default=VENDOR_ID, help="USB vendor ID (hex, default 20bc)")
    p.add_argument("--pid", type=_hexint, default=PRODUCT_ID, help="USB product ID (hex, default 5500)")
    p.add_argument("--sysfs", default="/sys", help=argparse.SUPPRESS)
    p.add_argument("--dev", default="/dev", help=argparse.SUPPRESS)
    # -v/-q also accepted after the subcommand (SUPPRESS keeps the global value otherwise)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="count", default=argparse.SUPPRESS)
    common.add_argument("-q", "--quiet", action="store_true", default=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="command", required=True)
    _add = sub.add_parser
    sub.add_parser = lambda *a, **kw: _add(*a, parents=[common], **kw)  # type: ignore[method-assign]

    def node_filters(sp):
        sp.add_argument("--interface", "-i", type=int, action="append", help="USB interface number (repeatable)")
        sp.add_argument("--node", action="append", help="hidraw node name, e.g. hidraw3 (repeatable)")

    sp = sub.add_parser("list", help="list receivers and their hidraw interfaces")
    sp.set_defaults(func=cmd_list)

    sp = sub.add_parser("describe", help="decode HID report descriptors")
    node_filters(sp)
    sp.add_argument("--hex-file", help="parse a descriptor given as hex text instead")
    sp.set_defaults(func=cmd_describe)

    sp = sub.add_parser("diagnose", help="print a full diagnostic report")
    sp.add_argument("-o", "--output")
    sp.set_defaults(func=cmd_diagnose)

    sp = sub.add_parser("capture", help="record raw reports (all interfaces by default)")
    node_filters(sp)
    sp.add_argument("-d", "--duration", type=float, default=None, help="seconds (default: until Ctrl+C)")
    sp.add_argument("-o", "--output", help="save as JSON Lines for 'analyze'")
    sp.add_argument("--all", action="store_true", help="print every report, not only changes")
    sp.add_argument("--markers", action="store_true", help="lines typed on stdin are saved as annotations")
    sp.add_argument("--label", help="free text stored in the capture header")
    sp.set_defaults(func=cmd_capture)

    sp = sub.add_parser("analyze", help="analyse a capture file")
    sp.add_argument("file")
    sp.add_argument("--max-changes", type=int, default=40)
    sp.set_defaults(func=cmd_analyze)

    sp = sub.add_parser("monitor", help="show decoded state of each gamepad interface live")
    node_filters(sp)
    sp.set_defaults(func=cmd_monitor)

    sp = sub.add_parser("map", help="interactive wizard that writes a TOML button/axis mapping")
    node_filters(sp)
    sp.add_argument("-o", "--output")
    sp.set_defaults(func=cmd_map)

    sp = sub.add_parser("write", help="send a raw output report (first byte = report ID, 00 if none)")
    node_filters(sp)
    sp.add_argument("hex", help='e.g. "00 00 00 00 00"')
    sp.set_defaults(func=cmd_write)

    sp = sub.add_parser("run", help="run the driver (hidraw -> uinput)")
    sp.add_argument("--mapping", default="kernel", help="profile (kernel, standard, twin) or TOML file")
    sp.add_argument("--dry-run", action="store_true", help="log events instead of creating uinput devices")
    sp.add_argument("--virtual-id", help="VID:PID for virtual devices (hex, default: receiver's)")
    sp.add_argument("--name", default="Twin Gamepad P{player}", help="virtual device name template")
    sp.add_argument("--rescan", type=float, default=2.0, help="hotplug rescan interval in seconds")
    sp.add_argument("--strict", action="store_true", help="reject reports longer than the descriptor says")
    sp.add_argument("--no-keep-virtual", action="store_true", help="destroy virtual pads when the receiver goes away")
    sp.set_defaults(func=cmd_run)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(-1 if args.quiet else args.verbose)
    try:
        return args.func(args)
    except PermissionError as exc:
        log.error("%s", exc)
        return 13
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
