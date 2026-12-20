"""Name firmware globals from byte-exact SDK matches.

For each compiled SDK function that matches the firmware exactly (exact-all.tsv, unique), every R_PI32V2_MOV_ABS32
relocation (type 5) names a symbol (+addend); the same instruction in the firmware holds the real address.
Collect votes name -> address (address - addend). Output: globals.tsv (address, name, votes, conflicts).
"""
import sys, os, glob, collections, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jlar import elf
IMG = open('../../../firmware/GK10-Lite-98-app.bin', 'rb').read()
DATA_OFF, B = 0x286FC, 0x1E00120
def off_of(a):
    return a - B if B <= a < B + DATA_OFF else DATA_OFF + a - 0x2000000 if 0x2000000 <= a < 0x2000000 + 0x4508 else None

exact = {}
for l in open('exact-all.tsv', encoding='utf-8').read().splitlines()[1:]:
    r = l.split('\t')
    if r[7] == 'unique': exact.setdefault(r[1], int(r[0], 16))
objs = glob.glob('../sdkcompile/*/*.objs/*.o') + glob.glob('../sdklto/*/out.elf.o') + glob.glob('../sdkapp/*/sdk.elf.o')
votes = collections.defaultdict(collections.Counter)
for path in objs:
    E = elf(open(path, 'rb').read())
    if not E: continue
    syms = E['syms']
    for s in syms:
        if s['type'] != 2 or s['name'] not in exact or not s['size']: continue
        o = off_of(exact[s['name']])
        if o is None: continue
        sec = E['secs'][s['shndx']]
        code = E['raw'][sec['off'] + s['value']: sec['off'] + s['value'] + s['size']]
        if IMG[o:o + 2] != code[:2]: continue
        for (ro, rt, si, add) in E['rels'].get(s['shndx'], []):
            rel = ro - s['value']
            if rt != 5 or not (0 <= rel < s['size'] - 5) or si >= len(syms): continue
            tgt = syms[si]
            name = tgt['name'] or E['secs'][tgt['shndx']]['name'] if tgt['shndx'] < len(E['secs']) else tgt['name']
            if not name or name.startswith('.') or tgt['type'] == 2: continue      # skip sections and functions
            fw_val = struct.unpack_from('<I', IMG, o + rel + 2)[0]
            implicit = struct.unpack_from('<I', code, rel + 2)[0]                  # REL: addend may sit in the field
            votes[name][fw_val - (add or implicit)] += 1
with open('globals.tsv', 'w', encoding='utf-8', newline='') as f:
    f.write('address\tname\tvotes\tconflicts\n')
    n = 0
    for name, c in sorted(votes.items()):
        (addr, v), *rest = c.most_common()
        if addr >= 0x40000 and not (0x1E00000 <= addr < 0x1E30000): continue
        f.write(f'{addr:08x}\t{name}\t{v}\t{sum(x[1] for x in rest)}\n'); n += 1
print('globals', n, 'with conflicts', sum(1 for c in votes.values() if len(c) > 1))
