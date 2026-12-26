from batch import *
from collections import Counter
tiles={int(r['name'][-2:],16):[x-256 for x in r['tiles']] for r in m['rows'] if r['group']=='Terrain'}
def data(k,w):
 tag='L' if k in (97,100,101) else ''
 d=root/'captures'/f'{w}-{k:02X}{tag}'
 lines=(d/'trace.txt').read_text().splitlines()
 cols=[l.split() for l in lines if l.startswith('C')]
 ends=[int(l.split()[2]) for l in lines if l.startswith('P')]
 pp=(d/'ppu.bin').read_bytes()
 assert len(pp)==len(ends)*2080
 snaps={end:pp[i*2080:i*2080+2080] for i,end in enumerate(ends)}
 return cols,snaps
def compare(cols,snaps,delay=2):
 errors=Counter()
 for i,c in enumerate(cols):
  assert int(c[2])==i
  a=int(c[4],16)-8192
  assert a==128+2*(i%16)+1024*((i//16)%2)
  snap=snaps[min(max(snaps),max(24,i//2*2+2+delay))]
  for j,val in enumerate(bytes.fromhex(c[6])):
   b=a+j*64
   t=[snap[b+o] for o in [0,1,32,33]]
   attr=snap[b//1024*1024+960+(j//2+1)*8+(i%16)//2]>>((j%2)*4+(i%2)*2)&3
   if t!=tiles.get(val):errors['tile']+=1
   if attr!=val//64:errors['attr']+=1
 return errors
if __name__=='__main__':
 for k,w in jobs:
  try:
   cols,snaps=data(k,w)
   print(w,'%02X'%k,len(cols),cols[0][3],cols[-1][5][:6],len(layouts[k]['records'])*2,dict(compare(cols,snaps)),snaps[24][-32:-16].hex())
  except Exception as e:print(w,k,type(e).__name__)
