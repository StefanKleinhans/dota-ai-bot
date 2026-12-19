// Parses the brain's replies. Spec: protocol/README.md

export type Command =
  | { token: string; kind: "noop" }
  | { token: string; kind: "stop" }
  | { token: string; kind: "move"; x: number; y: number }
  | { token: string; kind: "attack"; target: number };

/** One command line without a pid: `<token> <kind> [args]`. */
export function parseCommand(body: string | undefined): Command | undefined {
  if (body === undefined) return undefined;
  const parts = body
    .trim()
    .split(" ")
    .filter((p) => p !== "");
  if (parts.length < 2) return undefined;
  const token = parts[0];
  const kind = parts[1];

  if (kind === "noop" || kind === "stop") {
    if (parts.length !== 2) return undefined;
    return kind === "noop" ? { token, kind: "noop" } : { token, kind: "stop" };
  }
  if (kind === "move") {
    if (parts.length !== 4) return undefined;
    const x = Number(parts[2]);
    const y = Number(parts[3]);
    if (!isFiniteNumber(x) || !isFiniteNumber(y)) return undefined;
    return { token, kind: "move", x, y };
  }
  if (kind === "attack") {
    if (parts.length !== 3) return undefined;
    const target = Number(parts[2]);
    if (!isFiniteNumber(target) || Math.floor(target) !== target) return undefined;
    return { token, kind: "attack", target };
  }
  return undefined;
}

export interface TeamReply {
  commands: { pid: number; command: Command }[];
  badLines: number;
}

/** Team reply: one `<pid> <token> <kind> [args]` line per bot. Bad lines are counted, not fatal. */
export function parseTeamReply(body: string | undefined): TeamReply {
  const reply: TeamReply = { commands: [], badLines: 0 };
  if (body === undefined) return reply;
  for (const raw of body.split("\n")) {
    const line = raw.trim();
    if (line === "") continue;
    const space = line.indexOf(" ");
    const pid = space > 0 ? Number(line.substring(0, space)) : NaN;
    const command = space > 0 ? parseCommand(line.substring(space + 1)) : undefined;
    if (!isFiniteNumber(pid) || Math.floor(pid) !== pid || command === undefined) {
      reply.badLines += 1;
      continue;
    }
    reply.commands.push({ pid, command });
  }
  return reply;
}

function isFiniteNumber(n: number): boolean {
  return n === n && n !== Infinity && n !== -Infinity;
}
