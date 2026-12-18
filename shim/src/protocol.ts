// Parses the brain's reply. Spec: protocol/README.md

export type Command =
  | { token: string; kind: "noop" }
  | { token: string; kind: "stop" }
  | { token: string; kind: "move"; x: number; y: number };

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
  return undefined;
}

function isFiniteNumber(n: number): boolean {
  return n === n && n !== Infinity && n !== -Infinity;
}
