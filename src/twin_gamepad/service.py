"""The driver daemon: hidraw -> decode -> uinput, with hotplug handling."""

from __future__ import annotations

import logging
import select
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from .controller import Controller
from .device import PRODUCT_ID, VENDOR_ID, HidrawNode, find_receiver_nodes
from .hid_reader import DeviceGone, HidrawReader
from .logger import RateLimiter
from .mapping import Mapping, kernel_profile
from .protocol import GamepadLayout, NotAGamepadError, ReportError
from .virtual_gamepad import GamepadSink, Identity, UInputGamepad

log = logging.getLogger(__name__)


@dataclass
class ServiceConfig:
    mapping: Mapping = field(default_factory=kernel_profile)
    vendor_id: int = VENDOR_ID
    product_id: int = PRODUCT_ID
    virtual_vendor: int | None = None  # None: reuse receiver IDs
    virtual_product: int | None = None
    virtual_version: int = 0x0001
    name_template: str = "Twin Gamepad P{player}"
    rescan_interval: float = 2.0
    strict_length: bool = False
    keep_virtual: bool = True  # keep uinput devices across receiver reconnects
    sysfs_root: str = "/sys"
    dev_root: str = "/dev"


@dataclass
class Slot:
    player: int
    node: HidrawNode
    reader: HidrawReader
    layout: GamepadLayout
    controller: Controller


def _fmt_events(events) -> str:
    from . import ecodes

    out = []
    for t, c, v in events:
        names = ecodes.KEY_NAMES if t == ecodes.EV_KEY else ecodes.ABS_NAMES
        out.append(f"{names.get(c, hex(c))}={v}")
    return " ".join(out)


def select_wait(readers: Sequence[HidrawReader], timeout: float) -> list[HidrawReader]:
    if not readers:
        time.sleep(timeout)
        return []
    ready, _, _ = select.select(list(readers), [], [], timeout)
    return ready


class TwinGamepadService:
    def __init__(
        self,
        config: ServiceConfig,
        *,
        discover: Callable[..., dict[str, list[HidrawNode]]] = find_receiver_nodes,
        open_reader: Callable[[str], HidrawReader] = HidrawReader,
        make_sink: Callable[[Identity, object], GamepadSink] = UInputGamepad,
        wait: Callable[[Sequence[HidrawReader], float], list] = select_wait,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.config = config
        self._discover = discover
        self._open_reader = open_reader
        self._make_sink = make_sink
        self._wait = wait
        self._clock = clock
        self.slots: dict[str, list[Slot]] = {}  # receiver key -> slots
        # Non-gamepad interfaces of each receiver, kept open and drained: the
        # 20bc:5500 firmware sends NO gamepad reports unless the interrupt
        # endpoint of interface 2 is being read as well (verified on hardware).
        self.aux: dict[str, list[HidrawReader]] = {}
        self.sinks: dict[int, GamepadSink] = {}  # player -> virtual device
        self._players: dict[tuple[str, int | None], int] = {}
        self._failed: set[tuple[str, str]] = set()
        self._last_scan = float("-inf")
        self._rl = RateLimiter(5.0, clock)
        self.stats = {"reports": 0, "invalid": 0, "events": 0}
        self._seen: set[int] = set()

    # -- discovery -------------------------------------------------------
    def _player_for(self, node: HidrawNode) -> int:
        key = (node.receiver_key, node.interface)
        if key not in self._players:
            self._players[key] = len(self._players) + 1
        return self._players[key]

    def scan(self) -> None:
        self._last_scan = self._clock()
        cfg = self.config
        try:
            groups = self._discover(cfg.sysfs_root, cfg.dev_root, cfg.vendor_id, cfg.product_id)
        except OSError as exc:
            log.error("device scan failed: %s", exc)
            return
        for key in [k for k in self.slots if k not in groups]:
            self._detach(key, "receiver removed")
        for key, nodes in groups.items():
            if key in self.slots:
                continue
            slots, aux = self._attach(key, nodes)
            if slots:
                self.slots[key] = slots
                self.aux[key] = aux
            else:
                for r in aux:
                    r.close()

    def _attach(self, key: str, nodes: list[HidrawNode]) -> tuple[list[Slot], list[HidrawReader]]:
        slots: list[Slot] = []
        aux: list[HidrawReader] = []
        for node in nodes:
            fail_key = (key, node.name)
            try:
                layout = GamepadLayout.from_descriptor(node.read_descriptor())
            except NotAGamepadError:
                try:
                    aux.append(self._open_reader(str(node.devnode)))
                    log.info("%s: not a gamepad, kept open and drained (receiver needs it)", node.label())
                except OSError as exc:
                    if fail_key not in self._failed:
                        log.warning("%s: cannot open auxiliary interface: %s", node.label(), exc)
                        self._failed.add(fail_key)
                continue
            except (OSError, ValueError) as exc:
                if fail_key not in self._failed:
                    log.warning("%s: cannot read/parse descriptor: %s", node.label(), exc)
                    self._failed.add(fail_key)
                continue
            try:
                reader = self._open_reader(str(node.devnode))
            except DeviceGone:
                continue
            except OSError as exc:
                if fail_key not in self._failed:
                    log.error("%s: %s", node.label(), exc)
                    self._failed.add(fail_key)
                continue
            self._failed.discard(fail_key)
            player = self._player_for(node)
            controller = Controller(layout, self.config.mapping, player)
            controller.initial_events()
            try:
                self._ensure_sink(player, controller)
            except Exception:
                reader.close()
                raise
            slots.append(Slot(player, node, reader, layout, controller))
            log.info(
                "player %d <- %s: %d-byte reports, %d buttons, hat=%s, axes=%s",
                player, node.label(), layout.report_length, len(layout.buttons),
                layout.hat is not None, ",".join(layout.axis_names),
            )
        if not slots and nodes and (key, "*") not in self._failed:
            log.warning("receiver %s found but no usable gamepad interface", key)
            self._failed.add((key, "*"))
        return slots, aux

    def _ensure_sink(self, player: int, controller: Controller) -> None:
        if player in self.sinks:
            return
        cfg = self.config
        identity = Identity(
            name=cfg.name_template.format(player=player),
            vendor=cfg.virtual_vendor if cfg.virtual_vendor is not None else cfg.vendor_id,
            product=cfg.virtual_product if cfg.virtual_product is not None else cfg.product_id,
            version=cfg.virtual_version,
            phys=f"twin-gamepad/player{player}",
        )
        self.sinks[player] = self._make_sink(identity, controller.capabilities())

    def _detach(self, key: str, reason: str) -> None:
        slots = self.slots.pop(key, [])
        for r in self.aux.pop(key, []):
            r.close()
        if slots:
            log.warning("receiver %s detached (%s)", key, reason)
        for s in slots:
            s.reader.close()
            sink = self.sinks.get(s.player)
            if sink is None:
                continue
            try:
                sink.emit(s.controller.neutral())
            except OSError as exc:
                log.error("player %d: failed to release controls: %s", s.player, exc)
            if not self.config.keep_virtual:
                sink.close()
                del self.sinks[s.player]
        self._failed = {f for f in self._failed if f[0] != key}

    # -- main loop -------------------------------------------------------
    def _handle(self, slot: Slot, report: bytes) -> None:
        self.stats["reports"] += 1
        if slot.player not in self._seen:
            self._seen.add(slot.player)
            log.info("player %d: first report from %s: %s", slot.player, slot.node.name, report.hex(" "))
        try:
            state = slot.layout.decode(report, strict=self.config.strict_length)
        except ReportError as exc:
            self.stats["invalid"] += 1
            if self._rl.allow(("invalid", slot.player)):
                log.warning("player %d: invalid report %s: %s", slot.player, report.hex(" "), exc)
            return
        events = slot.controller.update(state)
        if events:
            self.stats["events"] += len(events)
            sink = self.sinks[slot.player]
            sink.emit(events)
            if log.isEnabledFor(logging.DEBUG):
                log.debug("player %d -> %s: %s", slot.player, sink.device_path, _fmt_events(events))

    def poll_once(self, timeout: float = 0.5) -> None:
        if self._clock() - self._last_scan >= self.config.rescan_interval:
            self.scan()
        by_reader: dict[int, tuple[str, Slot | None, HidrawReader]] = {
            id(s.reader): (k, s, s.reader) for k, slots in self.slots.items() for s in slots
        }
        by_reader.update({id(r): (k, None, r) for k, rs in self.aux.items() for r in rs})
        readers = [r for _, _, r in by_reader.values()]
        try:
            ready = self._wait(readers, timeout)
        except (OSError, ValueError) as exc:  # fd closed under us
            log.debug("wait failed: %s", exc)
            ready = []
            self._last_scan = float("-inf")
        for reader in ready:
            key, slot, _ = by_reader[id(reader)]
            if key not in self.slots:
                continue
            try:
                reports = reader.read_reports()
                if slot is None:
                    self.stats["aux"] = self.stats.get("aux", 0) + len(reports)
                    continue
                for report in reports:
                    self._handle(slot, report)
            except DeviceGone as exc:
                self._detach(key, str(exc))

    def run(self, should_stop: Callable[[], bool], timeout: float = 0.5) -> None:
        log.info(
            "waiting for receiver %04x:%04x (rescan every %.1fs)",
            self.config.vendor_id, self.config.product_id, self.config.rescan_interval,
        )
        next_stats = self._clock() + 10
        while not should_stop():
            self.poll_once(timeout)
            if self._clock() >= next_stats:
                next_stats = self._clock() + 10
                log.debug("stats: %s, players attached: %s", self.stats,
                          sorted(s.player for slots in self.slots.values() for s in slots))

    def close(self) -> None:
        for key in list(self.slots):
            self._detach(key, "service stopping")
        for sink in self.sinks.values():
            sink.close()
        self.sinks.clear()
