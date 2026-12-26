from run import *
from PIL import Image
from functools import lru_cache
chrdata=(out/'source.nes').read_bytes()[32784:]
rgb=Path(os.environ['SMB_PALETTE']).read_bytes()
@lru_cache(maxsize=3)
def load(name):
 return frames(name),(out/name/'pixels.bin').read_bytes()
def decode(name,i,enemy=False,skip=0):
 fs,screens=load(name)
 r=fs[i];prev=fs[i-1]
 assert r[2048:2304]==prev[512:768]
 start=prev[0x6e5] if enemy else 4
 n=6 if enemy else 8
 a=r[2048+start:2048+start+4*n]
 x0,y0=a[4*skip+3],a[4*skip]+1-8*(skip//2)
 img=Image.new('RGBA',(16,n*4))
 diff=total=0
 for j in range(skip,n):
  y,t,attr,x=a[j*4:j*4+4]
  for v in range(8):
   row=16*t+(7-v if attr&128 else v)
   for u in range(8):
    shift=u if attr&64 else 7-u
    val=((chrdata[row]>>shift)&1)+2*((chrdata[row+8]>>shift)&1)
    if not val: continue
    assert x+u<256 and y+1+v<240
    p=3*(r[-16+4*(attr&3)+val]&63)
    color=rgb[p:p+3]
    q=3*(((i-250)*14+(8 if enemy else 0)+j)*64+8*v+u)
    total+=1
    diff+=color!=screens[q:q+3]
    img.putpixel((x-x0+u,y+1-y0+v),(*color,255))
 return img,total,diff,dict(frame=i,x=x0,y=y0,slot=start,oam=a.hex(),palette=r[-16:].hex(),objectId=prev[22] if enemy else None)
