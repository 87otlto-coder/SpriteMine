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
-- SM_STAGE="id,column,row;..." writes an object list into spare RAM (see SM_OBJECTS) for staged runs.
local stage = {0}
for id, x, y in (os.getenv("SM_STAGE") or ""):gmatch("(%d+),(%d+),(%d+)") do
    stage[#stage + 1] = tonumber(id); stage[#stage + 1] = tonumber(x); stage[#stage + 1] = tonumber(y)
end
stage[#stage + 1] = 0xFF
local STATE_BASE, IDS_BASE = tonumber(os.getenv("SM_OBJECT_STATE")), tonumber(os.getenv("SM_OBJECT_IDS"))
local AUTOSCROLL = tonumber(os.getenv("SM_AUTOSCROLL"))  -- Level_AScrlConfig; cleared so the drag can sweep
local seeded = false
-- Scripted play (SM_INPUT="frames:key+key;...") replaces the drag; SM_SUIT picks Mario's suit.
local script, suit, queue_suit = {}, nil, nil
for count, keys in (os.getenv("SM_INPUT") or ""):gmatch("(%d+):([^;]*)") do
    script[#script + 1] = { tonumber(count), keys }
end
if #script > 0 then suit, queue_suit = number("SM_SUIT"), number("SM_QUEUE_SUIT") end
-- SM_MOVIE=<folder with Input.txt and SaveState.mss, i.e. an unpacked MesenCE movie>: load that savestate (from a
-- CPU exec callback, the only place Mesen allows it) and feed the logged buttons instead of the script, so a
-- human run is replayed with all the usual logs. The headless runner has no movie command.
local movie_dir = os.getenv("SM_MOVIE")
local movie_inputs, movie_state, movie_polls, movie_loaded = {}, nil, 0, false
if movie_dir then
    local handle = assert(io.open(movie_dir .. "/SaveState.mss", "rb")); movie_state = handle:read("a"); handle:close()
    local names = { "up", "down", "left", "right", "start", "select", "b", "a" }
    for line in io.lines(movie_dir .. "/Input.txt") do
        local p1 = line:match("^|..|(........)|")
        if p1 then
            local pressed = {}
            for i = 1, 8 do if p1:sub(i, i) ~= "." then pressed[names[i]] = true end end
            movie_inputs[#movie_inputs + 1] = pressed
        end
    end
end
local waypoints = {}
for x, y in assert(os.getenv("SM_PATH")):gmatch("(%-?%d+),(%-?%d+)") do
    waypoints[#waypoints + 1] = { tonumber(x), tonumber(y) }
end

local ram = emu.memType.nesMemory
local function read(a) return emu.read(a, ram) end
local function write(a, v) emu.write(a, v & 0xFF, ram) end
local function word(a, v) write(a, v); write(a + 1, v >> 8) end

local frame, hooked, target, px, py, captures = 0, nil, 1, nil, nil, 0
local ram_log
local index = assert(io.open(dir .. "/frames.csv", "wb"))
index:write("frame,capture,scroll_x,scroll_y,raster\n")

-- Reactive keys in a script step: "hop" runs and jumps on a fixed rhythm, "auto" runs right and jumps when a live object is 12 to 48
-- pixels ahead (so it stomps instead of walking into it), "firing" taps B, and "star" keeps the
-- star timer full. They only press buttons or hold the game's own star counter; every object and
-- Mario state is then reached by the game's code.
-- SM_START="x,y" puts Mario at that pixel position once, just before the script starts, so a
-- scripted scene can begin next to the thing it needs (a slope, a vine). Position only.
local start_x, start_y = (os.getenv("SM_START") or ""):match("^(%d+),(%d+)$")
local jump_left = 0
local hop_empty, pit_hold = tonumber(os.getenv("SM_HOP_EMPTY")), 0
local last_x, stalled = nil, 0
-- "pswitch" keeps the game's own P-switch timer running, as "star" does the star timer.
-- "shoe" plays against a Goomba in Kuribo's shoe (object $2B): Mario waits under the block it rests on and
-- jumps, which bumps the block and throws the Goomba out; then Mario is put once just above the empty shoe
-- (position only) so that he lands in it. The game's own code does the ejecting and the pickup.
local VAR4, KURIBO = tonumber(os.getenv("SM_VAR4")), tonumber(os.getenv("SM_KURIBO"))
local shoe_jump, shoe_drop_at = 0, -1000
local function shoe(keys, at)
    if read(KURIBO) ~= 0 then return end
    local STATE_AT, IDS_AT = tonumber(os.getenv("SM_OBJECT_STATE")), tonumber(os.getenv("SM_OBJECT_IDS"))
    local mx, my = read(0x75) * 256 + read(0x90), read(0x87) * 256 + read(0xA2)
    for i = 0, 4 do
        if read(STATE_AT + i) == 2 and read(IDS_AT + i) == 0x2B then
            local sx, sy = read(0x76 + i) * 256 + read(0x91 + i), read(0x88 + i) * 256 + read(0xA3 + i)
            if read(VAR4 + i) == 0 then
                if shoe_jump > 0 then shoe_jump = shoe_jump - 1; keys.a = shoe_jump > 0; return end
                if sx > mx + 3 then keys.right = true elseif sx < mx - 3 then keys.left = true end
                if sy < my - 16 and math.abs(sx - mx) < 12 and read(0xD8) == 0 then shoe_jump = 24 end
            elseif at - shoe_drop_at > 90 then
                shoe_drop_at = at
                write(0x90, sx); write(0x75, sx >> 8); write(0xA2, sy - 40); write(0x87, (sy - 40) >> 8)
                write(0xBD, 0); write(0xCF, 0)
            end
            return
        end
    end
end
local function react(keys, names, at)
    if names.shoe then shoe(keys, at) end
    if names.pswitch then write(PSWITCH, 0xF0) end
    if names.firing and at % 10 < 3 then keys.b = true end
    if names.star then write(0x553, 0xFF) end
    -- "hop": run right holding B and press A for 14 of every 24 frames, so Mario jumps again as soon as he lands.
    -- With SM_HOP_EMPTY (the tile id of open sky), a pit within six tiles ahead (bottom row empty) stops the
    -- hopping so that Mario runs up on the ground, and a long jump is held for 40 frames from the last tile before
    -- it. The tile ids are the decoded map's, read from the game's tile memory.
    if names.hop then
        keys.right, keys.b = true, true
        if at % 24 < 14 then keys.a = true end
        if hop_empty then
            local x = read(0x75) * 256 + read(0x90)
            local near = nil
            for dx = 0, 96, 8 do
                local col = (x + dx) // 16
                if read(0x6000 + (col // 16) * 0x1B0 + 26 * 16 + col % 16) == hop_empty then near = dx; break end
            end
            if near then
                keys.a = false
                if near <= 24 and read(0xD8) == 0 and pit_hold == 0 then pit_hold = 40 end
            end
            -- Blocked by a wall, a pipe or a stair for 4 frames: jump.
            stalled = (x == last_x) and stalled + 1 or 0
            last_x = x
            -- A must be let go for a frame before it can start a jump, so the frame that starts a hold presses nothing.
            local fresh = false
            if stalled >= 4 and pit_hold == 0 and read(0xD8) == 0 then pit_hold = 26; fresh = true; stalled = 0 end
            if fresh then keys.a = false
            elseif pit_hold > 0 then keys.a = true; pit_hold = pit_hold - 1 end
        end
    end
    if not names.auto then return end
    keys.right = true
    if jump_left > 0 then
        keys.a = true; jump_left = jump_left - 1
        return
    end
    if read(0xD8) ~= 0 then return end
    local mario = read(0x75) * 256 + read(0x90)
    local STATE_AT, IDS_AT = tonumber(os.getenv("SM_OBJECT_STATE")), tonumber(os.getenv("SM_OBJECT_IDS"))
    for i = 0, 7 do
        if read(STATE_AT + i) == 2 and read(IDS_AT + i) ~= 0 then
            local dx = read(0x76 + i) * 256 + read(0x91 + i) - mario
            if dx > 12 and dx < 48 then jump_left = 14; keys.a = true; return end
        end
    end
end

local presses = { {200, 6, "start"}, {300, 6, "start"}, {620, 4, "right"},
                  {700, 4, "right"}, {780, 4, "up"}, {860, 6, "a"} }
local movie_handle
if movie_dir then
    movie_handle = emu.addMemoryCallback(function()
        if movie_loaded or frame < 10 then return end
        movie_loaded = true
        assert(emu.loadSavestate(movie_state))
        emu.removeMemoryCallback(movie_handle, emu.callbackType.exec, 0x8000, 0xFFFF)
    end, emu.callbackType.exec, 0x8000, 0xFFFF)
end
emu.addEventCallback(function()
    if movie_dir then
        if movie_loaded then
            movie_polls = movie_polls + 1
            emu.setInput(movie_inputs[movie_polls] or {}, 0)
        end
        return
    end
    local keys = emu.getInput(0)
    for name in pairs(keys) do keys[name] = false end
    for _, p in ipairs(presses) do
        if frame >= p[1] and frame < p[1] + p[2] then keys[p[3]] = true end
    end
    if start_x and hooked and frame == hooked + 148 then
        local x, y = tonumber(start_x), tonumber(start_y)
        write(0x90, x); write(0x75, x >> 8); write(0xA2, y); write(0x87, y >> 8)
        write(0xBD, 0); write(0xCF, 0)
    end
    if #script > 0 and hooked and frame >= hooked + 150 then
        local at = hooked + 150
        for _, step in ipairs(script) do
            if frame >= at and frame < at + step[1] then
                local names = {}
                for key in step[2]:gmatch("%a+") do keys[key] = true; names[key] = true end
                react(keys, names, frame - at)
            end
            at = at + step[1]
        end
        if frame >= at then finished_script = true end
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

-- SM_FORCE="object id:state,state,...:frames after load": once the staged copies of that object have
-- spawned, write each of those states into one copy (the game then runs its own code for the state).
local force_id, force_states, force_at = (os.getenv("SM_FORCE") or ""):match("^(%d+):([%d,]+):(%d+)$")
if os.getenv("SM_STAGE") then
    emu.addEventCallback(function()
        if not hooked then return end
        for i, byte in ipairs(stage) do write(objects + i - 1, byte) end
        if force_id and frame == hooked + 90 + tonumber(force_at) then
            local states = {}
            for s in force_states:gmatch("%d+") do states[#states + 1] = tonumber(s) end
            local n = 0
            for slot = 0, 7 do
                if read(STATE_BASE + slot) == 2 and read(IDS_BASE + slot) == tonumber(force_id) then
                    n = n + 1
                    if n > 1 and states[n - 1] then write(STATE_BASE + slot, states[n - 1]) end
                end
            end
        end
    end, emu.eventType.startFrame)
end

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
-- SM_PSWITCH_AT=<frames after the load>: from that frame on, hold the timer at $80 instead, the value the game sets
-- when the switch is stomped. Only this timer is written; what changes on screen is the game's own doing.
-- A scripted run that names "pswitch" in SM_INPUT leaves the timer to the game (a stomped switch must count down).
local pswitch_at = tonumber(os.getenv("SM_PSWITCH_AT"))
local function switched() return pswitch_at and hooked and frame >= hooked + pswitch_at end
if not (os.getenv("SM_INPUT") or ""):find("pswitch", 1, true) then
    emu.addMemoryCallback(function()
        if hooked and not switched() then return 0 end
    end, emu.callbackType.write, PSWITCH)
end
if pswitch_at then
    emu.addEventCallback(function()
        if switched() then write(PSWITCH, 0x80) end
    end, emu.eventType.startFrame)
end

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

-- Optional fresh, same-frame graphics sampling for the World 1-1 composition.
if os.getenv("SM_GRAPHICS") then
    emu.addEventCallback(function()
        if not hooked or frame < hooked + 90 or frame >= hooked + 180 then return end
        local name = string.format("%06d", frame + 1)
        save(name .. "-start-ppu.bin", block(emu.memType.nesPpuMemory, 0, 0x3000))
        save(name .. "-start-palette.bin", block(emu.memType.nesPaletteRam, 0, 32))
    end, emu.eventType.startFrame)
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

-- Optional sprite log (SM_SPRITES=1): every SM_SPRITE_EVERY frames, record the hardware sprites on
-- screen, their palettes and banks, and which game routine or object slot wrote each one.
local sprite_log, sprite_every, screen_every, slot_log, player_log
if os.getenv("SM_SPRITES") then
    sprite_log = assert(io.open(dir .. "/sprites.bin", "wb"))
    sprite_every, screen_every = number("SM_SPRITE_EVERY"), number("SM_SCREEN_EVERY")
    local LOOP, LOOP_END = number("SM_OBJECT_LOOP"), number("SM_OBJECT_LOOP_END")
    local SLOT, IDS = number("SM_SLOT"), number("SM_OBJECT_IDS")
    local BANKS = number("SM_BANKS")             -- PatTable_BankSel
    local HIDE_X, HIDE_Y = number("SM_HVIS"), number("SM_VVIS")  -- Objects_SprHVis, Objects_SprVVis
    -- Object slots (state, id, animation frame) every 6 frames: shows which objects the game ran,
    -- including ones that draw nothing.
    local STATE, FRAMES = number("SM_OBJECT_STATE"), number("SM_OBJECT_FRAME")
    local CANNONS, EVENT = number("SM_CANNON"), number("SM_EVENT")
    slot_log = assert(io.open(dir .. "/slots.csv", "wb"))
    slot_log:write("frame,state0-7,id0-7,frame0-7,cannonfire0-7,levelevent\n")
    emu.addEventCallback(function()
        if not hooked or frame <= hooked + 90 or (frame - hooked) % 6 ~= 0 then return end
        local row = { frame }
        for _, base in ipairs({ STATE, IDS, FRAMES, CANNONS }) do
            local cells = {}
            for i = 0, 7 do cells[#cells + 1] = string.format("%02X", read(base + i)) end
            row[#row + 1] = table.concat(cells, " ")
        end
        row[#row + 1] = string.format("%02X", read(EVENT))
        slot_log:write(table.concat(row, ","), "\n")
    end, emu.eventType.endFrame)
    -- Mario's display frame (Player_Frame) and suit every frame: names the pose Player_Draw wrote.
    local PFRAME, PSUIT = number("SM_PLAYER_FRAME"), number("SM_PLAYER_SUIT")
    player_log = assert(io.open(dir .. "/player.csv", "wb"))
    player_log:write("frame,player_frame,suit,kuribo,flipbits,xvel,inair\n")
    -- Player_FlipBits ($00 face left, $40 face right in the reference), Player_XVel (signed) and Player_InAir.
    local PFLIP, PXVEL, PAIR = number("SM_PLAYER_FLIP"), number("SM_PLAYER_XVEL"), number("SM_PLAYER_INAIR")
    local IN_SHOE = number("SM_KURIBO")
    emu.addEventCallback(function()
        if hooked and frame > hooked + 90 then
            player_log:write(frame, ",", read(PFRAME), ",", read(PSUIT), ",", read(IN_SHOE), ",", read(PFLIP), ",", read(PXVEL), ",", read(PAIR), "\n")
        end
    end, emu.eventType.endFrame)
    local in_loop = false
    emu.addMemoryCallback(function() in_loop = true end, emu.callbackType.exec, LOOP)
    emu.addMemoryCallback(function() in_loop = false end, emu.callbackType.exec, LOOP_END)

    local building, shown = {}, {}
    -- Sprite entries written since the last copy, and object slots whose entries were written over.
    local wrote, damaged = {}, {}
    -- The tile byte of each 4-byte sprite entry identifies who drew it.
    emu.addMemoryCallback(function(address)
        if not hooked then return end
        local index = (address - 0x200) // 4
        if address % 4 ~= 1 then return end
        local pc = emu.getState()["cpu.pc"]
        local rom = emu.convertAddress(pc, ram, emu.cpuType.nes)
        local slot, ident = 0xFF, 0xFF
        if in_loop then
            slot = read(SLOT)
            if slot < 8 then ident = read(IDS + slot) end
        end
        local where = rom and rom.address or 0
        if wrote[index] and wrote[index] < 8 and wrote[index] ~= slot then damaged[wrote[index]] = true end
        wrote[index] = slot
        building[index] = string.pack("<BBI4", slot, ident, where)
    end, emu.callbackType.write, 0x200, 0x2FF)

    -- The sprite buffer is copied to the PPU here; keep the matching owners and banks.
    emu.addMemoryCallback(function()
        if not hooked then return end
        local t = {}
        for i = 0, 63 do t[#t + 1] = building[i] or string.pack("<BBI4", 0xFF, 0xFF, 0) end
        local banks = {}
        for i = 0, 5 do banks[#banks + 1] = string.char(read(BANKS + i)) end
        -- The game's own flags for object columns or rows that are off screen and not drawn.
        local clipped = {}
        for i = 0, 7 do
            local off_screen = (read(HIDE_X + i) ~= 0 or read(HIDE_Y + i) ~= 0) and 1 or 0
            clipped[#clipped + 1] = string.char(off_screen | (damaged[i] and 2 or 0))
        end
        wrote, damaged = {}, {}
        local states = {}
        for i = 0, 7 do states[#states + 1] = string.char(read(STATE + i)) end
        shown = { owners = table.concat(t), banks = table.concat(banks), clipped = table.concat(clipped),
                  states = table.concat(states) }
    end, emu.callbackType.write, 0x4014)

    emu.addEventCallback(function()
        if not hooked or frame <= hooked + 90 or not shown.owners then return end
        local with_screen = (frame - hooked) % screen_every == 0
        if (frame - hooked) % sprite_every ~= 0 and not with_screen then return end
        sprite_log:write(string.pack("<I4B", frame, with_screen and 1 or 0),
            block(emu.memType.nesSpriteRam, 0, 256), block(emu.memType.nesPaletteRam, 0, 32),
            shown.banks, string.char(read(RASTER)), shown.clipped, shown.states, shown.owners)
        if with_screen then sprite_log:write(screen()) end
    end, emu.eventType.endFrame)
end

-- Optional object log (SM_OBJLOG=1): every frame, the camera and each object slot's state, id and
-- position, so that where the game itself places objects can be compared with the decoded lists.
local object_log
if os.getenv("SM_OBJLOG") then
    local STATE, IDS = number("SM_OBJECT_STATE"), number("SM_OBJECT_IDS")
    local OX, OXH, OY, OYH = number("SM_OBJ_X"), number("SM_OBJ_XHI"), number("SM_OBJ_Y"), number("SM_OBJ_YHI")
    object_log = assert(io.open(dir .. "/objects.csv", "wb"))
    object_log:write("frame,camera_x,camera_y,mario_x,mario_y,slots(state:id:x:y)x8\n")
    emu.addEventCallback(function()
        if not hooked then return end     -- from the load itself, so spawn positions are not missed
        local row = { frame, read(0x12) * 256 + read(0xFD), read(0x13) * 256 + read(0xFC),
                      read(0x75) * 256 + read(0x90), read(0x87) * 256 + read(0xA2) }
        for i = 0, 7 do
            row[#row + 1] = string.format("%d:%d:%d:%d", read(STATE + i), read(IDS + i),
                read(OXH + i) * 256 + read(OX + i), read(OYH + i) * 256 + read(OY + i))
        end
        object_log:write(table.concat(row, ","), "\n")
    end, emu.eventType.endFrame)
end

-- SM_HOLD="x,y": keep Mario still at that pixel from the load until the drag starts. Rooms entered this way can drop him
-- into lava before frame 90, and a dead Mario never moves the camera. Position writes only.
local hold_x, hold_y = (os.getenv("SM_HOLD") or ""):match("^(%d+),(%d+)$")
if hold_x then
    emu.addEventCallback(function()
        if not hooked or frame >= hooked + 90 then return end
        local x, y = tonumber(hold_x), tonumber(hold_y)
        write(0x90, x); write(0x75, x >> 8); write(0xA2, y); write(0x87, y >> 8)
        write(0xBD, 0); write(0xCF, 0)
    end, emu.eventType.startFrame)
end

-- Optional watch log (SM_WATCH="addr,addr,..."): those bytes at the end of every frame from the level load.
local watch_log, watched = nil, {}
for address in (os.getenv("SM_WATCH") or ""):gmatch("%d+") do watched[#watched + 1] = tonumber(address) end
if #watched > 0 then
    watch_log = assert(io.open(dir .. "/watch.csv", "wb"))
    watch_log:write("frame," .. table.concat(watched, ",") .. "\n")
    emu.addEventCallback(function()
        if not hooked then return end
        local row = { frame }
        for _, address in ipairs(watched) do row[#row + 1] = read(address) end
        watch_log:write(table.concat(row, ","), "\n")
    end, emu.eventType.endFrame)
end

-- Optional RAM log (SM_RAMLOG=1): the 2 KiB of CPU RAM at the end of every frame from the level load, so
-- that one frame of the game's own object code can be rerun from any recorded state.
if os.getenv("SM_RAMLOG") then
    ram_log = assert(io.open(dir .. "/ram.bin", "wb"))
    emu.addEventCallback(function()
        if not hooked then return end
        ram_log:write(string.pack("<I4", frame), block(ram, 0, 0x800))
    end, emu.eventType.endFrame)
end

-- Optional tile log (SM_TILELOG=1): the tile memory every time it changes, from the level load. Blocks Mario hits and
-- breaks show on the frame the game changes them, not up to SM_EVERY frames later. Records: <I4 frame> + 0x1950 bytes.
local tile_log, tile_last
if os.getenv("SM_TILELOG") then
    tile_log = assert(io.open(dir .. "/tiles.bin", "wb"))
    emu.addEventCallback(function()
        if not hooked or frame < hooked + 90 then return end
        local now = block(ram, 0x6000, 0x1950)
        if now ~= tile_last then
            tile_log:write(string.pack("<I4", frame), now)
            tile_last = now
        end
    end, emu.eventType.endFrame)
end

local function finish(reason)
    index:close()
    if tile_log then tile_log:close() end
    if object_log then object_log:close() end
    if watch_log then watch_log:close() end
    if ram_log then ram_log:close() end
    if sprite_log then sprite_log:close() end
    if slot_log then slot_log:close() end
    if player_log then player_log:close() end
    save("done.txt", reason .. " frames=" .. frame .. " captures=" .. captures .. "\n")
    emu.stop(0)
end

local function step(value, goal)
    if value < goal then return math.min(goal, value + speed) end
    return math.max(goal, value - speed)
end

-- SM_IDLE=<frames>: write no position at all. The level's own code moves Mario (the airship intros run a cutscene that
-- scrolls the camera; dragging him through it killed him, and a dead Mario stops the scroll). The capture then ends this
-- many frames after the load.
local idle = tonumber(os.getenv("SM_IDLE"))
-- Frames after the load before the first capture may be taken. An idle run starts sooner, because a cutscene's camera
-- has already moved on by frame 90.
local first = idle and 30 or 90
-- SM_CAMERA_CAP=<pixels> with SM_VSCROLL=<address of Vert_Scroll>: hold the camera's height at that value or less. The
-- airship intro leaves for the airship once its camera reaches 112; held short of that, its own code keeps scrolling
-- right, so the columns the cutscene never shows can be drawn. Camera and Mario position writes only; the game does not do this.
local camera_cap, VSCROLL = tonumber(os.getenv("SM_CAMERA_CAP")), tonumber(os.getenv("SM_VSCROLL"))
if camera_cap then
    emu.addEventCallback(function()
        if not hooked or frame <= hooked + 30 or read(VSCROLL) < camera_cap then return end
        write(VSCROLL, camera_cap)
        -- Mario hangs still on the anchor, and the camera passing him kills him, which stops the scroll: keep him on screen.
        local x, y = read(0x12) * 256 + read(0xFD) + 96, camera_cap + 96
        write(0x90, x); write(0x75, x >> 8); write(0xA2, y); write(0x87, y >> 8)
        write(0xBD, 0); write(0xCF, 0); write(0x552, 100)
    end, emu.eventType.startFrame)
end
emu.addEventCallback(function()
    if not hooked or frame < hooked + 90 or idle then return end
    if #script > 0 then
        if suit > 0 and frame == hooked + 90 then write(queue_suit, suit + 1) end
        return
    end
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
    if os.getenv("SM_STAR") then write(0x553, 0xFF) end   -- star: the game's own contact kills what Mario touches
    write(0x3EE, 1)                                 -- free vertical scroll
    if AUTOSCROLL then write(AUTOSCROLL, 0) end
end, emu.eventType.startFrame)

local finished_at = nil
emu.addEventCallback(function()
    frame = frame + 1
    if frame > 3000 and not hooked then return finish("level never loaded") end
    if not hooked then return end
    if frame == hooked + 90 then
        save("tile_mem.bin", block(ram, 0x6000, 0x1950))
        save("palette.bin", block(emu.memType.nesPaletteRam, 0, 32))       -- the palette the level was loaded with
        if ram_log then save("sram.bin", block(ram, 0x6000, 0x2000)) end     -- all of WRAM: tile attribute table, spawn flags
        save("loaded.txt", string.format("tileset=%d width=%d vertical=%d\n",
            read(0x70A), read(0x22), read(0x3EF)))
    end
    if frame > hooked + first and (frame - hooked) % every == 0 then
        captures = captures + 1
        local name = string.format("c%03d", captures)
        save(name .. "_screen_rgb.bin", screen())
        save(name .. "_oam.bin", block(emu.memType.nesSpriteRam, 0, 256))
        save(name .. "_mem.bin", block(ram, 0x6000, 0x1950))   -- blocks broken or collected so far
        save(name .. "_pal.bin", block(emu.memType.nesPaletteRam, 0, 32))
        if ram_log then save(name .. "_sram.bin", block(ram, 0x6000, 0x2000)) end
        index:write(string.format("%d,%s,%d,%d,%d\n", frame, name,
            read(0x12) * 256 + read(0xFD), read(0x13) * 256 + read(0xFC), read(RASTER)))
    end
    if finished_script or (movie_dir and movie_polls >= #movie_inputs) then finish("path complete") end
    if idle and frame >= hooked + idle then finish("path complete") end
    if px ~= nil and target == #waypoints and px == waypoints[target][1] and py == waypoints[target][2] then
        finished_at = finished_at or frame
        if frame >= finished_at + 2 * every then finish("path complete") end
    end
end, emu.eventType.endFrame)
