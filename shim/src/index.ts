// Shim core. The Lua entry stubs in shim/lua/ require this bundle and call its exports.
import {
  BRAIN_STALE_S,
  BRAIN_TICK_URL,
  DIRE_PICKS,
  RADIANT_PICKS,
  REQUEST_TIMEOUT_S,
  SEND_INTERVAL_S,
  STATUS_LOG_INTERVAL_S,
} from "./config";
import { fallbackThink } from "./fallback";
import { encodeJson } from "./json";
import { observe } from "./observe";
import { parseCommand } from "./protocol";
import { sendSlot } from "./schedule";
import { type BotState, getState } from "./state";

let httpMissingLogged = false;

function round2(n: number): number {
  return Math.floor(n * 100 + 0.5) / 100;
}
let lastErrorLogAt = -1000;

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

  if (st.inFlight && now - st.sentAt > REQUEST_TIMEOUT_S) {
    st.inFlight = false; // a late reply is dropped through the reqId check
    st.errCount += 1;
  }
  const slot = sendSlot(now, pid, SEND_INTERVAL_S);
  if (!st.inFlight && slot !== st.lastSlot) {
    st.lastSlot = slot;
    sendTick(bot, st, now);
  }

  const brainHealthy = now - st.lastOkAt < BRAIN_STALE_S;
  if (brainHealthy) {
    if (st.usingFallback) {
      st.usingFallback = false;
      print(`[shim] pid=${pid} brain reachable again, leaving fallback`);
    }
    execute(bot, st);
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
      `[shim] pid=${pid} ok=${st.okCount} err=${st.errCount} rtt=${Math.floor(st.lastRttMs)}ms ` +
        `send=${round2(st.lastSendMs)}ms (obs=${round2(st.lastObsMs)} enc=${round2(st.lastEncMs)} ` +
        `http=${round2(st.lastHttpMs)}) fallback=${st.usingFallback} cmd=${st.executedToken}`,
    );
  }
}

function sendTick(bot: Unit, st: BotState, now: number): void {
  st.lastSendAt = now;
  if (CreateHTTPRequest === undefined) {
    if (!httpMissingLogged) {
      httpMissingLogged = true;
      print("[shim] CreateHTTPRequest is not available in this VM; fallback only");
    }
    return;
  }

  const loc = bot.GetLocation();
  const thinkMsAvg = st.thinkCount > 0 ? st.thinkMsSum / st.thinkCount : 0;
  const obs = observe(bot);
  const tObs = RealTime();
  const body = encodeJson({
    obs,
    think_ms_max: round2(st.thinkMsMax),
    think_ms_avg: round2(thinkMsAvg),
    send_ms: round2(st.lastSendMs),
    send_obs_ms: round2(st.lastObsMs),
    send_enc_ms: round2(st.lastEncMs),
    send_http_ms: round2(st.lastHttpMs),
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
    rtt_ms: st.lastRttMs,
    executed: st.executedToken,
    fallback: st.usingFallback,
  });
  const tEnc = RealTime();

  st.thinkMsMax = 0;
  st.thinkMsSum = 0;
  st.thinkCount = 0;
  st.reqId += 1;
  const id = st.reqId;
  st.inFlight = true;
  st.sentAt = now;

  const req = CreateHTTPRequest(BRAIN_TICK_URL);
  req.SetHTTPRequestRawPostBody("application/json", body);
  // Time observation + encoding + request setup. Send() itself is async in the engine.
  const tHttp = RealTime();
  st.lastSendMs = (tHttp - now) * 1000;
  st.lastObsMs = (tObs - now) * 1000;
  st.lastEncMs = (tEnc - tObs) * 1000;
  st.lastHttpMs = (tHttp - tEnc) * 1000;
  req.Send((result) => {
    if (id !== st.reqId) return; // a newer request superseded this one
    st.inFlight = false;
    if (result.StatusCode !== 200) {
      st.errCount += 1;
      return;
    }
    const cmd = parseCommand(result.Body);
    if (cmd === undefined) {
      st.errCount += 1;
      return;
    }
    const t = RealTime();
    st.okCount += 1;
    st.lastOkAt = t;
    st.lastRttMs = (t - st.sentAt) * 1000;
    st.pending = cmd; // executed in the next Think, not inside the HTTP callback
  });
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
  }
}

const selectionRequested: Record<number, boolean> = {};

/** Called from hero_selection.lua Think(). Picks the fixed Phase 0 lineup for bot slots. */
export function heroSelectionThink(this: void): void {
  const team = GetTeam();
  const picks = team === TEAM_RADIANT ? RADIANT_PICKS : DIRE_PICKS;
  let slot = 0;
  for (const pid of GetTeamPlayers(team)) {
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
