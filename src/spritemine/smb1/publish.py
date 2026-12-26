from catalogue import *
original()
players()
enemies()
more()
m=dict(clips=clips,runs=runs)
assert len(clips)==177
order=['Small Mario','Super Mario','Fire Mario','Transformations','Goomba','Green Koopa','Red Koopa','Buzzy Beetle','Paratroopa','Red Paratroopa','Hammer Bro','Lakitu','Spiny','Piranha Plant','Bullet Bill','Blooper','Cheep Cheep','Podoboo','Bowser','Fireball','Hammer','Spiny egg','Bowser flame','Fire bar','Toad','Princess Peach']
m['clips'].sort(key=lambda c:order.index(c['actor']))
for c in m['clips']:
 c['action']=c['action'].replace(chr(65533),'-')
 if c['action']=='Flight variant - ID 16':c['action']='Wing cycle - ID 16'
 if c['src']=='v2late17' and c['action']=='Return pose':c['note']='In this take ticks 501 and 504 were excluded. See Duck and return for a separate clean capture.'
 if c['src']=='v2special31':c['action']='Long bar - excerpt'
 if c['src']=='v2special27':c['action']='Short bar - excerpt'
 assert c['b']-c['a']+1==sum(v[1] for v in c['seq'])==len(c['track'])==len(c['meta'])
 assert len(c['meta'])==len(set(x[0] for x in c['meta']))
 assert all(len(x[3])==4 for x in c['meta']) if c['action']=='Kicked shell' else True
 if c['action']=='Kicked shell':assert c['w']==16
 if c['actor']=='Piranha Plant' and c['action']=='Hit pose':
  assert (c['w'],c['h'])==(16,24)
  assert all(len(row[3])==6 and list(row[4:])==[13,34] for row in c['meta'])
 img=Image.open(io.BytesIO(base64.b64decode(c['png'])))
 assert img.size==((1+max(k for k,v in c['seq']))*c['w'],c['h'])
 assert img.mode=='RGBA'
assert len(set((c['actor'],c['action']) for c in m['clips']))==len(m['clips'])
assert {x[4] for c in m['clips'] if c['group']=='Mario' for x in c['meta'] if x[3]}==set(range(0,208,8))
m.update(rom=romhash,checks=sum(c['checks'] for c in m['clips']),format='SMB1 private archive 2. Tick 0 is power-on. a,b inclusive. w,h in pixels. seq = [strip cell, ticks]. track = captured screen centre X and bottom Y. meta = [tick, left, top, OAM byte offsets, player table offset or object ID, optional slot 0 state]. For the egg and hatching sequences the child occupies slot 2. Rules = [first, last, RAM address, value]. SHA-256 values. Strip cells are unique, zero-based, in first-use order.')
for c in m['clips']:
 if c['src']=='v2cloud':
  fs=frames(c['src'])
  for a in c['meta']:a[4:]=[fs[a[0]-1][24],fs[a[0]-1][32]]
 if c['src'].startswith('v2') and c['group']=='Projectiles' and c['actor'] in ['Hammer','Fireball']:
  for a in c['meta']:del a[4:]
print(collections.Counter(c['group'] for c in m['clips']),len(m['runs']),m['checks'],sum(not c['staged'] for c in m['clips']))
(out/'archive.json').write_text(json.dumps(m),encoding='utf8')
html=(here/'actors.html').read_text(encoding='utf-8-sig').replace('/*ARCHIVE*/',json.dumps(m,separators=(',',':')))
(dest/'SMB1-Character-Archive.html').write_text(html,encoding='utf8')
