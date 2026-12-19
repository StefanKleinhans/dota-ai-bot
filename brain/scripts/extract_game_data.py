"""Read items, recipes, hero abilities and Valve's bot builds from the installed game.

Run after each Dota update; it only reads the game folder:
    python scripts/extract_game_data.py [--dota "C:/.../dota 2 beta"]
Writes src/brain/data/gamedata.json.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import Any

DEFAULT_DOTA = "C:/Program Files (x86)/Steam/steamapps/common/dota 2 beta"
OUT = Path(__file__).parent.parent / "src" / "brain" / "data" / "gamedata.json"
FILES = ("items.txt", "npc_heroes.txt", "bot_builds.txt", "bot_loadouts.txt", "bot_roles.txt")
NOT_HEROES = {"npc_dota_hero_base", "npc_dota_hero_target_dummy"}


# --- VPK archives ---------------------------------------------------------------------


def vpk_entries(index: bytes) -> Iterator[tuple[str, int, int, int, bytes]]:
    """(path, archive number, offset, length, preloaded bytes) for every file in a VPK index."""
    signature, version, _ = struct.unpack_from("<III", index)
    if signature != 0x55AA1234 or version not in (1, 2):
        raise ValueError("not a VPK index")
    p = 12 if version == 1 else 28

    def text() -> str:
        nonlocal p
        end = index.index(b"\0", p)
        s, p = index[p:end].decode("utf8", "replace"), end + 1
        return s

    while ext := text():
        while folder := text():
            while name := text():
                _, preload, archive, offset, length, _ = struct.unpack_from("<IHHIIH", index, p)
                p += 18
                yield f"{folder}/{name}.{ext}", archive, offset, length, index[p : p + preload]
                p += preload


def read_scripts(dota: Path) -> dict[str, str]:
    folder = dota / "game" / "dota"
    index = (folder / "pak01_dir.vpk").read_bytes()
    wanted = {f"scripts/npc/{f}" for f in FILES}
    out: dict[str, str] = {}
    for path, archive, offset, length, preload in vpk_entries(index):
        if path not in wanted and not path.startswith("scripts/npc/heroes/npc_dota_hero_"):
            continue
        if length and archive == 0x7FFF:
            raise ValueError(f"{path} is stored in the index, which isn't supported")
        data = b""
        if length:
            with open(folder / f"pak01_{archive:03d}.vpk", "rb") as f:
                f.seek(offset)
                data = f.read(length)
        out[path.rsplit("/", 1)[1]] = (preload + data).decode("utf8", "replace")
    missing = [f for f in FILES if f not in out]
    if missing:
        raise ValueError(f"not found in the game files: {missing}")
    return out


# --- KeyValues text -------------------------------------------------------------------

_TOKEN = re.compile(r'"((?:\\.|[^"\\])*)"|([{}])|//[^\n]*|([^\s"{}]+)')


def parse_kv(text: str) -> dict[str, Any]:
    """Valve KeyValues as nested dicts. For repeated keys the last one wins, except that
    repeated blocks are merged."""
    root: dict[str, Any] = {}
    stack, key = [root], None
    for m in _TOKEN.finditer(text):
        quoted, brace, bare = m.groups()
        if brace == "{":
            child = stack[-1].get(key)
            if not isinstance(child, dict):
                child = stack[-1][key] = {}
            stack.append(child)
            key = None
        elif brace == "}":
            stack.pop()
            key = None
        elif quoted is not None or bare is not None:
            if bare is not None and bare.startswith("["):
                continue  # platform condition
            value = quoted if quoted is not None else bare
            if key is None:
                key = value
            else:
                stack[-1][key] = value
                key = None
    return root


def _block(text: str) -> dict[str, Any]:
    return next(v for v in parse_kv(text).values() if isinstance(v, dict))


# --- what the brain needs -------------------------------------------------------------


def items(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name, d in raw.items():
        if not isinstance(d, dict) or not name.startswith("item_") or d.get("IsObsolete") == "1":
            continue
        out[name] = {"cost": int(d.get("ItemCost") or 0)}
        if d.get("SecretShop") == "1":
            out[name]["secret"] = True
        if d.get("ItemPurchasable") == "0":
            out[name]["buyable"] = False
    for name, d in raw.items():
        if not isinstance(d, dict) or d.get("ItemRecipe") != "1" or name not in out:
            continue
        result, options = d.get("ItemResult"), d.get("ItemRequirements") or {}
        first = next((v for v in options.values() if v), "")
        parts = [p.strip().rstrip("*") for p in first.split(";") if p.strip()]
        if result not in out or not parts or any(p not in out for p in parts):
            continue
        if out[name]["cost"] > 0:
            parts.append(name)
        out[result]["parts"] = parts
    return out


def _numbers(value: Any) -> list[float]:
    """A per-level list like "90 110 130 150"; a single value applies to every level."""
    if isinstance(value, dict):
        value = value.get("value")
    if not isinstance(value, str):
        return []
    try:
        out = [float(v) for v in value.split()]
    except ValueError:
        return []
    return out[:1] if len(set(out)) == 1 else out


_NOT_DAMAGE = re.compile(r"bonus|tooltip|scepter|shard|talent|tick|reduction|dot|per_|pct|creep|burn|interval|increase|delay|building|min_|duration|spread")


def ability(d: dict[str, Any]) -> dict[str, Any] | None:
    """What the brain needs to decide when to cast it. None for passives."""
    flags = [f.strip().removeprefix("DOTA_ABILITY_BEHAVIOR_") for f in d.get("AbilityBehavior", "").split("|") if f.strip()]
    if not flags or "PASSIVE" in flags:
        return None
    values = d.get("AbilityValues") if isinstance(d.get("AbilityValues"), dict) else {}

    def stat(key: str) -> list[float]:
        return _numbers(d.get(key)) or _numbers(values.get(key))

    def find(pattern: str, exclude: re.Pattern[str] | None = None) -> list[float]:
        for k, v in values.items():
            if re.search(pattern, k) and not (exclude and exclude.search(k)) and any(_numbers(v)):
                return _numbers(v)
        return []

    nonzero = [n for n in (_numbers(values.get("damage")), stat("AbilityDamage")) if any(n)]
    out = {
        "flags": flags,
        "team": d.get("AbilityUnitTargetTeam", "").removeprefix("DOTA_UNIT_TARGET_TEAM_").lower(),
        "kind": [t.strip().removeprefix("DOTA_UNIT_TARGET_").lower() for t in d.get("AbilityUnitTargetType", "").split("|") if t.strip()],
        "type": d.get("AbilityUnitDamageType", "").removeprefix("DAMAGE_TYPE_").lower(),
        "range": stat("AbilityCastRange"),
        "cast": stat("AbilityCastPoint"),
        "mana": stat("AbilityManaCost"),
        "channel": stat("AbilityChannelTime") or find(r"^channel_(duration|time)$"),
        "damage": nonzero[0] if nonzero else find(r"damage$", _NOT_DAMAGE),
        "stun": find(r"stun.*duration|stun_time|hex_duration", re.compile("scepter|shard|creep|tooltip")),
        "radius": find(r"^radius$|_radius$", re.compile("scepter|shard|vision|tooltip|bounce")),
        "speed": find(r"speed$", re.compile("move|attack|slow|bonus|change|vision")),
        "heal": find(r"^heal|_heal_amount|total_heal", re.compile("interval|pct|percent|radius")),
    }
    return {k: v for k, v in out.items() if v}


def abilities(scripts: dict[str, str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for file, text in sorted(scripts.items()):
        if not file.startswith("npc_dota_hero_"):
            continue
        for hero in _block(text).values():
            definitions = hero.get("AbilityDefinitions") if isinstance(hero, dict) else None
            for name, d in (definitions or {}).items():
                if isinstance(d, dict) and not name.startswith("special_bonus") and (a := ability(d)):
                    out[name] = a
    return out


def heroes(scripts: dict[str, str]) -> dict[str, dict[str, Any]]:
    base = _block(scripts["npc_heroes.txt"]).get("npc_dota_hero_base", {})
    builds, loadouts, roles = (_block(scripts[f]) for f in ("bot_builds.txt", "bot_loadouts.txt", "bot_roles.txt"))
    out: dict[str, dict[str, Any]] = {}
    for file, text in sorted(scripts.items()):
        if not file.startswith("npc_dota_hero_"):
            continue
        for name, d in _block(text).items():
            if not isinstance(d, dict) or not name.startswith("npc_dota_hero_") or name in NOT_HEROES or "HeroID" not in d:
                continue
            start = int(d.get("AbilityTalentStart") or base.get("AbilityTalentStart") or 10)
            slots = {int(k[7:]): v for k, v in d.items() if re.fullmatch(r"Ability\d+", k) and v}
            hero = {
                "id": int(d["HeroID"]),
                "melee": "MELEE" in d.get("AttackCapabilities", ""),
                "primary": d.get("AttributePrimary", "DOTA_ATTRIBUTE_ALL").removeprefix("DOTA_ATTRIBUTE_").lower(),
                "abilities": [v for k, v in sorted(slots.items()) if k < start and v != "generic_hidden"],
                "talents": [v for k, v in sorted(slots.items()) if start <= k < start + 8],
                "roles": [r for r, on in roles.get(name, {}).items() if on == "1"],
            }
            if name in builds:
                hero["skills"] = [v for _, v in sorted(builds[name].items(), key=lambda kv: int(kv[0]))]
            if name in loadouts:
                hero["core"] = list(loadouts[name])
            out[name] = hero
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dota", default=os.environ.get("DOTA_DIR", DEFAULT_DOTA))
    args = ap.parse_args()
    dota = Path(args.dota)

    info = dict(
        line.split("=", 1) for line in (dota / "game/dota/steam.inf").read_text().splitlines() if "=" in line
    )
    scripts = read_scripts(dota)
    data = {
        "game": {"version": info.get("ClientVersion"), "date": info.get("VersionDate")},
        "items": items(_block(scripts["items.txt"])),
        "heroes": heroes(scripts),
        "abilities": abilities(scripts),
    }
    OUT.parent.mkdir(exist_ok=True)
    # One item or hero per line, so a patch shows up as a readable diff.
    sections = [f'"game": {json.dumps(data["game"])}']
    for key in ("items", "heroes", "abilities"):
        rows = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in sorted(data[key].items()))
        sections.append(f'"{key}": {{\n{rows}\n}}')
    OUT.write_text("{\n" + ",\n".join(sections) + "\n}\n", encoding="utf8", newline="\n")
    print(f"game {data['game']}: {len(data['items'])} items, {len(data['heroes'])} heroes, {len(data['abilities'])} active abilities "
          f"({sum('core' in h for h in data['heroes'].values())} with a build) -> {OUT}")


if __name__ == "__main__":
    main()
