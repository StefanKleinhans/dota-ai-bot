import { describe, expect, it } from "vitest";
import { PHASES, sendSlot } from "../src/schedule";

describe("sendSlot", () => {
  const interval = 0.15;

  it("gives each team slot a different send moment, evenly spread", () => {
    // Step through two intervals in 1 ms frames; record when each pid's slot changes.
    const changes: Record<number, number[]> = {};
    const pids = [5, 6, 7, 8, 9]; // a Dire team
    const prev: Record<number, number> = {};
    for (let ms = 0; ms <= 300; ms++) {
      const t = 100 + ms / 1000;
      for (const pid of pids) {
        const s = sendSlot(t, pid, interval);
        if (prev[pid] !== undefined && s !== prev[pid]) (changes[pid] ??= []).push(ms);
        prev[pid] = s;
      }
    }
    const firstChange = pids.map((p) => changes[p][0]).sort((a, b) => a - b);
    expect(new Set(firstChange).size).toBe(PHASES);
    for (let i = 1; i < firstChange.length; i++) {
      expect(firstChange[i] - firstChange[i - 1]).toBeGreaterThanOrEqual(29); // ~interval / 5
    }
  });

  it("advances once per interval for a single bot", () => {
    expect(sendSlot(1.0, 0, interval)).toBe(6);
    expect(sendSlot(1.149, 0, interval)).toBe(7);
    expect(sendSlot(1.151, 0, interval)).toBe(7);
  });
});
