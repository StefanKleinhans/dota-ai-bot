import { FALLBACK_REORDER_S, RETREAT_HP_RATIO } from "./config";
import type { BotState } from "./state";

/**
 * Behavior used while the brain is unreachable: retreat to our ancient when hurt,
 * otherwise leave the bot alone. This keeps a brain crash from feeding kills.
 */
export function fallbackThink(bot: Unit, st: BotState, now: number): void {
  if (!bot.IsAlive()) return;
  const maxHp = bot.GetMaxHealth();
  if (maxHp <= 0) return;
  if (bot.GetHealth() / maxHp >= RETREAT_HP_RATIO) return;
  if (now - st.lastFallbackOrderAt < FALLBACK_REORDER_S) return;

  const ancient = GetAncient(GetTeam());
  if (ancient === undefined) return;
  bot.Action_MoveToLocation(ancient.GetLocation());
  st.lastFallbackOrderAt = now;
}
