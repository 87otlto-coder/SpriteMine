from atlas import *
import re
html=(root/'SMB1-Environment-Archive.html').read_text(encoding='utf8')
db=json.loads(re.search(r'id="data">(.*?)</script>',html)[1])
assert db['rom']==sha(rom)
assert len(db['rows'])==60
assert len({r['area'] for r in db['rows']})==34
@lru_cache(None)
def pattern(t,p):
 start=32784+4096+t*16
 raw=source[start:start+16]
 return b''.join(rgb[q*3:q*3+3] for a,b in zip(raw[:8],raw[8:]) for bit in range(7,-1,-1)
   for q in [p[((b>>bit)&1)*2+((a>>bit)&1)]])
source=rom.read_bytes()
pixels=0
for row in db['rows']:
 k,w=int(row['area'],16),int(row['stage'][0])
 cols,snaps=get(k,w)
 raw=base64.b64decode(db['assets'][row['key']],validate=True)
 assert hashlib.sha256(raw).hexdigest()==row['key']
 img=Image.open(BytesIO(raw))
 assert img.size==(row['width'],208)
 pal=snaps[24][2048:2064]
 for x in range(0,img.width,8):
  tx=x//8+32*row['page']
  snap=snaps[min(max(snaps),max(24,tx//4*2+4))]
  base=1024*((tx//32)%2)
  for y in range(4,30):
   t=snap[base+32*y+tx%32]
   attr=snap[base+960+8*(y//4)+tx%32//4]
   p=4*((attr>>((y&2)*2+(tx&2)))&3)
   v=8*y-32
   assert img.crop((x,v,x+8,v+8)).tobytes()==pattern(t,pal[:1]+pal[p+1:p+4]),(row,x,y)
   pixels+=64
print('Verified embedded pixels',pixels)
