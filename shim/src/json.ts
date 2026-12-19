// Minimal JSON encoder that compiles cleanly to Lua (the bot VM has no JSON library).
// Note: an empty object encodes as "[]" in Lua, because empty tables are ambiguous there.
// The shim never sends empty objects.
//
// This runs in the game's frame, so it avoids repeated work: strings (names and keys, the
// same few hundred all match) are escaped once, and an object that appears several times in
// one batch, like a creep two lane partners both see, is encoded once.

export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue | undefined };

const MAX_STRINGS = 2000;
let strings: Record<string, string> = {};
let stringCount = 0;
let shared: Record<string, string> = {}; // keyed by the object itself (any Lua value can be a key)

/** Encodes a batch. Objects must not change while this runs. */
export function encodeJson(value: JsonValue | undefined): string {
  shared = {};
  return encode(value);
}

function encode(value: JsonValue | undefined): string {
  if (value === undefined || value === null) return "null";
  if (typeof value === "number") return encodeNumber(value);
  if (typeof value === "string") return encodeString(value);
  if (typeof value === "boolean") return value ? "true" : "false";
  if (Array.isArray(value)) {
    const items: string[] = [];
    for (const v of value) items.push(encode(v));
    return "[" + items.join(",") + "]";
  }
  const isShareable = value.id !== undefined;
  if (isShareable) {
    const done = shared[value as unknown as string];
    if (done !== undefined) return done;
  }
  const parts: string[] = [];
  for (const key in value) {
    const v = value[key];
    if (v !== undefined) parts.push(encodeString(key) + ":" + encode(v));
  }
  const out = "{" + parts.join(",") + "}";
  if (isShareable) shared[value as unknown as string] = out;
  return out;
}

function encodeNumber(n: number): string {
  // NaN and +/-Infinity aren't valid JSON.
  if (n !== n || n === Infinity || n === -Infinity) return "null";
  return `${n}`;
}

function encodeString(s: string): string {
  const known = strings[s];
  if (known !== undefined) return known;
  if (stringCount >= MAX_STRINGS) {
    strings = {}; // command tokens keep changing, so start over now and then
    stringCount = 0;
  }
  const out = escape(s);
  strings[s] = out;
  stringCount += 1;
  return out;
}

function escape(s: string): string {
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
