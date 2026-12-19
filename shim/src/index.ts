// Shim core. The Lua entry stubs in shim/lua/ require this bundle and call its exports.
//
// Per team, per send slot (every 150 ms):
//   1. each bot's Think builds its own snapshot (observations + status) once;
//   2. when every active bot has a fresh snapshot (or MAX_BATCH_WAIT_S has passed),
//      the bot that notices sends ONE batched request for the whole team;
//   3. the reply holds one command per bot; each bot executes its own in its next Think.
import {
  BRAIN_STALE_S,
  BRAIN_TICK_URL,
  DIRE_PICKS,
  ECONOMY_EVERY,
  MAX_BATCH_WAIT_S,
  MEMBER_ACTIVE_S,
  RADIANT_PICKS,
  REQUEST_TIMEOUT_S,
  SEND_INTERVAL_S,
  STATUS_LOG_INTERVAL_S,
} from "./config";
import { economyObs, runInstant } from "./economy";
import { fallbackThink } from "./fallback";
import { encodeJson, type JsonValue } from "./json";
import { observe } from "./observe";
import { type Command, parseTeamReply } from "./protocol";
import { sendSlot, teamPhase } from "./schedule";
import { type BotState, getState, registerMember, team } from "./state";
import { rotateUnits, unitById } from "./units";

let httpMissingLogged = false;
let lastErrorLogAt = -1000;

function round2(n: number): number {
  return Math.floor(n * 100 + 0.5) / 100;
}

/** Called from bot_generic.lua Think() for every bot, every frame. */
export function think(this: void): void {
  try {
    thinkInner();
  } catch (e) {
    const now = RealTime();
    if (now - lastErrorLogAt > 5) {
      lastErrorLogAt = now;
      print(`[shim] error in think: ${e}`);
    }
  }
}

function thinkInner(): void {
  const bot = GetBot();
  const pid = bot.GetPlayerID();
  const st = getState(pid);
  const now = RealTime();
  thinkBody(bot, pid, st, now);
  const ms = (RealTime() - now) * 1000;
  st.thinkCount += 1;
  st.thinkMsSum += ms;
  if (ms > st.thinkMsMax) st.thinkMsMax = ms;
}

function thinkBody(bot: Unit, pid: number, st: BotState, now: number): void {
  registerMember(pid);
  st.lastSeenAt = now;
  // Death cancels the current order in game, so forget it: the brain repeats its
  // command every tick and the bot picks it up again after respawning.
  if (!bot.IsAlive()) st.executedToken = "";

  if (team.inFlight && now - team.sentAt > REQUEST_TIMEOUT_S) {
    team.inFlight = false; // a late reply is dropped through the reqId check
    team.errCount += 1;
  }

  rotateUnits(now);
  const slot = sendSlot(now, teamPhase(GetTeam(), TEAM_DIRE), SEND_INTERVAL_S);
  if (team.currentSlot !== slot) {
    team.currentSlot = slot;
    team.slotFirstSeenAt = now;
  }
  if (st.snapshotSlot !== slot) {
    st.snapshot = buildSnapshot(bot, st, slot);
    st.snapshotSlot = slot;
    st.lastSnapMs = (RealTime() - now) * 1000;
  }
  if (!team.inFlight && team.lastSentSlot !== slot) {
    if (allFresh(slot, now) || now - team.slotFirstSeenAt >= MAX_BATCH_WAIT_S) {
      team.lastSentSlot = slot;
      sendBatch(now);
    }
  }

  const brainHealthy = now - team.lastOkAt < BRAIN_STALE_S;
  if (brainHealthy) {
    if (st.usingFallback) {
      st.usingFallback = false;
      print(`[shim] pid=${pid} brain reachable again, leaving fallback`);
    }
    execute(bot, st);
    executeInstant(bot, st);
  } else {
    if (!st.usingFallback) {
      st.usingFallback = true;
      st.executedToken = ""; // re-apply the brain's current command when it's back
      print(`[shim] pid=${pid} brain unreachable, using fallback`);
    }
    fallbackThink(bot, st, now);
  }

  if (now - st.lastLogAt >= STATUS_LOG_INTERVAL_S) {
    st.lastLogAt = now;
    print(
      `[shim] pid=${pid} ok=${team.okCount} err=${team.errCount} rtt=${Math.floor(team.lastRttMs)}ms ` +
        `batch=${team.lastBatchSize} snap=${round2(st.lastSnapMs)}ms enc=${round2(team.lastEncMs)}ms ` +
        `http=${round2(team.lastHttpMs)}ms fallback=${st.usingFallback} cmd=${st.executedToken}`,
    );
  }
}

function isActive(pid: number, now: number): boolean {
  return now - getState(pid).lastSeenAt <= MEMBER_ACTIVE_S;
}

function allFresh(slot: number, now: number): boolean {
  for (const pid of team.members) {
    if (isActive(pid, now) && getState(pid).snapshotSlot !== slot) return false;
  }
  return true;
}

function buildSnapshot(bot: Unit, st: BotState, slot: number): JsonValue {
  const loc = bot.GetLocation();
  const snap: JsonValue = {
    obs: observe(bot, slot),
    eco: (slot + bot.GetPlayerID()) % ECONOMY_EVERY === 0 ? economyObs(bot) : undefined,
    inst: st.instantToken,
    inst_res: st.instantResult,
    think_ms_max: round2(st.thinkMsMax),
    think_ms_avg: round2(st.thinkCount > 0 ? st.thinkMsSum / st.thinkCount : 0),
    snap_ms: round2(st.lastSnapMs),
    pid: bot.GetPlayerID(),
    team: GetTeam(),
    hero: bot.GetUnitName(),
    dota_time: DotaTime(),
    x: loc.x,
    y: loc.y,
    z: loc.z,
    alive: bot.IsAlive(),
    hp: bot.GetHealth(),
    hp_max: bot.GetMaxHealth(),
    mana: bot.GetMana(),
    mana_max: bot.GetMaxMana(),
    rtt_ms: team.lastRttMs,
    executed: st.executedToken,
    fallback: st.usingFallback,
  };
  st.thinkMsMax = 0;
  st.thinkMsSum = 0;
  st.thinkCount = 0;
  return snap;
}

function sendBatch(now: number): void {
  if (CreateHTTPRequest === undefined) {
    if (!httpMissingLogged) {
      httpMissingLogged = true;
      print("[shim] CreateHTTPRequest is not available in this VM; fallback only");
    }
    return;
  }

  const bots: JsonValue[] = [];
  for (const pid of team.members) {
    const s = getState(pid);
    if (isActive(pid, now) && s.snapshot !== undefined) bots.push(s.snapshot);
  }
  const body = encodeJson({
    team: GetTeam(),
    enc_ms: round2(team.lastEncMs),
    http_ms: round2(team.lastHttpMs),
    bots,
  });
  const tEnc = RealTime();

  team.reqId += 1;
  const id = team.reqId;
  team.inFlight = true;
  team.sentAt = now;
  team.lastBatchSize = bots.length;

  const req = CreateHTTPRequest(BRAIN_TICK_URL);
  req.SetHTTPRequestRawPostBody("application/json", body);
  req.Send((result) => {
    if (id !== team.reqId) return; // a newer request superseded this one
    team.inFlight = false;
    if (result.StatusCode !== 200) {
      team.errCount += 1;
      return;
    }
    const reply = parseTeamReply(result.Body);
    if (reply.commands.length === 0) {
      team.errCount += 1;
      return;
    }
    const t = RealTime();
    team.okCount += 1;
    team.lastOkAt = t;
    team.lastRttMs = (t - team.sentAt) * 1000;
    for (const c of reply.commands) {
      getState(c.pid).pending = c.command; // executed in that bot's next Think
    }
    for (const c of reply.instants) getState(c.pid).pendingInstant = c.command;
  });
  // Send() itself is async in the engine; this times encoding and request setup.
  const tHttp = RealTime();
  team.lastEncMs = (tEnc - now) * 1000;
  team.lastHttpMs = (tHttp - tEnc) * 1000;
}

function execute(bot: Unit, st: BotState): void {
  const cmd = st.pending;
  if (cmd === undefined) return;
  st.pending = undefined;
  if (cmd.token === st.executedToken) return;
  if (!bot.IsAlive()) return; // not marked executed; the brain resends it after respawn

  st.executedToken = cmd.token;
  if (cmd.kind === "move") {
    bot.Action_MoveToLocation(Vector(cmd.x, cmd.y, 0));
  } else if (cmd.kind === "stop") {
    bot.Action_ClearActions(true);
  } else if (cmd.kind === "attack") {
    attack(bot, cmd.target);
  } else if (cmd.kind === "cast") {
    cast(bot, cmd);
  }
}

function executeInstant(bot: Unit, st: BotState): void {
  const cmd = st.pendingInstant;
  if (cmd === undefined) return;
  st.pendingInstant = undefined;
  if (cmd.token === st.instantToken) return;
  st.instantToken = cmd.token;
  st.instantResult = runInstant(bot, cmd);
}

function attack(bot: Unit, target: number): void {
  const u = unitById(target);
  if (u === undefined) return;
  try {
    if (u.IsAlive()) bot.Action_AttackUnit(u, true);
  } catch {
    // The unit was removed from the game; the brain picks a new target next tick.
  }
}

function findAbility(bot: Unit, name: string): Ability | undefined {
  if (!name.startsWith("item_")) return bot.GetAbilityByName(name);
  for (let slot = 0; slot <= 15; slot++) {
    if (slot >= 6 && slot < 15) continue; // backpack and stash items can't be used
    const item = bot.GetItemInSlot(slot);
    if (item !== undefined && item.GetName() === name) return item;
  }
  return undefined;
}

function cast(bot: Unit, cmd: Command & { kind: "cast" }): void {
  try {
    const ability = findAbility(bot, cmd.name);
    if (ability === undefined || !ability.IsFullyCastable()) return;
    if (cmd.on === "none") {
      bot.Action_UseAbility(ability);
    } else if (cmd.on === "point") {
      bot.Action_UseAbilityOnLocation(ability, Vector(cmd.x, cmd.y, 0));
    } else {
      const u = unitById(cmd.target);
      if (u !== undefined && u.IsAlive()) bot.Action_UseAbilityOnEntity(ability, u);
    }
  } catch {
    // The target was removed from the game; the brain decides again next tick.
  }
}

const selectionRequested: Record<number, boolean> = {};

/** Called from hero_selection.lua Think(). Picks the fixed Phase 0 lineup for bot slots. */
export function heroSelectionThink(this: void): void {
  const teamId = GetTeam();
  const picks = teamId === TEAM_RADIANT ? RADIANT_PICKS : DIRE_PICKS;
  let slot = 0;
  for (const pid of GetTeamPlayers(teamId)) {
    if (IsPlayerBot(pid) && !selectionRequested[pid]) {
      const selected = GetSelectedHeroName(pid);
      if (selected === undefined || selected === "") {
        SelectHero(pid, picks[slot % picks.length]);
        selectionRequested[pid] = true;
      }
    }
    slot += 1;
  }
}
