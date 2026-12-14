-- Capture one SMB3 level from a clean power-on in MesenCE's headless test runner.
--
-- The script walks from the title screen into World 1-1. When the game is about to
-- load that level it swaps in another level's layout pointer and tileset, and an
-- empty object list, so the game itself loads and draws the chosen level. It then
-- moves the player along waypoints so the camera sweeps the map, and saves frames.
-- Everything written under SM_DIR is game data and stays private.

local dir = assert(os.getenv("SM_DIR"))
local function number(name) return assert(tonumber(os.getenv(name)), name) end
local layout, objects = number("SM_LAYOUT"), number("SM_OBJECTS")
local tileset, world = number("SM_TILESET"), number("SM_WORLD")
local speed, every = number("SM_SPEED"), number("SM_EVERY")
local LEVEL_SETUP = number("SM_HOOK")        -- PRG030_893F, after the map chose a level
local LOADER = number("SM_LOADER")           -- LevelLoad_ByTileset
local RANDOM = number("SM_RANDOM")           -- RandomN
local PSWITCH = number("SM_PSWITCH")         -- Level_PSwitchCnt
local RASTER = number("SM_RASTER")           -- Raster_Effect, the split-screen mode
local seeded = false
local waypoints = {}
for x, y in assert(os.getenv("SM_PATH")):gmatch("(%-?%d+),(%-?%d+)") do
    waypoints[#waypoints + 1] = { tonumber(x), tonumber(y) }
end

local ram = emu.memType.nesMemory
local function read(a) return emu.read(a, ram) end
local function write(a, v) emu.write(a, v & 0xFF, ram) end
local function word(a, v) write(a, v); write(a + 1, v >> 8) end

local frame, hooked, target, px, py, captures = 0, nil, 1, nil, nil, 0
local index = assert(io.open(dir .. "/frames.csv", "wb"))
index:write("frame,capture,scroll_x,scroll_y,raster\n")

local presses = { {200, 6, "start"}, {300, 6, "start"}, {620, 4, "right"},
                  {700, 4, "right"}, {780, 4, "up"}, {860, 6, "a"} }
emu.addEventCallback(function()
    local keys = emu.getInput(0)
    for name in pairs(keys) do keys[name] = false end
    for _, p in ipairs(presses) do
        if frame >= p[1] and frame < p[1] + p[2] then keys[p[3]] = true end
    end
    emu.setInput(keys, 0)
end, emu.eventType.inputPolled)

emu.addMemoryCallback(function()
    if hooked then return end
    hooked = frame
    word(0x61, layout); word(0x7EB9, layout)        -- Level_LayPtr, Level_LayPtrOrig
    word(0x65, objects); word(0x7EBB, objects)      -- Level_ObjPtr, Level_ObjPtrOrig
    write(0x70A, tileset); write(0x727, world)      -- Level_Tileset, World_Num
end, emu.callbackType.exec, LEVEL_SETUP)

-- Some decorations are placed at random, so record the generator state the loader starts with.
emu.addMemoryCallback(function()
    if seeded or not hooked then return end
    seeded = true
    local t = {}
    for i = 0, 7 do t[#t + 1] = string.format("%02x", read(RANDOM + i)) end
    local f = assert(io.open(dir .. "/seed.txt", "wb"))
    f:write(table.concat(t))
    f:close()
end, emu.callbackType.exec, LOADER)

-- Toad houses replace the object pointer after the first hook, so clear it again for the loader.
emu.addMemoryCallback(function()
    if not hooked then return end
    word(0x65, objects); word(0x7EBB, objects)
end, emu.callbackType.exec, LOADER)

-- The dragged player can land on a P-switch, which would turn bricks into coins on screen.
-- Keep its timer at zero so the level stays as loaded.
emu.addMemoryCallback(function()
    if hooked then return 0 end
end, emu.callbackType.write, PSWITCH)

local function save(name, data)
    local f = assert(io.open(dir .. "/" .. name, "wb"))
    f:write(data)
    f:close()
end

local function block(kind, first, count)
    local t = {}
    for i = 0, count - 1 do t[#t + 1] = string.char(emu.read(first + i, kind)) end
    return table.concat(t)
end

local function screen()
    local pixels, t = emu.getScreenBuffer(), {}
    assert(#pixels == 256 * 240, "Unexpected screen size")
    for i = 1, #pixels do
        local v = pixels[i]
        t[i] = string.char((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF)
    end
    return table.concat(t)
end

local function finish(reason)
    index:close()
    save("done.txt", reason .. " frames=" .. frame .. " captures=" .. captures .. "\n")
    emu.stop(0)
end

local function step(value, goal)
    if value < goal then return math.min(goal, value + speed) end
    return math.max(goal, value - speed)
end

emu.addEventCallback(function()
    if not hooked or frame < hooked + 90 then return end
    if px == nil then
        px = read(0x75) * 256 + read(0x90)
        py = read(0x87) * 256 + read(0xA2)
    end
    local goal = waypoints[target]
    px, py = step(px, goal[1]), step(py, goal[2])
    if px == goal[1] and py == goal[2] and target < #waypoints then target = target + 1 end
    write(0x90, px); write(0x75, px >> 8)
    write(0xA2, py); write(0x87, py >> 8)
    write(0xBD, 0); write(0xCF, 0)                  -- no velocity
    write(0x552, 100)                               -- flashing invincibility
    write(0x3EE, 1)                                 -- free vertical scroll
end, emu.eventType.startFrame)

local finished_at = nil
emu.addEventCallback(function()
    frame = frame + 1
    if frame > 3000 and not hooked then return finish("level never loaded") end
    if not hooked then return end
    if frame == hooked + 90 then
        save("tile_mem.bin", block(ram, 0x6000, 0x1950))
        save("loaded.txt", string.format("tileset=%d width=%d vertical=%d\n",
            read(0x70A), read(0x22), read(0x3EF)))
    end
    if frame > hooked + 90 and (frame - hooked) % every == 0 then
        captures = captures + 1
        local name = string.format("c%03d", captures)
        save(name .. "_screen_rgb.bin", screen())
        save(name .. "_oam.bin", block(emu.memType.nesSpriteRam, 0, 256))
        save(name .. "_mem.bin", block(ram, 0x6000, 0x1950))   -- blocks broken or collected so far
        index:write(string.format("%d,%s,%d,%d,%d\n", frame, name,
            read(0x12) * 256 + read(0xFD), read(0x13) * 256 + read(0xFC), read(RASTER)))
    end
    if px ~= nil and target == #waypoints and px == waypoints[target][1] and py == waypoints[target][2] then
        finished_at = finished_at or frame
        if frame >= finished_at + 2 * every then finish("path complete") end
    end
end, emu.eventType.endFrame)
