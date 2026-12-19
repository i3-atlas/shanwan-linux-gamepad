"""Interactive tools: live decoded monitor and mapping wizard."""

from __future__ import annotations

import select
import sys
import time
from dataclasses import dataclass
from typing import IO

from . import ecodes
from .device import HidrawNode
from .hid_reader import DeviceGone, HidrawReader
from .mapping import AxisMap, Mapping, dump_mapping, kernel_profile
from .protocol import GamepadLayout, GamepadState, NotAGamepadError, ReportError


def gamepad_nodes(nodes: list[HidrawNode]) -> list[tuple[HidrawNode, GamepadLayout]]:
    out = []
    for n in nodes:
        try:
            out.append((n, GamepadLayout.from_descriptor(n.read_descriptor())))
        except (NotAGamepadError, OSError, ValueError):
            continue
    return out


def format_state(st: GamepadState) -> str:
    axes = " ".join(f"{k}={v:3d}" for k, v in st.axes)
    hat = "-" if st.hat is None else str(st.hat)
    return f"buttons={st.pressed() or '[]'} hat={hat} {axes}"


def open_drains(nodes: list[HidrawNode]) -> dict[int, HidrawReader]:
    """Open interfaces that must be read but whose data is ignored (see service.py)."""
    out = {}
    for n in nodes:
        r = HidrawReader(n.devnode)
        out[r.fileno()] = r
    return out


def monitor(
    pairs: list[tuple[HidrawNode, GamepadLayout]],
    drains: list[HidrawNode] = (),  # type: ignore[assignment]
    console: IO[str] = sys.stdout,
) -> None:
    """Print decoded HID state of every gamepad interface whenever it changes."""
    readers = {}
    for n, layout in pairs:
        r = HidrawReader(n.devnode)
        readers[r.fileno()] = (n, layout, r)
    aux = open_drains(list(drains))
    last: dict[str, GamepadState] = {}
    console.write("monitoring " + ", ".join(n.label() for n, _, _ in readers.values()) + " (Ctrl+C to stop)\n")
    try:
        while readers:
            ready, _, _ = select.select(list(readers) + list(aux), [], [], 0.5)
            for fd in ready:
                if fd in aux:
                    try:
                        aux[fd].drain()
                    except DeviceGone:
                        aux.pop(fd).close()
                    continue
                n, layout, r = readers[fd]
                try:
                    reports = r.read_reports()
                except DeviceGone as exc:
                    console.write(f"{n.name}: disconnected ({exc})\n")
                    r.close()
                    del readers[fd]
                    continue
                for rep in reports:
                    try:
                        st = layout.decode(rep)
                    except ReportError as exc:
                        console.write(f"if{n.interface}: invalid report {rep.hex(' ')}: {exc}\n")
                        continue
                    if last.get(n.name) != st:
                        console.write(f"if{n.interface} {n.name}: {format_state(st)}\n")
                        last[n.name] = st
    except KeyboardInterrupt:
        pass
    finally:
        for _, _, r in readers.values():
            r.close()
        for r in aux.values():
            r.close()


# ------------------------------------------------------------ mapping wizard
@dataclass(frozen=True)
class Step:
    kind: str  # "button", "axis", "trigger"
    target: str  # key or abs code name; trigger: "BTN_xx|ABS_yy"
    prompt: str


WIZARD_STEPS = [
    Step("button", "BTN_SOUTH", "Pressione o botão INFERIOR da face (A / Cruz)"),
    Step("button", "BTN_EAST", "Pressione o botão DIREITO da face (B / Círculo)"),
    Step("button", "BTN_WEST", "Pressione o botão ESQUERDO da face (X / Quadrado)"),
    Step("button", "BTN_NORTH", "Pressione o botão SUPERIOR da face (Y / Triângulo)"),
    Step("button", "BTN_TL", "Pressione L1 / LB"),
    Step("button", "BTN_TR", "Pressione R1 / RB"),
    Step("trigger", "BTN_TL2|ABS_Z", "Pressione L2 / LT até o fim"),
    Step("trigger", "BTN_TR2|ABS_RZ", "Pressione R2 / RT até o fim"),
    Step("button", "BTN_SELECT", "Pressione SELECT / BACK"),
    Step("button", "BTN_START", "Pressione START"),
    Step("button", "BTN_MODE", "Pressione HOME / MODE (se existir)"),
    Step("button", "BTN_THUMBL", "Clique o analógico ESQUERDO (L3)"),
    Step("button", "BTN_THUMBR", "Clique o analógico DIREITO (R3)"),
    Step("axis", "ABS_X", "Mova o analógico ESQUERDO totalmente para a DIREITA"),
    Step("axis", "ABS_Y", "Mova o analógico ESQUERDO totalmente para BAIXO"),
    Step("axis", "ABS_RX", "Mova o analógico DIREITO totalmente para a DIREITA"),
    Step("axis", "ABS_RY", "Mova o analógico DIREITO totalmente para BAIXO"),
]


@dataclass(frozen=True)
class Detection:
    button: int | None = None  # 1-based
    axis: str | None = None
    invert: bool = False


class StepDetector:
    """Detects which control the user actuated, relative to a baseline state."""

    def __init__(self, layout: GamepadLayout, kind: str, baseline: GamepadState, threshold: float = 0.35):
        self.kind = kind
        self.baseline = baseline
        self.ranges = {a.name: (a.minimum, a.maximum) for a in layout.axes}
        self.threshold = threshold

    def feed(self, st: GamepadState) -> Detection | None:
        if self.kind in ("button", "trigger"):
            for i, (now, before) in enumerate(zip(st.buttons, self.baseline.buttons)):
                if now and not before:
                    return Detection(button=i + 1)
        if self.kind in ("axis", "trigger"):
            base = dict(self.baseline.axes)
            best = None
            for name, v in st.axes:
                lo, hi = self.ranges[name]
                delta = (v - base[name]) / max(1, hi - lo)
                if abs(delta) >= self.threshold and (best is None or abs(delta) > abs(best[1])):
                    best = (name, delta)
            if best:
                return Detection(axis=best[0], invert=best[1] < 0)
        return None

    def released(self, st: GamepadState) -> bool:
        if any(st.buttons):
            return False
        base = dict(self.baseline.axes)
        for name, v in st.axes:
            lo, hi = self.ranges[name]
            if abs(v - base[name]) > 0.15 * (hi - lo):
                return False
        return True


def build_mapping(layout: GamepadLayout, results: dict[str, Detection]) -> Mapping:
    """Detected controls override the kernel defaults; colliding defaults are dropped."""
    m = Mapping()
    used_buttons: dict[int, int] = {}
    detected_axes: dict[str, AxisMap] = {}
    for target, det in results.items():
        btn_name, _, abs_name = target.partition("|")
        if det.button is not None:
            used_buttons[det.button] = ecodes.key_code(btn_name)
        elif det.axis is not None:
            detected_axes[det.axis] = AxisMap(ecodes.abs_code(abs_name or btn_name), det.invert)
    taken = {a.code for a in detected_axes.values()}
    for name in layout.axis_names:
        if name in detected_axes:
            m.axes[name] = detected_axes[name]
        else:
            default = kernel_profile().axes.get(name)
            if default is not None and default.code not in taken:
                m.axes[name] = default
    spare = (ecodes.KEYS["BTN_TRIGGER_HAPPY1"] + k for k in range(40))
    for idx in range(1, len(layout.buttons) + 1):
        m.buttons[idx] = used_buttons[idx] if idx in used_buttons else next(spare)
    return m


def run_wizard(
    node: HidrawNode,
    layout: GamepadLayout,
    drains: list[HidrawNode] = (),  # type: ignore[assignment]
    console: IO[str] = sys.stdout,
    step_timeout: float = 20.0,
) -> str:
    results: dict[str, Detection] = {}
    aux = open_drains(list(drains))
    with HidrawReader(node.devnode) as reader:
        state = layout.neutral_state()

        def pump(timeout: float) -> tuple[list[GamepadState], bool]:
            ready, _, _ = select.select([reader.fileno(), sys.stdin.fileno(), *aux], [], [], timeout)
            for fd in ready:
                if fd in aux:
                    aux[fd].drain()
            skipped = False
            states = []
            if sys.stdin.fileno() in ready:
                sys.stdin.readline()
                skipped = True
            if reader.fileno() in ready:
                for rep in reader.read_reports():
                    try:
                        states.append(layout.decode(rep))
                    except ReportError:
                        pass
            return states, skipped

        console.write(f"Assistente de mapeamento em {node.label()}. ENTER pula um passo.\n")
        console.write("Solte todos os controles...\n")
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            sts, _ = pump(0.1)
            if sts:
                state = sts[-1]
        for step in WIZARD_STEPS:
            console.write(f"> {step.prompt}: ")
            console.flush()
            det = StepDetector(layout, step.kind, state)
            deadline = time.monotonic() + step_timeout
            found = None
            while found is None and time.monotonic() < deadline:
                sts, skipped = pump(0.1)
                if skipped:
                    break
                for st in sts:
                    found = det.feed(st)
                    if found:
                        break
            if found is None:
                console.write("pulado\n")
                continue
            what = f"botão {found.button}" if found.button else f"eixo {found.axis}{' (invertido)' if found.invert else ''}"
            console.write(f"{what}\n")
            results[step.target] = found
            # wait for release
            deadline = time.monotonic() + step_timeout
            released = False
            while not released and time.monotonic() < deadline:
                sts, _ = pump(0.1)
                released = any(det.released(s) for s in sts)
    for r in aux.values():
        r.close()
    return dump_mapping(build_mapping(layout, results), base="kernel", all_axes=layout.axis_names)
