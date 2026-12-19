"""Run the brain:  python -m brain [--policy operator|patrol|laning] [--no-worldstate]"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
from pathlib import Path

from aiohttp import web

from .commands import CommandBook
from .economy import EconomyManager
from .laning import LaningPolicy
from .policy import OperatorPolicy, PatrolPolicy, Policy
from .server import BrainState, create_app
from .telemetry import Telemetry
from .worldstate import WorldStateClient, load_decoder

log = logging.getLogger("brain")

TEAM_RADIANT, TEAM_DIRE = 2, 3

POLICIES: dict[str, type[Policy]] = {"operator": OperatorPolicy, "patrol": PatrolPolicy, "laning": LaningPolicy}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="brain", description=__doc__)
    p.add_argument("--port", type=int, default=8765, help="HTTP port the shim calls (must match shim/src/config.ts)")
    p.add_argument(
        "--host",
        action="append",
        help="address to bind (repeatable). Default: 127.0.0.1 and ::1, in case Dota resolves localhost to IPv6",
    )
    p.add_argument("--policy", choices=sorted(POLICIES), default="operator")
    p.add_argument("--no-economy", action="store_true", help="don't spend skill points or gold")
    p.add_argument("--no-worldstate", action="store_true", help="don't connect to the world-state sockets")
    p.add_argument("--ws-radiant", type=int, default=12120)
    p.add_argument("--ws-dire", type=int, default=12121)
    p.add_argument("--record-dir", type=Path, help="save raw world-state frames here for offline replay")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


async def run(args: argparse.Namespace) -> None:
    policy: Policy = POLICIES[args.policy]()
    clients: list[WorldStateClient] = []
    if not args.no_worldstate:
        decoder = load_decoder()
        clients = [
            WorldStateClient(TEAM_RADIANT, args.ws_radiant, decoder=decoder, record_dir=args.record_dir),
            WorldStateClient(TEAM_DIRE, args.ws_dire, decoder=decoder, record_dir=args.record_dir),
        ]

    book = CommandBook()
    economy = None if args.no_economy else EconomyManager(book.boot_id)
    state = BrainState(book=book, telemetry=Telemetry(), policy=policy, worldstate=clients, economy=economy)
    runner = web.AppRunner(create_app(state), access_log=None)
    await runner.setup()

    hosts = args.host or ["127.0.0.1", "::1"]
    bound = []
    for host in hosts:
        try:
            await web.TCPSite(runner, host, args.port).start()
            bound.append(host)
        except OSError as e:
            log.warning("could not bind %s:%d (%s)", host, args.port, e)
    if not bound:
        raise SystemExit(f"could not bind any address on port {args.port}")

    log.info("brain %s listening on %s port %d, policy=%s", state.book.boot_id, bound, args.port, args.policy)
    log.info("state: http://127.0.0.1:%d/state", args.port)

    tasks = [asyncio.create_task(c.run(), name=f"worldstate-{c.team}") for c in clients]
    try:
        await asyncio.Event().wait()
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await t
        await runner.cleanup()


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-5s %(name)s: %(message)s",
    )
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run(args))


if __name__ == "__main__":
    main()
