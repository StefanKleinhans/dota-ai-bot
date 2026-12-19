"""Commands sent to the shim, and the per-bot command book. Spec: protocol/README.md."""

from __future__ import annotations

import math
import secrets
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

# Dota map coordinates are roughly within +/-8300; anything outside is a bug.
MAP_LIMIT = 9000.0

Source = Literal["operator", "policy"]


class Kind(StrEnum):
    NOOP = "noop"
    STOP = "stop"
    MOVE = "move"
    ATTACK = "attack"
    CAST = "cast"


@dataclass(frozen=True, slots=True)
class Command:
    kind: Kind
    x: float | None = None
    y: float | None = None
    target: int | None = None  # unit id handed out by the shim
    name: str | None = None  # ability or item to cast; aimed at target, at x/y, or at nothing

    def __post_init__(self) -> None:
        if self.kind is Kind.CAST:
            if not self.name or any(c.isspace() for c in self.name):
                raise ValueError(f"cast needs an ability name, got {self.name!r}")
            if self.target is not None and self.x is not None:
                raise ValueError("cast takes a target or a point, not both")
            if (self.x is None) != (self.y is None):
                raise ValueError("a cast point needs x and y")
            for v in (self.x, self.y):
                if v is not None and (not math.isfinite(v) or abs(v) > MAP_LIMIT):
                    raise ValueError(f"cast point must be within +/-{MAP_LIMIT}, got {self.x}, {self.y}")
            return
        if self.name is not None:
            raise ValueError(f"{self.kind} takes no ability name")
        if self.kind is Kind.MOVE:
            for v in (self.x, self.y):
                if v is None or not math.isfinite(v) or abs(v) > MAP_LIMIT:
                    raise ValueError(f"move needs finite x/y within +/-{MAP_LIMIT}, got {self.x}, {self.y}")
        elif self.x is not None or self.y is not None:
            raise ValueError(f"{self.kind} takes no coordinates")
        if (self.kind is Kind.ATTACK) != (self.target is not None):
            raise ValueError("attack needs a target, and only attack takes one")

    @classmethod
    def noop(cls) -> Command:
        return cls(Kind.NOOP)

    @classmethod
    def stop(cls) -> Command:
        return cls(Kind.STOP)

    @classmethod
    def move(cls, x: float, y: float) -> Command:
        return cls(Kind.MOVE, float(x), float(y))

    @classmethod
    def attack(cls, target: int) -> Command:
        return cls(Kind.ATTACK, target=target)

    @classmethod
    def cast(cls, name: str, target: int | None = None, x: float | None = None, y: float | None = None) -> Command:
        return cls(Kind.CAST, x=x, y=y, target=target, name=name)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Command:
        try:
            kind = Kind(data.get("kind"))
        except ValueError:
            raise ValueError(f"unknown kind {data.get('kind')!r}") from None
        if kind is Kind.MOVE:
            try:
                return cls.move(float(data["x"]), float(data["y"]))
            except (KeyError, TypeError) as e:
                raise ValueError("move needs numeric x and y") from e
        if kind is Kind.ATTACK:
            target = data.get("target")
            if isinstance(target, bool) or not isinstance(target, int):
                raise ValueError("attack needs an integer target")
            return cls.attack(target)
        if kind is Kind.CAST:
            if not isinstance(data.get("name"), str):
                raise ValueError("cast needs an ability name")
            try:
                point = {k: float(data[k]) for k in ("x", "y") if data.get(k) is not None}
                return cls.cast(data["name"], data.get("target"), **point)
            except TypeError as e:
                raise ValueError("bad cast arguments") from e
        return cls(kind)

    def encode(self, token: str) -> str:
        if self.kind is Kind.MOVE:
            return f"{token} move {self.x:.1f} {self.y:.1f}"
        if self.kind is Kind.ATTACK:
            return f"{token} attack {self.target}"
        if self.kind is Kind.CAST:
            if self.target is not None:
                return f"{token} cast {self.name} unit {self.target}"
            if self.x is not None:
                return f"{token} cast {self.name} point {self.x:.1f} {self.y:.1f}"
            return f"{token} cast {self.name} none"
        return f"{token} {self.kind.value}"


@dataclass(frozen=True, slots=True)
class Entry:
    token: str
    command: Command
    source: Source


class CommandBook:
    """Latest command per player id. Each new command gets a fresh token."""

    def __init__(self, boot_id: str | None = None) -> None:
        # The boot id makes tokens unique across brain restarts, so the shim never
        # skips a new command because its token matches one from the previous run.
        self.boot_id = boot_id or secrets.token_hex(3)
        self._seq = 0
        self._entries: dict[int, Entry] = {}

    def set(self, pid: int, command: Command, source: Source = "operator") -> str:
        self._seq += 1
        token = f"{self.boot_id}:{self._seq}"
        self._entries[pid] = Entry(token, command, source)
        return token

    def get(self, pid: int) -> Entry:
        return self._entries.get(pid) or Entry(f"{self.boot_id}:0", Command.noop(), "policy")

    def release(self, pid: int) -> None:
        """Drop an operator override so the policy takes over again."""
        self._entries.pop(pid, None)

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return {
            str(pid): {"token": e.token, "command": e.command.encode(e.token), "source": e.source}
            for pid, e in sorted(self._entries.items())
        }
