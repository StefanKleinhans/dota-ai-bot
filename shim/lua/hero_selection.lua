-- Hero selection entry point. Logic lives in shim_core.lua (built from shim/src).
local core = require(GetScriptDirectory() .. "/shim_core")

function Think()
  core.heroSelectionThink()
end
