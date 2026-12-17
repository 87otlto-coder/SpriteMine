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
local tail = tonumber(os.getenv("SM_TAIL") or "240")     -- frames logged after the keys are let go
-- SM_TAP=<frames>: press A again every that many frames and keep up held, which is how Mario swims upward
local tap = tonumber(os.getenv("SM_TAP") or "")
-- SM_WATCH="name=address;name=address": the bytes logged every frame
local watched = {}
for name, address in (os.getenv("SM_WATCH")):gmatch("([%w_]+)=(%d+)") do
    watched[#watched + 1] = { name, tonumber(address) }
end

-- SM_STAR (retry mode): hold the star timer, as tools/m5_objects/star_bot.py does, and drag the player to the
-- start position instead of teleporting him, so that the camera follows. Autoscroll is switched off.
local star = os.getenv("SM_STAR")
local STAR_HELD = os.getenv("SM_STAR_HELD")   -- stages only: hold the star so that nothing in the level can end them
local AUTOSCROLL = tonumber(os.getenv("SM_AUTOSCROLL") or "")
local SPEED, HOLD_X, HIGH = 2, 32, 200
local px, py, target = nil, nil, 1

-- SM_STAGES="x,y,keys,until;...": things to do before the probe itself, each starting with the player put at x,y
-- with the keys held. keys are joined by "+" ("-" for none). until is what ends the stage:
--   junction  the game has started and completed its own junction into another area (SM_JCT: Level_JctCtl)
--   switch    the game has set the P-switch timer (SM_PSWITCH: Level_PSwitchCnt)
--   <number>  that many frames
--   walk      the player has been dragged there (at SM_STAGE_DRAG), so the camera scrolled past what lies between
--             and the game spawned those objects as it would in play
-- SM_STAGE_DRAG=<pixels per frame>: after the stages (or with none), drag the player from where he is to
-- SM_PX,SM_PY instead of teleporting, so that the camera follows (vertical levels need this).
local stages = {}
for x, y, keys, ends in (os.getenv("SM_STAGES") or ""):gmatch("(%d+),(%d+),([%a%+%-]+),(%w+)") do
    local held = {}
    for key in keys:gmatch("%a+") do held[key] = true end
    stages[#stages + 1] = { x = tonumber(x), y = tonumber(y), keys = held, ends = ends }
end
local JCT, PSWITCH = tonumber(os.getenv("SM_JCT") or ""), tonumber(os.getenv("SM_PSWITCH") or "")
local STAGE_DRAG = tonumber(os.getenv("SM_STAGE_DRAG") or "")
local stage, stage_at, stage_seen, stages_done = 0, nil, false, nil
local drag_x, drag_y = nil, nil

-- SM_LIFT=<pixels per frame>: once placed and the keys are down, raise the player (position only) by up to 48 pixels,
-- which is how a ceiling pipe is met where there is nothing to jump from.
local LIFT = tonumber(os.getenv("SM_LIFT") or "")
local PIPE_MOVE
for _, w in ipairs(watched) do if w[1] == "Level_PipeMove" then PIPE_MOVE = w[2] end end

-- SM_RIDE (autoscroll levels): leave the level's autoscroll running, keep the player on screen until the
-- entrance has scrolled into view, then drop him on it. SM_CAMERA is the address of Horz_Scroll, SM_CAMERA_HI
-- of Horz_Scroll_Hi.
local ride = os.getenv("SM_RIDE")
local CAMERA, CAMERA_HI = tonumber(os.getenv("SM_CAMERA") or ""), tonumber(os.getenv("SM_CAMERA_HI") or "")
local RIDE_LIMIT = tonumber(os.getenv("SM_RIDE_LIMIT") or "9000")

local ram = emu.memType.nesMemory
local function read(a) return emu.read(a, ram) end
local function write(a, v) emu.write(a, v & 0xFF, ram) end
local function word(a, v) write(a, v); write(a + 1, v >> 8) end

local frame, hooked, placed = 0, nil, nil
local log = assert(io.open(dir .. "/probe.csv", "wb"))
local header = { "frame", "placed" }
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
    local since, held = placed, keys_held
    if stage > 0 and not stages_done then since, held = stage_at, stages[stage].keys end
    if since and frame >= since + 10 and frame < since + 10 + hold_frames then
        -- doors and jumps react to a new press made on the ground, so up and A are released every so often
        local released = (frame - since - 10) % 40 >= 30
        for key in pairs(held) do keys[key] = not (released and (key == "up" or key == "a")) end
        if tap and held.a then
            keys.a = (frame - since - 10) % tap < tap // 2
            if held.up then keys.up = true end
        end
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
local function put(x, y)
    write(0x90, x); write(0x75, x >> 8)
    write(0xA2, y & 0xFF); write(0x87, y >> 8)
    write(0xBD, 0); write(0xCF, 0)
end

local function step(value, goal)
    if value < goal then return math.min(goal, value + SPEED) end
    return math.max(goal, value - SPEED)
end

-- One frame of dragging the player from where he is towards x,y; true once he is there.
local function drag_to(x, y)
    if not drag_x then drag_x, drag_y = read(0x75) * 256 + read(0x90), read(0x87) * 256 + read(0xA2) end
    local function toward(value, goal)
        if value < goal then return math.min(goal, value + STAGE_DRAG) end
        return math.max(goal, value - STAGE_DRAG)
    end
    drag_x, drag_y = toward(drag_x, x), toward(drag_y, y)
    write(0x552, 100); write(0x553, 0xFF); write(0x3EE, 1)
    put(drag_x, drag_y)
    return drag_x == x and drag_y == y
end

emu.addEventCallback(function()
    if star and hooked then
        write(0x553, 0xFF)
        if AUTOSCROLL then write(AUTOSCROLL, 0) end
    end
    if LIFT and placed and frame >= placed + 10 and read(PIPE_MOVE) == 0 then
        local raised = math.min((frame - placed - 10) * LIFT, 48)
        write(0x553, 0xFF); write(0x552, 100)
        put(start_x, start_y - raised)
    end
    if not hooked or placed then return end
    if #stages > 0 or STAGE_DRAG then
        if STAR_HELD then write(0x553, 0xFF); write(0x552, 100) end
        if stage == 0 and #stages > 0 then
            if frame == hooked + 90 then
                stage, stage_at = 1, frame
                if stages[1].ends ~= "walk" then put(stages[1].x, stages[1].y) end
            end
        elseif stages_done or (#stages == 0 and frame >= hooked + 90) then
            if not STAGE_DRAG then
                if frame >= stages_done + 90 then put(start_x, start_y); placed = frame end
                return
            end
            if drag_to(start_x, start_y) then placed = frame end
        elseif stage > 0 and stages[stage].ends == "walk" then
            stages[stage].arrived = drag_to(stages[stage].x, stages[stage].y)
        end
        return
    end
    if ride then
        if frame < hooked + 90 then return end
        write(0x553, 0xFF); write(0x552, 100)
        local camera = read(CAMERA_HI) * 256 + read(CAMERA)
        if camera + 176 >= start_x then put(start_x, start_y); placed = frame
        else put(camera + 96, math.min(start_y, 112)) end
        return
    end
    if not star then
        if frame == hooked + 90 then put(start_x, start_y); placed = frame end
        return
    end
    write(0x552, 100)
    write(0x3EE, 1)                     -- free vertical scroll while being dragged
    local high = math.min(start_y, HIGH)
    if frame < hooked + 90 then put(HOLD_X, HIGH); return end
    if not px then px, py = HOLD_X, HIGH end
    local way = { { HOLD_X, high }, { start_x, high }, { start_x, start_y } }
    local goal = way[target]
    px, py = step(px, goal[1]), step(py, goal[2])
    put(px, py)
    if px == goal[1] and py == goal[2] then
        if target < #way then target = target + 1 else placed = frame end
    end
end, emu.eventType.startFrame)

local ended_at = nil
emu.addEventCallback(function()
    frame = frame + 1
    if frame > 3000 and not hooked then return finish("level never loaded") end
    if not hooked then return end
    if stage > 0 and not stages_done then
        local current, over = stages[stage], false
        if current.ends == "junction" then
            if read(JCT) ~= 0 then stage_seen = true elseif stage_seen then over = true end
        elseif current.ends == "walk" then
            over, stage_at = current.arrived == true, frame      -- a long walk is not a stuck step
        elseif current.ends == "switch" then
            over = read(PSWITCH) ~= 0
        else
            over = frame >= stage_at + tonumber(current.ends)
        end
        if over then
            drag_x, drag_y = nil, nil
            if stage == #stages then stages_done = frame
            else
                stage, stage_at, stage_seen = stage + 1, frame, false
                if stages[stage].ends ~= "walk" then put(stages[stage].x, stages[stage].y) end
            end
        elseif frame >= stage_at + 10 + hold_frames + 240 then
            return finish("probe incomplete: step " .. stage .. " before the entrance never finished (" .. current.ends .. ")")
        end
    end
    if ride and not placed and frame >= hooked + RIDE_LIMIT then
        return finish("probe incomplete: the entrance never scrolled into view")
    end
    local row = { frame, placed and 1 or 0 }
    for _, w in ipairs(watched) do row[#row + 1] = read(w[2]) end
    log:write(table.concat(row, ","), "\n")
    if frame >= placed + 10 + hold_frames + tail then finish("probe complete") end
end, emu.eventType.endFrame)
