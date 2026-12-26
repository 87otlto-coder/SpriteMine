from check import *
from PIL import Image,ImageDraw
from functools import lru_cache
chrdata=rom.read_bytes()[32784:]
rgb=Path(os.environ['SMB_PALETTE']).read_bytes()
assert hashlib.sha256(rgb).hexdigest()==m['rgbSha256']
@lru_cache(None)
def tile(idx,pal):
 pixels=[]
 for y in range(8):
  row=idx*16+y
  for s in reversed(range(8)):
   val=(chrdata[row]>>s&1)+2*(chrdata[row+8]>>s&1)
   off=3*pal[val];pixels.append(rgb[off:off+3])
 return Image.frombytes('RGB',(8,8),b''.join(pixels))
def get(k,w):
 return data(k,w)
def paint(k,w):
 cols,snaps=get(k,w)
 assert len(cols)==width(k) and int(cols[0][3],16)==k
 assert int(cols[-1][5][4:6],16)==len(layouts[k]['records'])*2
 assert not compare(cols,snaps)
 pal=snaps[24][-32:-16]
 im=Image.new('RGB',(len(cols)*16,208))
 for i,c in enumerate(cols):
  for y,v in enumerate(bytes.fromhex(c[6])):
   colors=pal[:1]+pal[4*(v>>6)+1:4*(v>>6)+4]
   for j,t in enumerate(tiles[v]):
    im.paste(tile(t+256,colors),(16*i+8*(j%2),16*y+8*(j//2)))
 return im
if __name__=='__main__':
 canvas=Image.new('RGB',(1250,34*43),'#2b353f')
 dr=ImageDraw.Draw(canvas)
 for row,k in enumerate(layouts):
  w=next(w for n,w in jobs if n==k)
  dr.text((0,row*43),f'{w}-{k:02X}',fill='white')
  try:im=paint(k,w)
  except Exception as e:print(w,k,type(e).__name__,e);continue
  canvas.paste(im.resize((im.width*40//208,40),Image.Resampling.BOX),(42,row*43))
 canvas.save(root/'audit.png')
