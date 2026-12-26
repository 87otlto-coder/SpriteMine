from pathlib import Path
import hashlib,os,sys,subprocess,json
from concurrent.futures import ThreadPoolExecutor
here=Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent))
from run import out,exe,sha,fix
rom=out/'source.nes'
root=out.parent/'Environments'
m=json.loads((out.parent/'inventory.json').read_text())
assert sha(rom)==m['sha256']
layouts={r['area']:r for r in m['rows'] if r['group']=='Layouts'}
routes=[r for r in m['rows'] if r['group']=='World routes']
def capture(key,world,width=352,tag=''):
 d=root/'captures'/f'{world}-{key:02X}{tag}'
 d.mkdir(parents=True,exist_ok=True)
 env=dict(os.environ,LV_DIR=str(d),LV_ID=str(key),LV_WORLD=str(world),LV_WIDTH=str(width))
 result=subprocess.run([str(exe),'--testRunner','--timeout=45','--doNotSaveSettings',str(here/'panorama.lua'),str(rom)],cwd=exe.parent,env=env,capture_output=True,timeout=60,creationflags=subprocess.CREATE_NO_WINDOW)
 assert result.returncode==0,(result.returncode,result.stderr)
 trace=(d/'trace.txt').read_text().splitlines()
 print(d.name,len([l for l in trace if l.startswith('C')]),trace[-1],flush=True)
 return d
