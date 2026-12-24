import pytest

from brain.builds import game_data
from brain.commands import Command, Kind
from brain.laning import FOUNTAIN, POST, LaningPolicy, dist
from brain.spells import Use, spell
from brain.telemetry import Tick

TOWER = "npc_dota_badguys_tower1_mid"
OURS = [{"id": 10 + i, "n": "npc_dota_creep_goodguys_melee", "x": -400 - 60 * i, "y": -400 - 60 * i, "hp": 550, "hpm": 550} for i in range(3)]


def foe(id=70, x=-300, y=-300, hp=700, hpm=700, **over):
    return {"id": id, "n": "npc_dota_hero_invoker", "pid": 0, "x": x, "y": y, "hp": hp, "hpm": hpm, "dmg": 55, "spa": 1.6, "range": 600, **over}


def friend(id=80, x=-800, y=-700, hp=600, **over):
    return {**foe(id, x, y, hp, 600), "n": "npc_dota_hero_sven", "pid": 3, "range": 150, **over}


def tick(ready=(), t=100.0, hp=700, mana=600, mana_max=600, x=-700.0, y=-700.0, me=None, team=2, pid=0, eh=(), ah=(), **obs):
    self_ = {"id": 5, "range": 600, "dmg": 50, "ms": 300, "ap": 0.4, "ps": 900, "spa": 1.7,
             "ready": [{"n": n, "l": lv} for n, lv in ready], **(me or {})}
    return Tick.from_json({
        "pid": pid, "team": team, "x": x, "y": y, "hp": hp, "hp_max": 700, "mana": mana, "mana_max": mana_max, "dota_time": t,
        "obs": {"self": self_, "ac": OURS, "eh": list(eh), "ah": list(ah), **obs},
    })


def decide(*args, **kw):
    return LaningPolicy().decide(tick(*args, **kw))


IMPALE, HEX, FINGER = ("lion_impale", 4), ("lion_voodoo", 4), ("lion_finger_of_death", 1)


def test_classifies_our_heroes_abilities():
    uses = {
        "lion_finger_of_death": Use.NUKE, "sven_storm_bolt": Use.DISABLE, "skeleton_king_hellfire_blast": Use.DISABLE,
        "dragon_knight_dragon_tail": Use.DISABLE, "lina_laguna_blade": Use.NUKE, "lich_frost_shield": Use.SAVE,
        "lich_frost_nova": Use.NUKE, "viper_poison_attack": Use.ORB, "sniper_assassinate": Use.NUKE,
    }
    assert {n: spell(n).use for n in uses} == uses
    assert spell("lion_finger_of_death").ultimate and not spell("lion_impale").ultimate
    assert spell("lion_impale").damage(4) == pytest.approx(300 * 0.75)
    assert spell("sniper_headshot") is None  # passive


def test_every_usable_ability_can_be_aimed():
    for name in game_data()["abilities"]:
        s = spell(name)
        if s.use in (Use.DISABLE, Use.NUKE, Use.ORB, Use.FIGHT_ULT):
            assert s.unit_target or s.point_target, name
        if s.use is Use.SAVE:
            assert s.unit_target, name


def test_kills_with_as_little_as_needed_and_stuns_first():
    assert decide([IMPALE, FINGER], eh=[foe(hp=200)]) == Command.cast("lion_impale", target=70)  # finger is kept
    pol = LaningPolicy()
    assert pol.decide(tick([IMPALE, FINGER], eh=[foe(hp=620)])) == Command.cast("lion_impale", target=70)
    # once that has landed: finish
    cmd = pol.decide(tick([FINGER], t=101.5, eh=[foe(hp=400, st="s")]))
    assert cmd == Command.cast("lion_finger_of_death", target=70)


def test_does_not_waste_the_ultimate():
    cmd = decide([FINGER], eh=[foe(hp=700, hpm=700)])
    assert cmd.kind is not Kind.CAST


def test_spell_immune_and_invulnerable_heroes_are_left_alone():
    for status in ("m", "i"):
        cmd = decide([IMPALE, FINGER], eh=[foe(hp=100, st=status, dmg=10)])
        assert cmd is None or cmd.kind is not Kind.CAST


def test_interrupts_channelling():
    weak_us = {"hp": 300, "mana": 200}
    assert decide([HEX], eh=[foe(st="c", hp=2000, hpm=2000, dmg=200)], **weak_us) == Command.cast("lion_voodoo", target=70)


def test_lets_its_own_cast_finish():
    pol = LaningPolicy()
    assert pol.decide(tick([IMPALE, HEX], eh=[foe(hp=200)])).kind is Kind.CAST
    assert pol.decide(tick([HEX], t=100.15, eh=[foe(hp=200)])) is None
    assert pol.decide(tick([], t=103, me={"casting": True}, eh=[foe(hp=20)])) is None
    assert pol.decide(tick([], t=104, eh=[foe(hp=20)])) == Command.attack(70)


def test_does_not_stun_twice_at_once():
    pol = LaningPolicy()
    assert pol.decide(tick([("sven_storm_bolt", 4)], pid=3, eh=[foe(hp=260)])).name == "sven_storm_bolt"
    cmd = pol.decide(tick([HEX], t=100.1, pid=4, me={"byHero": True}, hp=700, eh=[foe(hp=600)], ah=[friend()]))
    assert cmd is None or cmd.name != "lion_voodoo"


def test_fleeing_stuns_the_pursuer_then_blinks_home():
    danger = {"me": {"byHero": True}, "hp": 180, "eh": [foe(hp=900, hpm=900, dmg=120)]}
    assert decide([HEX, ("item_blink", 1)], **danger) == Command.cast("lion_voodoo", target=70)
    away = decide([("item_blink", 1)], **danger)
    assert away.name == "item_blink" and dist((away.x, away.y), FOUNTAIN[2]) < dist((-700, -700), FOUNTAIN[2]) - 1000
    assert decide([("juggernaut_blade_fury", 2)], **danger) == Command.cast("juggernaut_blade_fury")


def test_blinks_in_for_a_kill_but_not_under_a_tower():
    far = [foe(x=300, y=300, hp=300, dmg=20)]
    # in reach of the fight odds check, out of reach of the spells
    blink = decide([IMPALE, FINGER, ("item_blink", 1)], eh=far)
    assert blink.name == "item_blink" and dist((blink.x, blink.y), (300, 300)) < 600
    tower = [{"id": 50, "n": TOWER, "x": 500, "y": 500, "hp": 1800, "hpm": 1800}]
    cmd = decide([IMPALE, FINGER, ("item_blink", 1)], eh=far, et=tower)
    assert cmd is None or cmd.name != "item_blink"


def test_protects_an_attacked_ally():
    shield = [("lich_frost_shield", 2)]
    assert decide(shield, eh=[foe(target_=0, tgt=80)], ah=[friend(hp=300)]) == Command.cast("lich_frost_shield", target=80)
    cmd = decide(shield, eh=[foe()], ah=[friend(hp=300)])
    assert cmd is None or cmd.kind is not Kind.CAST


def test_harasses_only_with_plenty_of_mana():
    nova = [("lich_frost_nova", 3)]
    assert decide(nova, eh=[foe()]) == Command.cast("lich_frost_nova", target=70)
    cmd = decide(nova, mana=300, eh=[foe()])
    assert cmd is None or cmd.kind is not Kind.CAST


def test_leads_a_moving_target_with_point_spells():
    pol, lsa = LaningPolicy(), [("lina_light_strike_array", 4)]
    pol.decide(tick(eh=[foe(x=-300, y=-300, hp=700, dmg=100)], t=99.85))
    cmd = pol.decide(tick(lsa, eh=[foe(x=-255, y=-300, hp=170)]))  # running right at 300
    assert cmd.name == "lina_light_strike_array" and cmd.x > -150 and cmd.y == pytest.approx(-300, abs=60)  # pulled back to casting range


def test_orb_replaces_the_attack_on_a_hero():
    assert decide([("viper_poison_attack", 2)], mana=100, eh=[foe(hp=300, hpm=900)]) == Command.cast("viper_poison_attack", target=70)


def test_buffs_before_a_fight_we_are_winning():
    fight = {"me": {"range": 150, "byHero": True}, "x": -400, "y": -400, "eh": [foe(hp=300)], "mana": 300}
    assert decide([("sven_gods_strength", 1)], **fight) == Command.cast("sven_gods_strength")
    cmd = decide([("sven_gods_strength", 1)], x=-2000, y=-1800)  # nobody here
    assert cmd.kind is not Kind.CAST


def test_silenced_or_stunned_bots_do_not_cast():
    for status in ("s", "x"):
        cmd = decide([IMPALE], me={"st": status}, eh=[foe(hp=100)])
        assert cmd is None or cmd.kind is not Kind.CAST


def test_teleports_to_lane_and_home():
    tp, home = [("item_tpscroll", 1)], FOUNTAIN[2]
    go = decide(tp, pid=1, x=home[0], y=home[1])
    assert (go.name, go.x, go.y) == ("item_tpscroll", *POST[(2, "bot")])
    assert decide(tp, pid=1, t=10, x=home[0], y=home[1]).kind is Kind.MOVE  # walks out at the start
    back = decide(tp, pid=1, hp=150, x=5500, y=-5700)
    assert (back.name, back.x, back.y) == ("item_tpscroll", *home)
    chased = decide(tp, pid=1, hp=150, x=5500, y=-5700, eh=[foe(x=5800, y=-5600, dmg=100)])
    assert chased.kind is Kind.MOVE


def test_waits_out_the_teleport_channel():
    pol, home = LaningPolicy(), FOUNTAIN[2]
    assert pol.decide(tick([("item_tpscroll", 1)], pid=1, x=home[0], y=home[1])).name == "item_tpscroll"
    for t in (101.0, 102.0, 103.0):  # the game may not report the channel straight away
        assert pol.decide(tick([], t=t, pid=1, x=home[0], y=home[1])) is None


def test_a_spell_that_did_not_go_off_is_not_spammed():
    pol, nova = LaningPolicy(), [("lich_frost_nova", 3)]
    assert pol.decide(tick(nova, eh=[foe()])).kind is Kind.CAST
    for i in range(1, 10):
        cmd = pol.decide(tick(nova, t=100 + 0.15 * i, eh=[foe()]))
        assert cmd is None or cmd.kind is not Kind.CAST
    assert pol.decide(tick(nova, t=102.5, eh=[foe()])).kind is Kind.CAST


SALVE = ("item_flask", 1)


def test_drinks_a_salve_out_of_reach_instead_of_going_home():
    pol = LaningPolicy()
    assert pol.decide(tick([SALVE], hp=200)) == Command.cast("item_flask", target=5)
    # healing: stays out, doesn't head home even though still low
    cmd = pol.decide(tick([], t=101, hp=230))
    assert cmd is None or dist((cmd.x, cmd.y), FOUNTAIN[2]) > 3000


def test_no_salve_while_a_hero_is_close_or_hitting():
    near = decide([SALVE], hp=200, eh=[foe(x=-400, y=-400, dmg=150)])
    assert near is None or near.name != "item_flask"
    hit = decide([SALVE], hp=200, me={"byHero": True})
    assert hit is None or hit.name != "item_flask"


def test_hit_during_the_salve_means_going_home():
    pol = LaningPolicy()
    pol.decide(tick([SALVE], hp=200))
    cmd = pol.decide(tick([], t=102, hp=180, me={"byHero": True}))
    assert cmd.kind is Kind.MOVE and dist((cmd.x, cmd.y), FOUNTAIN[2]) < dist((-700, -700), FOUNTAIN[2]) - 500


def test_steps_forward_to_hit_a_hero_it_clearly_beats():
    """Seen live: Viper was ahead (odds 1.3-1.6) of a Clinkz staying at 650-1000 and never hit him."""
    clinkz = foe(x=-700 + 600, y=-700 + 520, hp=600, dmg=55, spa=1.3)  # about 795 away
    viper = {"dmg": 64, "spa": 1.05, "range": 575}
    assert decide([], hp=700, me=viper, eh=[clinkz]) == Command.attack(70)


def test_hits_back_when_harassed_and_even():
    even = foe(x=-700 + 470, y=-700 + 420, hp=700, dmg=60, spa=1.6)  # about 630 away
    assert decide([], hp=700, me={"byHero": True, "dmg": 60, "spa": 1.5}, eh=[even]) == Command.attack(70)
    assert decide([], hp=700, me={"dmg": 60, "spa": 1.5}, eh=[even]).kind is Kind.MOVE  # not without being hit


FURY = ("juggernaut_blade_fury", 2)
JUGG = {"range": 150, "dmg": 60, "spa": 1.4}


def test_walks_after_the_enemy_while_spinning():
    """Seen live: Juggernaut spun on the spot for 5 s because the game said he was busy."""
    pol = LaningPolicy()
    start = tick([FURY], x=-400, y=-400, me={**JUGG, "byHero": True}, eh=[foe(x=-250, y=-300, hp=400)])
    assert pol.decide(start) == Command.cast("juggernaut_blade_fury")
    cmd = pol.decide(tick([], t=100.5, x=-400, y=-400, me={**JUGG, "casting": True}, eh=[foe(x=-150, y=-200, hp=380)]))
    assert cmd == Command.move(-150, -200)
    # it ends after 5 s
    cmd = pol.decide(tick([], t=105.5, x=-150, y=-200, me=JUGG, eh=[foe(x=-120, y=-180, hp=200)]))
    assert cmd is None or cmd.kind is not Kind.MOVE or (cmd.x, cmd.y) != (-120, -180)


def test_runs_while_spinning_to_escape():
    pol = LaningPolicy()
    danger = {"me": {**JUGG, "byHero": True}, "hp": 200, "eh": [foe(x=-500, y=-500, hp=900, hpm=900, dmg=150)]}
    assert pol.decide(tick([FURY], **danger)) == Command.cast("juggernaut_blade_fury")
    cmd = pol.decide(tick([], t=100.5, **{**danger, "me": {**JUGG, "casting": True}}))
    assert cmd.kind is Kind.MOVE and dist((cmd.x, cmd.y), FOUNTAIN[2]) < dist((-700, -700), FOUNTAIN[2])


def test_no_salve_or_teleport_right_after_an_enemy_vanishes_nearby():
    pol = LaningPolicy()
    pol.decide(tick([], t=99.5, hp=500, eh=[foe(x=-400, y=-400, hp=600, dmg=100)]))
    gone = pol.decide(tick([SALVE], t=100, hp=200))  # Clinkz went invisible
    assert gone is None or gone.name != "item_flask"
    assert pol.decide(tick([SALVE], t=104.5, hp=200)) == Command.cast("item_flask", target=5)

    pol = LaningPolicy()
    home = {"pid": 1, "x": 5500, "y": -5700}
    pol.decide(tick([], t=99.5, hp=150, eh=[foe(x=5800, y=-5600, hp=600, dmg=100)], **home))
    cmd = pol.decide(tick([("item_tpscroll", 1)], t=100, hp=150, **home))
    assert cmd is None or cmd.name != "item_tpscroll"


def test_a_hero_seen_far_away_does_not_count():
    pol = LaningPolicy()
    pol.decide(tick([], t=99.5, hp=500, eh=[foe(x=1500, y=1500, hp=600)]))
    assert pol.decide(tick([SALVE], t=100, hp=200)) == Command.cast("item_flask", target=5)
