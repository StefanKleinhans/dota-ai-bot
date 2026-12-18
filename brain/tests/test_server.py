import json

import pytest

from brain.commands import CommandBook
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
