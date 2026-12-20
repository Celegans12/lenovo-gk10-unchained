"""Exact (relocation-masked) byte matching of JieLi-clang-compiled SDK functions against the GK10 app image.

Compiled objects: ../sdkcompile/<tag>/<lib>.objs/*.o (built by sdkcompile/build.sh with the firmware's LTO options).
Image: firmware/GK10-Lite-98-app.bin. File offset < 0x286FC is flash code (runtime +0x1E00120); the rest is the
.data load image, i.e. RAM code at 0x2000000 + (off - 0x286FC).
Output: exact.tsv (runtime_addr, sdk_name, lib, obj, size, versions, n_hits, status)
"""
import sys, glob, os, collections, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jlar import elf

IMG = open('../../../firmware/GK10-Lite-98-app.bin', 'rb').read()
DATA_OFF = 0x286FC
MASK = {2: (0, 4), 5: (2, 6), 8: (0, 4)}     # reloc type -> masked byte range relative to r_offset

def runtime(off):
    return 0x1E00120 + off if off < DATA_OFF else 0x2000000 + (off - DATA_OFF)

OBJ_GLOB = os.environ.get('OBJ_GLOB', '../sdkcompile/{tag}/*.objs/*.o')   # e.g. ../sdklto/{tag}/out.elf.o
OUT = os.environ.get('OUT', 'exact.tsv')

def funcs(tag):
    for path in glob.glob(OBJ_GLOB.format(tag=tag)):
        lib = os.path.basename(os.path.dirname(path)).removesuffix('.objs')
        E = elf(open(path, 'rb').read())
        if not E: continue
        for s in E['syms']:
            if s['type'] != 2 or not s['size'] or not (0 < s['shndx'] < len(E['secs'])): continue
            sec = E['secs'][s['shndx']]
            if sec['type'] == 8: continue
            code = bytearray(E['raw'][sec['off'] + s['value']: sec['off'] + s['value'] + s['size']])
            mask = bytearray(b'\xff' * len(code))
            for (ro, rt, rsym, _) in E['rels'].get(s['shndx'], []):
                o = ro - s['value']
                if 0 <= o < len(code) or 0 <= o + 6 > 0 and o < len(code):
                    a, b = MASK.get(rt, (0, 4))
                    for i in range(max(0, o + a), min(len(code), o + b)): mask[i] = 0
            yield dict(name=s['name'], lib=lib, obj=os.path.basename(path)[:-2], code=bytes(code), mask=bytes(mask), bind=s['bind'])

def find_all(code, mask):
    # longest fully-unmasked run as search key
    best, cur, start = (0, 0), 0, 0
    for i, m in enumerate(mask):
        if m: cur += 1
        else: cur = 0
        if cur > best[0]: best = (cur, i - cur + 1)
    klen, kpos = best
    if klen < 4: return None
    key = code[kpos:kpos + klen]; hits = []; i = IMG.find(key)
    while i >= 0:
        base = i - kpos
        if base >= 0 and base + len(code) <= len(IMG):
            seg = IMG[base:base + len(code)]
            if all(m == 0 or a == b for a, b, m in zip(seg, code, mask)): hits.append(base)
        i = IMG.find(key, i + 1)
    return hits

if __name__ == '__main__':
    found = collections.defaultdict(dict)     # off -> {name: (lib, obj, size, set(tags))}
    perfunc = {}
    for tag in os.environ.get('TAGS', 'v2.4.0,v2.3.0').split(','):
        n = hit = 0
        for f in funcs(tag):
            n += 1
            if len(f['code']) < 8: continue          # too small to be meaningful on its own
            h = find_all(f['code'], f['mask'])
            if not h: continue
            hit += 1
            for off in h:
                e = found[off].setdefault(f['name'], [f['lib'], f['obj'], len(f['code']), set(), len(h)])
                e[3].add(tag); e[4] = max(e[4], len(h))
        print(tag, 'functions', n, 'found', hit)
    out = open(OUT, 'w', encoding='utf-8', newline='')
    out.write('runtime\tsdk_name\tlib\tobj\tsize\tversions\tn_hits\tstatus\n')
    stat = collections.Counter()
    for off in sorted(found):
        cands = found[off]
        names = sorted(cands)
        # prefer the longest pattern at this address; ambiguity if several different names of that size
        maxsz = max(c[2] for c in cands.values())
        top = [nm for nm in names if cands[nm][2] == maxsz]
        nm = top[0]; lib, obj, sz, tags, nh = cands[nm]
        status = 'unique' if len(top) == 1 and nh == 1 else ('same-code-names' if len(top) > 1 else 'multi-site')
        stat[status] += 1
        out.write(f'{runtime(off):08x}\t{nm if len(top)==1 else "|".join(top)}\t{lib}\t{obj}\t{sz}\t{"+".join(sorted(tags))}\t{nh}\t{status}\n')
    print('addresses', len(found), dict(stat))
