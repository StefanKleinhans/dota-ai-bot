import type { JsonValue } from "./json";
import type { Command, InstantCommand } from "./protocol";

/**
 * Per-bot state. All bots of a team share one Lua VM (and so this module), so state
 * is keyed by player id. If a VM ever holds one bot only, everything still works and
 * each batch just contains that one bot.
 */
export interface BotState {
  executedToken: string;
  pending: Command | undefined;
  pendingInstant: InstantCommand | undefined;
  /** Last immediate action run, and how it went. Reported back to the brain. */
  instantToken: string;
  instantResult: string;
  usingFallback: boolean;
  lastFallbackOrderAt: number;
  lastLogAt: number;
  lastSeenAt: number;
  /** Latest snapshot of this bot, and the send slot it was built for. */
  snapshot: JsonValue | undefined;
  snapshotSlot: number;
  lastSnapMs: number;
  /** Think timing since this bot's last snapshot, in ms (RealTime-based). */
  thinkMsMax: number;
  thinkMsSum: number;
  thinkCount: number;
}

/** State shared by a team: the one in-flight batched request and brain health. */
export interface TeamState {
  members: number[];
  reqId: number;
  inFlight: boolean;
  sentAt: number;
  lastSentSlot: number;
  currentSlot: number;
  slotFirstSeenAt: number;
  lastOkAt: number;
  lastRttMs: number;
  okCount: number;
  errCount: number;
  lastEncMs: number;
  lastHttpMs: number;
  lastBatchSize: number;
}

const states: Record<number, BotState> = {};

export function getState(pid: number): BotState {
  let st = states[pid];
  if (st === undefined) {
    st = {
      executedToken: "",
      pending: undefined,
      pendingInstant: undefined,
      instantToken: "",
      instantResult: "",
      usingFallback: false,
      lastFallbackOrderAt: -1000,
      lastLogAt: -1000,
      lastSeenAt: -1000,
      snapshot: undefined,
      snapshotSlot: -1,
      lastSnapMs: 0,
      thinkMsMax: 0,
      thinkMsSum: 0,
      thinkCount: 0,
    };
    states[pid] = st;
  }
  return st;
}

export const team: TeamState = {
  members: [],
  reqId: 0,
  inFlight: false,
  sentAt: 0,
  lastSentSlot: -1,
  currentSlot: -1,
  slotFirstSeenAt: 0,
  lastOkAt: -1000,
  lastRttMs: 0,
  okCount: 0,
  errCount: 0,
  lastEncMs: 0,
  lastHttpMs: 0,
  lastBatchSize: 0,
};

export function registerMember(pid: number): void {
  for (const m of team.members) if (m === pid) return;
  team.members.push(pid);
}
