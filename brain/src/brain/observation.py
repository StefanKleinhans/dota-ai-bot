"""Typed view of the `obs` block a bot sends with each tick (see shim/src/observe.ts)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _opt(d: dict, key: str) -> float | None:
    v = d.get(key)
    return float(v) if v is not None else None


@dataclass(frozen=True, slots=True)
class UnitObs:
    name: str
    x: float
    y: float
    hp: float
    hp_max: float
    pid: int | None = None
    id: int = 0  # handed out by the shim, unique per team
    # Attack details. None when the shim couldn't read them.
    target: int | None = None  # id of the unit it's attacking
    damage: float | None = None
    attack_point: float | None = None
    interval: float | None = None
    projectile_speed: float | None = None
    since_attack: float | None = None  # seconds since its last attack
    activity: int | None = None
    cycle: float | None = None  # animation progress, 0 to 1
    attack_range: float | None = None  # heroes only
    status: str = ""  # heroes: s stunned, r rooted, x silenced, m spell immune, i invulnerable, c channelling
    incoming: tuple[tuple[float, int], ...] = ()  # attack projectiles: (distance, shooter id)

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
                target=int(d["tgt"]) if d.get("tgt") is not None else None,
                damage=_opt(d, "dmg"),
                attack_point=_opt(d, "ap"),
                interval=_opt(d, "spa"),
                projectile_speed=_opt(d, "ps"),
                since_attack=_opt(d, "la"),
                activity=int(d["act"]) if d.get("act") is not None else None,
                cycle=_opt(d, "cyc"),
                attack_range=_opt(d, "range"),
                status=str(d.get("st") or ""),
                incoming=tuple((float(p["d"]), int(p["by"])) for p in d.get("inc") or ()),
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
    id: int | None = None
    # Damaged by these within the last second
    hit_by_hero: bool = False
    hit_by_creep: bool = False
    hit_by_tower: bool = False
    status: str = ""  # as for UnitObs
    casting: bool = False
    ready: tuple[tuple[str, int], ...] = ()  # abilities and items usable now, with their level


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
                id=int(s["id"]) if s.get("id") is not None else None,
                hit_by_hero=bool(s.get("byHero")),
                hit_by_creep=bool(s.get("byCreep")),
                hit_by_tower=bool(s.get("byTower")),
                status=str(s.get("st") or ""),
                casting=bool(s.get("casting")),
                ready=tuple((str(r["n"]), int(r.get("l", 1))) for r in s.get("ready") or ()),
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
