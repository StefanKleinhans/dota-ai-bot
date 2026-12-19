"""Typed view of the `obs` block a bot sends with each tick (see shim/src/observe.ts)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class UnitObs:
    name: str
    x: float
    y: float
    hp: float
    hp_max: float
    pid: int | None = None
    id: int = 0  # handed out by the shim, unique per team

    @property
    def hp_frac(self) -> float:
        return self.hp / self.hp_max if self.hp_max > 0 else 0.0

    @classmethod
    def from_json(cls, d: Any) -> UnitObs:
        if not isinstance(d, dict):
            raise ValueError("unit must be an object")
        pid = d.get("pid")
        try:
            return cls(
                name=str(d.get("n", "")),
                x=float(d["x"]),
                y=float(d["y"]),
                hp=float(d.get("hp", 0)),
                hp_max=float(d.get("hpm", 0)),
                pid=int(pid) if pid is not None else None,
                id=int(d.get("id", 0)),
            )
        except KeyError as e:
            raise ValueError(f"unit missing field {e}") from None
        except TypeError as e:
            raise ValueError(f"bad unit field: {e}") from None


@dataclass(frozen=True, slots=True)
class SelfObs:
    level: int = 0
    gold: int = 0
    attack_range: float = 0.0
    attack_damage: float = 0.0
    move_speed: float = 0.0
    # Not confirmed in every API version, so the shim may leave these out.
    attack_point: float = 0.4
    projectile_speed: float = 900.0
    attack_interval: float = 1.6
    last_hits: int | None = None


@dataclass(frozen=True, slots=True)
class Observation:
    me: SelfObs = field(default_factory=SelfObs)
    enemy_heroes: tuple[UnitObs, ...] = ()
    ally_heroes: tuple[UnitObs, ...] = ()
    enemy_creeps: tuple[UnitObs, ...] = ()
    ally_creeps: tuple[UnitObs, ...] = ()
    enemy_towers: tuple[UnitObs, ...] = ()
    ally_towers: tuple[UnitObs, ...] = ()

    @classmethod
    def from_json(cls, d: Any) -> Observation:
        if d is None:
            return cls()
        if not isinstance(d, dict):
            raise ValueError("obs must be an object")

        def units(key: str) -> tuple[UnitObs, ...]:
            raw = d.get(key) or []
            # Lua encodes an empty table as [] but could also send {}; treat both as empty.
            if isinstance(raw, dict):
                raw = list(raw.values())
            return tuple(UnitObs.from_json(u) for u in raw)

        s = d.get("self") or {}
        return cls(
            me=SelfObs(
                level=int(s.get("lvl", 0)),
                gold=int(s.get("gold", 0)),
                attack_range=float(s.get("range", 0)),
                attack_damage=float(s.get("dmg", 0)),
                move_speed=float(s.get("ms", 0)),
                attack_point=float(s.get("ap", 0.4)),
                projectile_speed=float(s.get("ps", 900)),
                attack_interval=float(s.get("spa", 1.6)),
                last_hits=int(s["lh"]) if s.get("lh") is not None else None,
            ),
            enemy_heroes=units("eh"),
            ally_heroes=units("ah"),
            enemy_creeps=units("ec"),
            ally_creeps=units("ac"),
            enemy_towers=units("et"),
            ally_towers=units("at"),
        )

    def counts(self) -> dict[str, int]:
        return {
            "enemy_heroes": len(self.enemy_heroes),
            "ally_heroes": len(self.ally_heroes),
            "enemy_creeps": len(self.enemy_creeps),
            "ally_creeps": len(self.ally_creeps),
            "enemy_towers": len(self.enemy_towers),
            "ally_towers": len(self.ally_towers),
        }
