from render import *
from io import BytesIO
import base64

objects={r['area']:r['records'] for r in m['rows'] if r['group']=='Object streams'}
names=['Grassland','Underground · Warp Zone','Treetops','Castle',
       'Grassland','Underwater','Bridges','Castle',
       'Nightfall','Night run','Treetops at night','Castle',
       'Grassland','Underground · Warp Zone','Mushroom platforms','Looping castle',
       'Grassland','High pipes','Treetops','Castle',
       'Nightfall','Pipe field','Snowy treetops','Castle',
       'Grassland','Underwater','Bridges','Looping castle',
       'Long run','Grassland','Castle walls','Final castle · Pipe maze']
special={0:'Underwater bonus',2:'Underwater passage',37:'Surface exit',43:'Cloud bonus',
         47:'Sky Warp Zone',52:'Cloud bonus',66:'Coin room'}
def entries():
 for r in routes:
  stage=r['name'][:3]
  w=int(stage[0])
  k=r['area']
  if k==41:
   yield stage,k,0,'Link','Pipe entrance',r['offset']
   continue
  yield stage,k,0,'Level',names[(w-1)*4+int(stage[-1])-1],r['offset']
  for rec in objects[k]:
   if rec['category']!='transition':continue
   _,dest,v=bytes.fromhex(rec['bytes'])
   dest&=127
   page=v&31
   if (v>>5)+1!=w or dest==k:continue
   label=special[dest]
   if dest==66:label+=' '+str(page//2+1)
   yield stage,dest,page,('Link' if dest in (2,37) else 'Bonus'),label,rec['offset']

def build():
 pics={pair:paint(*pair) for pair in jobs}
 rows=[]
 assets={}
 used=set()
 for stage,k,page,kind,label,offset in entries():
  pair=k,int(stage[0])
  used.add(pair)
  im=pics[pair]
  left=page*256
  # The coin-room drain extends one metatile into the following screen.
  right={41:256,66:left+272}.get(k,im.width)
  assert left<right<=im.width
  png=BytesIO()
  im.crop((left,0,right,208)).save(png,'PNG',optimize=True)
  buf=png.getvalue()
  key=hashlib.sha256(buf).hexdigest()
  assets[key]=base64.b64encode(buf).decode()
  rows.append(dict(stage=stage,area=f'{k:02X}',page=page,kind=kind,label=label,
                   offset=offset,width=right-left,key=key))
 assert used==set(jobs) and {k for k,w in used}==set(layouts)
 assert Counter(r['kind'] for r in rows)=={'Level':32,'Link':9,'Bonus':19}
 assert len(set(r['stage'] for r in rows if r['kind']=='Level'))==32
 assert {r['page'] for r in rows if r['area']=='42'}=={0,2,4,6,8}
 archive=dict(rows=rows,assets=assets,rom=m['sha256'],palette=m['rgbSha256'])
 (root/'atlas.json').write_text(json.dumps(archive),encoding='utf8')
 path=root/'SMB1-Environment-Archive.html'
 html=(here/'atlas.html').read_text(encoding='utf-8-sig').replace('__DATA__',json.dumps(archive,separators=(',',':')))
 path.write_text(html,encoding='utf8')
 print(path,path.stat().st_size,len(assets),len(jobs),sum(im.width//16 for im in pics.values()))
if __name__=='__main__':build()
