-- Probe one pipe or door of one SMB3 level in MesenCE's headless test runner.
--
-- Like capture_level.lua, this walks from power-on into World 1-1 and, when the game is about to load
-- the level, swaps in the layout pointer, tileset and an empty object list of the level to probe.
-- 90 frames after the load it puts the player in the air above the entrance (position only; gravity,
-- the pad and the game's own pipe, door and junction code do the rest), holds the keys, and logs the
-- game's junction variables every frame. Everything written under SM_DIR is game data and stays private.

local dir = assert(os.getenv("SM_DIR"))
local function number(name) return assert(tonumber(os.getenv(name)), name) end
local layout, objects = number("SM_LAYOUT"), number("SM_OBJECTS")
local tileset, world = number("SM_TILESET"), number("SM_WORLD")
local HOOK, LOADER = number("SM_HOOK"), number("SM_LOADER")
local start_x, start_y = number("SM_PX"), number("SM_PY")
local keys_held = {}
for key in (os.getenv("SM_KEYS") or ""):gmatch("%a+") do keys_held[key] = true end
local hold_frames = number("SM_HOLD_FRAMES")
-- SM_WATCH="name=address;name=address": the bytes logged every frame
local watched = {}
for name, address in (os.getenv("SM_WATCH")):gmatch("([%w_]+)=(%d+)") do
    watched[#watched + 1] = { name, tonumber(address) }
end

local ram = emu.memType.nesMemory
local function read(a) return emu.read(a, ram) end
local function write(a, v) emu.write(a, v & 0xFF, ram) end
local function word(a, v) write(a, v); write(a + 1, v >> 8) end

local frame, hooked, placed = 0, nil, nil
local log = assert(io.open(dir .. "/probe.csv", "wb"))
local header = { "frame" }
for _, w in ipairs(watched) do header[#header + 1] = w[1] end
log:write(table.concat(header, ","), "\n")

local presses = { {200, 6, "start"}, {300, 6, "start"}, {620, 4, "right"},
                  {700, 4, "right"}, {780, 4, "up"}, {860, 6, "a"} }
emu.addEventCallback(function()
    local keys = emu.getInput(0)
    for name in pairs(keys) do keys[name] = false end
    for _, p in ipairs(presses) do
        if frame >= p[1] and frame < p[1] + p[2] then keys[p[3]] = true end
    end
    if placed and frame >= placed + 10 and frame < placed + 10 + hold_frames then
        -- doors and jumps react to a new press made on the ground, so up and A are released every so often
        local released = (frame - placed - 10) % 40 >= 30
        for key in pairs(keys_held) do keys[key] = not (released and (key == "up" or key == "a")) end
    end
    emu.setInput(keys, 0)
end, emu.eventType.inputPolled)

emu.addMemoryCallback(function()
    if hooked then return end
    hooked = frame
    word(0x61, layout); word(0x7EB9, layout)
    word(0x65, objects); word(0x7EBB, objects)
    write(0x70A, tileset); write(0x727, world)
end, emu.callbackType.exec, HOOK)
emu.addMemoryCallback(function()
    if not hooked then return end
    word(0x65, objects); word(0x7EBB, objects)
end, emu.callbackType.exec, LOADER)

local function finish(reason)
    log:close()
    local f = assert(io.open(dir .. "/done.txt", "wb"))
    f:write(reason .. " frames=" .. frame .. "\n")
    f:close()
    emu.stop(0)
end

-- Position only: the player starts in the air above the entrance. No velocity, objects or states are written
-- besides a full star-free invincibility timer so that nothing in the empty level can end the probe.
emu.addEventCallback(function()
    if hooked and not placed and frame == hooked + 90 then
        write(0x90, start_x); write(0x75, start_x >> 8)
        write(0xA2, start_y & 0xFF); write(0x87, start_y >> 8)
        write(0xBD, 0); write(0xCF, 0)
        placed = frame
    end
end, emu.eventType.startFrame)

local ended_at = nil
emu.addEventCallback(function()
    frame = frame + 1
    if frame > 3000 and not hooked then return finish("level never loaded") end
    if not placed then return end
    local row = { frame }
    for _, w in ipairs(watched) do row[#row + 1] = read(w[2]) end
    log:write(table.concat(row, ","), "\n")
    if frame >= placed + 10 + hold_frames + 240 then finish("probe complete") end
end, emu.eventType.endFrame)
