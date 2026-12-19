"""Basic laning: follow the creep wave, last-hit, back off when hurt or near a tower.

Each tick a bot does the first of these that applies:
  1. dead: forget everything (it starts fresh after respawning)
  2. hurt: walk home and stay there until healed
  3. too close to an enemy tower: step out of its range
  4. attack in progress: let it finish (a new order would cancel the wind-up)
  5. a creep will be killable when our hit lands: attack it
  6. otherwise stand behind our own creeps, or wait at our tower if there are none
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

from .commands import MAP_LIMIT, Command
from .observation import UnitObs
from .telemetry import Tick

Point = tuple[float, float]

RADIANT, DIRE = 2, 3
TOP, MID, BOT = "top", "mid", "bot"

# Lane by slot on the team. Two supports/cores share each side lane.
LANES = (MID, BOT, BOT, TOP, TOP)

FOUNTAIN: dict[int, Point] = {RADIANT: (-6900, -6300), DIRE: (6800, 5900)}
# Where to wait for a wave: next to our own tier 1 tower.
POST: dict[tuple[int, str], Point] = {
    (RADIANT, TOP): (-6350, 1600),
    (RADIANT, MID): (-1700, -1550),
    (RADIANT, BOT): (4600, -6100),
    (DIRE, TOP): (-4900, 5900),
    (DIRE, MID): (750, 850),
    (DIRE, BOT): (6250, -2000),
}

RETREAT_HP = 0.35
RETURN_HP = 0.80
TOWER_DANGER = 900.0  # tower range is 700, plus hull sizes and a margin
MAX_CHASE = 250.0  # how far beyond attack range we'll walk for a last hit
MELEE_RANGE = 200.0  # heroes at or below this have no projectile
HULL = 50.0  # attack range is measured between hulls, positions between centres

LATENCY_S = 0.12  # order decided -> executed in game: half a tick, RTT, next Think
TURN_S = 0.08
MIN_DAMAGE = 0.94  # attack damage is an average; plan for a low roll
DPS_WINDOW_S = 2.0
# Count on only part of the damage our creeps should do before our hit lands. A late hit
# still kills; an early one leaves the creep alive and wastes the cooldown.
EXPECTED_DAMAGE_SHARE = 0.6
MOVE_EPSILON = 100.0


def lane_of(pid: int) -> str:
    return LANES[pid % 5]


def lane_at(p: Point) -> str:
    """Which lane a map position belongs to. The mid lane runs along x = y."""
    if p[1] - p[0] > 3500:
        return TOP
    if p[0] - p[1] > 3500:
        return BOT
    return MID


def dist(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def toward(a: Point, b: Point, d: float) -> Point:
    """The point `d` units from `a` in the direction of `b` (negative `d`: away from it)."""
    n = dist(a, b)
    if n < 1e-6:
        return a
    return (a[0] + (b[0] - a[0]) * d / n, a[1] + (b[1] - a[1]) * d / n)


def pos(u: UnitObs | Tick) -> Point:
    return (u.x, u.y)


def damage_factor(creep: UnitObs) -> float:
    """Share of a hero's attack damage a lane creep actually takes."""
    if "siege" in creep.name:
        return 0.5  # fortified armor
    if "melee" in creep.name or "flagbearer" in creep.name:
        return 0.89  # 2 armor
    return 1.0


@dataclass
class _Bot:
    retreating: bool = False
    move_target: Point | None = None
    target: int | None = None
    busy_until: float = -1e9  # attack wind-up in progress
    ready_at: float = -1e9  # next attack available
    attacks: int = 0


@dataclass
class _Creep:
    history: deque[tuple[float, float]] = field(default_factory=lambda: deque(maxlen=32))

    def add(self, t: float, hp: float) -> None:
        if not self.history or t > self.history[-1][0]:
            self.history.append((t, hp))

    def dps(self) -> float:
        """Recent damage per second, 0 until there's enough history."""
        if len(self.history) < 2:
            return 0.0
        t1, hp1 = self.history[-1]
        t0, hp0 = next((t, h) for t, h in self.history if t >= t1 - DPS_WINDOW_S)
        # Dividing by at least a second keeps one early hit from looking like huge DPS.
        return max(0.0, hp0 - hp1) / max(t1 - t0, 1.0)


class LaningPolicy:
    def __init__(self) -> None:
        self._bots: dict[int, _Bot] = {}
        self._creeps: dict[tuple[int, int], _Creep] = {}
        self._claims: dict[tuple[int, int], tuple[int, float]] = {}  # creep -> (pid, until)
        self._last_time = -1e9

    def decide(self, tick: Tick) -> Command | None:
        now = tick.dota_time
        if now < self._last_time - 5:  # the clock jumped back: a new match
            self.__init__()
        self._last_time = max(self._last_time, now)

        if not tick.alive:
            self._bots.pop(tick.pid, None)
            return None
        bot = self._bots.setdefault(tick.pid, _Bot())
        self._track(tick)
        me = pos(tick)

        hp = tick.hp / tick.hp_max if tick.hp_max > 0 else 1.0
        if hp < RETREAT_HP:
            bot.retreating = True
        elif hp >= RETURN_HP:
            bot.retreating = False
        if bot.retreating:
            return self._move(bot, me, FOUNTAIN[tick.team])

        for tower in tick.obs.enemy_towers:
            if dist(me, pos(tower)) < TOWER_DANGER:
                return self._move(bot, me, toward(pos(tower), me, TOWER_DANGER + 150))

        if bot.target is not None:
            if now < bot.busy_until and any(c.id == bot.target for c in tick.obs.enemy_creeps):
                return None
            bot.target = None
            bot.move_target = None  # the attack replaced the move order, so order it again

        return self._last_hit(tick, bot) or self._move(bot, me, self._stand(tick))

    # --- last-hitting -----------------------------------------------------------------

    def _last_hit(self, tick: Tick, bot: _Bot) -> Command | None:
        now, me, stats = tick.dota_time, pos(tick), tick.obs.me
        best: tuple[float, UnitObs, float] | None = None  # (predicted hp, creep, walk time)
        for c in tick.obs.enemy_creeps:
            claim = self._claims.get((tick.team, c.id))
            if claim and claim[0] != tick.pid and now < claim[1]:
                continue
            gap = dist(me, pos(c)) - stats.attack_range - HULL
            if gap > MAX_CHASE or self._tower_covers(tick, toward(me, pos(c), max(0.0, gap))):
                continue
            walk = max(0.0, gap) / max(stats.move_speed, 100.0)
            lead = max(LATENCY_S + TURN_S + walk, bot.ready_at - now) + stats.attack_point
            if stats.attack_range > MELEE_RANGE and stats.projectile_speed > 0:
                lead += min(dist(me, pos(c)), stats.attack_range) / stats.projectile_speed
            track = self._creeps.get((tick.team, c.id))
            incoming = (track.dps() if track else 0.0) * lead
            predicted = c.hp - incoming
            if c.hp - incoming * EXPECTED_DAMAGE_SHARE <= stats.attack_damage * MIN_DAMAGE * damage_factor(c):
                if best is None or predicted < best[0]:
                    best = (predicted, c, walk)
        # Wait out the rest of the cooldown first, unless it ends before the order lands.
        if best is None or bot.ready_at - now > LATENCY_S:
            return None

        _, creep, walk = best
        swing_at = max(now + LATENCY_S + TURN_S + walk, bot.ready_at)
        bot.target = creep.id
        bot.busy_until = swing_at + stats.attack_point + 0.1
        bot.ready_at = swing_at + stats.attack_interval
        bot.attacks += 1
        self._claims[(tick.team, creep.id)] = (tick.pid, bot.busy_until + 0.3)
        return Command.attack(creep.id)

    def _track(self, tick: Tick) -> None:
        now = tick.dota_time
        for c in tick.obs.enemy_creeps:
            self._creeps.setdefault((tick.team, c.id), _Creep()).add(now, c.hp)
        if len(self._creeps) > 400:
            self._creeps = {k: v for k, v in self._creeps.items() if now - v.history[-1][0] < 5}
            self._claims = {k: v for k, v in self._claims.items() if now < v[1]}

    # --- positioning ------------------------------------------------------------------

    def _stand(self, tick: Tick) -> Point:
        lane = lane_of(tick.pid)
        home, post = FOUNTAIN[tick.team], POST[(tick.team, lane)]
        # All lanes meet in the base, so creeps near the fountain don't count as ours.
        ours = [c for c in tick.obs.ally_creeps if lane_at(pos(c)) == lane and dist(pos(c), home) > 5000]
        if not ours:
            return post
        front = max(ours, key=lambda c: dist(pos(c), home))

        enemies = [c for c in tick.obs.enemy_creeps if dist(pos(c), pos(front)) < 900]
        if enemies:
            nearest = min(enemies, key=lambda c: dist(pos(c), pos(front)))
            ranged = tick.obs.me.attack_range > MELEE_RANGE
            back = max(250.0, tick.obs.me.attack_range * 0.85) if ranged else 250.0
            centre = (sum(c.x for c in ours) / len(ours), sum(c.y for c in ours) / len(ours))
            # Behind our creeps as seen from the enemy wave.
            away = centre if dist(centre, pos(nearest)) > 50 else post
            spot = toward(pos(nearest), away, back)
        else:
            spot = toward(pos(front), home, 300)

        for tower in tick.obs.enemy_towers:
            if dist(spot, pos(tower)) < TOWER_DANGER + 100:
                spot = toward(pos(tower), pos(tick), TOWER_DANGER + 100)
        # Two bots in a lane stand side by side instead of fighting for one spot.
        side = 110.0 if tick.pid % 2 else -110.0
        ahead = toward((0.0, 0.0), (pos(front)[0] - home[0], pos(front)[1] - home[1]), 1.0)
        return (spot[0] - ahead[1] * side, spot[1] + ahead[0] * side)

    def _tower_covers(self, tick: Tick, p: Point) -> bool:
        return any(dist(p, pos(t)) < TOWER_DANGER for t in tick.obs.enemy_towers)

    def _move(self, bot: _Bot, me: Point, to: Point) -> Command | None:
        to = (max(-MAP_LIMIT, min(MAP_LIMIT, to[0])), max(-MAP_LIMIT, min(MAP_LIMIT, to[1])))
        bot.target = None
        if bot.move_target is not None and dist(bot.move_target, to) < MOVE_EPSILON:
            return None
        bot.move_target = to
        return Command.move(*to)

