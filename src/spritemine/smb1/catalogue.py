from archive import *
def players():
 for s,label in [('m','Small Mario'),('s','Super Mario'),('f','Fire Mario')]:
  def add(action,src,a,b,kind='Sequence',note=''):
   clip('Mario',label,action,s+src,a,b,'M',kind,note)
  if s=='f':
   add('Stand right','jumpR',255,274,'Pose')
   add('Stand left','sitL',329,340,'Pose')
   add('Walk right','irewalk',321,332,'Loop')
   add('Walk left','walkL',343,354,'Loop')
   add('Run right','left',316,321,'Loop')
   add('Brake left','left',362,380,'Pose')
   add('Jump right','jumpR',276,327)
   add('Crouch right','ireduck',276,300,'Pose')
  if s!='m':
   add('Crouch left','sitL',342,375,'Pose')
   add('Crouch jump','crawl',296,351)
  add('Run left','left',416,421,'Loop')
  add('Brake right','turn',304,310,'Pose')
  add('Jump left','jumpL',326,377)
  add('Fall','drop',276,300)
  add('Swim cycle','swimloop',320,343,'Loop','Staged sustained stroke with held swim timer.')
  add('Swim right','swimR',276,352)
  add('Swim left','swimleft',276,347)
  add('Climb up - left','climbL',285,300,'Loop')
  add('Climb down - left','climbL',337,344,'Loop')
  add('Climb up - right','vineR',285,300,'Loop')
  add('Climb down - right','vineR',345,352,'Loop')
  add('Flagpole slide','pole',271,316)
  add('Pole turn and release','pole',350,405)
  add('Pipe entry - down','pipe',276,306,'Sequence','Visible travel only. No pipe mask or scenery.')
  add('Pipe entry - side','in',276,304,'Sequence','Player layer during the side-entry routine.')
  add('Pipe exit - up','emerge',276,323,'Sequence','Player layer during the rise. No pipe mask.')
  add('Star power','star',321,344,'Loop','Rapid palette changes. Playback starts paused.')
 for action,src,a,b in [('Throw right','fire',320,341),('Throw left','throwleft',335,355),('Running throw right','fire',424,443),('Running throw left','fireL',310,343),('Jump throw right','fire',469,525),('Jump throw left','throwleft',376,426),('Underwater throw','waterfire',287,321)]:
  clip('Mario','Fire Mario',action,src,a,b)
 for action,src,a,b in [('Mushroom growth','grow',272,333),('Fire Flower','flower',272,345),('Fire damage','firewalk',458,525),('Super damage','bigwalk',458,525)]:
  clip('Mario','Transformations',action,src,a,b,note='Damage includes hidden OAM ticks. Colour changes and flicker start paused.' if 'damage' in action else 'Staged power-up transition. The game advances the animation.',base=src=='bigwalk')
def more():
 clip('Enemies','Bullet Bill','Stomp defeat','bl410x158',416,438,6)
 clip('Enemies','Bullet Bill','Star hit','blstar',446,501,6)
 clip('Enemies','Bullet Bill','Travel','blplain',405,431,6)
 clip('Enemies','Lakitu','Duck and return','ice',470,525,6,note='Separate elevated staging with the second enemy slot cleared during release. All displayed ticks passed.')

 for label,src,a,b in [('Green Koopa','starwalk0',470,485),('Red Koopa','starwalk1',469,485),('Goomba','starwalk6',471,484),('Buzzy Beetle','starhit2',447,479),('Hammer Bro','starhit5',453,499),('Spiny','starhit18',447,479),('Blooper','starhit7',452,512),('Paratroopa','starhit14',447,479),('Red Paratroopa','starhit15',447,487),('Podoboo','starhit12',448,499),('Cheep Cheep','starhit20',463,512)]:
  clip('Enemies',label,'Star hit',src,a,b,6,note='Staged star contact. Only visible, unobstructed ticks shown.')
 clip('Enemies','Spiny','Hatch and walk','cloud',566,616,(2,6))
 clip('Enemies','Piranha Plant','Retreat','flow13',465,519,6)
 clip('Enemies','Piranha Plant','Hit pose','test13x1',493,501,6,'Pose',note='Staged fireball hit after the floating score releases both top tiles.')
 clip('Enemies','Bowser','Stride cycle','special45',464,527,12,'Loop')
 clip('Projectiles','Spiny egg','Spin','cloud',519,534,(2,6),'Loop')

 for label,src,a,b in [('Blooper','test7x1',451,514),('Cheep Cheep','test10x1',480,519)]:
  clip('Enemies',label,'Fireball defeat' if label=='Blooper' else 'Fireball defeat · green',src,a,b,6,note='Staged projectile contact. Visible fall segment.')
 clip('Projectiles','Fireball','Impact','pop',352,357,'burst')
 clip('Enemies','Piranha Plant','Rise from pipe','flow13',593,649,6)
 clip('Enemies','Lakitu','Return pose','late17',505,528,6,'Pose','Return ticks 501 and 504 excluded after failed screen checks.')
 clip('Enemies','Hammer Bro','Jump and fall','hammer',577,607,6)
def enemies():
 def add(label,action,src,a,b,sel=6,kind='Sequence',note=''):
  clip('Enemies',label,action,src,a,b,sel,kind,note)
 for num,label in enumerate(['Green Koopa','Red Koopa','Buzzy Beetle']):
  if num:add(label,'Shell','wake'+str(num),535,554,6,'Pose')
  add(label,'Kicked shell','kick'+str(num),574,588)
  add(label,'Wake and walk','wake'+str(num),719,830)
  if num!=2:add(label,'Shell tremble','wake'+str(num),727,742,6,'Loop')
 add('Green Koopa','Walk right','special4',423,438,6,'Loop')
 for label,src,a,b in [('Green Koopa','shoot0',456,485),('Red Koopa','shoot1',456,485),('Goomba','shoot6',484,519),('Lakitu','shoot17',472,491),('Spiny','shoot18',466,495),('Hammer Bro','target5',462,495),('Cheep Cheep','shoot11',523,567),('Paratroopa','target14',451,481),('Red Paratroopa','target15',451,482)]:
  add(label,'Fireball defeat',src,a,b,note='Visible portion after the hit. Floating points excluded.')
 add('Hammer Bro','Stomp defeat','land5',448,480)
 add('Hammer Bro','Wind-up and release','hammer',475,508)
 add('Lakitu','Stomp defeat','stomp17',479,490)
 add('Lakitu','Duck','late17',475,500)
 add('Paratroopa','Lose wings','land14',445,491,note='Grounded form after the stomp.')
 add('Red Paratroopa','Lose wings','land9',445,490,note='Grounded form after the stomp.')
 add('Paratroopa','Flight variant - ID 16','special16',423,438,6,'Loop')
 add('Cheep Cheep','Leaping fish','special20',423,480)
 add('Cheep Cheep','Stomp defeat','land20',451,502)
 add('Podoboo','Rise and dive','special12',418,505)
 add('Bowser','Patrol','special45',499,562,12)
 add('Bowser','Breathe fire','special45',574,626,12)
 add('Bowser','Defeat','boss',546,598,12,note='Staged fireball hits. Visible portion of the fall.')
 add('Bowser','World 8 attack','castle',575,618,12,note='World 8 behaviour. Hammer is a separate object.')
 for actorName,src in [('Toad','special53'),('Princess Peach','late53')]:
  clip('Cast',actorName,'Rescue pose',src,460,480,6,'Pose')
 for label,action,src,a,b,sel,kind in [
 ('Fireball','Spin','fire',331,346,'shot','Loop'),('Fireball','Bounce','fire',328,374,'shot','Sequence'),
 ('Bowser flame','Flicker','special21',423,426,3,'Loop'),('Bowser flame','Travel','special21',415,478,3,'Sequence'),
 ('Hammer','Spin','hammer',475,490,'hammer','Loop'),('Hammer','Flight','hammer',475,506,'hammer','Sequence'),
 ('Spiny egg','Drop and hatch','cloud',510,609,(2,6),'Sequence'),
 ('Fire bar','Short rotation','special27',455,582,6,'Sequence'),
 ('Fire bar','Long rotation','special31',622,725,12,'Sequence')]:
  clip('Projectiles',label,action,src,a,b,sel,kind)
if __name__=='__main__':
 original();players();enemies();more()
 print(len(clips))
