import pytest

from brain.observation import Observation, UnitObs
from brain.telemetry import Tick

# Shaped like the shim's real output (see shim/test/lua-bundle.test.ts).
OBS = {
    "self": {"lvl": 3, "gold": 812, "range": 550, "dmg": 61, "ms": 290},
    "eh": [{"n": "npc_dota_hero_viper", "pid": 5, "x": -5001, "y": -4801, "hp": 500, "hpm": 620}],
    "ah": [{"n": "npc_dota_hero_lion", "pid": 1, "x": -6900, "y": -6400, "hp": 480, "hpm": 560}],
    "ec": [],
    "ac": [{"n": "npc_dota_creep_goodguys_melee", "x": -6000, "y": -5000, "hp": 550, "hpm": 550}],
    "et": {},  # an empty Lua table may arrive as {}
    "at": [],
}


def test_parses_shim_observation():
    obs = Observation.from_json(OBS)
    assert obs.me.gold == 812 and obs.me.attack_range == 550
    assert obs.enemy_heroes[0].pid == 5
    assert obs.enemy_heroes[0].hp_frac == pytest.approx(500 / 620)
    assert obs.ally_creeps[0].pid is None
    assert obs.enemy_towers == ()
    assert obs.counts()["ally_creeps"] == 1


def test_missing_obs_is_empty():
    assert Observation.from_json(None) == Observation()


def test_bad_unit_rejected():
    with pytest.raises(ValueError):
        Observation.from_json({"eh": [{"n": "x"}]})


def test_tick_carries_obs_and_timing():
    t = Tick.from_json({"pid": 0, "team": 2, "x": 0, "y": 0, "obs": OBS, "think_ms_max": 7.3, "snap_ms": 0.8})
    assert t.obs.me.level == 3 and t.think_ms_max == 7.3 and t.snap_ms == 0.8


def test_zero_max_hp():
    assert UnitObs("x", 0, 0, 0, 0).hp_frac == 0.0
