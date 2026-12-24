"""Laning: follow the creep wave, last-hit, and react to enemy heroes and towers.

Each tick a bot does the first of these that applies:
  1. dead: forget everything (it starts fresh after respawning)
     busy casting: let it finish
     something worth casting: cast it (see casting.py)
  2. hurt: walk home (along the lane first) and stay there until healed
  3. too close to an enemy tower: step out of its range
  4. attack in progress: let it finish (a new order would cancel the wind-up)
  5. we'd lose to an enemy hero who is hitting us or too close: back off along the lane
  6. a creep will be killable when our hit lands: attack it
  7. an enemy hero is in reach and we'd win the trade: hit them
  8. otherwise stand behind our own creeps, or wait at our tower if there are none
"""

from __future__ import annotations

import logging
import math
from collections import deque
from dataclasses import dataclass, field

from .casting import Casting, Situation
from .combat import MELEE_RANGE, damage_factor, fight_odds, health_at, hits_on
from .commands import MAP_LIMIT, Command
from .observation import UnitObs
from .spells import Use, spell
from .telemetry import Tick

log = logging.getLogger(__name__)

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

# The route creeps walk, from the Radiant to the Dire side. Recorded from a live match
# (medians of creep positions); only the points inside each base are estimates.
PATH: dict[str, tuple[Point, ...]] = {
    TOP: (
        (-6600, -4000), (-6500, 1100), (-6560, 1720), (-6490, 2570), (-6380, 3080), (-6300, 3730), (-6190, 4700),
        (-6050, 5170), (-5600, 5600), (-5000, 5750), (-4340, 5890), (-3270, 6090), (3500, 5800),
    ),
    MID: ((-4500, -4000), (-820, -700), (-70, -10), (940, 660), (2450, 1820), (3800, 3030)),
    BOT: (
        (-4000, -6100), (3230, -6200), (4500, -6070), (5230, -5910), (5670, -5650), (5940, -5320), (6120, -4420),
        (6280, -3970), (6360, -3200), (6470, -2560), (6340, 3000),
    ),
}

RETREAT_HP = 0.35
RETURN_HP = 0.80
TOWER_DANGER = 900.0  # tower range is 700, plus hull sizes and a margin
MAX_CHASE = 250.0  # how far beyond attack range we'll walk for a last hit
HULL = 50.0  # attack range is measured between hulls, positions between centres

LATENCY_S = 0.12  # order decided -> executed in game: half a tick, RTT, next Think
TURN_S = 0.08
MIN_DAMAGE = 0.94  # attack damage is an average; plan for a low roll
DPS_WINDOW_S = 1.0
# Count on only part of the damage our creeps should do before our hit lands: their hits
# come in bursts. Chosen on 118 creep deaths recorded live (2026-12-19): 0.8 over 1 s would
# have killed 50% (melee) and 53% (ranged), against 51% and 33% for 0.6 over 2 s.
EXPECTED_DAMAGE_SHARE = 0.8
SOON_HITS = 3.0  # walk into reach of a creep once it has this many of our hits left
MOVE_EPSILON = 60.0
HIT_MARGIN_S = 0.08  # a creep's hit only counts if it lands at least this long before ours

FIGHT_RADIUS = 1100.0  # heroes this close take part in a fight
BACK_OFF_ODDS = 0.9  # fight odds (see combat.fight_odds) below which we give way when hit
HURT_BACK_OFF_ODDS = 1.5  # the same, when below half health
TRADE_ODDS = 1.1  # needed to start hitting an enemy hero
THREAT_ODDS = 0.5  # below this, don't even stand near an enemy hero
THREAT_RADIUS = 450.0  # start backing off from such a hero at this distance (or their range)...
CLEAR_RADIUS = 900.0  # ...and don't come back until they're this far away
BACK_OFF_S = 2.0
BACK_OFF_DISTANCE = 600.0
KILL_HITS = 3.0  # chase an enemy hero with this many of our hits left
CLEAR_ODDS = 1.3  # this far ahead, step forward to hit an enemy hero who stays out of range
HIT_BACK_ODDS = 1.0  # when an enemy hero hits us and we're about even, hit back
STEP_IN = 150.0  # how far forward to hit back
SALVE = "item_flask"
SALVE_S = 8.0  # how long a Healing Salve heals; damage from heroes and towers ends it
SALVE_SAFE = 700.0  # no enemy hero this close when drinking one
DRINK_HP = 0.55
STUCK_S = 1.5  # repeat a move order if the bot hasn't moved for this long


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


class LanePath:
    """A lane as a line from our side to the enemy's, measured by distance walked."""

    def __init__(self, points: tuple[Point, ...]) -> None:
        self.points = points
        self.starts = [0.0]
        for a, b in zip(points, points[1:]):
            self.starts.append(self.starts[-1] + dist(a, b))

    def progress(self, p: Point) -> float:
        """How far along the lane the closest point to `p` is."""
        best = (math.inf, 0.0)
        for a, b, start in zip(self.points, self.points[1:], self.starts):
            n = dist(a, b)
            along = ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / n
            along = max(0.0, min(n, along))
            best = min(best, (dist(p, toward(a, b, along)), start + along))
        return best[1]

    def at(self, progress: float, side: float = 0.0) -> Point:
        """The point this far along the lane, `side` units to its left (negative: right)."""
        for a, b, start in zip(self.points, self.points[1:], self.starts):
            n = dist(a, b)
            if progress <= start + n or b == self.points[-1]:
                x, y = toward(a, b, max(0.0, min(n, progress - start)))
                return (x - (b[1] - a[1]) / n * side, y + (b[0] - a[0]) / n * side)
        raise AssertionError("a lane has at least two points")


LANE_PATHS: dict[tuple[int, str], LanePath] = {
    **{(RADIANT, lane): LanePath(points) for lane, points in PATH.items()},
    **{(DIRE, lane): LanePath(points[::-1]) for lane, points in PATH.items()},
}


@dataclass
class _Bot:
    retreating: bool = False
    move_target: Point | None = None
    moved_at: float = -1e9  # when and where the bot was last seen moving
    moved_from: Point = (0.0, 0.0)
    target: int | None = None
    busy_until: float = -1e9  # attack wind-up in progress
    launch_at: float = -1e9  # when the hit leaves our hands
    ready_at: float = -1e9  # next attack available
    ready_before: float = -1e9  # what ready_at was before the current attack
    attacks: int = 0
    back_off_until: float = -1e9
    creeps_on_us_until: float = -1e9
    casting_until: float = -1e9
    healing_until: float = -1e9  # drinking a Healing Salve
    spin_until: float = -1e9  # spinning: free to walk, can't attack
    spin_flee: bool = False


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
        self._casting = Casting()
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
        self._casting.track(tick)
        me = pos(tick)
        if dist(me, bot.moved_from) > 25:
            bot.moved_at, bot.moved_from = now, me

        hp = tick.hp / tick.hp_max if tick.hp_max > 0 else 1.0
        me_stats = tick.obs.me
        if me_stats.hit_by_hero or me_stats.hit_by_tower:
            bot.healing_until = -1e9  # that ended the salve
        healing = now < bot.healing_until
        if hp < DRINK_HP and not healing and self._can_drink(tick) and not me_stats.casting:
            bot.healing_until = now + SALVE_S
            bot.retreating = False  # it can heal here instead of walking home
            bot.back_off_until = now + SALVE_S  # stay out of harm's way while it works
            bot.target = bot.move_target = None
            log.info("pid=%d %s t=%.1f hp=%.0f%%: drinks a Healing Salve", tick.pid, tick.hero.removeprefix("npc_dota_hero_"), now, hp * 100)
            return Command.cast(SALVE, target=me_stats.id)
        if hp < RETREAT_HP and not healing:
            bot.retreating = True
        elif hp >= RETURN_HP:
            bot.retreating = False
        if self._should_back_off(tick, hp, now < bot.back_off_until):
            bot.back_off_until = now + BACK_OFF_S

        if now < bot.spin_until:
            # The game calls a spin "using an ability" too, but the hero can and should walk:
            # after the enemy, or away (seen live: Juggernaut spun on the spot for 5 s).
            return self._move(bot, tick, self._spin_to(tick, bot))
        if tick.obs.me.casting or now < bot.casting_until:
            return None
        swinging = bot.target is not None and now < bot.launch_at
        cast = None if swinging else self._casting.decide(tick, self._situation(tick, bot))
        if cast is not None:
            bot.casting_until = now + cast.busy_s
            if cast.spin_s:
                bot.spin_until, bot.spin_flee = now + cast.spin_s, cast.flee
            log.info(
                "pid=%d %s t=%.1f hp=%.0f%% mana=%.0f: %s",
                tick.pid, tick.hero.removeprefix("npc_dota_hero_"), now, hp * 100, tick.mana, cast.command.encode("").strip(),
            )
            bot.target = bot.move_target = None  # the cast replaced those orders
            return cast.command

        if bot.retreating:
            return self._move(bot, tick, self._way_home(tick))

        for tower in tick.obs.enemy_towers:
            if dist(me, pos(tower)) < TOWER_DANGER:
                return self._move(bot, tick, toward(pos(tower), me, TOWER_DANGER + 150))

        if bot.target is not None:
            alive = any(u.id == bot.target for u in (*self._enemies(tick), *self._heroes(tick)))
            if alive and now < bot.busy_until:
                return None
            if not alive and now < bot.launch_at:
                bot.ready_at = bot.ready_before  # it died before we swung: no cooldown spent
            bot.target = None
            bot.move_target = None  # the attack replaced the move order, so order it again

        if tick.obs.me.hit_by_creep:
            bot.creeps_on_us_until = now + BACK_OFF_S
        if now < bot.back_off_until:
            return self._move(bot, tick, self._back_off(tick))

        return self._last_hit(tick, bot) or self._trade(tick, bot, hp) or self._move(bot, tick, self._stand(tick, bot))

    # --- enemy heroes -----------------------------------------------------------------

    @staticmethod
    def _heroes(tick: Tick) -> list[UnitObs]:
        return [h for h in tick.obs.enemy_heroes if h.hp > 0]

    def _situation(self, tick: Tick, bot: _Bot) -> Situation:
        return Situation(
            odds=self._odds(tick),
            backing_off=tick.dota_time < bot.back_off_until,
            retreating=bot.retreating,
            home=FOUNTAIN[tick.team],
            lane_post=POST[(tick.team, lane_of(tick.pid))],
            under_tower=self._tower_covers(tick, pos(tick)),
        )

    def _odds(self, tick: Tick) -> float:
        me = pos(tick)
        allies = [a for a in tick.obs.ally_heroes if a.hp > 0 and dist(pos(a), me) < FIGHT_RADIUS]
        enemies = [e for e in self._heroes(tick) if dist(pos(e), me) < FIGHT_RADIUS]
        return fight_odds(tick.hp, tick.obs.me, allies, enemies)

    def _spin_to(self, tick: Tick, bot: _Bot) -> Point:
        heroes = self._heroes(tick)
        if bot.spin_flee or bot.retreating or not heroes:
            return self._way_home(tick) if bot.retreating else self._back_off(tick)
        return pos(min(heroes, key=lambda h: dist(pos(tick), pos(h))))

    def _can_drink(self, tick: Tick) -> bool:
        me = tick.obs.me
        if me.id is None or not any(n == SALVE for n, _ in me.ready) or me.hit_by_hero or me.hit_by_tower:
            return False
        if self._casting.vanished_near(tick):
            return False  # seen live: Juggernaut drank next to an invisible Clinkz and died
        return all(dist(pos(tick), pos(h)) > SALVE_SAFE for h in self._heroes(tick))

    def _should_back_off(self, tick: Tick, hp: float, backing_off: bool) -> bool:
        odds = self._odds(tick)
        if tick.obs.me.hit_by_hero and odds < (HURT_BACK_OFF_ODDS if hp < 0.5 else BACK_OFF_ODDS):
            return True
        if odds >= THREAT_ODDS:
            return False
        return any(
            dist(pos(tick), pos(h)) < (CLEAR_RADIUS if backing_off else max(THREAT_RADIUS, (h.attack_range or 0) + HULL))
            for h in self._heroes(tick)
        )

    @staticmethod
    def _way_home(tick: Tick) -> Point:
        """Along the lane to our tower, then the fountain. The direct route from a side lane
        leads through the river, past the enemy."""
        lane = lane_of(tick.pid)
        path = LANE_PATHS[(tick.team, lane)]
        here, post = path.progress(pos(tick)), path.progress(POST[(tick.team, lane)])
        on_lane = dist(path.at(here), pos(tick)) < 1500
        return path.at(max(here - 800, post - 100)) if on_lane and here > post else FOUNTAIN[tick.team]

    @staticmethod
    def _back_off(tick: Tick) -> Point:
        """Down the lane, but no further than just behind our own tower."""
        lane = lane_of(tick.pid)
        path = LANE_PATHS[(tick.team, lane)]
        here, post = path.progress(pos(tick)), path.progress(POST[(tick.team, lane)])
        return path.at(max(here - BACK_OFF_DISTANCE, min(here, post - 300)))

    def _trade(self, tick: Tick, bot: _Bot, hp: float) -> Command | None:
        now, me, stats = tick.dota_time, pos(tick), tick.obs.me
        if hp < 0.5 or bot.ready_at - now > LATENCY_S:
            return None
        creeps = self._enemies(tick)
        # Last hits come first: keep the attack ready if a creep is about to need it.
        if any(c.hp <= 2 * stats.attack_damage and dist(me, pos(c)) < 900 for c in creeps):
            return None
        odds = self._odds(tick)
        if odds < (HIT_BACK_ODDS if stats.hit_by_hero else TRADE_ODDS):
            return None
        # Hitting a hero makes nearby enemy creeps turn on us.
        # Orb abilities don't: use one instead of a normal hit when there is one.
        orb = next((n for n, _ in stats.ready if (s := spell(n)) and s.use is Use.ORB), None)
        crowded = orb is None and sum(dist(me, pos(c)) < 500 for c in creeps) > 2
        for hero in sorted(self._heroes(tick), key=lambda h: h.hp):
            gap = max(0.0, dist(me, pos(hero)) - stats.attack_range - HULL)
            killable = hero.hp <= KILL_HITS * stats.attack_damage
            reach = 50.0
            if killable or odds >= CLEAR_ODDS:
                reach = MAX_CHASE
            elif stats.hit_by_hero and odds >= HIT_BACK_ODDS:
                reach = STEP_IN
            if gap > reach or (crowded and not killable):
                continue
            if self._tower_covers(tick, toward(me, pos(hero), gap)):
                continue
            order = self._swing(tick, bot, hero, gap / max(stats.move_speed, 100.0))
            return Command.cast(orb, target=hero.id) if orb else order
        return None

    # --- last-hitting -----------------------------------------------------------------

    def _last_hit(self, tick: Tick, bot: _Bot) -> Command | None:
        now, me, stats = tick.dota_time, pos(tick), tick.obs.me
        best: tuple[float, UnitObs, float] | None = None  # (predicted hp, creep, walk time)
        creeps = self._enemies(tick)
        # About half of all attempts miss, so back up the lane partner's attack, unless another
        # creep will need our hit soon.
        free = [c for c in creeps if not self._claimed(tick, c)]
        needed = any(c.hp <= 2 * stats.attack_damage and dist(me, pos(c)) < 900 for c in free)
        for c in free if needed else creeps:
            gap = dist(me, pos(c)) - stats.attack_range - HULL
            if gap > MAX_CHASE or self._tower_covers(tick, toward(me, pos(c), max(0.0, gap))):
                continue
            walk = max(0.0, gap) / max(stats.move_speed, 100.0)
            lead = max(LATENCY_S + TURN_S + walk, bot.ready_at - now) + stats.attack_point
            if stats.attack_range > MELEE_RANGE and stats.projectile_speed > 0:
                lead += min(dist(me, pos(c)), stats.attack_range) / stats.projectile_speed
            hits = hits_on(c, tick.obs)
            if hits is not None:
                # Elapsed time is measured from now, and these hits need no order from us.
                cautious = health_at(c, hits, lead - HIT_MARGIN_S)
                predicted = health_at(c, hits, lead)
            else:
                track = self._creeps.get((tick.team, c.id))
                incoming = (track.dps() if track else 0.0) * lead
                cautious = c.hp - incoming * EXPECTED_DAMAGE_SHARE
                predicted = c.hp - incoming
            if cautious <= stats.attack_damage * MIN_DAMAGE * damage_factor(c):
                # Creeps we can still save for ourselves first, then the most urgent one.
                if best is None or (predicted <= 0, predicted) < (best[0] <= 0, best[0]):
                    best = (predicted, c, walk)
        # Wait out the rest of the cooldown first, unless it ends before the order lands.
        if best is None or bot.ready_at - now > LATENCY_S:
            return None

        _, creep, walk = best
        flight = 0.0
        if stats.attack_range > MELEE_RANGE and stats.projectile_speed > 0:
            flight = min(dist(me, pos(creep)), stats.attack_range) / stats.projectile_speed
        order = self._swing(tick, bot, creep, walk)
        # Once our hit has landed, the lane partner may finish the creep.
        self._claims[(tick.team, creep.id)] = (tick.pid, bot.busy_until + flight)
        return order

    @staticmethod
    def _swing(tick: Tick, bot: _Bot, target: UnitObs, walk: float) -> Command:
        stats = tick.obs.me
        swing_at = max(tick.dota_time + LATENCY_S + TURN_S + walk, bot.ready_at)
        bot.target = target.id
        bot.launch_at = swing_at + stats.attack_point
        bot.busy_until = bot.launch_at + 0.1
        bot.ready_before = bot.ready_at
        bot.ready_at = swing_at + stats.attack_interval
        bot.attacks += 1
        return Command.attack(target.id)

    def _track(self, tick: Tick) -> None:
        now = tick.dota_time
        for c in tick.obs.enemy_creeps:
            self._creeps.setdefault((tick.team, c.id), _Creep()).add(now, c.hp)
        if len(self._creeps) > 400:
            self._creeps = {k: v for k, v in self._creeps.items() if now - v.history[-1][0] < 5}
            self._claims = {k: v for k, v in self._claims.items() if now < v[1]}

    # --- positioning ------------------------------------------------------------------

    @staticmethod
    def _enemies(tick: Tick) -> list[UnitObs]:
        # A creep that just died is still reported for a moment, with no health.
        return [c for c in tick.obs.enemy_creeps if c.hp > 0]

    def _stand(self, tick: Tick, bot: _Bot) -> Point:
        lane, stats = lane_of(tick.pid), tick.obs.me
        home, post, path = FOUNTAIN[tick.team], POST[(tick.team, lane)], LANE_PATHS[(tick.team, lane)]
        ranged = stats.attack_range > MELEE_RANGE
        back = max(250.0, stats.attack_range * 0.85) if ranged else 220.0
        if ranged and tick.dota_time < bot.creeps_on_us_until:
            back += 200  # let the creeps that are hitting us lose interest

        # All lanes meet in the base, so creeps near the fountain don't count as ours.
        ours = [c for c in tick.obs.ally_creeps if lane_at(pos(c)) == lane and dist(pos(c), home) > 5000]
        enemies = [c for c in self._enemies(tick) if lane_at(pos(c)) == lane]
        if ours:
            front = max(ours, key=lambda c: path.progress(pos(c)))
            near = [c for c in enemies if dist(pos(c), pos(front)) < 900]
            along = path.progress(pos(front)) - (100 if near else 300)
        else:
            near = [c for c in enemies if dist(pos(c), post) < 1500]
            if not near:
                return post
            along = path.progress(post)
        if near:
            # Measured from the enemy creep nearest our side, so none end up behind us.
            along = min(along, min(path.progress(pos(c)) for c in near) - back)

        # Two bots in a lane stand side by side instead of fighting for one spot.
        side = 110.0 if tick.pid % 2 else -110.0
        spot = path.at(along, side)
        while along > 0 and self._near_tower(tick, spot):
            along -= 100
            spot = path.at(along, side)

        if ours:
            soon = [
                c for c in near
                if c.hp <= SOON_HITS * stats.attack_damage and dist(pos(c), pos(tick)) < 700
            ]
            if soon:
                c = min(soon, key=lambda c: c.hp)
                reach = stats.attack_range + HULL - 30
                close = toward(pos(c), spot, reach)
                clear = not ranged or all(dist(close, pos(e)) > 300 for e in near)
                if dist(spot, pos(c)) > reach and clear and not self._near_tower(tick, close):
                    return close
        return spot

    @staticmethod
    def _near_tower(tick: Tick, p: Point) -> bool:
        return any(dist(p, pos(t)) < TOWER_DANGER + 100 for t in tick.obs.enemy_towers)

    def _claimed(self, tick: Tick, creep: UnitObs) -> bool:
        claim = self._claims.get((tick.team, creep.id))
        return claim is not None and claim[0] != tick.pid and tick.dota_time < claim[1]

    def _tower_covers(self, tick: Tick, p: Point) -> bool:
        return any(dist(p, pos(t)) < TOWER_DANGER for t in tick.obs.enemy_towers)

    def _move(self, bot: _Bot, tick: Tick, to: Point) -> Command | None:
        to = (max(-MAP_LIMIT, min(MAP_LIMIT, to[0])), max(-MAP_LIMIT, min(MAP_LIMIT, to[1])))
        bot.target = None
        stuck = dist(pos(tick), to) > 150 and tick.dota_time - bot.moved_at > STUCK_S
        if bot.move_target is not None and dist(bot.move_target, to) < MOVE_EPSILON and not stuck:
            return None
        bot.move_target = to
        bot.moved_at = tick.dota_time
        return Command.move(*to)

