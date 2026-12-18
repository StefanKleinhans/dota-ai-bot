/** Brain endpoint. Dota's bot HTTP API only reaches localhost and takes ":port/path". */
export const BRAIN_TICK_URL = ":8765/tick";

/** Minimum real-time seconds between ticks for one bot. */
export const SEND_INTERVAL_S = 0.15;
/** Give up on an in-flight request after this long; a late reply is ignored. */
export const REQUEST_TIMEOUT_S = 1.0;
/** With no good reply for this long, the bot switches to its built-in fallback. */
export const BRAIN_STALE_S = 1.5;

/** Fallback: retreat to the ancient below this health fraction. */
export const RETREAT_HP_RATIO = 0.35;
/** Fallback: minimum seconds between repeated fallback orders. */
export const FALLBACK_REORDER_S = 3.0;

/** Seconds between per-bot status lines in the console. */
export const STATUS_LOG_INTERVAL_S = 10.0;

/** Phase 0 fixed lineups: simple kits, no overlap between teams. */
export const RADIANT_PICKS = [
  "npc_dota_hero_sniper",
  "npc_dota_hero_lion",
  "npc_dota_hero_skeleton_king",
  "npc_dota_hero_sven",
  "npc_dota_hero_lich",
];
export const DIRE_PICKS = [
  "npc_dota_hero_viper",
  "npc_dota_hero_lina",
  "npc_dota_hero_dragon_knight",
  "npc_dota_hero_juggernaut",
  "npc_dota_hero_witch_doctor",
];
