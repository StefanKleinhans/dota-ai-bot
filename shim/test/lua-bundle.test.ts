// Runs the *compiled* shim (dist/shim_core.lua plus the lua/ entry stubs) in fengari,
// a Lua VM written in JS, against a fake Dota bot API. This catches TypeScriptToLua
// translation problems that the TS-level tests can't see.
//
// Caveat: fengari is Lua 5.3, while Dota's bot VM is LuaJIT (5.1). The shim avoids
// version-specific features, but final confirmation still needs the in-game test.
import { existsSync, readFileSync } from "node:fs";
import fengari from "fengari";
import { beforeEach, describe, expect, it } from "vitest";

const { lua, lauxlib, lualib, to_luastring } = fengari;

const root = new URL("../", import.meta.url);
const bundlePath = new URL("dist/shim_core.lua", root);
const read = (rel: string) => readFileSync(new URL(rel, root), "utf8");

// Fake Dota bot API. Tests steer it through __now, __bot and __respond.
const MOCK_API = `
unpack = unpack or table.unpack
TEAM_RADIANT, TEAM_DIRE = 2, 3
__now = 0
__log, __orders, __requests, __picks = {}, {}, {}, {}
function RealTime() return __now end
function DotaTime() return __now - 90 end
function GetTeam() return 2 end
function GetScriptDirectory() return "bots" end
function Vector(x, y, z) return { x = x, y = y, z = z } end
function print(...)
  local parts = {}
  for i = 1, select("#", ...) do parts[#parts + 1] = tostring(select(i, ...)) end
  __log[#__log + 1] = table.concat(parts, " ")
end

local bot = { loc = { x = -7000, y = -6500, z = 128 }, hp = 600, maxhp = 600, alive = true }
function bot:GetLocation() return Vector(self.loc.x, self.loc.y, self.loc.z) end
function bot:GetHealth() return self.hp end
function bot:GetMaxHealth() return self.maxhp end
function bot:GetMana() return 300 end
function bot:GetMaxMana() return 300 end
function bot:IsAlive() return self.alive end
function bot:GetUnitName() return "npc_dota_hero_sniper" end
function bot:GetPlayerID() return 0 end
function bot:GetTeam() return 2 end
function bot:GetLevel() return 3 end
function bot:GetGold() return 812 end
function bot:GetAttackRange() return 550 end
function bot:GetAttackDamage() return 61 end
function bot:GetCurrentMovementSpeed() return 290 end
BOT_MODE_NONE = 0

local function mkunit(name, pid, x, y, hp, hpm)
  local u = {}
  function u:GetUnitName() return name end
  function u:GetPlayerID() return pid end
  function u:GetLocation() return Vector(x, y, 0) end
  function u:GetHealth() return hp end
  function u:GetMaxHealth() return hpm end
  return u
end
-- allies include the bot itself (pid 0), as the engine does
function bot:GetNearbyHeroes(r, enemies, mode)
  if enemies then return { mkunit("npc_dota_hero_viper", 5, -5000.7, -4800.2, 500, 620) } end
  return { mkunit("npc_dota_hero_sniper", 0, -7000, -6500, 600, 600), mkunit("npc_dota_hero_lion", 1, -6900, -6400, 480, 560) }
end
function bot:GetNearbyLaneCreeps(r, enemies)
  if enemies then return nil end -- engine may return nil
  return { mkunit("npc_dota_creep_goodguys_melee", -1, -6000, -5000, 550, 550) }
end
function bot:GetNearbyTowers(r, enemies) return {} end
function bot:Action_MoveToLocation(v) __orders[#__orders + 1] = string.format("move %.1f %.1f", v.x, v.y) end
function bot:Action_ClearActions(stop) __orders[#__orders + 1] = "clear" end
__bot = bot
function GetBot() return bot end
function GetAncient(team)
  return { GetLocation = function(self) return Vector(-6000, -5800, 0) end }
end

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

const json = (L: LuaState, expr: string) => {
  // Small Lua -> JSON helper for arrays of strings.
  const s = run(L, `local t = ${expr}; local o = {} for i, v in ipairs(t) do o[i] = string.format("%q", v) end return "[" .. table.concat(o, ",") .. "]"`);
  return JSON.parse((s ?? "[]").replace(/\\\n/g, "\\n")) as string[];
};

describe("compiled shim in a Lua VM", () => {
  let L: LuaState;

  const think = () => run(L, "BOT.Think()");
  const at = (t: number) => run(L, `__now = ${t}`);
  const log = () => json(L, "__log");
  const orders = () => json(L, "__orders");
  const requestCount = () => Number(run(L, "return tostring(#__requests)"));
  const requestBody = (i: number) => run(L, `return __requests[${i}].body`)!;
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
    expect(json(L, "__picks")).toEqual([
      "0=npc_dota_hero_sniper",
      "2=npc_dota_hero_skeleton_king",
      "3=npc_dota_hero_sven",
      "4=npc_dota_hero_lich",
    ]);
  });

  it("sends a well-formed tick to :8765/tick", () => {
    at(1);
    think();
    expect(requestCount()).toBe(1);
    expect(run(L, "return __requests[1].url")).toBe(":8765/tick");
    expect(run(L, "return __requests[1].ct")).toBe("application/json");
    const tick = JSON.parse(requestBody(1));
    expect(tick).toMatchObject({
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

  it("includes observations and timing in the tick", () => {
    at(1);
    think();
    const tick = JSON.parse(requestBody(1));
    expect(tick.obs.self).toEqual({ lvl: 3, gold: 812, range: 550, dmg: 61, ms: 290 });
    expect(tick.obs.eh).toEqual([{ n: "npc_dota_hero_viper", pid: 5, x: -5001, y: -4801, hp: 500, hpm: 620 }]);
    // the bot itself is filtered out of the ally list
    expect(tick.obs.ah).toEqual([{ n: "npc_dota_hero_lion", pid: 1, x: -6900, y: -6400, hp: 480, hpm: 560 }]);
    expect(tick.obs.ac).toEqual([{ n: "npc_dota_creep_goodguys_melee", x: -6000, y: -5000, hp: 550, hpm: 550 }]);
    expect(tick.obs.ec).toEqual([]); // nil from the engine becomes an empty list
    expect(tick.obs.et).toEqual([]);
    expect(typeof tick.think_ms_max).toBe("number");
    expect(typeof tick.send_ms).toBe("number");
  });

  it("sends once per slot and keeps one request in flight", () => {
    at(1.0); // slot 6 for pid 0 (interval 0.15)
    think();
    respond(1, 200, "b:0 noop");
    at(1.04);
    think(); // same slot: no send
    expect(requestCount()).toBe(1);
    at(1.06);
    think(); // slot 7
    expect(requestCount()).toBe(2);
    at(1.2);
    think(); // slot 8, but request 2 is still in flight
    expect(requestCount()).toBe(2);
    respond(2, 200, "b:0 noop");
    at(1.21);
    think();
    expect(requestCount()).toBe(3);
  });

  it("executes a move once per token, on the next think", () => {
    at(1);
    think();
    respond(1, 200, "b:1 move -6000.0 -5500.0");
    expect(orders()).toEqual([]); // not inside the HTTP callback
    think();
    expect(orders()).toEqual(["move -6000.0 -5500.0"]);

    at(1.2);
    think();
    respond(2, 200, "b:1 move -6000.0 -5500.0"); // same token again
    think();
    expect(orders()).toEqual(["move -6000.0 -5500.0"]);
    expect(JSON.parse(requestBody(2)).executed).toBe("b:1");

    at(1.4);
    think();
    respond(3, 200, "b:2 stop");
    think();
    expect(orders()).toEqual(["move -6000.0 -5500.0", "clear"]);
  });

  it("does not mark a command executed while dead", () => {
    run(L, "__bot.alive = false");
    at(1);
    think();
    respond(1, 200, "b:1 move 10 20");
    think();
    expect(orders()).toEqual([]);
    run(L, "__bot.alive = true");
    at(1.2);
    think();
    respond(2, 200, "b:1 move 10 20");
    think();
    expect(orders()).toEqual(["move 10.0 20.0"]);
  });

  it("ignores bad replies", () => {
    at(1);
    think();
    respond(1, 500, "oops");
    at(1.2);
    think();
    respond(2, 200, "garbage");
    think();
    expect(orders()).toEqual([]);
  });

  it("falls back when the brain is silent, retreats when hurt, and recovers", () => {
    run(L, "__bot.hp = 100");
    at(1);
    think(); // request 1 never answered
    at(2.6);
    think();
    expect(log()).toContain("[shim] pid=0 brain unreachable, using fallback");
    expect(orders()).toEqual(["move -6000.0 -5800.0"]);
    at(3);
    think();
    expect(orders()).toHaveLength(1); // re-order throttled

    // a late reply to the timed-out request is ignored
    respond(1, 200, "b:9 move 1 1");
    // the current request succeeds
    const last = requestCount();
    respond(last, 200, "b:1 move 50 60");
    think();
    expect(log()).toContain("[shim] pid=0 brain reachable again, leaving fallback");
    expect(orders()).toEqual(["move -6000.0 -5800.0", "move 50.0 60.0"]);
  });

  it("logs once when CreateHTTPRequest is missing", () => {
    run(L, "CreateHTTPRequest = nil");
    at(1);
    think();
    at(2);
    think();
    const msgs = log().filter((l) => l.includes("CreateHTTPRequest is not available"));
    expect(msgs).toHaveLength(1);
  });
});
