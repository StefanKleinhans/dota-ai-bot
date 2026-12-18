import pytest

from brain.commands import Command
from brain.policy import PatrolPolicy
from brain.telemetry import Telemetry, Tick


def make_tick(pid=0, x=-7000.0, y=-6500.0, alive=True, rtt_ms=0.0) -> Tick:
    return Tick.from_json(
        {"pid": pid, "team": 2, "hero": "npc_dota_hero_sniper", "x": x, "y": y, "alive": alive, "rtt_ms": rtt_ms}
    )


def test_tick_parses_lua_style_numbers():
    t = Tick.from_json({"pid": 3.0, "team": 2, "x": 1, "y": 2})
    assert t.pid == 3 and t.fallback is False


@pytest.mark.parametrize("bad", [[], {"pid": 1, "team": 2, "x": 0}, {"pid": 1.5, "team": 2, "x": 0, "y": 0}])
def test_tick_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        Tick.from_json(bad)


def test_patrol_moves_toward_centre_then_back():
    pol = PatrolPolicy(distance=700, arrive_radius=150)
    first = pol.decide(make_tick())
    assert first is not None and first.x > -7000 and first.y > -6500  # toward (0, 0)

    assert pol.decide(make_tick(x=-6900, y=-6400)) is None  # still walking

    back = pol.decide(make_tick(x=first.x, y=first.y))  # arrived at B
    assert back == Command.move(-7000, -6500)


def test_patrol_ignores_dead_bots():
    assert PatrolPolicy().decide(make_tick(alive=False)) is None


def test_telemetry_summary_percentiles():
    tel = Telemetry()
    for rtt in [0, 10, 20, 30, 40]:
        tel.record(make_tick(rtt_ms=rtt))
    s = tel.summary()["0"]
    assert s["ticks"] == 5
    assert s["rtt_ms_p50"] == 30  # zero (no measurement yet) is ignored: median of 10..40
    assert s["rtt_ms_p95"] == 40
    assert tel.known_pids() == [0]
