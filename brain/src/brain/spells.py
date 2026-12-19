"""What each ability is for, worked out from the game's own data.

Most abilities fall into a few uses (stun, nuke, buff, save, ...) that follow from how
they're aimed, whom they target and what numbers they carry. OVERRIDES holds the ones the
data gets wrong, and the ones better left alone until they get their own logic.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache

from .builds import game_data


class Use(StrEnum):
    DISABLE = "disable"  # stuns and hexes, with or without damage
    NUKE = "nuke"  # damage to an enemy hero
    ORB = "orb"  # an attack with a bonus, like Poison Attack: replaces a normal hit
    BUFF = "buff"  # makes us stronger for a fight
    SAVE = "save"  # protects an ally or ourselves
    HEAL = "heal"  # heals around a spot
    SPIN = "spin"  # damages and protects around ourselves, like Blade Fury
    FIGHT_ULT = "fight_ult"  # wants several enemies, or a long fight
    SKIP = "skip"


OVERRIDES: dict[str, Use] = {
    "lion_voodoo": Use.DISABLE,  # a hex: "duration" in the data doesn't say so
    "lion_impale": Use.DISABLE,
    "lina_light_strike_array": Use.DISABLE,
    "shadow_shaman_voodoo": Use.DISABLE,
    "witch_doctor_paralyzing_cask": Use.DISABLE,
    "lich_sinister_gaze": Use.DISABLE,
    "lich_frost_shield": Use.SAVE,
    "lich_chain_frost": Use.FIGHT_ULT,
    "witch_doctor_death_ward": Use.FIGHT_ULT,
    "witch_doctor_maledict": Use.NUKE,
    "sven_gods_strength": Use.BUFF,
    "sven_warcry": Use.BUFF,
    "skeleton_king_bone_guard": Use.BUFF,
    "dragon_knight_elder_dragon_form": Use.BUFF,
    "lina_flame_cloak": Use.BUFF,
    "sniper_take_aim": Use.BUFF,
    "juggernaut_blade_fury": Use.SPIN,
    "juggernaut_healing_ward": Use.HEAL,
    "juggernaut_omni_slash": Use.NUKE,
    "viper_poison_attack": Use.ORB,
    "viper_nethertoxin": Use.NUKE,
    "viper_viper_strike": Use.NUKE,
    # Need logic of their own:
    "lion_mana_drain": Use.SKIP,
    "lich_death_charge": Use.SKIP,
    "witch_doctor_voodoo_restoration": Use.SKIP,
    "viper_nose_dive": Use.SKIP,
    "skeleton_king_reincarnation": Use.SKIP,
}

# Damage the data doesn't give as one number, per level.
DAMAGE: dict[str, tuple[float, ...]] = {
    "witch_doctor_maledict": (90, 120, 150, 180),
    "viper_nethertoxin": (90, 160, 230, 300),
    "viper_viper_strike": (350, 550, 750),
    "juggernaut_omni_slash": (600, 800, 1000),
    "sniper_shrapnel": (120, 180, 240, 300),
}


@dataclass(frozen=True)
class Spell:
    name: str
    use: Use
    ranges: tuple[float, ...] = ()
    damages: tuple[float, ...] = ()
    damage_type: str = ""
    cast_points: tuple[float, ...] = ()
    manas: tuple[float, ...] = ()
    channel: float = 0.0
    radius: float = 0.0
    speed: float = 0.0  # projectile speed, 0: instant
    unit_target: bool = False
    point_target: bool = False
    ultimate: bool = False

    @staticmethod
    def _at(values: tuple[float, ...], level: int, default: float = 0.0) -> float:
        return values[min(max(level, 1), len(values)) - 1] if values else default

    def range(self, level: int) -> float:
        return self._at(self.ranges, level)

    def damage(self, level: int) -> float:
        """After an average hero's resistance to this damage type."""
        raw = self._at(self.damages, level)
        return raw * {"magical": 0.75, "physical": 0.7}.get(self.damage_type, 1.0)

    def cast_point(self, level: int) -> float:
        return self._at(self.cast_points, level, 0.3)

    def mana(self, level: int) -> float:
        return self._at(self.manas, level)


def _classify(name: str, d: dict) -> Use:
    if name in OVERRIDES:
        return OVERRIDES[name]
    flags, team, kinds = set(d["flags"]), d.get("team", ""), d.get("kind", [])
    aimed = "UNIT_TARGET" in flags or "POINT" in flags
    if flags & {"TOGGLE", "HIDDEN", "VECTOR_TARGETING"} or d.get("channel"):
        return Use.SKIP
    if "ATTACK" in flags and "AUTOCAST" in flags:
        return Use.ORB if d.get("team") == "enemy" else Use.SKIP
    if "UNIT_TARGET" in flags and team in ("enemy", "both") and "hero" not in kinds:
        return Use.SKIP  # creeps, trees and the like
    if aimed and team != "friendly":
        if d.get("stun"):
            return Use.DISABLE
        if d.get("damage"):
            return Use.NUKE
        return Use.SKIP
    if "UNIT_TARGET" in flags and team == "friendly" and "hero" in kinds:
        return Use.SAVE
    return Use.SKIP


@lru_cache(maxsize=1)
def ultimates() -> frozenset[str]:
    """The game data doesn't mark them, but each hero's last ability is the ultimate."""
    return frozenset(h["abilities"][-1] for h in game_data()["heroes"].values() if h["abilities"])


@lru_cache(maxsize=None)
def spell(name: str) -> Spell | None:
    d = game_data()["abilities"].get(name)
    if d is None:
        return None
    flags = set(d["flags"])
    return Spell(
        name=name,
        use=_classify(name, d),
        ranges=tuple(d.get("range", ())),
        damages=DAMAGE.get(name) or tuple(d.get("damage", ())),
        damage_type=d.get("type", ""),
        cast_points=tuple(d.get("cast", ())),
        manas=tuple(d.get("mana", ())),
        channel=max(d.get("channel", (0.0,))),
        radius=max(d.get("radius", (0.0,))),
        speed=max(d.get("speed", (0.0,))),
        unit_target="UNIT_TARGET" in flags,
        point_target="POINT" in flags,
        ultimate=name in ultimates(),
    )
