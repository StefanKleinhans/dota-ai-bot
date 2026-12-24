"""When to use abilities and active items.

`Casting.decide` looks for, in this order:
  1. interrupt an enemy hero who is channelling
  2. a kill with what's ready now (blinking in if that gets us there)
  3. survival while backing off or fleeing: protect ourselves, stop the pursuer, blink away
  4. protect an ally who is being hit
  5. fight: buffs, stuns and nukes while we're ahead
  6. harass with nukes while there's plenty of mana
  7. upkeep: healing, mana, teleporting between lane and base
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .commands import MAP_LIMIT, Command
from .observation import UnitObs
from .spells import Spell, Use, spell
from .telemetry import Tick

Point = tuple[float, float]

HULL = 50.0
LATENCY_S = 0.12
TURN_S = 0.08
ARMOR = 0.75  # share of attack damage an average hero takes
KILL_MARGIN = 25.0  # regeneration and small errors
STUN_OVERLAP_S = 1.0  # don't stun a hero a teammate has just gone for
RETRY_S = 1.5  # a spell that's still ready right after casting it must have failed
BLINK_RANGE = 1150.0
FLEE_RADIUS = 700.0
HARASS_MANA = 0.7
FIGHT_MANA = 0.2
TP = "item_tpscroll"
TP_DISTANCE = 5500.0
# Any order before the channel shows up would cancel it (seen live: Lina tried three times).
TP_CHANNEL_S = 3.2
SPIN_S = 5.0  # Blade Fury and the like
# An enemy hero who vanished this close, this recently, may be invisible right next to us.
VANISHED_RADIUS = 1000.0
VANISHED_S = 4.0


@dataclass
class Situation:
    """What the laning policy already worked out this tick."""

    odds: float  # fight odds around us
    backing_off: bool
    retreating: bool
    home: Point
    lane_post: Point
    under_tower: bool  # an enemy tower can hit us here


@dataclass
class _Seen:
    t: float
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0


@dataclass
class Cast:
    command: Command
    busy_s: float  # how long not to give other orders
    spin_s: float = 0.0  # a spin that keeps us free to move: walk while it lasts
    flee: bool = False  # cast to get away


@dataclass
class Casting:
    _seen: dict[tuple[int, int], _Seen] = field(default_factory=dict)  # (team, unit id) -> movement
    _stunned_until: dict[tuple[int, int], float] = field(default_factory=dict)
    _retry_at: dict[tuple[int, str], float] = field(default_factory=dict)

    def track(self, tick: Tick) -> None:
        for h in tick.obs.enemy_heroes:
            old = self._seen.get((tick.team, h.id))
            if old is None or tick.dota_time - old.t > 1.0:
                self._seen[(tick.team, h.id)] = _Seen(tick.dota_time, h.x, h.y)
            elif tick.dota_time - old.t > 0.1:
                dt = tick.dota_time - old.t
                self._seen[(tick.team, h.id)] = _Seen(tick.dota_time, h.x, h.y, (h.x - old.x) / dt, (h.y - old.y) / dt)

    def vanished_near(self, tick: Tick, radius: float = VANISHED_RADIUS, within_s: float = VANISHED_S) -> bool:
        """An enemy hero we can't see now was close a moment ago (invisibility, or fog)."""
        visible = {h.id for h in tick.obs.enemy_heroes if h.hp > 0}
        return any(
            team == tick.team and hid not in visible and 0 < tick.dota_time - s.t <= within_s
            and math.dist((s.x, s.y), (tick.x, tick.y)) < radius
            for (team, hid), s in self._seen.items()
        )

    def decide(self, tick: Tick, at: Situation) -> Cast | None:
        me = tick.obs.me
        if "s" in me.status:
            return None
        now = tick.dota_time
        ready = [(n, lv) for n, lv in me.ready if now >= self._retry_at.get((tick.pid, n), -1e9)]
        spells = [(s, lv) for n, lv in ready if (s := spell(n)) and s.use is not Use.SKIP] if "x" not in me.status else []
        items = {n for n, _ in ready if n.startswith("item_")}
        enemies = [h for h in tick.obs.enemy_heroes if h.hp > 0 and "i" not in h.status]
        return (
            self._interrupt(tick, spells, enemies)
            or self._kill(tick, at, spells, items, enemies)
            or self._survive(tick, at, spells, items, enemies)
            or self._protect(tick, spells, items)
            or self._fight(tick, at, spells, items, enemies)
            or self._harass(tick, at, spells, enemies)
            or self._upkeep(tick, at, spells, items, enemies)
        )

    # --- 1 to 3 -----------------------------------------------------------------------

    def _interrupt(self, tick: Tick, spells: list, enemies: list[UnitObs]) -> Cast | None:
        for h in enemies:
            if "c" in h.status:
                for s, lv in self._of(spells, Use.DISABLE):
                    if self._reaches(tick, s, lv, h):
                        return self._cast(tick, s, lv, h)
        return None

    def _kill(self, tick: Tick, at: Situation, spells: list, items: set[str], enemies: list[UnitObs]) -> Cast | None:
        me = tick.obs.me
        for h in sorted(enemies, key=lambda h: h.hp):
            usable = [(s, lv) for s, lv in self._of(spells, Use.DISABLE, Use.NUKE) if not (s.channel and s.use is Use.DISABLE)]
            near = [(s, lv) for s, lv in usable if self._reaches(tick, s, lv, h)]
            plan = self._plan(tick, near, h, _dist(tick, h) <= me.attack_range + HULL + 100)
            if plan:
                return self._cast(tick, *plan[0], h)
            # Out of reach: blink in, if we'd win what follows.
            if "item_blink" in items and at.odds >= 1.2 and not at.retreating and usable:
                reach = min(s.range(lv) for s, lv in usable) * 0.8
                if _dist(tick, h) < BLINK_RANGE + reach and self._plan(tick, usable, h, False):
                    spot = _toward((h.x, h.y), (tick.x, tick.y), max(150.0, min(reach, 500.0)))
                    if not any(math.dist(spot, (t.x, t.y)) < 900 for t in tick.obs.enemy_towers):
                        return self._item(tick, "item_blink", point=spot)
        return None

    def _plan(self, tick: Tick, usable: list, h: UnitObs, can_attack: bool) -> list[tuple[Spell, int]]:
        """The spells that kill `h`, in casting order, using as few as possible. Empty if none do."""
        usable = [(s, lv) for s, lv in usable if not ("m" in h.status and s.damage_type != "physical")]
        stun = next(((s, lv) for s, lv in usable if s.use is Use.DISABLE), None)
        hits = (2 if stun else 1) if can_attack else 0
        need = h.hp + KILL_MARGIN - hits * tick.obs.me.attack_damage * ARMOR
        mana, total, used = tick.mana, 0.0, []
        for s, lv in sorted(usable, key=lambda p: (p[0].ultimate, -p[0].damage(p[1]))):
            if total >= need:
                break
            if s.damage(lv) > 0 and s.mana(lv) <= mana:
                mana -= s.mana(lv)
                total += s.damage(lv)
                used.append((s, lv))
        if total < need or not used:
            return []
        if stun and stun not in used and stun[0].mana(stun[1]) <= mana:
            used.append(stun)
        stunned = "s" in h.status or self._stun_pending(tick, h)
        # Stun first, unless they can't move anyway.
        return sorted(used, key=lambda p: (p[0].use is Use.DISABLE) == stunned)

    def _survive(self, tick: Tick, at: Situation, spells: list, items: set[str], enemies: list[UnitObs]) -> Cast | None:
        if not (at.backing_off or at.retreating) or not enemies:
            return None
        pursuer = min(enemies, key=lambda h: _dist(tick, h))
        if _dist(tick, pursuer) > FLEE_RADIUS:
            return None
        hurt = tick.hp < 0.5 * tick.hp_max
        if hurt or tick.obs.me.hit_by_hero:
            for s, lv in self._of(spells, Use.SAVE):
                if tick.obs.me.id is not None:
                    return self._cast(tick, s, lv, None, target_id=tick.obs.me.id)
            for s, lv in self._of(spells, Use.DISABLE):
                if not s.channel and "s" not in pursuer.status and not self._stun_pending(tick, pursuer) and self._reaches(tick, s, lv, pursuer):
                    return self._cast(tick, s, lv, pursuer)
            for s, lv in self._of(spells, Use.SPIN):
                return self._spin(tick, s, lv, flee=True)
        if hurt:
            if "item_blink" in items:
                return self._item(tick, "item_blink", point=_toward((tick.x, tick.y), at.home, BLINK_RANGE))
            if "item_glimmer_cape" in items and tick.obs.me.id is not None:
                return self._item(tick, "item_glimmer_cape", target=tick.obs.me.id)
            if tick.obs.me.hit_by_hero:
                for name in ("item_magic_wand", "item_magic_stick"):
                    if name in items:
                        return self._item(tick, name)
        if "item_phase_boots" in items:
            return self._item(tick, "item_phase_boots")
        return None

    # --- 4 to 6 -----------------------------------------------------------------------

    def _protect(self, tick: Tick, spells: list, items: set[str]) -> Cast | None:
        attacked = {h.target for h in tick.obs.enemy_heroes if h.hp > 0 and h.target is not None}
        for a in sorted(tick.obs.ally_heroes, key=lambda a: a.hp_frac):
            if a.hp <= 0 or a.hp_frac > 0.7 or a.id not in attacked:
                continue
            for s, lv in self._of(spells, Use.SAVE):
                if self._reaches(tick, s, lv, a):
                    return self._cast(tick, s, lv, a)
            if "item_glimmer_cape" in items and a.hp_frac < 0.4 and _dist(tick, a) < 600:
                return self._item(tick, "item_glimmer_cape", target=a.id)
        return None

    def _fight(self, tick: Tick, at: Situation, spells: list, items: set[str], enemies: list[UnitObs]) -> Cast | None:
        me = tick.obs.me
        close = [h for h in enemies if _dist(tick, h) < max(600.0, me.attack_range + 150)]
        if not close or at.odds < 1.0 or at.backing_off or at.retreating or at.under_tower:
            return None
        ours = {me.id, *(a.id for a in tick.obs.ally_heroes)}
        fighting = me.hit_by_hero or any(h.target in ours for h in close) or any(h.hp_frac < 0.5 for h in close)
        if not fighting:
            return None
        target = min(close, key=lambda h: h.hp)
        big = len(close) >= 2 or target.hp_frac < 0.6
        mana_left = tick.mana / tick.mana_max if tick.mana_max > 0 else 0.0

        for s, lv in self._of(spells, Use.BUFF):
            if big or not s.ultimate:
                return self._cast(tick, s, lv, None)
        for name, wanted in (
            ("item_black_king_bar", len(close) >= 2 and me.hit_by_hero),
            ("item_satanic", tick.hp < 0.5 * tick.hp_max),
            ("item_manta", True),
            ("item_shivas_guard", True),
            ("item_mask_of_madness", at.odds > 1.5 and me.attack_range < 200),
            ("item_phase_boots", True),
        ):
            if wanted and name in items:
                return self._item(tick, name)
        if mana_left > FIGHT_MANA:
            for s, lv in self._of(spells, Use.DISABLE):
                if "s" not in target.status and not self._stun_pending(tick, target) and self._reaches(tick, s, lv, target):
                    return self._cast(tick, s, lv, target)
            for s, lv in self._of(spells, Use.NUKE):
                if not s.ultimate and self._reaches(tick, s, lv, target):
                    return self._cast(tick, s, lv, target)
        for s, lv in self._of(spells, Use.SPIN):
            if _dist(tick, target) < 250:
                return self._spin(tick, s, lv, flee=False)
        if big and at.odds >= 1.1:
            for s, lv in self._of(spells, Use.FIGHT_ULT):
                if self._reaches(tick, s, lv, target) and (s.channel or self._neighbours(tick, target) >= 1):
                    return self._cast(tick, s, lv, target)
        return None

    def _harass(self, tick: Tick, at: Situation, spells: list, enemies: list[UnitObs]) -> Cast | None:
        if at.retreating or at.under_tower or tick.mana < HARASS_MANA * tick.mana_max:
            return None
        for s, lv in self._of(spells, Use.NUKE):
            if s.ultimate or s.damage(lv) <= 0:
                continue
            for h in sorted(enemies, key=lambda h: h.hp):
                if self._reaches(tick, s, lv, h):
                    return self._cast(tick, s, lv, h)
        return None

    # --- 7 ----------------------------------------------------------------------------

    def _upkeep(self, tick: Tick, at: Situation, spells: list, items: set[str], enemies: list[UnitObs]) -> Cast | None:
        missing_mana = tick.mana_max - tick.mana
        if "item_arcane_boots" in items and missing_mana > 200:
            return self._item(tick, "item_arcane_boots")
        safe = not enemies and not tick.obs.me.hit_by_hero and not self.vanished_near(tick)
        if safe and tick.hp < 0.6 * tick.hp_max and math.dist((tick.x, tick.y), at.home) > 2500:
            for s, lv in self._of(spells, Use.HEAL):
                return self._cast(tick, s, lv, None, point=(tick.x, tick.y))
        if TP in items and safe and not tick.obs.me.hit_by_creep and not tick.obs.me.hit_by_tower:
            here = (tick.x, tick.y)
            if at.retreating and math.dist(here, at.home) > TP_DISTANCE:
                return self._item(tick, TP, point=at.home, busy=TP_CHANNEL_S)
            healthy = tick.hp > 0.8 * tick.hp_max and not at.retreating
            if healthy and tick.dota_time > 60 and math.dist(here, at.home) < 2000 and math.dist(here, at.lane_post) > TP_DISTANCE:
                return self._item(tick, TP, point=at.lane_post, busy=TP_CHANNEL_S)
        return None

    # --- helpers ----------------------------------------------------------------------

    @staticmethod
    def _of(spells: list, *uses: Use) -> list[tuple[Spell, int]]:
        return [(s, lv) for s, lv in spells if s.use in uses]

    @staticmethod
    def _reaches(tick: Tick, s: Spell, level: int, u: UnitObs) -> bool:
        if "m" in u.status and s.damage_type != "physical" and s.use is not Use.SAVE:
            return False
        return _dist(tick, u) <= s.range(level) + HULL

    def _stun_pending(self, tick: Tick, h: UnitObs) -> bool:
        return tick.dota_time < self._stunned_until.get((tick.team, h.id), -1e9)

    @staticmethod
    def _neighbours(tick: Tick, h: UnitObs) -> int:
        others = (*tick.obs.enemy_heroes, *tick.obs.enemy_creeps)
        return sum(u.hp > 0 and u.id != h.id and math.dist((u.x, u.y), (h.x, h.y)) < 500 for u in others)

    def _cast(
        self, tick: Tick, s: Spell, level: int, target: UnitObs | None, target_id: int | None = None, point: Point | None = None
    ) -> Cast:
        now = tick.dota_time
        self._retry_at[(tick.pid, s.name)] = now + RETRY_S + s.cast_point(level)
        busy = LATENCY_S + TURN_S + s.cast_point(level) + 0.1
        if target is not None and s.use is Use.DISABLE:
            travel = _dist(tick, target) / s.speed if s.speed else 0.0
            self._stunned_until[(tick.team, target.id)] = now + busy + travel + STUN_OVERLAP_S
        if target_id is not None:
            return Cast(Command.cast(s.name, target=target_id), busy)
        if target is not None and s.unit_target:
            return Cast(Command.cast(s.name, target=target.id), busy)
        if target is not None and s.point_target:
            point = self._lead(tick, s, level, target)
        if point is not None:
            return Cast(Command.cast(s.name, x=_clamp(point[0]), y=_clamp(point[1])), busy)
        return Cast(Command.cast(s.name), busy)

    def _spin(self, tick: Tick, s: Spell, level: int, flee: bool) -> Cast:
        cast = self._cast(tick, s, level, None)
        return Cast(cast.command, cast.busy_s, spin_s=SPIN_S, flee=flee)

    def _lead(self, tick: Tick, s: Spell, level: int, h: UnitObs) -> Point:
        """Where `h` will be when the spell lands, within casting range."""
        seen = self._seen.get((tick.team, h.id))
        delay = LATENCY_S + TURN_S + s.cast_point(level) + (_dist(tick, h) / s.speed if s.speed else 0.3)
        x, y = (h.x + seen.vx * delay * 0.8, h.y + seen.vy * delay * 0.8) if seen and "s" not in h.status else (h.x, h.y)
        me, reach = (tick.x, tick.y), s.range(level)
        return _toward(me, (x, y), reach) if reach and math.dist(me, (x, y)) > reach else (x, y)

    def _item(self, tick: Tick, name: str, target: int | None = None, point: Point | None = None, busy: float = 0.2) -> Cast:
        self._retry_at[(tick.pid, name)] = tick.dota_time + RETRY_S
        if point is not None:
            return Cast(Command.cast(name, x=_clamp(point[0]), y=_clamp(point[1])), busy)
        return Cast(Command.cast(name, target=target), busy)


def _clamp(v: float) -> float:
    return max(-MAP_LIMIT, min(MAP_LIMIT, v))


def _dist(tick: Tick, u: UnitObs) -> float:
    return math.hypot(u.x - tick.x, u.y - tick.y)


def _toward(a: Point, b: Point, d: float) -> Point:
    n = math.dist(a, b)
    return a if n < 1e-6 else (a[0] + (b[0] - a[0]) * d / n, a[1] + (b[1] - a[1]) * d / n)
