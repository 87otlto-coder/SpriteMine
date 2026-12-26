local dir=os.getenv("SMB_DIR")
local log=assert(io.open(dir.."/frames.bin","wb"))
local n=0
local pixels=assert(io.open(dir.."/pixels.bin","wb"))
local last=0
local extra=assert(io.open(dir.."/extra.bin","wb"))
local function dump(m,count)
 local t={}
 for i=0,count-1 do t[i+1]=string.char(emu.read(i,m)) end
 log:write(table.concat(t))
end
local steps={}
for count,buttons in os.getenv("SMB_PAD"):gmatch("(%d+):([%a+]*)") do
 local keys={}
 for key in buttons:gmatch("%a+") do keys[key]=true end
 for i=1,tonumber(count) do steps[#steps+1]=keys end
end
emu.addEventCallback(function() emu.setInput(steps[n+1] or {},0) end,emu.eventType.inputPolled)
emu.addEventCallback(function()
 dump(emu.memType.nesMemory,2048)
 dump(emu.memType.nesSpriteRam,256)
 dump(emu.memType.nesPaletteRam,32)
 if n>=250 then
  local buf=emu.getScreenBuffer()
  local t={}
  for _,section in ipairs({{4,8},{last,6}}) do
   for j=0,section[2]-1 do
    local index=section[1]+4*j
    local x=emu.read(index+3,emu.memType.nesSpriteRam)
    local y=emu.read(index,emu.memType.nesSpriteRam)+1
    for dy=0,7 do for dx=0,7 do
     local v=buf[1+x+dx+256*(y+dy)] or 0
     t[#t+1]=string.char((v>>16)&255,(v>>8)&255,v&255)
    end end
   end
  end
  pixels:write(table.concat(t))
  local records={}
  for k=4,252,4 do
   local y=emu.read(k,emu.memType.nesSpriteRam)+1
   local x=emu.read(k+3,emu.memType.nesSpriteRam)
   if y<=232 and x<=248 and emu.read(k+1,emu.memType.nesSpriteRam)~=252 then
    local a={string.char(k)}
    for dy=0,7 do for dx=0,7 do
     local v=buf[1+x+dx+256*(y+dy)]
     a[#a+1]=string.char((v>>16)&255,(v>>8)&255,v&255)
    end end
    records[#records+1]=table.concat(a)
   end
  end
  extra:write(string.char(#records),table.concat(records))
 end
 last=emu.read(0x6e5,emu.memType.nesMemory)
 if os.getenv("SMB_SCREEN"):find(","..n..",",1,true) then
  local f=assert(io.open(dir.."/"..n..".rgb","wb"))
  local t={}
  for i,v in ipairs(emu.getScreenBuffer()) do t[i]=string.char((v>>16)&255,(v>>8)&255,v&255) end
  f:write(table.concat(t));f:close()
 end
 n=n+1
 if n>=#steps then log:close();pixels:close();extra:close();emu.stop(0) end
end,emu.eventType.endFrame)
local enemy=tonumber(os.getenv("SMB_ENEMY"))
if enemy then
 emu.addMemoryCallback(function(addr,v)
  if v==6 then return enemy end
 end,emu.callbackType.read,0x9f05)
end
local suit=tonumber(os.getenv("SMB_SUIT"))
if suit then
 emu.addEventCallback(function()
  if n==245 then
   emu.write(0x754,0,emu.memType.nesMemory)
   emu.write(0x756,suit,emu.memType.nesMemory)
  end
 end,emu.eventType.startFrame)
end
local rules={}
for first,final,address,value in os.getenv("SMB_STEPS"):gmatch("(%d+),(%d+),(%d+),(%d+)") do
 rules[#rules+1]={tonumber(first),tonumber(final),tonumber(address),tonumber(value)}
end
emu.addEventCallback(function()
 for _,r in ipairs(rules) do
  if n>=r[1] and n<=r[2] then emu.write(r[3],r[4],emu.memType.nesMemory) end
 end
end,emu.eventType.startFrame)
