import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { parseCommand, parseTeamReply } from "../src/protocol";

type CmdFixture = { token: string; kind: string; x?: number; y?: number; target?: number };
type TeamFixture = { body: string; commands: (CmdFixture & { pid: number })[]; badLines: number };

const fixtures = JSON.parse(
  readFileSync(new URL("../../protocol/command_fixtures.json", import.meta.url), "utf8"),
) as {
  valid: (CmdFixture & { body: string })[];
  invalid: string[];
  team: TeamFixture[];
  team_tolerant: TeamFixture[];
};

function expectedCommand(f: CmdFixture): Record<string, unknown> {
  const out: Record<string, unknown> = { token: f.token, kind: f.kind };
  if (f.kind === "move") {
    out.x = f.x;
    out.y = f.y;
  }
  if (f.kind === "attack") out.target = f.target;
  return out;
}

describe("parseCommand (shared fixtures)", () => {
  for (const f of fixtures.valid) {
    it(`parses "${f.body}"`, () => {
      expect(parseCommand(f.body)).toEqual(expectedCommand(f));
    });
  }
  for (const body of fixtures.invalid) {
    it(`rejects "${body}"`, () => {
      expect(parseCommand(body)).toBeUndefined();
    });
  }
  it("tolerates trailing newline and extra spaces", () => {
    expect(parseCommand("t:1  move  10 20\n")).toEqual({ token: "t:1", kind: "move", x: 10, y: 20 });
  });
  it("rejects undefined body", () => {
    expect(parseCommand(undefined)).toBeUndefined();
  });
});

describe("parseTeamReply (shared fixtures)", () => {
  for (const f of [...fixtures.team, ...fixtures.team_tolerant]) {
    it(`parses ${JSON.stringify(f.body)}`, () => {
      const reply = parseTeamReply(f.body);
      expect(reply.badLines).toBe(f.badLines);
      expect(reply.commands).toEqual(f.commands.map((c) => ({ pid: c.pid, command: expectedCommand(c) })));
    });
  }
  it("handles undefined body", () => {
    expect(parseTeamReply(undefined)).toEqual({ commands: [], badLines: 0 });
  });
});
