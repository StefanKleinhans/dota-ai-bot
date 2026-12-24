"""Skill points, shopping, courier and inventory.

The shim sends an `eco` block with every fourth tick. For each one this picks at most one
immediate action, which runs next to the bot's main command without interrupting it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import Any

from .builds import AUTOMATIC_SKILLS, Build, all_parts, build_for, cost, first_unbuilt, is_secret, leftovers, next_skill, shopping_list
from .telemetry import Tick

log = logging.getLogger(__name__)

MAIN, BACKPACK, STASH = range(0, 6), range(6, 9), range(9, 15)
CARRY = 9  # main slots plus backpack

ACK_TIMEOUT_S = 2.0
BLOCK_S = 20.0  # leave something alone this long after it failed
COURIER_REPEAT_S = 4.0
AT_SECRET_SHOP = 250
AT_FOUNTAIN = 1200
EARLY_DONE = 2  # with this many core items finished, early items are no longer needed
SMALL_DONE = 4
SMALL_ITEM = 1000
TP = "item_tpscroll"
SALVE = "item_flask"
SALVE_UNTIL = 720.0
# Not sold while laning; afterwards an unused one is just taking up space.
CONSUMABLES = {SALVE, "item_tango", "item_clarity", "item_faerie_fire", "item_enchanted_mango"}
SHARD = "item_aghanims_shard"
OUT_OF_STOCK = "purchase failed: 82"
OUT_OF_STOCK_BLOCK_S = 60.0
ALREADY_OWNED = "purchase failed: 114"  # the answer to buying a second shard (seen live)


@dataclass(frozen=True)
class Economy:
    """The shim's `eco` block."""

    points: int = 0
    levels: dict[str, int] = field(default_factory=dict)
    upgradable: dict[str, int] = field(default_factory=dict)  # name -> hero level needed
    items: dict[int, str] = field(default_factory=dict)  # slot -> name
    has_shard: bool = False
    fountain_distance: float = 1e9
    courier_state: str | None = None
    courier_secret_distance: float = 1e9
    courier_items: tuple[str, ...] = ()

    @classmethod
    def from_json(cls, d: Any) -> Economy:
        def rows(v: Any) -> list[dict]:
            return list(v.values()) if isinstance(v, dict) else list(v or [])

        try:
            abilities, c = rows(d.get("ab")), d.get("cour") or {}
            return cls(
                points=int(d.get("pts") or 0),
                levels={a["n"]: int(a["l"]) for a in abilities},
                upgradable={a["n"]: int(a.get("req") or 0) for a in abilities if a.get("up")},
                items={int(i["s"]): str(i["n"]) for i in rows(d.get("it"))},
                has_shard=bool(d.get("shard")),
                fountain_distance=float(d.get("home", 1e9)),
                courier_state=c.get("st"),
                courier_secret_distance=float(c.get("secret", 1e9)),
                courier_items=tuple(str(i["n"]) for i in rows(c.get("it"))),
            )
        except (KeyError, TypeError, AttributeError) as e:
            raise ValueError(f"bad eco block: {e!r}") from None

    def carried(self) -> list[str]:
        return [n for s, n in self.items.items() if s < CARRY]

    def stash(self) -> list[str]:
        return [n for s, n in self.items.items() if s in STASH]

    def bags(self) -> list[str]:
        return self.carried() + self.stash() + list(self.courier_items)

    def owned(self) -> list[str]:
        return self.bags() + ([SHARD] if self.has_shard else [])


@dataclass
class _Bot:
    pending: tuple[str, str] | None = None  # (token, action) sent and not yet confirmed
    sent_at: float = 0.0
    learning: tuple[str, int] | None = None  # (skill, level before)
    blocked: dict[str, float] = field(default_factory=dict)  # item or skill -> until
    courier_order: tuple[str, float] = ("", -1e9)
    goal: str | None = None
    bought_shard: bool = False


class EconomyManager:
    def __init__(self, boot_id: str) -> None:
        self._boot_id = boot_id
        self._seq = 0
        self._bots: dict[int, _Bot] = {}
        self._last_time = -1e9

    def decide(self, tick: Tick) -> str | None:
        """The `<token> do <verb> <args>` line for this bot, or None."""
        now = tick.dota_time
        if now < self._last_time - 5:  # a new match
            self._bots.clear()
            self._last_time = now
        self._last_time = max(self._last_time, now)
        bot = self._bots.setdefault(tick.pid, _Bot())

        if bot.pending is not None:
            token, action = bot.pending
            if tick.instant_token != token and now - bot.sent_at < ACK_TIMEOUT_S:
                return f"{token} do {action}"  # repeat until it arrives; it runs only once
        if tick.eco is None:
            return None
        eco = Economy.from_json(tick.eco)
        if eco.has_shard:
            bot.bought_shard = True
        if bot.pending is not None:
            self._settle(tick, bot, eco)
        # It's used up when bought, and the game doesn't always say we have it (seen live).
        # Never risk paying for it twice.
        eco = replace(eco, has_shard=bot.bought_shard)

        action = self._next(tick, bot, eco)
        if action is None:
            return None
        self._seq += 1
        token = f"{self._boot_id}:i{self._seq}"
        bot.pending, bot.sent_at = (token, action), now
        log.info("pid=%d %s t=%.0f gold=%d: %s", tick.pid, tick.hero.removeprefix("npc_dota_hero_"), now, tick.obs.me.gold, action)
        return f"{token} do {action}"

    def goal(self, pid: int) -> str | None:
        bot = self._bots.get(pid)
        return bot.goal if bot else None

    def _settle(self, tick: Tick, bot: _Bot, eco: Economy) -> None:
        token, action = bot.pending or ("", "")
        bot.pending = None
        if tick.instant_token != token:
            return  # never confirmed; decide again from what we see now
        verb, _, arg = action.partition(" ")
        failed = tick.instant_result != "ok"
        if verb == "level" and bot.learning is not None:
            failed = failed or eco.levels.get(bot.learning[0], 0) <= bot.learning[1]
        elif action == f"buy {SHARD}" and (not failed or tick.instant_result == ALREADY_OWNED):
            bot.bought_shard = True
            return
        if failed:
            log.warning("pid=%d %s didn't work: %s", tick.pid, action, tick.instant_result)
            # The shop restocks slowly (seen live: Healing Salves often sold out).
            wait = OUT_OF_STOCK_BLOCK_S if tick.instant_result == OUT_OF_STOCK else BLOCK_S
            bot.blocked[arg] = tick.dota_time + wait

    def _next(self, tick: Tick, bot: _Bot, eco: Economy) -> str | None:
        now = tick.dota_time
        bot.blocked = {k: t for k, t in bot.blocked.items() if t > now}
        build = build_for(tick.hero)
        return (
            self._learn(tick, bot, eco, build)
            or self._shop(tick, bot, eco, build)
            or self._courier(tick, bot, eco)
            or self._tidy(eco, build, laning=now < SALVE_UNTIL)
        )

    # --- skill points -----------------------------------------------------------------

    @staticmethod
    def _learn(tick: Tick, bot: _Bot, eco: Economy, build: Build) -> str | None:
        if eco.points <= 0:
            return None
        available = {
            n for n, req in eco.upgradable.items()
            if req <= tick.obs.me.level and n not in bot.blocked and n not in AUTOMATIC_SKILLS
        }
        skill = next_skill(build, eco.levels, available)
        if skill is None:
            return None
        bot.learning = (skill, eco.levels.get(skill, 0))
        return f"level {skill}"

    # --- shopping ---------------------------------------------------------------------

    @staticmethod
    def _goals(eco: Economy, build: Build) -> list[str]:
        owned = eco.owned()
        finished = sum(item in owned for item in build.core)
        if finished < EARLY_DONE:
            # An early item that a core item is built from (a Quelling Blade for Battle Fury) is
            # only a goal until we have it, so the core item can use it up.
            shared = {i for i in build.early if i in owned and any(i in all_parts(c) for c in build.core)}
            return [*(i for i in build.early if i not in shared), *build.core]
        # Later on, small core items (stat items, mostly) make room for the big ones.
        return [i for i in build.core if finished < SMALL_DONE or cost(i) >= SMALL_ITEM]

    def _shop(self, tick: Tick, bot: _Bot, eco: Economy, build: Build) -> str | None:
        everything = [*eco.items.values(), *eco.courier_items]
        # One Healing Salve while laning, so a bit of harass doesn't mean walking home.
        if SALVE not in everything and SALVE not in bot.blocked and tick.dota_time < SALVE_UNTIL and tick.obs.me.gold >= cost(SALVE):
            return f"buy {SALVE}"
        if TP not in everything and TP not in bot.blocked and tick.dota_time > 120 and tick.obs.me.gold >= cost(TP):
            return f"buy {TP}"
        # Skip a goal whose parts can't be bought right now (out of stock, for example).
        goals = [g for g in self._goals(eco, build) if g not in bot.blocked]
        todo = shopping_list(goals, eco.owned())
        bot.goal = todo[0] if todo else None
        if todo is None:
            return None
        # With full bags, only buy for the item being built. Parts for later ones would take
        # the space its last part needs, and then nothing could ever be combined.
        if len(eco.bags()) >= CARRY and todo[0] != first_unbuilt(goals, eco.owned()):
            return None
        gold = tick.obs.me.gold
        affordable = [i for i in todo[1] if cost(i) <= gold and i not in bot.blocked]
        if len(eco.stash()) < len(STASH):
            for item in affordable:
                if not is_secret(item):
                    return f"buy {item}"
        for item in affordable:
            if is_secret(item) and eco.courier_state not in (None, "dead"):
                # Go by where it is: a courier on its way to the secret shop, or waiting
                # there, reports a state we don't know (seen live).
                if eco.courier_secret_distance <= AT_SECRET_SHOP:
                    return f"cbuy {item}"
                # Deliver what's waiting first, then send the courier shopping.
                if not eco.courier_items and not eco.stash() and eco.courier_state in ("idle", "base"):
                    return self._send_courier(tick, bot, "secret")
        return None

    # --- courier and inventory --------------------------------------------------------

    @staticmethod
    def _send_courier(tick: Tick, bot: _Bot, order: str) -> str | None:
        last, at = bot.courier_order
        if last == order and tick.dota_time - at < COURIER_REPEAT_S:
            return None
        bot.courier_order = (order, tick.dota_time)
        return f"courier {order}"

    def _courier(self, tick: Tick, bot: _Bot, eco: Economy) -> str | None:
        # Done at the secret shop: _shop would have bought something if it still could.
        waiting = eco.courier_secret_distance <= AT_SECRET_SHOP and eco.courier_state not in (None, "dead")
        if waiting and not eco.courier_items:
            return self._send_courier(tick, bot, "return")
        if not tick.alive or len(eco.carried()) >= CARRY:
            return None
        if not waiting and eco.courier_state not in ("idle", "base", "returning"):
            return None
        if eco.courier_items:
            return self._send_courier(tick, bot, "transfer")
        if eco.stash():
            return self._send_courier(tick, bot, "deliver")
        # Couriers also call themselves idle when parked at base, so ask only once.
        if eco.courier_state == "idle" and bot.courier_order[0] != "return":
            return self._send_courier(tick, bot, "return")
        return None

    def _tidy(self, eco: Economy, build: Build, laning: bool = False) -> str | None:
        carried = {s: n for s, n in eco.items.items() if s < CARRY}
        # Sell outgrown early items when the bags are nearly full.
        if eco.fountain_distance < AT_FOUNTAIN and len(eco.bags()) >= CARRY - 1:
            unused = leftovers(self._goals(eco, build), eco.owned())
            keep = CONSUMABLES if laning else set()
            spare = [s for s, n in carried.items() if unused[n] > 0 and n not in keep]
            if spare:
                return f"sell {min(spare, key=lambda s: cost(carried[s]))}"
        # Items in the backpack do nothing: keep the most valuable ones in the main slots.
        bag = [s for s in BACKPACK if s in carried and _value(carried[s]) > 0]
        if not bag:
            return None
        best = max(bag, key=lambda s: _value(carried[s]))
        worst = min(MAIN, key=lambda s: _value(carried[s]) if s in carried else -1)
        if _value(carried.get(worst, "")) < _value(carried[best]) or worst not in carried:
            return f"swap {worst} {best}"
        return None


def _value(item: str) -> int:
    return 0 if "recipe" in item else cost(item)
