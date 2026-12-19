import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { parseCommand, parseTeamReply } from "../src/protocol";

type CmdFixture = { token: string; kind: string; x?: number; y?: number; target?: number; name?: string; on?: string };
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
  if (f.kind === "cast") return { ...f, body: undefined };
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
    expect(parseTeamReply(undefined)).toEqual({ commands: [], instants: [], badLines: 0 });
  });
});

describe("immediate actions", () => {
  it("parses them next to the main command", () => {
    const reply = parseTeamReply("3 b:1 noop\n3 b:i1 do buy item_boots\n3 b:i2 do sell 4\n3 b:i3 do swap 0 6");
    expect(reply.badLines).toBe(0);
    expect(reply.commands).toHaveLength(1);
    expect(reply.instants).toEqual([
      { pid: 3, command: { token: "b:i1", verb: "buy", name: "item_boots" } },
      { pid: 3, command: { token: "b:i2", verb: "sell", slot: 4 } },
      { pid: 3, command: { token: "b:i3", verb: "swap", a: 0, b: 6 } },
    ]);
  });
  it.each(["do", "do buy", "do buy a b", "do sell x", "do sell 17", "do swap 1", "do swap 1 -2", "do dance 1"])("rejects %s", (line) => {
    expect(parseTeamReply(`0 b:1 ${line}`)).toEqual({ commands: [], instants: [], badLines: 1 });
  });
});
