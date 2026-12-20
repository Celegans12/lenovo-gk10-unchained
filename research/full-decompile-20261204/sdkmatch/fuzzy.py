"""Fuzzy matching of compiled SDK functions to firmware functions on normalised instruction sequences.

Seeds: exact.tsv unique hits. Candidate pools come from locality (SDK object files of the nearest matched
neighbours in the same memory region), then a global n-gram pass for what is left.
Score: difflib ratio of instruction "shapes" (registers and numbers stripped) + size agreement.
Output: fuzzy.tsv (runtime, sdk_name, lib, obj, ratio, method, versions)
"""
import re, collections, difflib, bisect, sys

DATA_OFF, B = 0x286FC, 0x1E00120

def shape2(t):
    """registers stripped, small constants kept (opcodes, offsets), addresses and branch offsets masked"""
    t = t.split('<')[0].replace('  #', ' #').strip()
    t = re.sub(r'(goto|call) -?\w+', r'\1 J', t)
    t = re.sub(r'-?0x[0-9A-Fa-f]+|-?\b\d+\b', lambda m: m.group(0) if abs(int(m.group(0), 0)) < 0x10000 else 'A', t)
    t = re.sub(r'\br\d+\b', 'R', t)
    return re.sub(r'\s+', ' ', t)

def shape(t):
    t = t.split('<')[0].replace('  #', ' #').strip()
    t = re.sub(r'-?0x[0-9A-Fa-f]+|-?\b\d+\b', 'N', t)
    t = re.sub(r'\br\d+\b', 'R', t)
    return re.sub(r'\s+', ' ', t)

def parse_sdk(path):
    F = {}; cur = None; obj = lib = ''
    for l in open(path, encoding='utf-8', errors='replace'):
        if l.startswith('### '):
            p = l[4:].strip(); obj = p.split('/')[-1][:-2]; lib = p.split('/')[-2].removesuffix('.objs'); continue
        m = re.match(r'^([\w.$]+):\s*$', l)
        if m: cur = (m.group(1), lib, obj); F.setdefault(cur, []); continue
        m = re.match(r'\s+[0-9a-f]+:\s+(?:[0-9a-f]{2} )+\s*(.*)$', l)
        if m and cur: F[cur].append((shape(m.group(1)), shape2(m.group(1))))
    return F

def parse_fw():
    ins = {}
    for l in open('../../battery-debug-20261020/GK10-Lite-98-app.disasm.txt', encoding='utf-8', errors='replace'):
        m = re.match(r'\s*([0-9a-f]+):\s+((?:[0-9a-f]{2} )+)\s*(.*)$', l)
        if m: ins[int(m.group(1), 16)] = (len(m.group(2).split()), (shape(m.group(3)), shape2(m.group(3))))
    ents = []
    for l in open('../output/functions.tsv', encoding='utf-8').read().splitlines()[1:]:
        a = int(l.split('\t')[0], 16)
        if B <= a < B + DATA_OFF: off = a - B
        elif 0x2000000 <= a < 0x2000000 + 0x4508: off = DATA_OFF + a - 0x2000000
        else: continue
        ents.append((off, a))
    ents.sort(); offs = [e[0] for e in ents]
    FW = {}
    for i, (off, a) in enumerate(ents):
        end = ents[i + 1][0] if i + 1 < len(ents) else off + 0x400
        seq = []; o = off
        while o < end and o in ins and len(seq) < 4000:
            n, s = ins[o]; seq.append(s); o += n
        FW[a] = seq
    return FW

def ratio(a, b):
    """mean of shape similarity and constant-keeping similarity; 0 unless the latter is >= 0.6"""
    if not a or not b: return 0.0
    if max(len(a), len(b)) > 2.5 * min(len(a), len(b)) + 4: return 0.0
    r1 = difflib.SequenceMatcher(None, [x[0] for x in a], [x[0] for x in b], autojunk=False).ratio()
    if r1 < 0.6: return 0.0
    r2 = difflib.SequenceMatcher(None, [x[1] for x in a], [x[1] for x in b], autojunk=False).ratio()
    return 0.0 if r2 < 0.6 else (r1 + r2) / 2

def region(a): return 'ram' if a >= 0x2000000 else 'flash'

if __name__ == '__main__':
    FW = parse_fw()
    SDK = {}
    import json
    home = {}                                   # function name -> (lib, obj) from the IR
    for tag in ('v2.4.0', 'v2.3.0'):
        for v in json.load(open(f'ir-{tag}.json')).values():
            home.setdefault(v['name'], (v['lib'], v['obj']))
        for k, v in parse_sdk(f'../sdkcompile/{tag}.dis.txt').items():
            SDK.setdefault(k, {})[tag] = v
    # whole-program (full-LTO) builds: extra code variants for the same SDK functions
    for var, path in [(v, f'../sdklto/{v}.dis.txt') for v in ('v2.4.0', 'v2.3.0', 'v2.4.0-allext', 'v2.3.0-allext')] + [('app-v2.4.0', '../sdkapp/v2.4.0.dis.txt')]:
        for (name, _l, _o), v in parse_sdk(path).items():
            if name not in home and var.startswith('app'):          # app-layer function (not in the libraries)
                home[name] = ('app', 'sdk_app')
                SDK.setdefault((name, 'app', 'sdk_app'), {})
            if name not in home: continue
            key = (name, home[name][0], home[name][1])
            cands = [k for k in SDK if k[0] == name] if key not in SDK else [key]
            for k in cands: SDK[k]['lto-' + var] = v
    byobj = collections.defaultdict(list)
    for k in SDK: byobj[(k[1], k[2])].append(k)
    m = {}; used = set()
    for l in open('exact-all.tsv', encoding='utf-8').read().splitlines()[1:]:
        a, nm, lib, obj, sz, vers, nh, st = l.split('\t')
        a = int(a, 16)
        if st == 'unique' and a in FW:
            m[a] = (nm, lib, obj, 1.0, 'exact', vers); used.add((nm, lib, obj))
    print('seeds', len(m))
    ents = sorted(FW)
    def best_for(a, pool):
        res = []
        for k in pool:
            if k in used: continue
            r = max(ratio(FW[a], s) for s in SDK[k].values())
            if r > 0: res.append((r, k))
        res.sort(reverse=True)
        return res
    for rnd in range(6):
        added = 0
        for i, a in enumerate(ents):
            if a in m or len(FW[a]) < 3: continue
            objs = set()
            for step in (-1, 1):
                j = i + step
                while 0 <= j < len(ents) and region(ents[j]) == region(a):
                    if ents[j] in m: objs.add((m[ents[j]][1], m[ents[j]][2])); break
                    j += step
            pool = [k for o in objs for k in byobj[o]]
            res = best_for(a, pool)
            if not res: continue
            r1, k = res[0]; r2 = res[1][0] if len(res) > 1 else 0
            if r1 >= 0.80 and r1 - r2 >= 0.08:
                m[a] = (k[0], k[1], k[2], round(r1, 3), 'locality', '+'.join(sorted(SDK[k]))); used.add(k); added += 1
        print('round', rnd, 'added', added)
        if not added: break
    # global pass: length-bucketed, only for functions with >= 12 instructions
    allk = [k for k in SDK if k not in used and max(len(s) for s in SDK[k].values()) >= 12]
    added = 0
    for a in ents:
        if a in m or len(FW[a]) < 20: continue
        L = len(FW[a])
        pool = [k for k in allk if k not in used and 0.8 * L <= max(len(s) for s in SDK[k].values()) <= 1.25 * L]
        res = best_for(a, pool)
        if not res: continue
        r1, k = res[0]; r2 = res[1][0] if len(res) > 1 else 0
        if r1 >= 0.88 and r1 - r2 >= 0.1:
            m[a] = (k[0], k[1], k[2], round(r1, 3), 'global', '+'.join(sorted(SDK[k]))); used.add(k); added += 1
    print('global added', added)
    with open('fuzzy.tsv', 'w', encoding='utf-8', newline='') as f:
        f.write('runtime\tsdk_name\tlib\tobj\tratio\tmethod\tversions\n')
        for a in sorted(m): f.write(f'{a:08x}\t' + '\t'.join(str(x) for x in m[a]) + '\n')
    print('total', len(m), collections.Counter(v[4] for v in m.values()))
