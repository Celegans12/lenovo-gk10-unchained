"""Name second copies of already-named code (run after merge_names.py, then merge again).
RAM code exists at its data address x, its instruction-bus address 0x2000000+x, and (for .data)
as a load image in flash at 0x1E2881C+x. Boot ROM: 0x110000+y and 0x2110000+y."""
from pathlib import Path
H=Path(__file__).resolve().parent
F={int(l.split('\t')[0],16):l.split('\t')[1] for l in (H.parent/'output'/'functions.tsv').read_text(encoding='utf-8').splitlines()[1:]}
N={int(l.split('\t')[0],16):l.split('\t')[2] for l in (H/'names.tsv').read_text(encoding='utf-8').splitlines()[1:] if l.split('\t')[1]=='function'}
own={int(l.split('\t')[0],16) for p in H.glob('*.tsv') if p.name not in ('names.tsv','aliases.tsv') for l in p.read_text(encoding='utf-8').splitlines()[1:] if l.strip()}
base=lambda n: n.removesuffix('_dbus').removesuffix('_flash_copy')
def views(a):
    if a>=0x2110000: y=a-0x2110000; return [0x110000+y]
    if a>=0x2000000: x=a-0x2000000; return [x,0x1E2881C+x]
    if 0x110000<=a<0x112800: return [0x2000000+a]
    if a<0x30000: return [0x2000000+a,0x1E2881C+a]
    if 0x1E2881C<=a<0x1E2CD24: x=a-0x1E2881C; return [x,0x2000000+x]
    return []
suffix=lambda a: '' if a>=0x2000000 else ('_flash_copy' if a>=0x1E00000 else '_dbus')
rows={}
for a,n in N.items():
    if a not in own: continue
    for b in views(a):
        if b in F and b not in own and b not in rows:
            rows[b]=(base(n)+suffix(b))[:63], f'same code as {n} at 0x{a:x} (another address view)'
with open(H/'aliases.tsv','w',encoding='utf-8',newline='') as f:
    f.write('address\tkind\tname\tconfidence\tevidence\n')
    for b,(n,e) in sorted(rows.items()): f.write(f'{b:08x}\tfunction\t{n}\thigh\t{e}\n')
print('aliases',len(rows))
