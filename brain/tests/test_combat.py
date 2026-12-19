import pytest

from brain import combat
from brain.combat import fight_odds, health_at, hits_on
from brain.laning import LaningPolicy
from brain.observation import Observation, SelfObs, UnitObs
from brain.commands import Command, Kind
from test_laning import MELEE, OURS, RANGED, tick, unit

MELEE_CREEP = {"dmg": 20, "ap": 0.47, "spa": 1.0, "ps": 0}
RANGED_CREEP = {"dmg": 24, "ap": 0.5, "spa": 1.0, "ps": 900}


def ally(id, la, tgt=1, kind="melee", x=-400, **over):
    stats = MELEE_CREEP if kind == "melee" else RANGED_CREEP
    return {**unit(id, x, -400, n=f"npc_dota_creep_goodguys_{kind}"), **stats, "la": la, "tgt": tgt, **over}


def hits(ec, *ac):
    obs = Observation.from_json({"ec": [ec], "ac": list(ac)})
    return hits_on(obs.enemy_creeps[0], obs)


def test_melee_creep_hits_once_per_interval():
    got = hits(unit(1, -300, -400), ally(10, la=0.3))
    assert [t for t, _ in got] == pytest.approx([0.7, 1.7])
    assert got[0][1] == pytest.approx(20 * 0.89)


def test_last_attack_time_as_swing_start(monkeypatch):
    monkeypatch.setattr(combat, "LAST_ATTACK_IS_LAUNCH", False)
    # swing began 0.3 s ago, wind-up 0.47 s: lands in 0.17 s
    assert hits(unit(1, -300, -400), ally(10, la=0.3))[0][0] == pytest.approx(0.17)
    # this swing already hit; the next one lands an interval later
    assert hits(unit(1, -300, -400), ally(10, la=0.6))[0][0] == pytest.approx(0.87)


def test_ranged_creep_hits_after_flight_with_bonus_damage():
    got = hits(unit(1, 74, -400, n="npc_dota_creep_badguys_ranged"), ally(10, la=0.5, kind="ranged"))
    assert got[0][0] == pytest.approx(0.5 + (474 - 24) / 900)
    assert got[0][1] == pytest.approx(36)


def test_counts_projectiles_already_in_the_air():
    got = hits({**unit(1, -300, -400), "inc": [{"d": 204, "by": 10}, {"d": 50, "by": 99}]}, ally(10, la=0.1, tgt=2, kind="ranged"))
    assert got == [(pytest.approx(0.2), pytest.approx(24 * 1.5 * 0.89))]  # shooter 99 is unknown


def test_attacks_on_other_creeps_and_late_attackers():
    assert hits(unit(1, -300, -400), ally(10, la=0.3, tgt=2)) == []
    assert hits(unit(1, -300, -400), ally(10, la=5.0))[0][0] == pytest.approx(0.47)  # was walking: full wind-up


def test_unknown_without_attack_data():
    assert hits(unit(1, -300, -400), unit(10, -400, -400)) is None


def test_health_at():
    assert health_at(UnitObs("c", 0, 0, 100, 550), [(0.2, 30), (0.9, 30)], 0.5) == 70


def test_times_the_hit_around_our_creeps_hits():
    """Same health, different timing of our creeps: attack only if their hits land before ours."""
    ec = [unit(1, -300, -300, hp=75)]
    # ours lands in 0.12 + 0.08 + 0.4 = 0.6 s
    soon = tick(x=-400, y=-400, me=MELEE, ec=ec, ac=[ally(10, la=0.7), ally(11, la=0.8)])
    assert LaningPolicy().decide(soon) == Command.attack(1)
    later = tick(x=-400, y=-400, me=MELEE, ec=ec, ac=[ally(10, la=0.1), ally(11, la=0.2)])
    cmd = LaningPolicy().decide(later)
    assert cmd is None or cmd.kind is Kind.MOVE


def test_prefers_a_creep_it_can_still_get():
    lost, savable = unit(1, -300, -300, hp=15), unit(2, -300, -330, hp=45)
    cmd = LaningPolicy().decide(tick(x=-400, y=-400, me=MELEE, ec=[lost, savable], ac=[ally(10, la=0.8)]))
    assert cmd == Command.attack(2)


# --- enemy heroes ---------------------------------------------------------------------


def hero(id=70, x=-300, y=-300, hp=600, dmg=55, spa=1.6):
    return {**unit(id, x, y, hp=hp, hpm=600, n="npc_dota_hero_invoker"), "pid": 0, "dmg": dmg, "spa": spa, "range": 600}


def test_fight_odds():
    me = SelfObs(attack_damage=55, attack_interval=1.6)
    foe = UnitObs("h", 0, 0, 600, 600, damage=55, interval=1.6)
    assert fight_odds(600, me, [], [foe]) == pytest.approx(1)
    assert fight_odds(600, me, [foe], [foe]) == pytest.approx(4)
    assert fight_odds(600, me, [], []) == float("inf")


def test_trades_when_ahead_but_not_when_behind():
    assert LaningPolicy().decide(tick(ac=OURS, eh=[hero(hp=300)])) == Command.attack(70)
    assert LaningPolicy().decide(tick(ac=OURS, eh=[hero(hp=600, dmg=90)])).kind is Kind.MOVE
    assert LaningPolicy().decide(tick(hp=250, ac=OURS, eh=[hero(hp=100)])).kind is Kind.MOVE  # too hurt


def test_last_hits_come_before_trading():
    low, hurt = unit(1, -300, -300, hp=30), unit(2, -300, -300, hp=90)
    assert LaningPolicy().decide(tick(ac=OURS, ec=[low], eh=[hero(hp=300)])) == Command.attack(1)
    assert LaningPolicy().decide(tick(ac=OURS, ec=[hurt], eh=[hero(hp=300)])).kind is Kind.MOVE


def test_does_not_trade_among_enemy_creeps_unless_it_kills():
    ec = [unit(i, -500 - 20 * i, -500) for i in range(1, 4)]
    assert LaningPolicy().decide(tick(ac=OURS, ec=ec, eh=[hero(hp=300)])).kind is Kind.MOVE
    assert LaningPolicy().decide(tick(ac=OURS, ec=ec, eh=[hero(hp=120)])) == Command.attack(70)


def test_does_not_chase_a_hero_under_their_tower():
    tower = unit(50, 500, 600, hp=1800, hpm=1800, n="npc_dota_badguys_tower1_mid")
    cmd = LaningPolicy().decide(tick(x=-200, y=-200, me=MELEE, et=[tower], ac=OURS, eh=[hero(x=100, y=100, hp=100)]))
    assert cmd is None or cmd.kind is Kind.MOVE


def test_backs_off_when_losing_then_returns():
    pol = LaningPolicy()
    hit = {**RANGED, "byHero": True}
    away = pol.decide(tick(me=hit, ac=OURS, eh=[hero(dmg=90)]))
    assert away.kind is Kind.MOVE and away.x < -1000 and away.y < -1000
    # keeps going for a moment after the last hit, even past an easy creep
    assert pol.decide(tick(t=60.5, ac=OURS, ec=[unit(1, -300, -300, hp=20)], eh=[hero(dmg=90)])) is None
    back = pol.decide(tick(t=62.5, ac=OURS, eh=[hero(dmg=90)]))
    assert back.kind is Kind.MOVE and back.x > -1000


def test_stays_back_while_a_much_stronger_hero_is_close():
    """Recorded live: Dragon Knight walked back next to Monkey King 2 s after the last hit."""
    pol = LaningPolicy()
    strong = {"hp": 1060, "dmg": 110, "spa": 1.2}
    assert pol.decide(tick(me={**RANGED, "byHero": True}, ac=OURS, eh=[hero(**strong)])).x < -1000
    for t in (61, 62, 63, 64):  # not hit again, but they're still here
        cmd = pol.decide(tick(t=t, x=-1100, y=-950, ac=OURS, eh=[hero(x=-700, y=-600, **strong)]))
        assert cmd is None or cmd.x < -1100
    back = pol.decide(tick(t=66.5, x=-1100, y=-950, ac=OURS, eh=[hero(x=300, y=300, **strong)]))
    assert back.kind is Kind.MOVE and back.x > -1000


def test_keeps_its_distance_from_a_much_stronger_hero():
    strong = hero(x=-400, y=-400, hp=1060, dmg=110, spa=1.2)
    assert LaningPolicy().decide(tick(ac=OURS, eh=[strong])).x < -1000
    far = {**hero(x=100, y=100, hp=1060, dmg=110, spa=1.2)}
    assert LaningPolicy().decide(tick(ac=OURS, eh=[far])).x > -1000


def test_holds_its_ground_when_winning():
    assert LaningPolicy().decide(tick(me={**RANGED, "byHero": True}, ac=OURS, eh=[hero(hp=200)])) == Command.attack(70)


def test_back_off_never_walks_towards_the_enemy():
    """Already behind our tower: stay put instead of walking forward to it."""
    cmd = LaningPolicy().decide(tick(x=-2600, y=-2350, me={**RANGED, "byHero": True}, eh=[hero(x=-2200, y=-2000, dmg=200)]))
    assert cmd is None or (cmd.x <= -2550 and cmd.y <= -2300)
