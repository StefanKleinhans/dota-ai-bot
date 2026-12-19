"""What will hit a creep soon, and who would win a fight. No state: works on one observation."""

from __future__ import annotations

import math

from .observation import Observation, SelfObs, UnitObs

# When the engine's "last attack time" is taken: as the hit leaves the attacker (True), or as
# the swing starts (False). NOT yet checked in game; test with a live recording.
LAST_ATTACK_IS_LAUNCH = True

HORIZON_S = 2.5
MELEE_RANGE = 200.0  # units at or below this have no projectile
# Projectiles are aimed at the target's centre but count as hits a bit earlier.
PROJECTILE_HIT_RADIUS = 24.0


def damage_factor(creep: UnitObs) -> float:
    """Share of a hero's attack damage a lane creep actually takes."""
    if "siege" in creep.name:
        return 0.5  # fortified armor
    if "melee" in creep.name or "flagbearer" in creep.name:
        return 0.89  # 2 armor
    return 1.0


def damage_to_creep(attacker: UnitObs, creep: UnitObs) -> float:
    dmg = attacker.damage or 0.0
    if "ranged" in attacker.name and "creep" in attacker.name:
        dmg *= 1.5  # piercing attacks against creeps (recorded live: drops of 31 and 35)
    return dmg * damage_factor(creep)


def _is_ranged(u: UnitObs) -> bool:
    return (u.projectile_speed or 0) > 0 and "melee" not in u.name and "flagbearer" not in u.name


def hits_on(creep: UnitObs, obs: Observation) -> list[tuple[float, float]] | None:
    """Upcoming hits from our creeps and towers as (seconds from now, damage), soonest first.

    None if nothing about our creeps' attacks is known, so the caller has to estimate.
    """
    attackers = [*obs.ally_creeps, *obs.ally_towers]
    if not any(a.since_attack is not None for a in obs.ally_creeps):
        return None
    by_id = {a.id: a for a in attackers}
    hits: list[tuple[float, float]] = []

    for gap, shooter in creep.incoming:
        a = by_id.get(shooter)
        if a is not None and a.projectile_speed:
            hits.append((max(0.0, gap - PROJECTILE_HIT_RADIUS) / a.projectile_speed, damage_to_creep(a, creep)))

    for a in attackers:
        if a.target != creep.id or a.since_attack is None or not a.interval:
            continue
        flight = 0.0
        if _is_ranged(a):
            gap = math.hypot(a.x - creep.x, a.y - creep.y)
            flight = max(0.0, gap - PROJECTILE_HIT_RADIUS) / a.projectile_speed
        launch = a.interval - a.since_attack
        if not LAST_ATTACK_IS_LAUNCH:
            launch += a.attack_point or 0.0
            if launch >= a.interval:  # still winding up the current swing
                launch -= a.interval
        # Overdue (it was walking or turning): it still needs a full wind-up.
        if launch < 0:
            launch = a.attack_point or 0.4
        while launch + flight < HORIZON_S:
            hits.append((launch + flight, damage_to_creep(a, creep)))
            launch += a.interval
    return sorted(hits)


def health_at(creep: UnitObs, hits: list[tuple[float, float]], t: float) -> float:
    return creep.hp - sum(dmg for when, dmg in hits if when <= t)


def _strength(hp: float, damage: float | None, interval: float | None) -> tuple[float, float]:
    return hp, (damage or 50.0) / (interval or 1.6)


def fight_odds(hp: float, me: SelfObs, allies: list[UnitObs], enemies: list[UnitObs]) -> float:
    """Our fighting strength over theirs, from health and attacks only. Above 1: we'd win.

    Spells and items aren't counted, so ask for a clear margin before picking a fight.
    """
    ours = [_strength(hp, me.attack_damage, me.attack_interval)]
    ours += [_strength(a.hp, a.damage, a.interval) for a in allies]
    theirs = [_strength(e.hp, e.damage, e.interval) for e in enemies]

    def total(side: list[tuple[float, float]]) -> float:
        return sum(h for h, _ in side) * sum(d for _, d in side)

    return total(ours) / total(theirs) if total(theirs) > 0 else math.inf
