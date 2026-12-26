from explore import *
def end(key):
 page=0
 for r in layouts[key]['records']:
  x,b=bytes.fromhex(r['bytes'])
  page+=b>>7
  if x%16==13 and not b&0xc0:page=b&31
 return page*16+x//16
def width(key):
 return ((end(key)+24)//16)*16
extra={37:[2,4,7],0:[5,6],2:[8],43:[2,5],47:[4],52:[3,6],66:[1,2,3,4,5,6,7,8]}
jobs=list(dict.fromkeys([(r['area'],int(r['name'][0])) for r in routes]+[(k,w) for k,v in extra.items() for w in v]))
def run(pair):capture(*pair,width(pair[0]),'L' if pair[0] in (97,100,101) else '')
if __name__=='__main__':
 with ThreadPoolExecutor(3) as pool:list(pool.map(run,jobs))
