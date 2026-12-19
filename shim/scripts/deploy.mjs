// Copies the built shim into Dota's local-dev bot folder:
//   <DOTA_DIR>/game/dota/scripts/vscripts/bots
//
// Usage:  node scripts/deploy.mjs [--dry-run] [--remove]
// Env:    DOTA_DIR  (default: C:/Program Files (x86)/Steam/steamapps/common/dota 2 beta)
//
// Safety: it refuses to touch a non-empty bots folder it didn't create (checked by a marker file),
// so an existing local-dev bot setup is never overwritten.
import { copyFileSync, existsSync, mkdirSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const MARKER = ".dota-lobby-ai-bot";
const here = dirname(fileURLToPath(import.meta.url));
const shimRoot = resolve(here, "..");
const dotaDir =
  process.env.DOTA_DIR ?? "C:/Program Files (x86)/Steam/steamapps/common/dota 2 beta";
const target = join(dotaDir, "game", "dota", "scripts", "vscripts", "bots");

const dryRun = process.argv.includes("--dry-run");
const remove = process.argv.includes("--remove");

const files = [
  [join(shimRoot, "dist", "shim_core.lua"), "shim_core.lua"],
  [join(shimRoot, "lua", "bot_generic.lua"), "bot_generic.lua"],
  [join(shimRoot, "lua", "hero_selection.lua"), "hero_selection.lua"],
  [join(shimRoot, "lua", "item_purchase_generic.lua"), "item_purchase_generic.lua"],
  [join(shimRoot, "lua", "ability_item_usage_generic.lua"), "ability_item_usage_generic.lua"],
];

function fail(msg) {
  console.error(`deploy: ${msg}`);
  process.exit(1);
}

if (!existsSync(join(dotaDir, "game", "dota"))) {
  fail(`Dota not found at "${dotaDir}". Set DOTA_DIR to your "dota 2 beta" folder.`);
}

const targetExists = existsSync(target);
const ours = targetExists && existsSync(join(target, MARKER));
if (targetExists && !ours && readdirSync(target).length > 0) {
  fail(`"${target}" already has files not deployed by this project. Move them away first.`);
}

if (remove) {
  if (!ours) fail("nothing to remove (no marker file).");
  for (const [, name] of files) {
    const p = join(target, name);
    console.log(`${dryRun ? "[dry] " : ""}remove ${p}`);
    if (!dryRun) rmSync(p, { force: true });
  }
  if (!dryRun) rmSync(join(target, MARKER), { force: true });
  process.exit(0);
}

for (const [src] of files) {
  if (!existsSync(src)) fail(`missing ${src}; run "npm run build" first.`);
}

if (!dryRun) mkdirSync(target, { recursive: true });
for (const [src, name] of files) {
  const dst = join(target, name);
  console.log(`${dryRun ? "[dry] " : ""}${src} -> ${dst}`);
  if (!dryRun) copyFileSync(src, dst);
}
if (!dryRun) writeFileSync(join(target, MARKER), "Deployed by dota-lobby-ai-bot/shim. Safe to delete.\n");
console.log("deploy: done");
