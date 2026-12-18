import { describe, expect, it } from "vitest";
import { sendSlot, teamPhase } from "../src/schedule";

const RADIANT = 2;
const DIRE = 3;
const interval = 0.15;

describe("schedule", () => {
  it("offsets Dire by half an interval", () => {
    expect(teamPhase(RADIANT, DIRE)).toBe(0);
    expect(teamPhase(DIRE, DIRE)).toBe(0.5);
  });

  it("puts Radiant and Dire slot boundaries 75 ms apart", () => {
    const boundaries = (phase: number) => {
      const out: number[] = [];
      let prev = sendSlot(100, phase, interval);
      for (let ms = 1; ms <= 300; ms++) {
        const s = sendSlot(100 + ms / 1000, phase, interval);
        if (s !== prev) out.push(ms);
        prev = s;
      }
      return out;
    };
    const r = boundaries(teamPhase(RADIANT, DIRE));
    const d = boundaries(teamPhase(DIRE, DIRE));
    expect(r).toHaveLength(2);
    expect(d).toHaveLength(2);
    for (const rb of r) {
      for (const db of d) expect(Math.abs(rb - db)).toBeGreaterThanOrEqual(74);
    }
  });

  it("advances once per interval", () => {
    expect(sendSlot(1.0, 0, interval)).toBe(6);
    expect(sendSlot(1.149, 0, interval)).toBe(7);
    expect(sendSlot(1.0, 0.5, interval)).toBe(6); // (1.0 - 0.075) / 0.15 = 6.17
  });
});
