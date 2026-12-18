// Spreads the bots' ticks across the send interval.
//
// Live finding (2026-12-18): when several bots on a team send in the same frame,
// each send blocks for ~3.6 ms behind the previous one, and the 4th/5th bot's Think
// reaches 7+ ms. Giving each bot its own phase within the interval avoids that.

/** Number of distinct phases; one per bot slot on a team. */
export const PHASES = 5;

/** Index of the send slot `now` falls into, shifted by this bot's phase. */
export function sendSlot(now: number, pid: number, interval: number): number {
  const phase = ((pid % PHASES) / PHASES) * interval;
  return Math.floor((now - phase) / interval);
}
