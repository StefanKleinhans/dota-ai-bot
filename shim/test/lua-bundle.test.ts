// Runs the *compiled* shim (dist/shim_core.lua plus the lua/ entry stubs) in fengari,
// a Lua VM written in JS, against a fake Dota bot API. This catches TypeScriptToLua
// translation problems that the TS-level tests can't see.
//
// Caveat: fengari is Lua 5.3, while Dota's bot VM is Lua 5.1. The shim avoids
// version-specific features, but final confirmation still needs the in-game test.
//
// Like Dota, all bots of a team run in one VM: tests switch bots with use(pid).
import { existsSync, readFileSync } from "node:fs";
import fengari from "fengari";
import { beforeEach, describe, expect, it } from "vitest";

const { lua, lauxlib, lualib, to_luastring } = fengari;

const root = new URL("../", import.meta.url);
const bundlePath = new URL("dist/shim_core.lua", root);
const read = (rel: string) => readFileSync(new URL(rel, root), "utf8");

// Fake Dota bot API. Tests steer it through __now, __team, __current, __bots and __respond.
const MOCK_API = `
unpack = unpack or table.unpack
TEAM_RADIANT, TEAM_DIRE = 2, 3
BOT_MODE_NONE = 0
__now, __team = 0, 2
__log, __orders, __requests, __picks = {}, {}, {}, {}
function RealTime() return __now end
function DotaTime() return __now - 90 end
function GameTime() return __now + 7 end
function GetTeam() return __team end
function GetScriptDirectory() return "bots" end
function Vector(x, y, z) return { x = x, y = y, z = z } end
function print(...)
  local parts = {}
  for i = 1, select("#", ...) do parts[#parts + 1] = tostring(select(i, ...)) end
  __log[#__log + 1] = table.concat(parts, " ")
end

local function mkunit(name, pid, x, y, hp, hpm)
  local u = {}
  function u:GetUnitName() return name end
  function u:GetPlayerID() return pid end
  function u:GetLocation() return Vector(x, y, 0) end
  function u:GetHealth() return hp end
  function u:GetMaxHealth() return hpm end
  return u
end

-- one lasting handle, unlike the heroes below which get a new one per query
__creep = mkunit("npc_dota_creep_goodguys_melee", -1, -6000, -5000, 550, 550)
function __creep:IsAlive() return not __creep_dead end
-- full attack information, which the other fake units don't have
__foe = mkunit("npc_dota_creep_badguys_ranged", -1, -5900, -5000, 120, 300)
function __creep:GetAttackTarget() return __foe end
function __creep:GetAttackDamage() return 21 end
function __creep:GetAttackPoint() return 0.467 end
function __creep:GetSecondsPerAttack() __creep_reads = (__creep_reads or 0) + 1 return 1 end
function __creep:GetAttackProjectileSpeed() return 0 end
function __creep:GetLastAttackTime() return GameTime() - 0.25 end
function __creep:GetIncomingTrackingProjectiles()
  return {
    { location = Vector(-5700, -5400, 0), caster = __foe, is_attack = true },
    { location = Vector(-5700, -5400, 0), caster = __foe, is_attack = false }, -- a spell
    { location = Vector(-5700, -5400, 0), is_attack = true }, -- shooter not visible
  }
end

function __newbot(pid, name)
  local bot = { pid = pid, name = name, loc = { x = -7000, y = -6500, z = 128 }, hp = 600, maxhp = 600, alive = true }
  function bot:GetLocation() return Vector(self.loc.x, self.loc.y, self.loc.z) end
  function bot:GetHealth() return self.hp end
  function bot:GetMaxHealth() return self.maxhp end
  function bot:GetMana() return 300 end
  function bot:GetMaxMana() return 300 end
  function bot:IsAlive() return self.alive end
  function bot:GetUnitName() return self.name end
  function bot:GetPlayerID() return self.pid end
  function bot:GetTeam() return __team end
  function bot:GetLevel() return 3 end
  function bot:GetGold() return 812 end
  function bot:GetAttackRange() return 550 end
  function bot:GetAttackDamage() return 61 end
  function bot:GetCurrentMovementSpeed() return 290 end
  function bot:Action_MoveToLocation(v) __orders[#__orders + 1] = string.format("%d move %.1f %.1f", self.pid, v.x, v.y) end
  function bot:GetAttackPoint() return 0.17 end
  function bot:GetAttackProjectileSpeed() return 3000 end
  function bot:GetSecondsPerAttack() error("not in this API version") end
  function bot:GetLastHits() return 4 end
  function bot:WasRecentlyDamagedByAnyHero(s) return true end
  function bot:WasRecentlyDamagedByCreep(s) return false end
  function bot:Action_AttackUnit(u, once) __orders[#__orders + 1] = self.pid .. " attack " .. u:GetUnitName() .. " " .. tostring(once) end
  function bot:Action_ClearActions(stop) __orders[#__orders + 1] = self.pid .. " clear" end
  -- allies include the bot itself, as the engine does
  function bot:GetNearbyHeroes(r, enemies, mode)
    if enemies then
      local seen = { mkunit("npc_dota_hero_viper", 5, -5000.7, -4800.2, 500, 620) }
      -- what the engine returns for a unit that just entered fog
      if __fogged then table.insert(seen, 1, mkunit("npc_dota_hero_lina", 6, 0, 0, -1, -1)) end
      return seen
    end
    return { mkunit(self.name, self.pid, -7000, -6500, 600, 600), mkunit("npc_dota_hero_lion", 1, -6900, -6400, 480, 560) }
  end
  function bot:GetNearbyLaneCreeps(r, enemies)
    if enemies then return nil end -- the engine may return nil
    return { __creep }
  end
  function bot:GetNearbyTowers(r, enemies) return {} end
  local abil
  local function no() return false end
  bot.IsStunned, bot.IsRooted, bot.IsSilenced, bot.IsMagicImmune, bot.IsInvulnerable, bot.IsUsingAbility = no, no, no, no, no, no
  function bot:IsHexed() return true end
  function bot:IsChanneling() return __channeling == true end
  function bot:GetAbilityByName(n) for _, a in pairs(abil) do if a:GetName() == n then return a end end end
  function bot:Action_UseAbility(a) __orders[#__orders + 1] = self.pid .. " use " .. a:GetName() end
  function bot:Action_UseAbilityOnEntity(a, u) __orders[#__orders + 1] = self.pid .. " use " .. a:GetName() .. " on " .. u:GetUnitName() end
  function bot:Action_UseAbilityOnLocation(a, v) __orders[#__orders + 1] = string.format("%d use %s at %.0f %.0f", self.pid, a:GetName(), v.x, v.y) end
  local function named(n, level, up) return { IsPassive = function() return n == "item_gloves" end, IsHidden = no,
    IsFullyCastable = function() return level > 0 and not (__cooldown and n == "sniper_shrapnel") end, GetName = function() return n end, GetLevel = function() return level end,
    CanAbilityBeUpgraded = function() return up end, GetHeroLevelRequiredToUpgrade = function() return 3 end } end
  abil = { [0] = named("sniper_shrapnel", 1, true), [2] = named("generic_hidden", 0, true), [5] = named("sniper_assassinate", 0, false), [7] = named("plus_high_five", 1, false) }
  local inv = { [0] = named("item_phase_boots", 1), [9] = named("item_gloves", 1) }
  function bot:GetAbilityPoints() return 1 end
  function bot:GetAbilityInSlot(i) return abil[i] end
  function bot:GetItemInSlot(i) return inv[i] end
  function bot:HasModifier(m) return false end
  function bot:DistanceFromFountain() return 812.7 end
  function bot:ActionImmediate_LevelAbility(n) __orders[#__orders + 1] = self.pid .. " level " .. n end
  function bot:ActionImmediate_PurchaseItem(n) __orders[#__orders + 1] = self.pid .. " buy " .. n return n == "item_relic" and 33 or -1 end
  function bot:ActionImmediate_SellItem(i) __orders[#__orders + 1] = self.pid .. " sell " .. i:GetName() end
  function bot:ActionImmediate_SwapItems(a, b) __orders[#__orders + 1] = self.pid .. " swap " .. a .. " " .. b end
  function bot:ActionImmediate_Courier(c, a) __orders[#__orders + 1] = self.pid .. " courier " .. c.name .. " " .. a end
  __bots[pid] = bot
  return bot
end
__bots = {}
__newbot(0, "npc_dota_hero_sniper")
__current = 0
function GetBot() return __bots[__current] end
function GetAncient(team)
  return { GetLocation = function(self) return Vector(-6000, -5800, 0) end }
end

PURCHASE_ITEM_SUCCESS = -1
COURIER_STATE_IDLE, COURIER_STATE_AT_BASE, COURIER_STATE_MOVING = 0, 1, 2
COURIER_STATE_DELIVERING_ITEMS, COURIER_STATE_RETURNING_TO_BASE, COURIER_STATE_DEAD = 3, 4, 5
COURIER_ACTION_RETURN, COURIER_ACTION_SECRET_SHOP = 0, 1
COURIER_ACTION_TRANSFER_ITEMS, COURIER_ACTION_TAKE_AND_TRANSFER_ITEMS = 4, 6
local function mkcourier(name, pid)
  local c = { name = name }
  function c:GetPlayerID() return pid end
  function c:DistanceFromSecretShop() return 4000.5 end
  function c:GetItemInSlot(i) return nil end
  function c:ActionImmediate_PurchaseItem(n) __orders[#__orders + 1] = name .. " buys " .. n return -1 end
  return c
end
local __couriers = { [0] = mkcourier("c1", 1), [1] = mkcourier("c0", 0) }
function GetNumCouriers() return 2 end
function GetCourier(i) return __couriers[i] end
function GetCourierState(c) return COURIER_STATE_AT_BASE end

function CreateHTTPRequest(url)
  local r = { url = url }
  function r:SetHTTPRequestRawPostBody(ct, body) self.ct, self.body = ct, body end
  function r:Send(cb) self.cb = cb; __requests[#__requests + 1] = self end
  return r
end
function __respond(i, status, body) __requests[i].cb({ StatusCode = status, Body = body }) end

-- hero selection: slots 0..4, slot 1 is a human
function GetTeamPlayers(team) return { 0, 1, 2, 3, 4 } end
function IsPlayerBot(pid) return pid ~= 1 end
function GetSelectedHeroName(pid) return "" end
function SelectHero(pid, name) __picks[#__picks + 1] = pid .. "=" .. name end
`;

type LuaState = unknown;

function run(L: LuaState, src: string): string | undefined {
  const status = lauxlib.luaL_loadstring(L, to_luastring(src));
  if (status !== lua.LUA_OK) throw new Error(lua.lua_tojsstring(L, -1));
  if (lua.lua_pcall(L, 0, 1, 0) !== lua.LUA_OK) throw new Error(lua.lua_tojsstring(L, -1));
  const out = lua.lua_isnil(L, -1) ? undefined : lua.lua_tojsstring(L, -1);
  lua.lua_pop(L, 1);
  return out;
}

/** Load one entry stub with the bundle preloaded as bots/shim_core. Each stub gets its own env, as in Dota. */
function loadEntry(L: LuaState, stubFile: string, envName: string): void {
  run(L, `${envName} = setmetatable({}, { __index = _G })`);
  run(
    L,
    `local chunk = assert(load(${JSON.stringify(read(stubFile))}, "${stubFile}", "t", ${envName})); chunk()`,
  );
}

function luaStrings(L: LuaState, expr: string): string[] {
  const s = run(
    L,
    `local t = ${expr}; local o = {} for i, v in ipairs(t) do o[i] = string.format("%q", v) end return "[" .. table.concat(o, ",") .. "]"`,
  );
  return JSON.parse((s ?? "[]").replace(/\\\n/g, "\\n")) as string[];
}

describe("compiled shim in a Lua VM", () => {
  let L: LuaState;

  const use = (pid: number) => run(L, `__current = ${pid}`);
  const think = (pid = 0) => {
    use(pid);
    run(L, "BOT.Think()");
  };
  const at = (t: number) => run(L, `__now = ${t}`);
  const log = () => luaStrings(L, "__log");
  const orders = () => luaStrings(L, "__orders");
  const requestCount = () => Number(run(L, "return tostring(#__requests)"));
  const batch = (i: number) => JSON.parse(run(L, `return __requests[${i}].body`)!);
  const respond = (i: number, status: number, body: string) =>
    run(L, `__respond(${i}, ${status}, ${JSON.stringify(body)})`);

  beforeEach(() => {
    if (!existsSync(bundlePath)) throw new Error("dist/shim_core.lua missing: run `npm run build` first");
    L = lauxlib.luaL_newstate();
    lualib.luaL_openlibs(L);
    run(L, MOCK_API);
    run(L, `package.preload["bots/shim_core"] = function(...) ${read("dist/shim_core.lua")} end`);
    loadEntry(L, "lua/bot_generic.lua", "BOT");
    loadEntry(L, "lua/hero_selection.lua", "PICK");
  });

  it("picks heroes for bot slots only", () => {
    run(L, "PICK.Think()");
    run(L, "PICK.Think()"); // second call must not re-pick
    expect(luaStrings(L, "__picks")).toEqual([
      "0=npc_dota_hero_sniper",
      "2=npc_dota_hero_skeleton_king",
      "3=npc_dota_hero_sven",
      "4=npc_dota_hero_lich",
    ]);
  });

  it("sends a well-formed team batch to :8765/team_tick", () => {
    at(1);
    think();
    expect(requestCount()).toBe(1);
    expect(run(L, "return __requests[1].url")).toBe(":8765/team_tick");
    expect(run(L, "return __requests[1].ct")).toBe("application/json");
    const b = batch(1);
    expect(b.team).toBe(2);
    expect(b.bots).toHaveLength(1);
    expect(b.bots[0]).toMatchObject({
      pid: 0,
      team: 2,
      hero: "npc_dota_hero_sniper",
      x: -7000,
      y: -6500,
      alive: true,
      hp: 600,
      executed: "",
      fallback: false,
    });
  });

  it("includes observations and timing in each snapshot", () => {
    at(1);
    think();
    const tick = batch(1).bots[0];
    expect(tick.obs.self).toEqual({
      id: expect.any(Number), lvl: 3, gold: 812, range: 550, dmg: 61, ms: 290, ap: 0.17, ps: 3000, lh: 4, byHero: true, byCreep: false,
      st: "s", casting: false, ready: [{ n: "sniper_shrapnel", l: 1 }, { n: "item_phase_boots", l: 1 }],
    }); // calls that fail (spa, byTower) are left out
    expect(tick.obs.eh).toEqual([{ id: expect.any(Number), n: "npc_dota_hero_viper", pid: 5, x: -5001, y: -4801, hp: 500, hpm: 620 }]);
    // the bot itself is filtered out of the ally list
    expect(tick.obs.ah).toEqual([{ id: expect.any(Number), n: "npc_dota_hero_lion", pid: 1, x: -6900, y: -6400, hp: 480, hpm: 560 }]);
    expect(tick.obs.ac).toMatchObject([{ id: expect.any(Number), n: "npc_dota_creep_goodguys_melee", x: -6000, y: -5000, hp: 550, hpm: 550 }]);
    expect(tick.obs.ec).toEqual([]); // nil from the engine becomes an empty list
    expect(tick.obs.et).toEqual([]);
    expect(typeof tick.think_ms_max).toBe("number");
    expect(typeof tick.snap_ms).toBe("number");
  });

  it("reports who a creep attacks and what is about to hit it", () => {
    at(1);
    think();
    const c = batch(1).bots[0].obs.ac[0];
    expect(c).toMatchObject({ dmg: 21, ap: 0.47, spa: 1, la: 0.25 });
    expect(c.tgt).not.toBe(c.id);
    expect(c.inc).toEqual([{ d: 500, by: c.tgt }]); // spells and unknown shooters are left out
  });

  it("reads a unit once per slot, however many teammates see it", () => {
    run(L, `__newbot(2, "npc_dota_hero_skeleton_king")`);
    at(1.0);
    think(0);
    think(2);
    expect(run(L, "return tostring(__creep_reads)")).toBe("1");
    respond(1, 200, "0 b:0 noop");
    at(1.06);
    think(0);
    think(2);
    expect(run(L, "return tostring(__creep_reads)")).toBe("2");
    const [a, b] = batch(2).bots;
    expect(a.obs.ac).toEqual(b.obs.ac);
  });

  it("reports abilities, items and courier with every fourth tick", () => {
    const seen: unknown[] = [];
    for (let i = 0; i < 8; i++) {
      at(1.01 + i * 0.15);
      think();
      const eco = batch(i + 1).bots[0].eco;
      if (eco !== undefined) seen.push(eco);
      respond(i + 1, 200, "0 b:0 noop");
    }
    expect(seen).toHaveLength(2);
    expect(seen[0]).toEqual({
      pts: 1,
      ab: [{ n: "sniper_shrapnel", l: 1, up: true, req: 3 }],
      it: [{ s: 0, n: "item_phase_boots" }, { s: 9, n: "item_gloves" }],
      shard: false,
      shard_wait: false,
      home: 812,
      cour: { st: "base", secret: 4000, it: [] }, // its own courier, not the first one
    });
  });

  it("runs immediate actions next to the main command, once per token", () => {
    at(1.0);
    think();
    respond(1, 200, "0 b:1 move 10 20\n0 b:i1 do buy item_relic");
    think();
    expect(orders()).toEqual(["0 move 10.0 20.0", "0 buy item_relic"]);
    at(1.06);
    think();
    expect(batch(2).bots[0]).toMatchObject({ inst: "b:i1", inst_res: "purchase failed: 33" });
    respond(2, 200, "0 b:1 move 10 20\n0 b:i1 do buy item_relic"); // already ran
    think();
    expect(orders()).toHaveLength(2);

    const steps = ["level sniper_shrapnel", "courier deliver", "cbuy item_relic", "swap 0 6", "sell 0", "sell 4"];
    steps.forEach((step, i) => {
      at(1.21 + i * 0.15);
      think();
      respond(i + 3, 200, `0 b:1 move 10 20\n0 b:i${i + 2} do ${step}`);
      think();
    });
    expect(orders().slice(2)).toEqual([
      "0 level sniper_shrapnel",
      "0 courier c0 6",
      "c0 buys item_relic",
      "0 swap 0 6",
      "0 sell item_phase_boots",
    ]);
    at(2.2);
    think();
    expect(batch(steps.length + 3).bots[0].inst_res).toBe("empty slot");
  });

  it("switches off Dota's default shopping and skilling", () => {
    loadEntry(L, "lua/item_purchase_generic.lua", "BUY");
    loadEntry(L, "lua/ability_item_usage_generic.lua", "USE");
    run(L, "BUY.ItemPurchaseThink() USE.AbilityLevelUpThink() USE.AbilityUsageThink() USE.ItemUsageThink() USE.CourierUsageThink() USE.BuybackUsageThink()");
    expect(orders()).toEqual([]);
  });

  it("batches the whole team into one request per slot", () => {
    run(L, `__newbot(2, "npc_dota_hero_skeleton_king")`);
    at(1.0);
    think(0); // only bot 0 known so far: sends alone
    think(2); // bot 2 joins; same slot already sent
    expect(requestCount()).toBe(1);
    respond(1, 200, "0 b:0 noop");

    at(1.06); // next slot
    think(0); // bot 2 hasn't refreshed yet: wait
    expect(requestCount()).toBe(1);
    think(2); // now everyone is fresh: send
    expect(requestCount()).toBe(2);
    expect(batch(2).bots.map((b: { pid: number }) => b.pid)).toEqual([0, 2]);
  });

  it("sends without a slow teammate after the batch wait", () => {
    run(L, `__newbot(2, "npc_dota_hero_skeleton_king")`);
    at(1.0);
    think(0);
    think(2);
    respond(1, 200, "0 b:0 noop");
    at(1.06);
    think(0); // waits for bot 2
    at(1.12);
    think(0); // > 50 ms into the slot: send anyway, with bot 2's older snapshot
    expect(requestCount()).toBe(2);
    expect(batch(2).bots).toHaveLength(2);
  });

  it("routes each command to its bot", () => {
    run(L, `__newbot(2, "npc_dota_hero_skeleton_king")`);
    at(1.0);
    think(0);
    think(2);
    respond(1, 200, "0 b:1 move -6000.0 -5500.0\n2 b:2 stop");
    expect(orders()).toEqual([]); // nothing runs inside the HTTP callback
    think(0);
    think(2);
    expect(orders()).toEqual(["0 move -6000.0 -5500.0", "2 clear"]);
  });

  it("executes a command once per token", () => {
    at(1.0);
    think();
    respond(1, 200, "0 b:1 move -6000.0 -5500.0");
    think();
    at(1.06);
    think();
    respond(2, 200, "0 b:1 move -6000.0 -5500.0"); // same token again
    think();
    expect(orders()).toEqual(["0 move -6000.0 -5500.0"]);
    at(1.2);
    think();
    expect(batch(3).bots[0].executed).toBe("b:1");
  });

  it("does not mark a command executed while dead", () => {
    run(L, "__bots[0].alive = false");
    at(1.0);
    think();
    respond(1, 200, "0 b:1 move 10 20");
    think();
    expect(orders()).toEqual([]);
    run(L, "__bots[0].alive = true");
    at(1.06);
    think();
    respond(2, 200, "0 b:1 move 10 20");
    think();
    expect(orders()).toEqual(["0 move 10.0 20.0"]);
  });

  it("repeats the current command after dying and respawning", () => {
    at(1.0);
    think();
    respond(1, 200, "0 b:1 move 10 20");
    think();
    run(L, "__bots[0].alive = false");
    at(1.06);
    think();
    respond(2, 200, "0 b:1 move 10 20");
    think();
    expect(orders()).toEqual(["0 move 10.0 20.0"]); // nothing ordered while dead
    run(L, "__bots[0].alive = true");
    at(1.2);
    think();
    respond(3, 200, "0 b:1 move 10 20"); // same token as before the death
    think();
    expect(orders()).toEqual(["0 move 10.0 20.0", "0 move 10.0 20.0"]);
  });

  it("drops listed enemies that are out of vision", () => {
    run(L, "__fogged = true");
    at(1.0);
    think();
    expect(batch(1).bots[0].obs.eh.map((u: { pid: number }) => u.pid)).toEqual([5]);
  });

  it("attacks a unit by id, and ignores dead, removed and unknown ones", () => {
    at(1.0);
    think();
    const id = batch(1).bots[0].obs.ac[0].id;
    respond(1, 200, `0 b:1 attack ${id}`);
    think();
    const hit = "0 attack npc_dota_creep_goodguys_melee true";
    expect(orders()).toEqual([hit]);

    run(L, "__creep_dead = true");
    at(1.06);
    think();
    respond(2, 200, `0 b:2 attack ${id}`);
    think();
    run(L, 'function __creep:IsAlive() error("null handle") end');
    at(1.2);
    think();
    respond(3, 200, `0 b:3 attack ${id}`);
    think();
    at(1.36);
    think();
    respond(4, 200, "0 b:4 attack 99999");
    think();
    expect(orders()).toEqual([hit]);
    expect(log().filter((l) => l.includes("error"))).toEqual([]);
  });

  it("casts on nothing, a unit or a point, and skips what can't be cast", () => {
    at(1.0);
    think();
    const id = batch(1).bots[0].obs.ac[0].id;
    const steps = [
      "item_phase_boots none",
      `sniper_shrapnel unit ${id}`,
      "sniper_shrapnel point 10 -20",
      "sniper_shrapnel unit 99999", // unknown unit
      "sniper_assassinate none", // not learned
      "item_gloves none", // in the stash
    ];
    steps.forEach((s, i) => {
      respond(i + 1, 200, `0 b:${i + 1} cast ${s}`);
      think();
      at(1.06 + i * 0.15);
      think();
    });
    expect(orders()).toEqual([
      "0 use item_phase_boots",
      "0 use sniper_shrapnel on npc_dota_creep_goodguys_melee",
      "0 use sniper_shrapnel at 10 -20",
    ]);
    run(L, "__cooldown = true");
    respond(steps.length + 1, 200, "0 b:9 cast sniper_shrapnel point 10 -20");
    think();
    expect(orders()).toHaveLength(3);
    expect(log().filter((l) => l.includes("error"))).toEqual([]);
  });

  it("keeps a unit's id stable for a lasting handle, and forgets unseen units", () => {
    const seen: number[] = [];
    for (let i = 0; i < 40; i++) {
      at(1.01 + i * 0.16); // 6.4 s: several rotations
      think();
      seen.push(batch(i + 1).bots[0].obs.ac[0].id);
      respond(i + 1, 200, `0 b:0 noop`);
    }
    expect(new Set(seen).size).toBe(1);
    const firstHero = batch(1).bots[0].obs.eh[0].id; // that handle was only seen once
    expect(batch(40).bots[0].obs.eh[0].id).not.toBe(firstHero);
    at(7.5);
    think();
    respond(41, 200, `0 b:1 attack ${firstHero}`);
    think();
    expect(orders()).toEqual([]);
  });

  it("ignores bad replies", () => {
    at(1.0);
    think();
    respond(1, 500, "oops");
    at(1.06);
    think();
    respond(2, 200, "garbage");
    think();
    expect(orders()).toEqual([]);
  });

  it("falls back when the brain is silent, retreats when hurt, and recovers", () => {
    run(L, "__bots[0].hp = 100");
    at(1.0);
    think(); // request 1 never answered; no brain contact yet: fallback
    expect(log()).toContain("[shim] pid=0 brain unreachable, using fallback");
    expect(orders()).toEqual(["0 move -6000.0 -5800.0"]);
    at(2.6);
    think(); // request 1 timed out; request 2 sent
    expect(requestCount()).toBe(2);
    at(3.0);
    think();
    expect(orders()).toHaveLength(1); // re-order throttled

    respond(1, 200, "0 b:9 move 1 1"); // late reply to the timed-out request: ignored
    respond(2, 200, "0 b:1 move 50 60");
    think();
    expect(log()).toContain("[shim] pid=0 brain reachable again, leaving fallback");
    expect(orders()).toEqual(["0 move -6000.0 -5800.0", "0 move 50.0 60.0"]);
  });

  it("works for Dire with the offset phase", () => {
    run(L, "__team = 3");
    at(1.0);
    think();
    expect(batch(1).team).toBe(3);
  });

  it("logs once when CreateHTTPRequest is missing", () => {
    run(L, "CreateHTTPRequest = nil");
    at(1.0);
    think();
    at(2.0);
    think();
    const msgs = log().filter((l) => l.includes("CreateHTTPRequest is not available"));
    expect(msgs).toHaveLength(1);
  });
});
