import random

import pytest

from brain.commands import Command, Kind
from brain.laning import FOUNTAIN, LANE_PATHS, POST, TOWER_DANGER, LaningPolicy, dist, lane_at, lane_of
from brain.telemetry import Tick

MELEE = {"range": 150, "dmg": 60, "ms": 300, "ap": 0.4, "ps": 0, "spa": 1.6}
RANGED = {"range": 600, "dmg": 50, "ms": 290, "ap": 0.3, "ps": 1100, "spa": 1.7}


def unit(id, x, y, hp=550, hpm=550, n="npc_dota_creep_badguys_melee"):
    return {"id": id, "n": n, "x": x, "y": y, "hp": hp, "hpm": hpm}


def tick(t=60.0, pid=0, team=2, x=-700.0, y=-700.0, hp=600, me=RANGED, alive=True, **obs):
    return Tick.from_json(
        {"pid": pid, "team": team, "x": x, "y": y, "hp": hp, "hp_max": 600, "alive": alive, "dota_time": t,
         "obs": {"self": me, **obs}}
    )


OURS = [unit(10 + i, -400 - 60 * i, -400 - 60 * i) for i in range(3)]


def test_lanes():
    assert [lane_of(p) for p in range(5)] == ["mid", "bot", "bot", "top", "top"]
    assert [lane_of(p) for p in range(5, 10)] == ["mid", "bot", "bot", "top", "top"]
    for (_, lane), p in POST.items():
        assert lane_at(p) == lane


@pytest.mark.parametrize("pid,team", [(p, 2 if p < 5 else 3) for p in range(10)])
def test_walks_to_its_lane_first_and_orders_once(pid, team):
    pol, (x, y) = LaningPolicy(), FOUNTAIN[team]
    assert pol.decide(tick(pid=pid, team=team, x=x, y=y)) == Command.move(*POST[(team, lane_of(pid))])
    assert pol.decide(tick(t=60.15, pid=pid, team=team, x=x, y=y)) is None


def test_stands_behind_own_creeps():
    cmd = LaningPolicy().decide(tick(ac=OURS, ec=[unit(1, -200, -200)]))
    assert cmd.kind is Kind.MOVE
    enemy, home = (-200, -200), FOUNTAIN[2]
    assert dist((cmd.x, cmd.y), home) < dist(enemy, home)
    assert 400 < dist((cmd.x, cmd.y), enemy) < 600  # close enough to hit, not on top of it


def test_attacks_only_killable_creeps():
    assert LaningPolicy().decide(tick(ac=OURS, ec=[unit(1, -300, -300, hp=200)])).kind is Kind.MOVE
    assert LaningPolicy().decide(tick(ac=OURS, ec=[unit(1, -300, -300, hp=30), unit(2, -300, -250)])) == Command.attack(1)


def test_does_not_interrupt_its_attack():
    pol = LaningPolicy()
    low = [unit(1, -300, -300, hp=30), unit(2, -300, -250, hp=20)]
    first = pol.decide(tick(ac=OURS, ec=low))
    assert first.kind is Kind.ATTACK
    assert pol.decide(tick(t=60.15, ac=OURS, ec=low)) is None
    # the target died before the swing: the cooldown isn't spent, so go for the next one
    left = [c for c in low if c["id"] != first.target]
    assert pol.decide(tick(t=60.3, ac=OURS, ec=left)) == Command.attack(left[0]["id"])


def test_cooldown_counts_once_the_hit_is_away():
    pol = LaningPolicy()
    assert pol.decide(tick(ac=OURS, ec=[unit(1, -300, -300, hp=30)])) == Command.attack(1)
    assert pol.decide(tick(t=60.75, ac=OURS, ec=[unit(2, -300, -250, hp=20)])).kind is Kind.MOVE


def test_ignores_creeps_that_just_died():
    cmd = LaningPolicy().decide(tick(ac=OURS, ec=[unit(1, -300, -300, hp=0), unit(2, -300, -250)]))
    assert cmd.kind is Kind.MOVE


def test_melee_walks_up_to_a_creep_that_will_soon_die():
    far, low = unit(1, -200, -200), unit(2, -330, -60, hp=150)
    cmd = LaningPolicy().decide(tick(x=-500, y=-500, me=MELEE, ac=OURS, ec=[far, low]))
    assert cmd.kind is Kind.MOVE and dist((cmd.x, cmd.y), (-330, -60)) <= MELEE["range"] + 50


def test_stands_clear_of_creeps_where_the_lane_turns():
    """Recorded live: Witch Doctor's spot was next to the enemy wave and both waves boxed him in."""
    ec = [unit(1, -6121, 4693), unit(2, -6203, 4724), unit(3, -6053, 4614), unit(4, -6193, 4594, hp=300)]
    ac = [unit(11, -6064, 5063), unit(12, -6139, 5119), unit(13, -6068, 5140), unit(14, -6018, 5229)]
    cmd = LaningPolicy().decide(tick(pid=9, team=3, x=-6099, y=4816, ac=ac, ec=ec))
    assert cmd.kind is Kind.MOVE
    assert min(dist((cmd.x, cmd.y), (c["x"], c["y"])) for c in ec) > 400


def test_repeats_a_move_order_when_stuck():
    pol = LaningPolicy()
    first = pol.decide(tick())
    assert pol.decide(tick(t=61)) is None
    assert pol.decide(tick(t=61.7)) == first
    assert pol.decide(tick(t=62)) is None


def test_lane_paths_run_from_each_side_to_the_other():
    for (team, lane), path in LANE_PATHS.items():
        assert dist(path.at(path.progress(POST[(team, lane)])), POST[(team, lane)]) < 600
        assert path.progress(POST[(team, lane)]) < path.progress(POST[(5 - team, lane)])
        assert path.progress(path.at(3000)) == pytest.approx(3000)


def test_lane_partners_split_up_when_two_creeps_are_low():
    pol = LaningPolicy()
    obs = {"ec": [unit(1, 5300, -5800, hp=30), unit(2, 5320, -5750, hp=40)], "ac": [unit(9, 5200, -5900)]}
    first = pol.decide(tick(pid=1, x=5000, y=-5900, **obs))
    second = pol.decide(tick(pid=2, x=5000, y=-5800, **obs))
    assert {first.target, second.target} == {1, 2}
    # the creep our partner is on is left alone while another one will need our hit soon
    pol, obs["ec"][1]["hp"] = LaningPolicy(), 90
    assert pol.decide(tick(pid=1, x=5000, y=-5900, **obs)) == Command.attack(1)
    assert pol.decide(tick(pid=2, x=5000, y=-5800, **obs)).kind is Kind.MOVE


def test_lane_partner_backs_up_the_only_low_creep():
    pol, obs = LaningPolicy(), {"ec": [unit(1, 5300, -5800, hp=30)], "ac": [unit(9, 5200, -5900)]}
    assert pol.decide(tick(pid=1, x=5000, y=-5900, **obs)) == Command.attack(1)
    assert pol.decide(tick(pid=2, x=5000, y=-5800, **obs)) == Command.attack(1)


def test_melee_stays_close_to_a_creep_its_partner_attacks():
    """Recorded live: Wraith King walked off whenever Lion reserved the creep, and never attacked."""
    pol = LaningPolicy()
    obs = {"ec": [unit(1, 5300, -5800, hp=30), unit(2, 5500, -5700, hp=110)], "ac": [unit(9, 5200, -5900)]}
    assert pol.decide(tick(pid=1, x=5000, y=-5900, **obs)) == Command.attack(1)
    cmd = pol.decide(tick(pid=2, x=5000, y=-5800, me=MELEE, **obs))
    assert cmd.kind is Kind.MOVE and dist((cmd.x, cmd.y), (5300, -5800)) <= MELEE["range"] + 50


def test_lane_partner_may_finish_a_creep_once_the_hit_has_landed():
    pol, obs = LaningPolicy(), {"ac": [unit(9, 5200, -5900)]}
    assert pol.decide(tick(pid=1, x=5000, y=-5900, ec=[unit(1, 5300, -5800, hp=30)], **obs)) == Command.attack(1)
    cmd = pol.decide(tick(t=61.2, pid=2, x=5000, y=-5800, ec=[unit(1, 5300, -5800, hp=4)], **obs))
    assert cmd == Command.attack(1)


def test_retreats_until_healed_then_returns():
    pol, home = LaningPolicy(), Command.move(*FOUNTAIN[2])
    first = pol.decide(tick(hp=150))  # along the lane to our tower first
    assert dist((first.x, first.y), (-700, -700)) > 500 and dist((first.x, first.y), POST[(2, "mid")]) < 600
    x, y = -2000, -1800  # past the tower
    assert pol.decide(tick(t=64, x=x, y=y, hp=150)) == home
    assert pol.decide(tick(t=65, x=x, y=y, hp=300)) is None  # still hurt: keeps walking home
    assert pol.decide(tick(t=80, hp=550)) == Command.move(*POST[(2, "mid")])


def test_flees_along_the_side_lane_not_through_the_river():
    """Recorded live: Witch Doctor ran south past Monkey King instead of back along the top lane."""
    cmd = LaningPolicy().decide(tick(pid=9, team=3, x=-5747, y=5308, hp=100))
    assert cmd.x > -5600 and cmd.y > 5308


def test_leaves_tower_range_and_never_chases_into_it():
    tower = unit(50, 500, 600, hp=1800, hpm=1800, n="npc_dota_badguys_tower1_mid")
    cmd = LaningPolicy().decide(tick(x=100, y=100, et=[tower], ec=[unit(1, 200, 200, hp=20)], ac=OURS))
    assert cmd.kind is Kind.MOVE and dist((cmd.x, cmd.y), (500, 600)) > TOWER_DANGER
    # a kill that would mean walking under the tower is skipped
    cmd = LaningPolicy().decide(tick(x=-200, y=-200, me=MELEE, et=[tower], ec=[unit(1, 60, 60, hp=20)], ac=OURS))
    assert cmd is None or cmd.kind is Kind.MOVE


def test_starts_fresh_after_death_and_in_a_new_match():
    pol = LaningPolicy()
    go = pol.decide(tick())
    assert pol.decide(tick(t=61, alive=False)) is None
    assert pol.decide(tick(t=90)) == go
    assert pol.decide(tick(t=-60)) == go


def simulate(stats, seed=0, pid=0):
    """One wave fight in mid: enemy creeps lose health in bursts, like real creep hits.

    Returns (creeps we last-hit, creeps that died). The bot sees a tick every 150 ms. How
    late its orders take effect, and how our creeps' hits are spaced, depends on the seed.
    """
    rng = random.Random(seed)
    delay = rng.uniform(0.04, 0.16)
    pol, dt, ranged = LaningPolicy(), 0.01, stats["range"] > 200
    creeps = {i: {"x": -200 + 70 * i, "y": -200 - 70 * i, "hp": 550.0, "hit": 0.0, "next": rng.uniform(0.1, 1.0)} for i in range(4)}
    x, y = -900.0, -900.0
    order, pending, windup, ready, shots, ours, dead = None, [], None, 0.0, [], 0, 0
    t = 0.0
    while creeps and t < 90:
        t += dt
        if round(t / dt) % 15 == 0:
            obs = [unit(i, c["x"], c["y"], hp=c["hp"]) for i, c in creeps.items()]
            cmd = pol.decide(tick(t=t, pid=pid, x=x, y=y, me=stats, ac=OURS, ec=obs))
            if cmd is not None:
                pending.append((t + delay, cmd))
        while pending and pending[0][0] <= t:
            order, windup = pending.pop(0)[1], None
        # our creeps focus the front two enemies: 20 damage a hit
        for n, (i, c) in enumerate(list(creeps.items())):
            c["hit"] += dt
            if c["hit"] >= c["next"]:
                c["hit"], c["next"] = 0.0, rng.uniform(0.3, 0.6) if n < 2 else rng.uniform(0.7, 1.3)
                c["hp"] -= rng.uniform(17, 22)
                if c["hp"] <= 0:
                    del creeps[i]
                    dead += 1
        goal = None
        if order and order.kind is Kind.MOVE:
            goal = (order.x, order.y)
        elif order and order.kind is Kind.ATTACK and order.target in creeps:
            c = creeps[order.target]
            if dist((x, y), (c["x"], c["y"])) > stats["range"] + 50:
                goal = (c["x"], c["y"])
            elif windup is None and t >= ready:
                windup = t
            elif windup is not None and t - windup >= stats["ap"]:
                travel = dist((x, y), (c["x"], c["y"])) / stats["ps"] if ranged else 0.0
                shots.append((t + travel, order.target))
                ready, windup, order = windup + stats["spa"], None, None
        if goal and dist((x, y), goal) > 5:
            d = dist((x, y), goal)
            step = min(stats["ms"] * dt, d)
            x, y = x + (goal[0] - x) * step / d, y + (goal[1] - y) * step / d
        for s in [s for s in shots if s[0] <= t]:
            shots.remove(s)
            if s[1] in creeps:
                creeps[s[1]]["hp"] -= stats["dmg"] * 0.89
                if creeps[s[1]]["hp"] <= 0:
                    del creeps[s[1]]
                    ours += 1
                    dead += 1
    return ours, dead


@pytest.mark.parametrize("stats", [MELEE, RANGED], ids=["melee", "ranged"])
def test_simulated_waves_get_most_last_hits(stats):
    results = [simulate(stats, seed) for seed in range(25)]
    assert all(dead == 4 for _, dead in results)
    rate = sum(ours for ours, _ in results) / sum(dead for _, dead in results)
    # Measured 55-63%; most misses are two creeps dying within one attack cooldown.
    assert rate >= 0.5, f"last-hit rate {rate:.0%}"
