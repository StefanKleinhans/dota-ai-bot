// What a bot can see, sent to the brain with every tick.
// The world-state socket isn't available on the normal client (Phase 0 finding),
// so observations come from the bot API. Field names are short to keep ticks small.
import type { JsonValue } from "./json";
import { unitId } from "./units";

/** Engine maximum for GetNearby* queries. */
export const OBSERVE_RADIUS = 1600;

function unitObs(u: Unit, isHero: boolean): JsonValue {
  const loc = u.GetLocation();
  return {
    id: unitId(u),
    n: u.GetUnitName(),
    pid: isHero ? u.GetPlayerID() : undefined,
    x: Math.floor(loc.x),
    y: Math.floor(loc.y),
    hp: u.GetHealth(),
    hpm: u.GetMaxHealth(),
  };
}

function list(units: Unit[] | undefined, isHero: boolean, excludePid?: number): JsonValue[] {
  const out: JsonValue[] = [];
  if (units === undefined) return out;
  for (const u of units) {
    if (excludePid !== undefined && u.GetPlayerID() === excludePid) continue;
    // A unit that just left vision can still be listed, with health -1 at (0, 0).
    if (u.GetHealth() < 0) continue;
    out.push(unitObs(u, isHero));
  }
  return out;
}

/** For API calls not yet confirmed in game: a failure drops one field, not the whole tick. */
function optional(read: () => number): number | undefined {
  try {
    return read();
  } catch {
    return undefined;
  }
}

export function observe(bot: Unit): JsonValue {
  const pid = bot.GetPlayerID();
  return {
    self: {
      lvl: bot.GetLevel(),
      gold: bot.GetGold(),
      range: bot.GetAttackRange(),
      dmg: bot.GetAttackDamage(),
      ms: bot.GetCurrentMovementSpeed(),
      ap: optional(() => bot.GetAttackPoint()),
      ps: optional(() => bot.GetAttackProjectileSpeed()),
      spa: optional(() => bot.GetSecondsPerAttack()),
      lh: optional(() => bot.GetLastHits()),
    },
    eh: list(bot.GetNearbyHeroes(OBSERVE_RADIUS, true, BOT_MODE_NONE), true),
    ah: list(bot.GetNearbyHeroes(OBSERVE_RADIUS, false, BOT_MODE_NONE), true, pid),
    ec: list(bot.GetNearbyLaneCreeps(OBSERVE_RADIUS, true), false),
    ac: list(bot.GetNearbyLaneCreeps(OBSERVE_RADIUS, false), false),
    et: list(bot.GetNearbyTowers(OBSERVE_RADIUS, true), false),
    at: list(bot.GetNearbyTowers(OBSERVE_RADIUS, false), false),
  };
}
