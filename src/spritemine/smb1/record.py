from run import *
from concurrent.futures import ThreadPoolExecutor
import tempfile
def capture(name,pad,screens=(),enemy=None,suit=None,rules=None):
 d=out/name
 d.mkdir(exist_ok=True,parents=True)
 script=here/('states.lua' if rules is not None else 'capture.lua')
 rules=rules or []
 env=dict(os.environ,SMB_STEPS=";".join(",".join(map(str,row)) for row in rules),SMB_ENEMY="" if enemy is None else str(enemy),SMB_SUIT="" if suit is None else str(suit),SMB_DIR=str(d),SMB_PAD=pad,SMB_SCREEN=','+','.join(map(str,screens))+',')
 r=subprocess.run([str(exe),'--testRunner','--timeout=30','--doNotSaveSettings',str(script),str(out/'source.nes')],env=env,cwd=exe.parent,capture_output=True,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
 if r.returncode: raise RuntimeError((r.returncode,r.stdout[-500:],r.stderr[-500:]))
 f=d/'frames.bin'
 assert f.stat().st_size==2336*sum(int(i.split(':')[0]) for i in pad.split(';'))
 (d/'run.json').write_text(json.dumps(dict(rules=rules,pixels=sha(d/"pixels.bin"),**({"extra":sha(d/"extra.bin")} if (d/"extra.bin").exists() else {}),enemy=enemy,suit=suit,pad=pad,screens=list(screens),frames=sha(f),lua=sha(script),exe=sha(exe),core=sha(exe.parent/'MesenCore.dll'),rom=sha(rom)),indent=2))
 return f.read_bytes()

def record(item):
 name,recipe=item
 capture(name,**recipe)
 with tempfile.TemporaryDirectory(dir=out) as tmp:
  capture(Path(tmp).name,**recipe)
  if (out/name/'run.json').read_bytes()!=(Path(tmp)/'run.json').read_bytes():
   raise RuntimeError(f'Non-repeatable capture: {name}')
 return name

if __name__=='__main__':
 recipes=json.loads((here/'inputs.json').read_text())
 with ThreadPoolExecutor(3) as pool:
  for i,name in enumerate(pool.map(record,recipes.items()),1):
   if i%10==0:print(f'Checked {i}/{len(recipes)} recordings',flush=True)
