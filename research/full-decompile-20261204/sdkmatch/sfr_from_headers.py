"""Turn JieLi BR23 SDK headers (br23.h, csfr.h) into register labels: sfr-labels.tsv (address, name, struct)."""
import re, sys
from pathlib import Path
A = Path(sys.argv[1])
env = {'ls_base': 0x1e0000, 'hs_base': 0x1f0000, 'csfr_base': 0x100000}
def map_adr(g, a): return (64 * g + a) * 4
out = {}
for h in ('br23.h', 'csfr.h'):
    s = A.joinpath(h).read_text(encoding='latin1')
    s = re.sub(r'//[^\n]*', '', s); s = re.sub(r'/\*.*?\*/', '', s, flags=re.S)
    for m in re.finditer(r'#define\s+(\w+)\s+(0x[0-9a-fA-F]+|\([^\n]*\))\s*\n', s):
        try: env[m.group(1)] = eval(m.group(2).replace('map_adr', 'map_adr'), {'map_adr': map_adr}, env)
        except Exception: pass
    structs = {}
    for m in re.finditer(r'typedef\s+struct\s*\{(.*?)\}\s*(\w+)\s*;', s, flags=re.S):
        fields, off = [], 0
        for f in re.finditer(r'__(?:RW|RO|WO)\s+__(?:u8|u16|u32|s16)\s+(\w+)\s*(?:\[([^\]]+)\])?\s*;', m.group(1)):
            n = eval(f.group(2), {}, env) if f.group(2) else 1
            fields.append((off, f.group(1), n)); off += 4 * n
        structs[m.group(2)] = fields
    if 'JL_TypeDef_q32DSP' in structs:   # core register file of CPU 0 (q32DSP(0)) at 0x10F000
        for off, fname, n in structs['JL_TypeDef_q32DSP']:
            if not fname.upper().startswith(('RESERVED', 'REV_')):
                out[0x10f000 + off] = (f'q32DSP_{fname}' + ('' if n == 1 else '_ARR'), 'JL_TypeDef_q32DSP')
    for m in re.finditer(r'#define\s+(\w+)\s+\(\(\s*(\w+)\s*\*\)\s*(\w+)\s*\)', s):
        inst, typ, base = m.groups()
        if typ in structs and base in env:
            for off, fname, n in structs[typ]:
                if fname.upper().startswith(('RESERVED', 'REV_')): continue
                out[env[base] + off] = (f'{inst}_{fname}' + ('' if n == 1 else '_ARR'), typ)
with open('sfr-labels.tsv', 'w', encoding='utf-8', newline='') as f:
    f.write('address\tname\tstruct\n')
    for a in sorted(out): f.write(f'{a:08x}\t{out[a][0]}\t{out[a][1]}\n')
print(len(out), 'registers;', 'blocks:', sorted({hex(a & 0xff0000) for a in out}))
