"""Private, hash-bound SMB1 catalogue. Run with python -B inventory.py."""
import hashlib, json, zipfile
from pathlib import Path
from collections import Counter
import os
out=Path(os.environ['SMB_WORK'])
source=out/'actors'/'source.nes'
sha=lambda b:hashlib.sha256(b).hexdigest()
rom=source.read_bytes()
digest='f61548fdf1670cffefcc4f0b7bdcdd9eaba0c226e3b74f8666071496988248de'
if sha(rom)!=digest: raise ValueError('Unrecognised image. Offsets apply to one ROM only.')
p,c=rom[16:32784],rom[32784:]
rgb=Path(os.environ['SMB_PALETTE']).read_bytes()
assert len(rgb)==192
rows=[]
def add(group,name,offset,size,detail='',status='decoded',**extra):
    block=rom[offset:offset+size]
    assert len(block)==size
    rows.append(dict(group=group,name=name,offset=offset,size=size,sha256=sha(block),detail=detail,status=status,**extra))
types=['Water','Ground','Underground','Castle']
for i in range(512):
    start=i*16
    role='Sprite' if i<256 else 'Background' if start<0x1ec0 else 'Title data' if start<0x1ff0 else 'Terminator / padding'
    add('CHR',f'{role} ${i%256:02X}',32784+start,16,'Pattern table '+str(i//256),'raw',tiles=[i] if start<0x1ec0 else [])
# $88DE reads the four split pointers. Tiles are column-major.
ptr=[p[0xb08+i]+256*p[0xb0c+i]-32768 for i in range(4)]+[0xca4]
for bank,(s,e) in enumerate(zip(ptr,ptr[1:])):
    assert (e-s)%4==0
    for j in range(s,e,4):
        a,b,d,f=p[j:j+4]
        add('Terrain',f'Metatile ${bank*64+(j-s)//4:02X}',16+j,4,f'Background palette {bank}',tiles=[x+256 for x in (a,d,b,f)],pal=bank)
# Indexed loads at $EBAA and $EFDC. Keep table rows distinct from runtime poses.
for name,start,end,width in [('Player',0x6e17,0x6ee7,8),('Enemy',0x673e,0x6840,6)]:
    assert (end-start)%width==0
    for j in range(start,end,width):
        add('Sprite parts',f'{name} row {(j-start)//width:02}',16+j,width,'Tile order only. Runtime flips, palette, visibility and timing unresolved.','candidate',tiles=list(p[j:j+width]),pal=4)
for i in range(27):
    x=p[0x6840+i]
    add('Object lookup',f'Object index ${i:02X}',16+0x6840+i,1,'Special case' if x==255 else f'Base enemy row {x//6}',attributeOffset=16+0x685b+i,attribute=p[0x685b+i])
def vram(data,start,stop):
    i=start
    while data[i]!=stop:
        a=data[i]*256+data[i+1]; flags=data[i+2]; n=flags&63
        assert n and 0x2000<=a<0x4000
        length=1 if flags&64 else n
        values=list(data[i+3:i+3+length])
        yield dict(index=i,address=a,step=32 if flags&128 else 1,values=values*n if flags&64 else values)
        i+=3+length
    return i+1
def stream(data,start,stop):
    commands=[]
    it=vram(data,start,stop)
    while True:
        try: commands.append(next(it))
        except StopIteration as end: return commands,end.value
palettes=[]
i=0xca4
for label in types+['Override A','Override B','Override C','Sprite override']:
    commands,end=stream(p,i,0)
    values=commands[0]['values']
    if len(values)==32: palettes.append(values)
    add('Palettes',label,16+i,end-i,'PPU $%04X'%commands[0]['address'],colors=values)
    i=end
assert i==0xd54
for start,stop,n,names in [(0x752,255,5,['HUD','World introduction','Time up','Game over','Warp zone']),(0xd54,0,7,['Mario thanks','Luigi thanks','Castle message','Ending A','Ending B','Button prompt','World selection'])]:
    i=start
    for label in names:
        commands,end=stream(p,i,stop)
        lines=[]
        for cmd in commands:
            if cmd['address']%1024<960:
                lines.append(''.join('0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ '[x] if x<=36 else f'[{x:02X}]' for x in cmd['values']).strip())
        add('Screens & text',label,16+i,end-i,' / '.join(filter(None,lines)),commands=commands)
        i=end
    assert i in (0x7ed,0xe04)
commands,end=stream(c,0x1ec0,0)
assert end==0x1ff1
add('Screens & text','Title screen writes',32784+0x1ec0,end-0x1ec0,f'{len(commands)} PPU commands. Only the stored writes are included.',commands=commands)
# $9C09 masks bits 5-6, $9C22 indexes separate enemy and terrain tables.
def pointer(base,t,k):
    slot=p[base+t]+k
    assert slot<34
    lo=base+4+slot
    return p[lo]+256*p[lo+34]-32768,[16+lo,16+lo+34]
links={}
bounds=list(p[0x1cb4:0x1cbc])+[36]
for world,(a,b) in enumerate(zip(bounds,bounds[1:]),1):
    stage=1
    for j in range(a,b):
        val=p[0x1cbc+j]; key=val&127
        name=f'{world}-{stage}'+(' entrance' if key==0x29 else '')
        links.setdefault(key,[]).append(name)
        add('World routes',name,16+0x1cbc+j,1,f'Area ${key:02X} / stored ${val:02X}',area=key)
        stage+=key!=0x29
    assert stage==5
for t,count in enumerate([3,22,3,6]):
    for k in range(count):
        key=t*32+k
        for enemy,base in enumerate([0x1d28,0x1ce0]):
            s,ptrs=pointer(base,t,k)
            j=s+(0 if enemy else 2); entries=[]
            while p[j]!=(255 if enemy else 253):
                y=p[j]&15
                length=3 if enemy and y==14 else 2
                entries.append(dict(offset=j+16,bytes=p[j:j+length].hex(),category=('transition' if y==14 else 'page' if y==15 else 'object' if enemy else 'layout command')))
                j+=length
                assert j-s<512
            usage=', '.join(links.get(key,[])) or 'No direct world entry'
            add('Object streams' if enemy else 'Layouts',f'{types[t]} ${key:02X}',16+s,j-s+1,f'{usage} / {len(entries)} records',area=key,pointerOffsets=ptrs,records=entries,header=None if enemy else p[s:s+2].hex())
for group,begin,end in [('Layouts',0x21af,0x2edb),('Object streams',0x1d70,0x21af)]:
    spans=Counter(i for r in rows if r['group']==group for i in range(r['offset']-16,r['offset']-16+r['size']))
    assert set(spans)==set(range(begin,end)) and all(n==1 or (n==2 and p[i]==255) for i,n in spans.items())
assert len(set(r['offset'] for r in rows if r['group']=='Layouts'))==34
assert all(v<492 for r in rows for v in r.get('tiles',[]))
# Literal LDA immediate / STA zero-page signatures, not proof of execution.
assert bytes.fromhex('85fb85fca90085ff85fe85fd85fa') in p[0x7340:0x7370]
for queue in range(0xfa,0x100):
    for bit in range(8):
        signature=bytes([0xa9,1<<bit,0x85,queue])
        sites=[j+16 for j in range(0x72d0) if p.startswith(signature,j)]
        if sites:
            label='Music control' if queue<0xfd else 'Sound effect'
            add('Audio leads',f'{label} ${queue:02X} / ${1<<bit:02X}',sites[0],4,f'{len(sites)} literal write site(s). Unconfirmed use and identity.','candidate',fileOffsets=sites)
manifest=dict(version='smb1-survey/1',source=os.environ['SMB_NAME'],sha256=digest,header=rom[:16].hex(),mapper=0,mirroring='vertical',offsets='Absolute file bytes including header. PPU command index relative to respective PRG or CHR bank.',rgbProfile='MesenCE 2.2.1 2C02 default',rgbSha256=sha(rgb),counts=dict(Counter(r['group'] for r in rows)),pending=['Runtime poses and animation timing','Full level rendering and transitions','Sound effects and music cue metadata','Bridge playback'],rows=rows)
out.mkdir(exist_ok=True)
(out/'inventory.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
print(manifest['counts'])
view=dict(manifest,patterns=list(c[:0x1ec0]),rgb=['#'+rgb[i:i+3].hex() for i in range(0,192,3)],palettes=palettes)
template=Path(__file__).with_name('viewer.html').read_text(encoding='utf-8-sig')
(out/'SMB1.html').write_text(template.replace('/*DATA*/',json.dumps(view,separators=(',',':'))),encoding='utf8')
