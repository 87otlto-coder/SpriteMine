local dir=os.getenv("TV_DIR")
local f=assert(io.open(dir.."/frames.bin","wb"))
local n=0
local interval=tonumber(os.getenv("TV_INTERVAL"))
local steps={}
for count,buttons in os.getenv("TV_PAD"):gmatch("(%d+):([%a+]*)") do
 local keys={}
 for key in buttons:gmatch("%a+") do keys[key]=true end
 for i=1,tonumber(count) do steps[#steps+1]=keys end
end
local function dump(m,a,count)
 local t={}
 for i=0,count-1 do t[i+1]=string.char(emu.read(a+i,m)) end
 f:write(table.concat(t))
end
local rules={}
for a,b,c,d in os.getenv("TV_RAM"):gmatch("(%d+),(%d+),(%d+),(%d+)") do
 rules[#rules+1]={tonumber(a),tonumber(b),tonumber(c),tonumber(d)}
end
emu.addEventCallback(function()
 for _,r in ipairs(rules) do if n>=r[1] and n<=r[2] then emu.write(r[3],r[4],emu.memType.nesMemory) end end
end,emu.eventType.startFrame)
emu.addEventCallback(function() emu.setInput(steps[n+1] or {},0) end,emu.eventType.inputPolled)
emu.addEventCallback(function()
 dump(emu.memType.nesMemory,0,256)
 dump(emu.memType.nesSpriteRam,0,256)
 dump(emu.memType.nesPaletteRam,0,32)
 if n%interval==0 then
  local fp=assert(io.open(dir.."/"..n..".rgb","wb"))
  local t={}
  for i,v in ipairs(emu.getScreenBuffer()) do t[i]=string.char((v>>16)&255,(v>>8)&255,v&255) end
  fp:write(table.concat(t));fp:close()
  dump(emu.memType.nesPpuMemory,0,8192)
  dump(emu.memType.nesPpuMemory,8192,2048)

 end
 n=n+1
 if n>=#steps then f:close();emu.stop(0) end
end,emu.eventType.endFrame)
