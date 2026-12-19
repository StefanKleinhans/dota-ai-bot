"""What each hero skills and buys, from the installed game's own data.

gamedata.json comes from scripts/extract_game_data.py. Valve only ships builds for 39
heroes; others get a simple build by role until match data fills the gap.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_FILE = Path(__file__).parent / "data" / "gamedata.json"

# Only useful when activated, which bots can't do yet.
SKIP = {"item_dust", "item_bottle"}
# The game gives these out by itself and refuses to have them learned (seen live).
AUTOMATIC_SKILLS = {"special_bonus_attributes"}
STAT_ITEM = {"strength": "item_bracer", "agility": "item_wraith_band", "intellect": "item_null_talisman"}
GENERIC_SUPPORT = ["item_tranquil_boots", "item_glimmer_cape", "item_force_staff", "item_aether_lens", "item_aghanims_shard"]
GENERIC_MELEE = ["item_phase_boots", "item_sange_and_yasha", "item_black_king_bar", "item_assault", "item_aghanims_shard"]
GENERIC_RANGED = ["item_power_treads", "item_dragon_lance", "item_black_king_bar", "item_butterfly", "item_aghanims_shard"]


@lru_cache(maxsize=1)
def game_data() -> dict[str, Any]:
    return json.loads(DATA_FILE.read_text(encoding="utf8"))


@dataclass(frozen=True)
class Build:
    skills: tuple[str, ...] = ()
    early: tuple[str, ...] = ()  # cheap items for the first minutes, sold later
    core: tuple[str, ...] = ()
    abilities: tuple[str, ...] = field(default=())  # in slot order, ultimate last


@lru_cache(maxsize=None)
def build_for(hero: str) -> Build:
    d = game_data()["heroes"].get(hero)
    if d is None:
        return Build(early=("item_bracer",), core=tuple(GENERIC_MELEE))
    roles = set(d["roles"])
    support = bool(roles) and roles <= {"Support", "HardSupport"}
    stat = STAT_ITEM.get(d["primary"], "item_null_talisman")
    early = [stat, "item_magic_wand"] if support else [stat, stat]
    if d["melee"] and not support:
        early.insert(0, "item_quelling_blade")
    core = d.get("core") or (GENERIC_SUPPORT if support else GENERIC_MELEE if d["melee"] else GENERIC_RANGED)
    return Build(
        skills=tuple(s for s in d.get("skills", ()) if s not in AUTOMATIC_SKILLS),
        early=tuple(i for i in early if i not in core),
        core=tuple(i for i in core if i not in SKIP),
        abilities=tuple(d["abilities"]),
    )


def cost(item: str) -> int:
    return game_data()["items"].get(item, {}).get("cost", 0)


def is_secret(item: str) -> bool:
    return game_data()["items"].get(item, {}).get("secret", False)


def parts(item: str) -> list[str]:
    """What the item is combined from, including its recipe. Empty for basic items."""
    return game_data()["items"].get(item, {}).get("parts", [])


@lru_cache(maxsize=None)
def all_parts(item: str) -> frozenset[str]:
    """Everything that goes into the item, at any depth."""
    direct = parts(item)
    return frozenset(direct).union(*(all_parts(p) for p in direct)) if direct else frozenset()


def _missing(item: str, pool: Counter[str]) -> list[str]:
    """Basic items still to buy for `item`. Takes what it uses out of `pool`."""
    if pool[item] > 0:
        pool[item] -= 1
        return []
    sub = parts(item)
    if not sub:
        return [item]
    return [m for p in sub for m in _missing(p, pool)]


def shopping_list(goals: list[str], owned: list[str]) -> tuple[str, list[str]] | None:
    """The first unfinished goal and the basic items it still needs. None when all are done."""
    pool = Counter(owned)
    for i, goal in enumerate(goals):
        if any(pool[later] > 0 and goal in all_parts(later) for later in goals[i + 1 :]):
            continue  # already built into a bigger item
        need = _missing(goal, pool)
        if need:
            return goal, need
    return None


def leftovers(goals: list[str], owned: list[str]) -> Counter[str]:
    """Owned items that no goal uses, either finished or as a part."""
    pool = Counter(owned)
    for i, goal in enumerate(goals):
        if pool[goal] > 0 or not any(pool[later] > 0 and goal in all_parts(later) for later in goals[i + 1 :]):
            _missing(goal, pool)
    return +pool


def first_unbuilt(goals: list[str], owned: list[str]) -> str | None:
    """The first goal that isn't finished yet, even if all its parts are bought."""
    pool = Counter(owned)
    for i, goal in enumerate(goals):
        if pool[goal] > 0:
            pool[goal] -= 1
        elif not any(pool[later] > 0 and goal in all_parts(later) for later in goals[i + 1 :]):
            return goal
    return None


def next_skill(build: Build, levels: dict[str, int], available: set[str]) -> str | None:
    """The next ability or talent to learn out of those `available` now."""
    wanted: Counter[str] = Counter()
    for skill in build.skills:
        wanted[skill] += 1
        # Entries that can't be learned (the game's own builds name a few removed talents)
        # are passed over.
        if levels.get(skill, 0) < wanted[skill] and skill in available:
            return skill
    # No usable build entry left: the ultimate, then the other abilities, then talents.
    for skill in (*build.abilities[-1:], *build.abilities, *sorted(available)):
        if skill in available:
            return skill
    return None
