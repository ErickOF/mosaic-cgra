from cocotb import handle as h, simulator
import cocotb
raiz=[None]
def espejo(obj,act):
    p=obj._path.split('.',1)[1]
    if raiz[0] is None: raiz[0]=h._make_sim_object(simulator.get_root_handle('gemelo'))
    o=raiz[0].u; import re
    for x in re.findall(r'[^.\[\]]+|\[\d+\]',p): o=o[int(x[1:-1])] if x[0]=='[' else getattr(o,x)
    act(o); print('GEMELO_FORCE',type(act).__name__,p,flush=True)
for C in (h.Force,h.Release):
    orig=C._dispatch
    def d(self,obj,orig=orig):
        orig(self,obj)
        if not obj._path.startswith('gemelo'): espejo(obj,lambda o:orig(self,o))
    C._dispatch=d
