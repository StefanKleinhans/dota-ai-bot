// Parses the brain's replies. Spec: protocol/README.md

export type Command =
  | { token: string; kind: "noop" }
  | { token: string; kind: "stop" }
  | { token: string; kind: "move"; x: number; y: number }
  | { token: string; kind: "attack"; target: number };

/** Actions that don't interrupt the hero: skill points, shopping, inventory, courier. */
export type InstantCommand =
  | { token: string; verb: "level" | "buy" | "cbuy" | "courier"; name: string }
  | { token: string; verb: "sell"; slot: number }
  | { token: string; verb: "swap"; a: number; b: number };

/** `<token> do <verb> <args>`, without the pid. */
export function parseInstant(body: string): InstantCommand | undefined {
  const parts = body
    .trim()
    .split(" ")
    .filter((p) => p !== "");
  if (parts.length < 4 || parts[1] !== "do") return undefined;
  const token = parts[0];
  const verb = parts[2];
  if (verb === "level" || verb === "buy" || verb === "cbuy" || verb === "courier") {
    if (parts.length !== 4) return undefined;
    return { token, verb, name: parts[3] };
  }
  const a = Number(parts[3]);
  if (!isSlot(a)) return undefined;
  if (verb === "sell" && parts.length === 4) return { token, verb, slot: a };
  if (verb === "swap" && parts.length === 5) {
    const b = Number(parts[4]);
    return isSlot(b) ? { token, verb, a, b } : undefined;
  }
  return undefined;
}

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
  instants: { pid: number; command: InstantCommand }[];
  badLines: number;
}

/** Team reply: one `<pid> <token> <kind> [args]` line per bot, and optional `do` lines. Bad lines are counted, not fatal. */
export function parseTeamReply(body: string | undefined): TeamReply {
  const reply: TeamReply = { commands: [], instants: [], badLines: 0 };
  if (body === undefined) return reply;
  for (const raw of body.split("\n")) {
    const line = raw.trim();
    if (line === "") continue;
    const space = line.indexOf(" ");
    const pid = space > 0 ? Number(line.substring(0, space)) : NaN;
    const rest = space > 0 ? line.substring(space + 1) : "";
    const command = parseCommand(rest);
    const instant = command === undefined ? parseInstant(rest) : undefined;
    if (!isFiniteNumber(pid) || Math.floor(pid) !== pid || (command === undefined && instant === undefined)) {
      reply.badLines += 1;
      continue;
    }
    if (command !== undefined) reply.commands.push({ pid, command });
    if (instant !== undefined) reply.instants.push({ pid, command: instant });
  }
  return reply;
}

function isSlot(n: number): boolean {
  return isFiniteNumber(n) && Math.floor(n) === n && n >= 0 && n <= 16;
}

function isFiniteNumber(n: number): boolean {
  return n === n && n !== Infinity && n !== -Infinity;
}
