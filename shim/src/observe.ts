// What a bot can see, sent to the brain with every tick.
// The world-state socket isn't available on the normal client (Phase 0 finding),
// so observations come from the bot API. Field names are short to keep ticks small.
import { isCosmetic } from "./economy";
import type { JsonValue } from "./json";
import { unitId } from "./units";

/** Engine maximum for GetNearby* queries. */
export const OBSERVE_RADIUS = 1600;
/** What counts as being hit "recently". */
const RECENT_S = 1.0;
/** Talents start after these. */
const LAST_ABILITY_SLOT = 8;
const LAST_MAIN_SLOT = 5;
const TP_SLOT = 15;

type Kind = "hero" | "creep" | "tower";

// Lane partners see the same units, so each unit is read once per send slot and shared.
let cacheSlot = -1;
let cache: Record<number, JsonValue> = {};

/** For API calls not yet confirmed in game: a failure drops one field, not the whole tick. */
function optional<T>(read: () => T): T | undefined {
  try {
    return read();
  } catch {
    return undefined;
  }
}

function round2(n: number): number {
  return Math.floor(n * 100 + 0.5) / 100;
}

/** Attack projectiles on their way to `u`: how far away each is and who fired it. */
function incoming(u: Unit): JsonValue[] | undefined {
  const projectiles = u.GetIncomingTrackingProjectiles();
  if (projectiles === undefined) return undefined;
  const loc = u.GetLocation();
  const out: JsonValue[] = [];
  for (const p of projectiles) {
    if (!p.is_attack || p.caster === undefined) continue;
    const dx = p.location.x - loc.x;
    const dy = p.location.y - loc.y;
    out.push({ d: Math.floor(Math.sqrt(dx * dx + dy * dy)), by: unitId(p.caster) });
  }
  return out.length > 0 ? out : undefined;
}

/** One letter per status that matters for casting; undefined for none. */
function status(u: Unit): string | undefined {
  let s = "";
  if (u.IsStunned() || u.IsHexed()) s += "s";
  if (u.IsRooted()) s += "r";
  if (u.IsSilenced()) s += "x";
  if (u.IsMagicImmune()) s += "m";
  if (u.IsInvulnerable()) s += "i";
  if (u.IsChanneling()) s += "c";
  return s === "" ? undefined : s;
}

/** Abilities and main-slot items that could be used right now. */
function ready(bot: Unit): JsonValue[] {
  const out: JsonValue[] = [];
  const add = (a: Ability | undefined) => {
    if (a === undefined || isCosmetic(a.GetName()) || a.IsPassive() || a.IsHidden() || !a.IsFullyCastable()) return;
    out.push({ n: a.GetName(), l: a.GetLevel() });
  };
  for (let i = 0; i <= LAST_ABILITY_SLOT; i++) add(bot.GetAbilityInSlot(i));
  for (let i = 0; i <= LAST_MAIN_SLOT; i++) add(bot.GetItemInSlot(i));
  add(bot.GetItemInSlot(TP_SLOT));
  return out;
}

function unitObs(u: Unit, kind: Kind): JsonValue {
  const id = unitId(u);
  const cached = cache[id];
  if (cached !== undefined) return cached;
  const loc = u.GetLocation();
  const obs: JsonValue = {
    id,
    n: u.GetUnitName(),
    pid: kind === "hero" ? u.GetPlayerID() : undefined,
    x: Math.floor(loc.x),
    y: Math.floor(loc.y),
    hp: u.GetHealth(),
    hpm: u.GetMaxHealth(),
    // Who it attacks, how hard, and where it is in its attack cycle.
    tgt: optional(() => {
      const target = u.GetAttackTarget();
      return target === undefined ? undefined : unitId(target);
    }),
    dmg: optional(() => u.GetAttackDamage()),
    ap: optional(() => round2(u.GetAttackPoint())),
    spa: optional(() => round2(u.GetSecondsPerAttack())),
    ps: optional(() => u.GetAttackProjectileSpeed()),
    la: optional(() => round2(GameTime() - u.GetLastAttackTime())),
    st: kind === "hero" ? optional(() => status(u)) : undefined,
    range: kind === "hero" ? optional(() => u.GetAttackRange()) : undefined,
    inc: kind === "creep" ? optional(() => incoming(u)) : undefined,
  };
  cache[id] = obs;
  return obs;
}

function list(units: Unit[] | undefined, kind: Kind, excludePid?: number): JsonValue[] {
  const out: JsonValue[] = [];
  if (units === undefined) return out;
  for (const u of units) {
    if (excludePid !== undefined && u.GetPlayerID() === excludePid) continue;
    // A unit that just left vision can still be listed, with health -1 at (0, 0).
    if (u.GetHealth() < 0) continue;
    out.push(unitObs(u, kind));
  }
  return out;
}

export function observe(bot: Unit, slot: number): JsonValue {
  if (slot !== cacheSlot) {
    cacheSlot = slot;
    cache = {};
  }
  const pid = bot.GetPlayerID();
  return {
    self: {
      id: unitId(bot),
      lvl: bot.GetLevel(),
      gold: bot.GetGold(),
      range: bot.GetAttackRange(),
      dmg: bot.GetAttackDamage(),
      ms: bot.GetCurrentMovementSpeed(),
      ap: optional(() => bot.GetAttackPoint()),
      ps: optional(() => bot.GetAttackProjectileSpeed()),
      spa: optional(() => bot.GetSecondsPerAttack()),
      lh: optional(() => bot.GetLastHits()),
      byHero: optional(() => bot.WasRecentlyDamagedByAnyHero(RECENT_S)),
      byCreep: optional(() => bot.WasRecentlyDamagedByCreep(RECENT_S)),
      byTower: optional(() => bot.WasRecentlyDamagedByTower(RECENT_S)),
      st: optional(() => status(bot)),
      casting: optional(() => bot.IsUsingAbility() || bot.IsChanneling()),
      ready: optional(() => ready(bot)),
    },
    eh: list(bot.GetNearbyHeroes(OBSERVE_RADIUS, true, BOT_MODE_NONE), "hero"),
    ah: list(bot.GetNearbyHeroes(OBSERVE_RADIUS, false, BOT_MODE_NONE), "hero", pid),
    ec: list(bot.GetNearbyLaneCreeps(OBSERVE_RADIUS, true), "creep"),
    ac: list(bot.GetNearbyLaneCreeps(OBSERVE_RADIUS, false), "creep"),
    et: list(bot.GetNearbyTowers(OBSERVE_RADIUS, true), "tower"),
    at: list(bot.GetNearbyTowers(OBSERVE_RADIUS, false), "tower"),
  };
}
