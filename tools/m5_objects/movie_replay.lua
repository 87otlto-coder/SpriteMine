-- Replay a human run (a MesenCE movie, unpacked to Input.txt + SaveState.mss) in the headless test runner and
-- log what enemy_check.py needs: CPU RAM every frame (ram.bin), the object table (objects.csv), and WRAM
-- snapshots (sram.bin at the start, then <name>_sram.bin with frames.csv). Frame numbers count the controller
-- polls since the savestate was loaded, i.e. movie frames. Mesen has no movie command in the test runner,
-- so the savestate is loaded from an exec callback and the inputs are fed from the log with emu.setInput.
-- Everything written under SM_DIR is game data and stays private.
local dir = assert(os.getenv("SM_DIR"))
local movie = assert(os.getenv("SM_MOVIE"))
local function number(name) return assert(tonumber(os.getenv(name)), name) end
local STATE, IDS = number("SM_OBJ_STATE"), number("SM_OBJ_IDS")
local OX, OXH, OY, OYH = number("SM_OBJ_X"), number("SM_OBJ_XHI"), number("SM_OBJ_Y"), number("SM_OBJ_YHI")
local EVERY = number("SM_EVERY")
local ram = emu.memType.nesMemory
local function read(a) return emu.read(a, ram) end
local function block(base, count)
    local t = {}
    for i = 0, count - 1 do t[#t + 1] = string.char(read(base + i)) end
    return table.concat(t)
end

local file = assert(io.open(movie .. "/SaveState.mss", "rb")); local state = file:read("a"); file:close()
local names = { "up", "down", "left", "right", "start", "select", "b", "a" }
local inputs = {}
for line in io.lines(movie .. "/Input.txt") do
    local p1 = line:match("^|..|(........)|")
    if p1 then
        local keys = {}
        for i = 1, 8 do if p1:sub(i, i) ~= "." then keys[names[i]] = true end end
        inputs[#inputs + 1] = keys
    end
end

local function save(name, data) local h = assert(io.open(dir .. "/" .. name, "wb")); h:write(data); h:close() end
local ram_log = assert(io.open(dir .. "/ram.bin", "wb"))
local objects = assert(io.open(dir .. "/objects.csv", "wb"))
local index = assert(io.open(dir .. "/frames.csv", "wb"))
objects:write("frame,camera_x,camera_y,mario_x,mario_y,slots(state:id:x:y)x8\n")
index:write("frame,capture\n")

local frames, polls, started, handle = 0, 0, false, nil
handle = emu.addMemoryCallback(function()
    if started or frames < 10 then return end
    started = true
    assert(emu.loadSavestate(state))
    emu.removeMemoryCallback(handle, emu.callbackType.exec, 0x8000, 0xFFFF)
    save("sram.bin", block(0x6000, 0x2000))     -- the state the movie starts from (frame 0)
end, emu.callbackType.exec, 0x8000, 0xFFFF)

emu.addEventCallback(function()
    if not started then return end
    polls = polls + 1
    emu.setInput(inputs[polls] or {}, 0)
end, emu.eventType.inputPolled)

emu.addEventCallback(function()
    frames = frames + 1
    if not started or polls == 0 then return end
    local row = { polls, read(0x12) * 256 + read(0xFD), read(0x13) * 256 + read(0xFC),
                  read(0x75) * 256 + read(0x90), read(0x87) * 256 + read(0xA2) }
    for i = 0, 7 do
        row[#row + 1] = string.format("%d:%d:%d:%d", read(STATE + i), read(IDS + i),
            read(OXH + i) * 256 + read(OX + i), read(OYH + i) * 256 + read(OY + i))
    end
    objects:write(table.concat(row, ","), "\n")
    ram_log:write(string.pack("<I4", polls), block(0, 0x800))
    if polls % EVERY == 0 then
        local name = string.format("c%04d", polls)
        save(name .. "_sram.bin", block(0x6000, 0x2000))
        index:write(polls, ",", name, "\n")
    end
    if polls >= #inputs then
        ram_log:close(); objects:close(); index:close()
        save("done.txt", "path complete frames=" .. polls .. "\n")
        emu.stop(0)
    end
end, emu.eventType.endFrame)
