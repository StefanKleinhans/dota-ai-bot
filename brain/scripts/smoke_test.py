"""End-to-end smoke test without Dota: pretends to be the game.

Plays both sides around a real brain process:
  - serves fake CMsgBotWorldState frames on the Radiant world-state port
  - posts shim-style ticks to /tick and checks the replies
  - sends an operator command and checks it reaches the bot

  python scripts/smoke_test.py           # spawns `python -m brain` on spare ports
Exit code 0 = all checks passed.
"""

from __future__ import annotations

import asyncio
import json
import socket
import struct
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(SRC / "brain" / "_proto"))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http(url: str, body: dict | None = None) -> tuple[int, str]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def fake_frame(dota_time: float) -> bytes:
    from dota_gcmessages_common_bot_script_pb2 import CMsgBotWorldState

    m = CMsgBotWorldState(team_id=2, dota_time=dota_time, game_time=dota_time + 90)
    u = m.units.add()
    u.handle, u.name, u.team_id = 1, "npc_dota_hero_sniper", 2
    p = m.players.add()
    p.player_id = 0
    data = m.SerializeToString()
    return struct.pack("<I", len(data)) + data


async def serve_worldstate(port: int, stop: asyncio.Event) -> None:
    async def handle(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        t = -90.0
        while not stop.is_set():
            writer.write(fake_frame(t))
            await writer.drain()
            t += 0.33
            await asyncio.sleep(0.1)
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", port)
    async with server:
        await stop.wait()


TICK = {"pid": 0, "team": 2, "hero": "npc_dota_hero_sniper", "dota_time": -80, "x": -7000, "y": -6500, "alive": True}


async def main() -> int:
    http_port, ws_port = free_port(), free_port()
    stop = asyncio.Event()
    ws_task = asyncio.create_task(serve_worldstate(ws_port, stop))
    brain = subprocess.Popen(
        [sys.executable, "-m", "brain", "--port", str(http_port), "--host", "127.0.0.1",
         "--ws-radiant", str(ws_port), "--ws-dire", str(free_port())],
        cwd=SRC.parent,
    )
    base = f"http://127.0.0.1:{http_port}"
    failures: list[str] = []

    def check(name: str, ok: bool, detail: object = "") -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail if not ok else ''}")
        if not ok:
            failures.append(name)

    try:
        for _ in range(50):
            try:
                if http(f"{base}/healthz")[0] == 200:
                    break
            except OSError:
                pass
            await asyncio.sleep(0.1)
        else:
            check("brain starts", False)
            return 1

        status, body = await asyncio.to_thread(http, f"{base}/tick", TICK)
        check("tick -> noop", status == 200 and body.endswith(":0 noop"), body)

        status, body = await asyncio.to_thread(http, f"{base}/command", {"pid": "all", "kind": "move", "x": -6000, "y": -5500})
        check("operator command accepted", status == 200, body)

        status, body = await asyncio.to_thread(http, f"{base}/tick", TICK)
        check("tick -> move", status == 200 and body.endswith(" move -6000.0 -5500.0"), body)

        status, body = await asyncio.to_thread(http, f"{base}/tick", {"pid": "x"})
        check("bad tick -> 400", status == 400, status)

        await asyncio.sleep(1.5)  # let world-state frames arrive
        _, body = await asyncio.to_thread(http, f"{base}/state")
        state = json.loads(body)
        ws = state["worldstate"][0]
        check("world-state connected", ws["connected"], ws)
        check("world-state frames decoded", ws["frames"] > 5 and ws["decoder"] and ws["decode_errors"] == 0, ws)
        check("world-state content", ws.get("units") == 1 and ws.get("dota_time", -999) > -90, ws)
        check("bot telemetry", state["bots"]["0"]["ticks"] == 2, state["bots"])
    finally:
        brain.terminate()
        brain.wait(timeout=5)
        stop.set()
        await ws_task

    print("smoke test:", "OK" if not failures else f"{len(failures)} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
