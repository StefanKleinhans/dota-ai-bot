"""HTTP endpoints: /team_tick (and /tick) for the shim, /command, /state and /bots for you."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from typing import Any

from aiohttp import web

from .commands import Command, CommandBook
from .economy import EconomyManager
from .policy import OperatorPolicy, Policy
from .telemetry import Telemetry, Tick
from .worldstate import WorldStateClient

log = logging.getLogger(__name__)


@dataclass
class BrainState:
    book: CommandBook = field(default_factory=CommandBook)
    telemetry: Telemetry = field(default_factory=Telemetry)
    policy: Policy = field(default_factory=OperatorPolicy)
    worldstate: list[WorldStateClient] = field(default_factory=list)
    economy: EconomyManager | None = None  # None: bots don't skill or shop


STATE = web.AppKey("brain_state", BrainState)


def _decide(st: BrainState, tick: Tick) -> str:
    """Record a bot's tick, let the policy act, and return its encoded current command."""
    first = st.telemetry.last_tick(tick.pid) is None
    st.telemetry.record(tick)
    if first:
        log.info("bot pid=%d team=%d hero=%s connected", tick.pid, tick.team, tick.hero)

    if st.book.get(tick.pid).source != "operator":
        cmd = st.policy.decide(tick)
        if cmd is not None:
            st.book.set(tick.pid, cmd, source="policy")

    entry = st.book.get(tick.pid)
    return entry.command.encode(entry.token)


def _instant_line(st: BrainState, tick: Tick) -> str:
    """Skilling and shopping. A mistake here must never stop the bots from moving."""
    if st.economy is None:
        return ""
    try:
        action = st.economy.decide(tick)
    except Exception:
        log.exception("economy failed for pid %d", tick.pid)
        return ""
    return f"\n{tick.pid} {action}" if action else ""


async def handle_tick(request: web.Request) -> web.Response:
    """Single-bot tick (protocol v0, kept for tools and tests)."""
    st = request.app[STATE]
    try:
        tick = Tick.from_json(json.loads(await request.text()))
    except (ValueError, json.JSONDecodeError) as e:
        log.debug("bad tick: %s", e)
        return web.Response(status=400, text=f"bad tick: {e}")
    return web.Response(text=_decide(st, tick))


async def handle_team_tick(request: web.Request) -> web.Response:
    """Batched tick for a whole team: {"team", "enc_ms", "http_ms", "bots": [tick, ...]}.

    Reply: one `<pid> <token> <kind> [args]` line per bot, plus `<pid> <token> do ...` lines.
    """
    st = request.app[STATE]
    try:
        data = json.loads(await request.text())
        if not isinstance(data, dict):
            raise ValueError("body must be a JSON object")
        team = data.get("team")
        raw_bots = data.get("bots") or []
        if isinstance(raw_bots, dict):  # an empty Lua table may arrive as {}
            raw_bots = list(raw_bots.values())
        if not isinstance(raw_bots, list):
            raise ValueError("bots must be a list")
        ticks = [Tick.from_json({"team": team, **b} if isinstance(b, dict) else b) for b in raw_bots]
        enc_ms = float(data.get("enc_ms", 0.0))
        http_ms = float(data.get("http_ms", 0.0))
    except (ValueError, TypeError, json.JSONDecodeError) as e:
        log.debug("bad team tick: %s", e)
        return web.Response(status=400, text=f"bad team tick: {e}")

    if ticks:
        st.telemetry.record_team(ticks[0].team, enc_ms, http_ms, len(ticks))
    return web.Response(text="\n".join(f"{t.pid} {_decide(st, t)}{_instant_line(st, t)}" for t in ticks))


async def handle_command(request: web.Request) -> web.Response:
    """Body: {"pid": 0 | "all", "kind": "move"|"stop"|"noop"|"release", "x": .., "y": ..}"""
    st = request.app[STATE]
    try:
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError("body must be a JSON object")
        pids = _resolve_pids(data.get("pid"), st.telemetry.known_pids())
        if data.get("kind") == "release":
            for pid in pids:
                st.book.release(pid)
            return web.json_response({"released": pids})
        cmd = Command.from_json(data)
    except (ValueError, json.JSONDecodeError) as e:
        return web.json_response({"error": str(e)}, status=400)

    tokens = {str(pid): st.book.set(pid, cmd, source="operator") for pid in pids}
    log.info("operator: %s -> pids %s", cmd, pids)
    return web.json_response({"tokens": tokens})


def _resolve_pids(raw: Any, known: list[int]) -> list[int]:
    if raw == "all":
        if not known:
            raise ValueError("no bots have connected yet")
        return known
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError('pid must be an integer or "all"')
    return [raw]


async def handle_state(request: web.Request) -> web.Response:
    st = request.app[STATE]
    return web.json_response(
        {
            "boot_id": st.book.boot_id,
            "policy": type(st.policy).__name__,
            "teams": st.telemetry.team_summary(),
            "bots": st.telemetry.summary(),
            "commands": st.book.snapshot(),
            "worldstate": [c.summary() for c in st.worldstate],
        }
    )


async def handle_bot(request: web.Request) -> web.Response:
    """Full last tick (including observations) for one bot: GET /bots/{pid}"""
    st = request.app[STATE]
    try:
        pid = int(request.match_info["pid"])
    except ValueError:
        return web.json_response({"error": "pid must be an integer"}, status=400)
    tick = st.telemetry.last_tick(pid)
    if tick is None:
        return web.json_response({"error": f"no ticks from pid {pid}"}, status=404)
    return web.json_response(asdict(tick))


async def handle_health(request: web.Request) -> web.Response:
    return web.Response(text="ok")


def create_app(state: BrainState) -> web.Application:
    app = web.Application(client_max_size=256 * 1024)
    app[STATE] = state
    app.router.add_post("/tick", handle_tick)
    app.router.add_post("/team_tick", handle_team_tick)
    app.router.add_post("/command", handle_command)
    app.router.add_get("/state", handle_state)
    app.router.add_get("/bots/{pid}", handle_bot)
    app.router.add_get("/healthz", handle_health)
    return app
