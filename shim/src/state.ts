import type { Command } from "./protocol";

/** Per-bot shim state. All bots of a team share one Lua VM, so state is keyed by player id. */
export interface BotState {
  reqId: number;
  inFlight: boolean;
  sentAt: number;
  lastSendAt: number;
  lastOkAt: number;
  lastRttMs: number;
  executedToken: string;
  pending: Command | undefined;
  usingFallback: boolean;
  lastFallbackOrderAt: number;
  lastLogAt: number;
  okCount: number;
  errCount: number;
  /** Think timing since the last tick was sent, in ms (RealTime-based). */
  thinkMsMax: number;
  thinkMsSum: number;
  thinkCount: number;
  /** Time spent building and sending the previous tick, in ms, total and per step. */
  lastSendMs: number;
  lastObsMs: number;
  lastEncMs: number;
  lastHttpMs: number;
  /** Send slot of the last tick (see schedule.ts). */
  lastSlot: number;
}

const states: Record<number, BotState> = {};

export function getState(pid: number): BotState {
  let st = states[pid];
  if (st === undefined) {
    st = {
      reqId: 0,
      inFlight: false,
      sentAt: 0,
      lastSendAt: -1000,
      lastOkAt: -1000,
      lastRttMs: 0,
      executedToken: "",
      pending: undefined,
      usingFallback: false,
      lastFallbackOrderAt: -1000,
      lastLogAt: -1000,
      okCount: 0,
      errCount: 0,
      thinkMsMax: 0,
      thinkMsSum: 0,
      thinkCount: 0,
      lastSendMs: 0,
      lastObsMs: 0,
      lastEncMs: 0,
      lastHttpMs: 0,
      lastSlot: -1,
    };
    states[pid] = st;
  }
  return st;
}
