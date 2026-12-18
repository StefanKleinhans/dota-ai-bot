import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { parseCommand } from "../src/protocol";

const fixtures = JSON.parse(
  readFileSync(new URL("../../protocol/command_fixtures.json", import.meta.url), "utf8"),
) as {
  valid: { body: string; token: string; kind: string; x?: number; y?: number }[];
  invalid: string[];
};

describe("parseCommand (shared fixtures)", () => {
  for (const f of fixtures.valid) {
    it(`parses "${f.body}"`, () => {
      const expected: Record<string, unknown> = { token: f.token, kind: f.kind };
      if (f.kind === "move") {
        expected.x = f.x;
        expected.y = f.y;
      }
      expect(parseCommand(f.body)).toEqual(expected);
    });
  }
  for (const body of fixtures.invalid) {
    it(`rejects "${body}"`, () => {
      expect(parseCommand(body)).toBeUndefined();
    });
  }
});

describe("parseCommand edge cases", () => {
  it("tolerates trailing newline and extra spaces", () => {
    expect(parseCommand("t:1  move  10 20\n")).toEqual({ token: "t:1", kind: "move", x: 10, y: 20 });
  });
  it("rejects undefined body", () => {
    expect(parseCommand(undefined)).toBeUndefined();
  });
});
