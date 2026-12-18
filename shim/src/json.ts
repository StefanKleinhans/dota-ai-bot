// Minimal JSON encoder that compiles cleanly to Lua (the bot VM has no JSON library).
// Note: an empty object encodes as "[]" in Lua, because empty tables are ambiguous there.
// The shim never sends empty objects.

export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue | undefined };

export function encodeJson(value: JsonValue | undefined): string {
  if (value === undefined || value === null) return "null";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "number") return encodeNumber(value);
  if (typeof value === "string") return encodeString(value);
  if (Array.isArray(value)) {
    return "[" + value.map((v) => encodeJson(v)).join(",") + "]";
  }
  const keys = Object.keys(value).sort();
  const parts: string[] = [];
  for (const key of keys) {
    const v = value[key];
    if (v === undefined) continue;
    parts.push(encodeString(key) + ":" + encodeJson(v));
  }
  return "{" + parts.join(",") + "}";
}

function encodeNumber(n: number): string {
  // NaN and +/-Infinity aren't valid JSON.
  if (n !== n || n === Infinity || n === -Infinity) return "null";
  return `${n}`;
}

function encodeString(s: string): string {
  let out = '"';
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    if (c === 34) out += '\\"';
    else if (c === 92) out += "\\\\";
    else if (c === 10) out += "\\n";
    else if (c === 13) out += "\\r";
    else if (c === 9) out += "\\t";
    else if (c < 32) out += "\\u" + ("0000" + c.toString(16)).slice(-4);
    else out += s.charAt(i);
  }
  return out + '"';
}
