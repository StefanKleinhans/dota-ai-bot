"""Decision policies. Phase 0 has two: operator-only, and a patrol demo for the closed loop."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

from .commands import Command
from .telemetry import Tick


class Policy(Protocol):
    def decide(self, tick: Tick) -> Command | None:
        """Return a new command for this bot, or None to keep the current one."""
        ...


class OperatorPolicy:
    """Never decides anything; commands come only from POST /command."""

    def decide(self, tick: Tick) -> Command | None:
        return None


@dataclass
class _Patrol:
    a: tuple[float, float]
    b: tuple[float, float]
    heading_to_b: bool


class PatrolPolicy:
    """Walks each bot back and forth between its spawn point and a point a short way
    toward the map centre, switching target on arrival.

    This proves the full loop: the hero's live position from the shim's tick drives the
    next order. The patrol stays inside the base, so it's safe in a real lobby.
    """

    def __init__(self, distance: float = 700.0, arrive_radius: float = 150.0) -> None:
        self.distance = distance
        self.arrive_radius = arrive_radius
        self._patrols: dict[int, _Patrol] = {}

    def decide(self, tick: Tick) -> Command | None:
        if not tick.alive:
            return None
        p = self._patrols.get(tick.pid)
        if p is None:
            a = (tick.x, tick.y)
            norm = math.hypot(tick.x, tick.y)
            ux, uy = ((-tick.x / norm, -tick.y / norm) if norm > 1e-6 else (1.0, 0.0))
            b = (tick.x + ux * self.distance, tick.y + uy * self.distance)
            self._patrols[tick.pid] = _Patrol(a, b, heading_to_b=True)
            return Command.move(*b)

        target = p.b if p.heading_to_b else p.a
        if math.hypot(tick.x - target[0], tick.y - target[1]) <= self.arrive_radius:
            p.heading_to_b = not p.heading_to_b
            return Command.move(*(p.b if p.heading_to_b else p.a))
        return None
