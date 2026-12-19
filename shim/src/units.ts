// Gives every reported unit an id, so the brain can name a target ("attack 42").
//
// The bot API has no entity id we rely on, so ids are handed out here and looked up by
// unit handle. If the engine returns the same handle for a unit each time, its id is
// stable across ticks and the brain can track its health. If not, ids still work as
// targets, since the reply arrives long before an id expires.

interface Generation {
  ids: Record<string, number>; // keyed by unit handle (any Lua value can be a table key)
  units: Record<number, Unit | undefined>;
}

const ROTATE_S = 2.0;
let nextId = 1;
let current: Generation = { ids: {}, units: {} };
let previous: Generation = { ids: {}, units: {} };
let rotatedAt = -1000;

/** Forgets units not seen for ROTATE_S to 2x ROTATE_S seconds. */
export function rotateUnits(now: number): void {
  if (now - rotatedAt < ROTATE_S) return;
  rotatedAt = now;
  previous = current;
  current = { ids: {}, units: {} };
}

export function unitId(u: Unit): number {
  const key = u as unknown as string;
  let id: number | undefined = current.ids[key];
  if (id === undefined) {
    id = previous.ids[key];
    if (id === undefined) {
      id = nextId;
      nextId += 1;
    }
    current.ids[key] = id;
    current.units[id] = u;
  }
  return id;
}

export function unitById(id: number): Unit | undefined {
  const u = current.units[id];
  return u !== undefined ? u : previous.units[id];
}
