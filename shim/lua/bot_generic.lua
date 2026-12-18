-- Entry point Dota calls for every bot without a hero-specific script.
-- Hand-written on purpose: Dota looks up Think in this file's scope, so it must be
-- a plain top-level function. All logic lives in shim_core.lua (built from shim/src).
local core = require(GetScriptDirectory() .. "/shim_core")

function Think()
  core.think()
end
