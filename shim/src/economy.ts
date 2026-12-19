// Abilities, inventory and courier: what the brain needs for buying items and spending
// skill points, plus the actions it asks for. These are all "immediate" actions, which
// don't interrupt what the hero is doing and also work while dead.
import type { JsonValue } from "./json";
import type { InstantCommand } from "./protocol";

/** Abilities and talents sit in the first slots; a few spares for heroes with extra ones. */
const ABILITY_SLOTS = 30;
/** 0-5 main, 6-8 backpack, 9-14 stash, 15 teleport scroll, 16 neutral item. */
const ITEM_SLOTS = 17;
const COURIER_ITEM_SLOTS = 9;
const SHARD = "modifier_item_aghanims_shard";
/** Bought, but no upgrade chosen yet. */
const SHARD_WAITING = "modifier_item_aghanims_shard_wait_for_upgrade_selected";

const couriers: Record<number, Unit | undefined> = {};

/** Each player has their own courier. */
function courierOf(pid: number): Unit | undefined {
  const known = couriers[pid];
  if (known !== undefined) return known;
  for (let i = 0; i < GetNumCouriers(); i++) {
    const c = GetCourier(i);
    if (c !== undefined && c.GetPlayerID() === pid) {
      couriers[pid] = c;
      return c;
    }
  }
  return undefined;
}

function section<T>(read: () => T): T | undefined {
  try {
    return read();
  } catch {
    return undefined;
  }
}

/** Event and Dota Plus extras are listed as abilities too. */
export function isCosmetic(name: string): boolean {
  return name.startsWith("plus_") || name.startsWith("seasonal_");
}

function abilities(bot: Unit): JsonValue[] {
  const out: JsonValue[] = [];
  for (let i = 0; i < ABILITY_SLOTS; i++) {
    const a = bot.GetAbilityInSlot(i);
    if (a === undefined) continue;
    const name = a.GetName();
    const level = a.GetLevel();
    const up = a.CanAbilityBeUpgraded();
    if (name === "generic_hidden" || isCosmetic(name) || (level === 0 && !up)) continue;
    out.push({ n: name, l: level, up, req: up ? section(() => a.GetHeroLevelRequiredToUpgrade()) : undefined });
  }
  return out;
}

function items(u: Unit, slots: number): JsonValue[] {
  const out: JsonValue[] = [];
  for (let i = 0; i < slots; i++) {
    const item = u.GetItemInSlot(i);
    if (item !== undefined) out.push({ s: i, n: item.GetName() });
  }
  return out;
}

function courier(pid: number): JsonValue | undefined {
  const c = courierOf(pid);
  if (c === undefined) return undefined;
  return {
    st: courierState(GetCourierState(c)),
    secret: Math.floor(c.DistanceFromSecretShop()),
    it: items(c, COURIER_ITEM_SLOTS),
  };
}

function courierState(s: number): string {
  if (s === COURIER_STATE_IDLE) return "idle";
  if (s === COURIER_STATE_AT_BASE) return "base";
  if (s === COURIER_STATE_MOVING) return "moving";
  if (s === COURIER_STATE_DELIVERING_ITEMS) return "delivering";
  if (s === COURIER_STATE_RETURNING_TO_BASE) return "returning";
  if (s === COURIER_STATE_DEAD) return "dead";
  return `unknown ${s}`; // seen live while travelling to the secret shop
}

/** Sent every few ticks. A part that can't be read is left out. */
export function economyObs(bot: Unit): JsonValue {
  return {
    pts: section(() => bot.GetAbilityPoints()),
    ab: section(() => abilities(bot)),
    it: section(() => items(bot, ITEM_SLOTS)),
    shard: section(() => bot.HasModifier(SHARD) || bot.HasModifier(SHARD_WAITING)),
    // Whether the game picks a shard upgrade for bots isn't known yet: report it separately.
    shard_wait: section(() => bot.HasModifier(SHARD_WAITING)),
    home: section(() => Math.floor(bot.DistanceFromFountain())),
    cour: section(() => courier(bot.GetPlayerID())),
  };
}

/** Runs one action and says how it went: "ok", or why not. */
export function runInstant(bot: Unit, cmd: InstantCommand): string {
  try {
    return run(bot, cmd);
  } catch (e) {
    return `error: ${e}`;
  }
}

function bought(result: number): string {
  return result === PURCHASE_ITEM_SUCCESS ? "ok" : `purchase failed: ${result}`;
}

function run(bot: Unit, cmd: InstantCommand): string {
  if (cmd.verb === "level") {
    bot.ActionImmediate_LevelAbility(cmd.name);
    return "ok";
  }
  if (cmd.verb === "buy") return bought(bot.ActionImmediate_PurchaseItem(cmd.name));
  if (cmd.verb === "sell") {
    const item = bot.GetItemInSlot(cmd.slot);
    if (item === undefined) return "empty slot";
    bot.ActionImmediate_SellItem(item);
    return "ok";
  }
  if (cmd.verb === "swap") {
    bot.ActionImmediate_SwapItems(cmd.a, cmd.b);
    return "ok";
  }
  const c = courierOf(bot.GetPlayerID());
  if (c === undefined) return "no courier";
  if (cmd.verb === "cbuy") return bought(c.ActionImmediate_PurchaseItem(cmd.name));
  if (cmd.name === "secret") bot.ActionImmediate_Courier(c, COURIER_ACTION_SECRET_SHOP);
  else if (cmd.name === "transfer") bot.ActionImmediate_Courier(c, COURIER_ACTION_TRANSFER_ITEMS);
  else if (cmd.name === "return") bot.ActionImmediate_Courier(c, COURIER_ACTION_RETURN);
  else bot.ActionImmediate_Courier(c, COURIER_ACTION_TAKE_AND_TRANSFER_ITEMS);
  return "ok";
}
