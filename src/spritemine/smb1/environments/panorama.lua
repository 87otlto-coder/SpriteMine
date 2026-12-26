local dir=os.getenv("LV_DIR")
local id=tonumber(os.getenv("LV_ID"))
local world=tonumber(os.getenv("LV_WORLD"))
local width=tonumber(os.getenv("LV_WIDTH"))
local f=assert(io.open(dir.."/trace.txt","w"))
local g=assert(io.open(dir.."/ppu.bin","wb"))
local n,seen,last=0,0,0
local mem=emu.memType.nesMemory
local function r(a) return emu.read(a,mem) end
local function w(a,v) emu.write(a,v,mem) end
local function block(a,l,m)
 local b={}
 for j=a,a+l-1 do b[#b+1]=string.char(emu.read(j,m or mem)) end
 return table.concat(b)
end
local function hex(a,l) return (block(a,l):gsub(".",function(s)return string.format("%02x",string.byte(s))end)) end
emu.addEventCallback(function() emu.setInput({start=n>=60 and n<65},0) end,emu.eventType.inputPolled)
emu.addMemoryCallback(function(addr,v)
 if n>=59 then return id end
end,emu.callbackType.read,0x9cbc,0x9cdf)
emu.addMemoryCallback(function()
 if n>=59 then w(0x75f,world-1) end
end,emu.callbackType.exec,0x9c13)
emu.addMemoryCallback(function()
 if n<65 then return end
 local col=r(0x725)*16+r(0x726)
 if r(0x71f)%2==1 then
  f:write(string.format("C %d %d %02x %s %s %s %s\n",n,col,r(0x750),hex(0x720,2),hex(0x72a,9),hex(0x6a1,13),hex(0x740,6)))
  seen=col+1
 end
end,emu.callbackType.exec,0x88ae)
emu.addMemoryCallback(function()
 if n>230 and r(0x71f)==0 then
  if seen>last then
   f:write(string.format("P %d %d\n",n,seen))
   g:write(block(0x2000,2048,emu.memType.nesPpuMemory),block(0,32,emu.memType.nesPaletteRam))
   last=seen
  end
  if seen<width then w(0x73d,32) end
 end
end,emu.callbackType.exec,0xaf6f)
emu.addEventCallback(function()
 if n>230 then
  if id==97 or id==100 or id==101 then w(0x745,0) end
  w(0xe9,0x7b);w(0xea,0x9f);w(14,8);w(0x86,40);w(0x6d,0);w(0xce,104);w(0xb5,1);w(0x9f,0);w(0x79e,8)
 end
end,emu.eventType.startFrame)
emu.addEventCallback(function()
 if n%60==0 then f:write(string.format("T %d %d %d %d %d %d %d %d\n",n,r(0x770),r(0x75f),r(0x750),r(0x71f),r(0x73d),r(14),seen)) end
 if n>230 and seen>last and r(0x71f)==0 and r(0x773)~=6 then
  f:write(string.format("P %d %d\n",n,seen))
  g:write(block(0x2000,2048,emu.memType.nesPpuMemory),block(0,32,emu.memType.nesPaletteRam))
  last=seen
 end
 n=n+1
 if n>width*6+400 or (last>=width and n>250) then f:close();g:close();emu.stop(0) end
end,emu.eventType.endFrame)
