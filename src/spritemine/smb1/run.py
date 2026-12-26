import os,subprocess,sys,hashlib,json
from pathlib import Path
here=Path(__file__).resolve().parent
out=Path(os.environ['SMB_WORK'])/'actors'
fix=Path(os.environ['SMB_PALETTE'])
exe=Path(os.environ['SMB_MESEN'])
rom=out/'source.nes'
sha=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
def frames(name):
 b=(out/name/'frames.bin').read_bytes()
 return [b[i:i+2336] for i in range(0,len(b),2336)]
