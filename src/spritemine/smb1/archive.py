"""SMB1 actor gallery. Regenerate from the private frame logs."""
from decode import *
import io,base64,collections
from functools import lru_cache
import itertools
dest=out.parent/'Characters'
romhash=sha(out/'source.nes')
assert romhash==json.loads((out.parent/'inventory.json').read_text())['sha256']
clips=[]
runs={}
@lru_cache(maxsize=5)
def samples(name):
 b=(out/name/'extra.bin').read_bytes()
 result=[]
 j=0
 while j<len(b):
  count=b[j];j+=1
  result.append({b[k]:b[k+1:k+193] for k in range(j,j+193*count,193)})
  j+=count*193
 assert j==len(b)
 return result
def actor(name,i,sel):
 fs,_=load(name)
 r=fs[i];prev=fs[i-1];o=r[2048:2304]
 assert prev[512:768]==o
 if sel=='M':
  if all(o[k]>=240 for k in range(4,36,4)):
   assert prev[0x79e] or prev[14]==10
   return Image.new('RGBA',(16,32)),0,[i,None,None,[],prev[0x6d5]]
  im,n,d,rec=decode(name,i)
  assert n>0 and d==0,(name,i,d)
  return im,n,[i,rec['x'],rec['y'],list(range(4,36,4)),prev[0x6d5]]
 if not name.startswith('v2'):
  skip=2 if name=='hit440' else 0
  im,n,d,rec=decode(name,i,True,skip)
  assert n and not d
  return im,n,[i,rec['x'],rec['y'],list(range(rec['slot']+skip*4,rec['slot']+24,4)),prev[22],prev[30]]
 screen=samples(name)[i-250]
 start=prev[0x6e5]
 if isinstance(sel,tuple):
  slot,count=sel;start=prev[0x6e5+slot]
  slots=[(start+k*4)%256 for k in range(count)]
 elif isinstance(sel,str):
  slots=[k for k in screen if o[k+1] in {'shot':(100,101),'burst':(102,103,104),'hammer':(128,129,130,131),'egg':(142,143)}[sel]]
 else:
  slots=[(start+k*4)%256 for k in range(sel)]
 # Ignore blank hardware cells and score digits assigned to the enemy allocation.
 slots=[k for k in slots if o[k+1]!=252 and o[k+1]<246 and o[k]<240]
 assert slots and all(k in screen for k in slots),(i,slots)
 x=min(o[k+3] for k in slots);y=min(o[k] for k in slots)+1
 w=max(o[k+3] for k in slots)+8-x;h=max(o[k] for k in slots)+9-y
 assert w<=112 and h<=112
 im=Image.new('RGBA',(w,h))
 n=0
 for k in sorted(slots):
  sy,t,attr,sx=o[k:k+4]
  for v in range(8):
   row=t*16+(7-v if attr&128 else v)
   for u in range(8):
    shift=u if attr&64 else 7-u
    val=((chrdata[row]>>shift)&1)+2*((chrdata[row+8]>>shift)&1)
    if not val:continue
    pos=(sx+u-x,sy+1+v-y)
    if im.getpixel(pos)[3]:continue
    p=3*(r[-16+4*(attr&3)+val]&63)
    col=rgb[p:p+3];idx=3*(8*v+u)
    assert col==screen[k][idx:idx+3],(name,i,k,t,'pixel')
    n+=1
    im.putpixel(pos,(*col,255))
 assert n
 return im,n,[i,x,y,slots,prev[22],prev[30]]
def valid(name,i,sel):
 try:return actor(name,i,sel)
 except (AssertionError,IndexError):return None
def ranges(name,sel,start=410,end=1000):
 name='v2'+name
 a=[bool(valid(name,i,sel)) for i in range(start,min(end,len(load(name)[0])))]
 ans=[];i=start
 for k,g in itertools.groupby(a):
  n=len(list(g))
  if k and n>1:ans.append((i,i+n-1))
  i+=n
 return ans
def png(im):
 f=io.BytesIO();im.save(f,format='PNG')
 return base64.b64encode(f.getvalue()).decode()
def clip(group,label,action,src,a,b,sel='M',kind='Sequence',note='',base=False):
 name=src if base else 'v2'+src
 if name not in runs:
  d=out/name;r=json.loads((d/'run.json').read_text())
  assert sha(d/'frames.bin')==r['frames']
  for key in ['pixels','extra']:
   if key in r:assert sha(d/(key+'.bin'))==r[key]
  runs[name]=r
 run=runs[name]
 staged=bool(run.get('rules')) or run['suit']!=None or run['enemy']!=None
 items=[]
 n=0
 for i in range(a,b+1):
  im,count,meta=actor(name,i,sel)
  items.append((im,meta));n+=count
 if kind=='Loop':
  for j,(im,_) in enumerate(items):
   nxt,c,_=actor(name,b+1+j,sel)
   assert im.size==nxt.size and im.tobytes()==nxt.tobytes(),(src,action,j)
   n+=c
 w=max(im.width for im,m in items);h=max(im.height for im,m in items)
 cells={};seq=[];track=[];last=(0,0)
 for im,m in items:
  norm=Image.new('RGBA',(w,h));norm.paste(im,((w-im.width)//2,h-im.height))
  key=norm.tobytes()
  if key not in cells:cells[key]=norm
  ix=list(cells).index(key)
  if seq and seq[-1][0]==ix:seq[-1][1]+=1
  else:seq.append([ix,1])
  if m[1]!=None:last=(m[1]+im.width//2,m[2]+im.height)
  track.append(last)
 if kind=='Loop':assert len(cells)>1
 if kind=='Pose':assert len(cells)==1,(src,action,len(cells))
 strip=Image.new('RGBA',(w*len(cells),h))
 for j,im in enumerate(cells.values()):strip.paste(im,(w*j,0))
 clips.append(dict(group=group,actor=label,action=action,src=name,a=a,b=b,kind=kind,note=note,staged=staged,checks=n,w=w,h=h,seq=seq,track=track,meta=[m for im,m in items],png=png(strip)))
def original():
 clip('Mario', 'Small Mario', 'Stand right', 'jump', 255, 274, 'M', 'Pose', base=True)
 clip('Mario', 'Small Mario', 'Walk right', 'walk', 321, 332, 'M', 'Loop', base=True)
 clip('Mario', 'Small Mario', 'Run right', 'run', 320, 325, 'M', 'Loop', base=True)
 clip('Mario', 'Small Mario', 'Jump right', 'jump', 276, 327, 'M', 'Sequence', base=True)
 clip('Mario', 'Small Mario', 'Brake left', 'jump', 405, 416, 'M', 'Pose', base=True)
 clip('Mario', 'Small Mario', 'Walk left', 'run', 426, 437, 'M', 'Loop', base=True)
 clip('Mario', 'Small Mario', 'Stand left', 'jump', 477, 490, 'M', 'Pose', base=True)
 clip('Mario', 'Small Mario', 'Defeat fall', 'walk', 465, 540, 'M', 'Sequence', base=True)
 clip('Mario', 'Super Mario', 'Stand right', 'big', 255, 274, 'M', 'Pose', base=True)
 clip('Mario', 'Super Mario', 'Walk right', 'bigwalk', 321, 332, 'M', 'Loop', base=True)
 clip('Mario', 'Super Mario', 'Run right', 'bigrun', 320, 325, 'M', 'Loop', base=True)
 clip('Mario', 'Super Mario', 'Jump right', 'big', 276, 327, 'M', 'Sequence', base=True)
 clip('Mario', 'Super Mario', 'Brake left', 'big', 405, 416, 'M', 'Pose', base=True)
 clip('Mario', 'Super Mario', 'Walk left', 'bigrun', 426, 437, 'M', 'Loop', base=True)
 clip('Mario', 'Super Mario', 'Stand left', 'big', 477, 490, 'M', 'Pose', base=True)
 clip('Mario', 'Super Mario', 'Crouch', 'duck', 276, 315, 'M', 'Pose', base=True)
 clip('Enemies', 'Goomba', 'Walk', 'walk', 415, 430, 6, 'Loop', base=True)
 clip('Enemies', 'Goomba', 'Flattened', 'hit440', 480, 504, 6, 'Pose', base=True)
 clip('Enemies', 'Green Koopa', 'Walk', 'id00', 415, 430, 6, 'Loop', base=True)
 clip('Enemies', 'Green Koopa', 'Shell', 'shell439', 530, 557, 6, 'Pose', base=True)
 clip('Enemies', 'Red Koopa', 'Walk', 'id01', 423, 438, 6, 'Loop', base=True)
 clip('Enemies', 'Buzzy Beetle', 'Walk', 'id02', 423, 438, 6, 'Loop', base=True)
 clip('Enemies', 'Hammer Bro', 'Step', 'id05', 423, 438, 6, 'Loop', base=True)
 clip('Enemies', 'Paratroopa', 'Wings - right', 'id09', 423, 438, 6, 'Loop', base=True)
 clip('Enemies', 'Cheep Cheep', 'Swim - green', 'id10', 423, 438, 6, 'Loop', base=True)
 clip('Enemies', 'Cheep Cheep', 'Swim - red', 'id11', 423, 438, 6, 'Loop', base=True)
 clip('Enemies', 'Piranha Plant', 'Bite', 'id13', 423, 438, 6, 'Loop', base=True)
 clip('Enemies', 'Paratroopa', 'Wings - left', 'id14', 423, 438, 6, 'Loop', base=True)
 clip('Enemies', 'Red Paratroopa', 'Wings left', 'id15', 423, 438, 6, 'Loop', base=True)
 clip('Enemies', 'Spiny', 'Walk', 'id18', 423, 438, 6, 'Loop', base=True)
 clip('Enemies', 'Blooper', 'Pulse', 'id07', 428, 490, 6, 'Sequence', base=True)
 clip('Enemies', 'Bullet Bill', 'Flight', 'id08', 415, 429, 6, 'Pose', base=True)
