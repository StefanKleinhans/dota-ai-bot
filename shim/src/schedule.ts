// Decides when a team sends its batched tick.
//
// Live findings (2026-12-18): creating an HTTP request blocks for ~3.6 ms per
// request the engine is still handling. With one request per bot, Dire's bots
// (whose scripts run after Radiant's each frame) regularly hit 4-7 ms Think times.
// Now each team sends one batched request per interval, and Dire is offset by half
// an interval, so the two teams' requests never overlap (RTT is ~12 ms vs a 75 ms gap).

/** Fraction of the interval by which a team's slot boundary is shifted. */
export function teamPhase(team: number, direTeam: number): number {
  return team === direTeam ? 0.5 : 0;
}

/** Index of the send slot `now` falls into for a team with the given phase. */
export function sendSlot(now: number, phase: number, interval: number): number {
  return Math.floor((now - phase * interval) / interval);
}
