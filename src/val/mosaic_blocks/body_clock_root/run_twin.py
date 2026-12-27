"""run_twin.py TILE MODO CARPETA [args de la regresion]: corre la regresion oficial de un tile con la ICG raiz.
MODO: off (ROOT_CLOCK_GATE=0), on (=1), gemelo (=1 y al lado una copia con 0, mismas entradas, se comparan todas las salidas en cada ciclo)."""
import importlib,os,re,sys,shlex
from pathlib import Path
R=os.environ.get('R') or str(Path(__file__).resolve().parents[4]); os.environ['PYTHONPATH']=str(Path(__file__).resolve().parent)+':'+os.environ.get('PYTHONPATH',''); tile,modo,out=sys.argv[1:4]; args=sys.argv[4:]
sys.path[:0]=[f'{R}/src/val/mosaic_blocks',f'{R}/src/val/mosaic_blocks/{tile}',f'{R}/src/val/lib']
r=importlib.import_module(f'run_{tile}_regression'); base=r.run_simulation
def puertos():
    s=open(f'{R}/src/rtl/mosaic_blocks/{tile}.sv').read(); s=s[re.search(rf'^module {tile} #\(',s,re.M).start():]; s=s[:s.index('\n);')]
    return re.findall(r'^\s*(input|output)\s+(?:wire|logic)?\s*(\[[^\]]+\])?\s*(\w+),?\s*$',s,re.M)
def gemelo(build,flags):
    P=puertos(); par=[(m[1],m[2]) for f in flags if (m:=re.match(rf'-P{tile}\.(\w+)=(.*)',f))]
    L=['`timescale 1ns/1ps','module gemelo;','  integer dif=0, n=0, act=0, cor=0;']
    L+=[f'  wire [$bits({tile}.{p})-1:0] g_{p}; integer m_{p}=0;' for d,_,p in P if d=='output']
    L.append(f'  {tile} #('+', '.join(f'.{k}({v})' for k,v in par if k!='ROOT_CLOCK_GATE')+', .ROOT_CLOCK_GATE(0)) u(')
    L.append(',\n'.join(f'    .{p}({tile}.{p})' if d=='input' else f'    .{p}(g_{p})' for d,_,p in P)+');')
    # se mira justo antes de cada flanco de subida y tambien despues, para ver caminos combinacionales
    L.append(f'  always @(negedge {tile}.i_clk) begin #1; n=n+1;')
    for d,_,p in P:
        if d=='output': L.append(f'    if (g_{p} !== {tile}.{p}) begin dif=dif+1; if (m_{p}==0) $display("GEMELO_DIF {p} t=%0t raiz=%h libre=%h",$time,{tile}.{p},g_{p}); m_{p}=1; end')
    L.append('  end')
    L.append(f'  always @(posedge {tile}.i_clk) begin #0.1; if ({tile}.body_clk_probe) act=act+1; else cor=cor+1; end')
    L.append('  final $display("GEMELO n=%0d dif=%0d con_reloj=%0d cortados=%0d",n,dif,act,cor);\nendmodule')
    t='\n'.join(L)
    pre=f'g_{tile}'
    t=t.replace(f'{tile}.body_clk_probe',f'{tile}.{pre}.body_clk')
    f=build/'gemelo.v'; f.write_text(t); return f
def run(a,root,td,top,mod,cls,build,sources,*,environment,parameters=None,compile_args=None,**k):
    build=Path(build); build.mkdir(parents=True,exist_ok=True); ca=a.compile_args if compile_args is None else compile_args
    on=modo!='off'
    if top==tile:
        assert f'ROOT_CLOCK_GATE={int(on)}' in ca, ca
        if modo=='gemelo': sources=f'{sources} {gemelo(build,shlex.split(ca))}'; ca+=' -s gemelo'
    if modo=='gemelo' and top==tile: k['make_variables']={**(k.get('make_variables') or {}),'COCOTB_TEST_MODULES':'gemelo_hook,'+mod}
    x=base(a,root,td,top,mod,cls,build,sources,environment=environment,parameters=parameters,compile_args=ca,**k)
    if modo=='gemelo':
        s=x[1].read_text(errors='replace'); l=[y for y in s.split('\n') if 'GEMELO' in y]
        with open(Path(out)/'gemelo.txt','a') as h: h.write(f'{build.name}: '+' | '.join(l[-1:]+l[:-1][:6])+'\n')
    return x
r.run_simulation=run
for _,p in r.PROFILES: p['ROOT_CLOCK_GATE']=int(modo!='off')
if os.environ.get('NC'):
    for _,p in r.PROFILES: p['SUPPORT_PERFORMANCE_COUNTERS']=0; p.get('EXTENDED_COUNTERS') and p.update(EXTENDED_COUNTERS=0)
Path(out).mkdir(parents=True,exist_ok=True)
sys.argv=[f'run_{tile}','--sim','icarus','--build-dir',out,*args]; sys.exit(r.main())
