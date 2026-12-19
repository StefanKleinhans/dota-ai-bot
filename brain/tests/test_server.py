import json

import pytest

from brain.commands import CommandBook
from brain.laning import LaningPolicy
from brain.policy import PatrolPolicy
from brain.server import BrainState, create_app

TICK = {"pid": 0, "team": 2, "hero": "npc_dota_hero_sniper", "x": -7000, "y": -6500, "alive": True}


@pytest.fixture
async def client(aiohttp_client):
    return await aiohttp_client(create_app(BrainState(book=CommandBook(boot_id="t"))))


async def post_tick(client, tick=TICK):
    resp = await client.post("/tick", data=json.dumps(tick), headers={"Content-Type": "application/json"})
    return resp.status, await resp.text()


async def test_tick_defaults_to_noop(client):
    assert await post_tick(client) == (200, "t:0 noop")


async def test_bad_tick_is_400(client):
    resp = await client.post("/tick", data="not json")
    assert resp.status == 400


async def test_operator_command_flows_to_tick(client):
    await post_tick(client)
    resp = await client.post("/command", json={"pid": "all", "kind": "move", "x": -6000, "y": -5500})
    assert resp.status == 200
    status, body = await post_tick(client)
    assert status == 200 and body == "t:1 move -6000.0 -5500.0"

    resp = await client.post("/command", json={"pid": 0, "kind": "release"})
    assert (await resp.json()) == {"released": [0]}
    assert await post_tick(client) == (200, "t:0 noop")


async def test_command_validation(client):
    resp = await client.post("/command", json={"pid": "all", "kind": "stop"})
    assert resp.status == 400  # no bots connected yet
    resp = await client.post("/command", json={"pid": 0, "kind": "move", "x": 99999, "y": 0})
    assert resp.status == 400


async def test_patrol_policy_issues_moves(aiohttp_client):
    client = await aiohttp_client(create_app(BrainState(book=CommandBook(boot_id="p"), policy=PatrolPolicy())))
    status, body = await post_tick(client)
    assert status == 200 and body.startswith("p:1 move ")


async def test_bot_endpoint(client):
    assert (await client.get("/bots/0")).status == 404
    await post_tick(client, {**TICK, "obs": {"self": {"gold": 99}, "eh": []}})
    data = await (await client.get("/bots/0")).json()
    assert data["obs"]["me"]["gold"] == 99
    assert (await client.get("/bots/abc")).status == 400


async def test_state_endpoint(client):
    await post_tick(client)
    resp = await client.get("/state")
    data = await resp.json()
    assert data["boot_id"] == "t"
    assert data["bots"]["0"]["last"]["hero"] == "npc_dota_hero_sniper"


async def post_team(client, body):
    resp = await client.post("/team_tick", data=json.dumps(body), headers={"Content-Type": "application/json"})
    return resp.status, await resp.text()


async def test_team_tick_answers_every_bot(client):
    bots = [{**TICK, "pid": 1}, {**TICK, "pid": 2}]
    for b in bots:
        del b["team"]  # the shim sends team per bot, but the batch-level team must suffice
    status, body = await post_team(client, {"team": 2, "enc_ms": 0.2, "http_ms": 3.6, "bots": bots})
    assert status == 200 and body == "1 t:0 noop\n2 t:0 noop"

    await client.post("/command", json={"pid": 2, "kind": "move", "x": 100, "y": 200})
    status, body = await post_team(client, {"team": 2, "bots": bots})
    assert body.splitlines() == ["1 t:0 noop", "2 t:1 move 100.0 200.0"]

    state = await (await client.get("/state")).json()
    assert state["teams"]["2"]["batches"] == 2
    assert state["teams"]["2"]["http_ms_max"] == 3.6
    assert state["bots"]["1"]["last"]["hero"] == "npc_dota_hero_sniper"


async def test_team_tick_tolerates_empty_lua_table(client):
    assert await post_team(client, {"team": 3, "bots": {}}) == (200, "")


@pytest.mark.parametrize("body", [[], {"team": 2, "bots": "x"}, {"team": 2, "bots": [{"pid": 1}]}])
async def test_team_tick_rejects_bad_input(client, body):
    status, _ = await post_team(client, body)
    assert status == 400


async def test_laning_policy_attacks_through_team_tick(aiohttp_client):
    client = await aiohttp_client(create_app(BrainState(book=CommandBook(boot_id="l"), policy=LaningPolicy())))
    creep = {"id": 42, "n": "npc_dota_creep_badguys_melee", "x": -500, "y": -500, "hp": 20, "hpm": 550}
    bot = {**TICK, "x": -800, "y": -800, "hp": 600, "hp_max": 600, "dota_time": 60,
           "obs": {"self": {"range": 550, "dmg": 50, "ms": 300}, "ec": [creep]}}
    assert await post_team(client, {"team": 2, "bots": [bot]}) == (200, "0 l:1 attack 42")


async def test_team_reply_includes_immediate_actions(aiohttp_client):
    from brain.economy import EconomyManager

    book = CommandBook(boot_id="b")
    state = BrainState(book=book, economy=EconomyManager("b"))
    client = await aiohttp_client(create_app(state))
    bot = {"pid": 1, "x": 0, "y": 0, "hero": "npc_dota_hero_lion", "obs": {"self": {"lvl": 1, "gold": 600}},
           "eco": {"pts": 1, "ab": [{"n": "lion_impale", "l": 0, "up": True, "req": 1}], "it": {}}}
    broken = {**bot, "pid": 2, "eco": {"ab": [{"oops": 1}]}}
    r = await client.post("/team_tick", json={"team": 2, "bots": [bot, broken]})
    # a bad economy block costs that bot its shopping, not its orders
    assert (await r.text()).splitlines() == ["1 b:0 noop", "1 b:i1 do level lion_impale", "2 b:0 noop"]
    last = (await (await client.get("/state")).json())["bots"]["1"]
    assert last["eco"]["pts"] == 1
