import { describe, expect, it } from "vitest";
import { encodeJson } from "../src/json";

describe("encodeJson", () => {
  it("round-trips a tick-shaped object through JSON.parse", () => {
    const tick = {
      pid: 3,
      team: 2,
      hero: "npc_dota_hero_sniper",
      dota_time: -88.5,
      x: -6700.25,
      y: -6200,
      alive: true,
      fallback: false,
      executed: "",
    };
    expect(JSON.parse(encodeJson(tick))).toEqual(tick);
  });

  it("skips undefined", () => {
    expect(encodeJson({ b: 1, a: undefined, c: "x" })).toBe('{"b":1,"c":"x"}');
  });

  it("doesn't reuse an object from an earlier batch", () => {
    const unit = { id: 1, hp: 500 };
    expect(JSON.parse(encodeJson([unit, unit]))).toEqual([unit, unit]);
    unit.hp = 400;
    expect(JSON.parse(encodeJson([unit]))).toEqual([{ id: 1, hp: 400 }]);
  });

  it("escapes strings", () => {
    const s = 'quote " backslash \\ newline \n tab \t ctl \u0001';
    expect(JSON.parse(encodeJson(s))).toBe(s);
  });

  it("maps non-finite numbers to null", () => {
    expect(encodeJson([NaN, Infinity, -Infinity, 1])).toBe("[null,null,null,1]");
  });

  it("encodes nested arrays and null", () => {
    expect(encodeJson({ a: [1, [true, null]] })).toBe('{"a":[1,[true,null]]}');
  });
});
