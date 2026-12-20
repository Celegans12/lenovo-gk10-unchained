"""Second-stage matcher: locality (functions of one SDK object file sit together in flash) + scoring.

Starts from match.py's results, then repeatedly: for each unmatched firmware function, take the SDK object
files of the nearest matched neighbours (before/after, same memory region) as the candidate pool, score each
unmatched SDK function in that pool by mapped calls/callers, shared constants and size, and accept a clear
winner. Runs on both SDK versions; a match is kept if the versions agree (or only one version has it).
`--holdout N` hides N random anchors first and reports how many are recovered correctly (precision check).
"""
import json, math, random, sys, collections, bisect
import match as M

def ratio_from(m, F, G):
    r = [F[f]['size'] / G[g]['ninst'] for f, (g, h, s) in m.items() if h == 'anchor' and G[g]['ninst'] > 3 and F[f]['size'] > 0]
    r.sort(); return r[len(r) // 2] if r else 3.0

def region(a):
    v = int(a, 16)
    return 'ram' if v >= 0x2000000 else 'flash' if v >= 0x1E00000 else 'other'

def stage2(F, G, byname, m, r, k, rounds=8, thr=3.0):
    ents = sorted(F, key=lambda a: int(a, 16))
    def neighbours(i):
        out = []
        for step in (-1, 1):
            j = i + step
            while 0 <= j < len(ents) and region(ents[j]) == region(ents[i]):
                if ents[j] in m: out.append(G[m[ents[j]][0]]['obj']); break
                j += step
        return out
    objfun = collections.defaultdict(list)
    for key, g in G.items(): objfun[(g['lib'], g['obj'])].append(key)
    for _ in range(rounds):
        added = 0
        for i, f in enumerate(ents):
            if f in m or region(f) == 'other': continue
            objs = set(neighbours(i))
            if not objs: continue
            pool = [key for (lib, o), ks in objfun.items() if o in objs for key in ks if key not in r]
            if not pool: continue
            fw = F[f]
            mc = {G[m[c][0]]['name'] for c in fw['calls'] if c in m}
            mr = {G[m[c][0]]['name'] for c in fw['callers'] if c in m}
            scored = []
            for key in pool:
                g = G[key]
                s = 2.0 * len(mc & g['calls']) + 2.0 * len(mr & {G[x]['name'] for x in g['callers']})
                s -= 1.0 * len(mc - g['calls'])                       # firmware calls the SDK function doesn't make
                s += 1.0 * len(set(fw['consts']) & g['consts'])
                est = max(g['ninst'] * k, 2)
                s -= 1.5 * abs(math.log(max(fw['size'], 2) / est))
                if len(pool) == 1: s += 1
                scored.append((s, key))
            scored.sort(reverse=True)
            s1, best = scored[0]; s2 = scored[1][0] if len(scored) > 1 else -9
            if s1 >= thr and s1 - s2 >= 1.5:
                m[f] = (best, 'locality', round(s1, 1)); r[best] = f; added += 1
        if not added: break
    return m

def run_all(F, names, holdout=0, seed=1):
    hidden = {}
    if holdout:
        random.seed(seed)
        cand = [f for f, n in names.items() if f in F]
        for f in random.sample(cand, min(holdout, len(cand))): hidden[f] = names.pop(f)
    res = {}
    for tag in ('v2.4.0', 'v2.3.0'):
        m, G = M.run(tag, F, names)
        _, byname = M.load_ir(tag)
        r = {g: f for f, (g, h, s) in m.items()}
        k = ratio_from(m, F, G)
        stage2(F, G, byname, m, r, k)
        for f, (g, h, s) in m.items(): res.setdefault(f, {})[tag] = (G[g]['name'], G[g]['lib'], G[g]['obj'], h, s)
    return res, hidden, k

if __name__ == '__main__':
    F = M.load_fw()
    names = {l.split('\t')[0]: l.split('\t')[2] for l in open('../naming/names.tsv', encoding='utf-8').read().splitlines()[1:]
             if l.split('\t')[1] == 'function'}
    sdknames = set()
    for tag in ('v2.4.0', 'v2.3.0'): sdknames |= {v['name'] for v in json.load(open(f'ir-{tag}.json')).values()}
    anchors = {f: n for f, n in names.items() if n in sdknames}
    if '--holdout' in sys.argv:
        n = int(sys.argv[sys.argv.index('--holdout') + 1]); ok = wrong = miss = 0
        for seed in range(5):
            res, hidden, k = run_all(F, dict(anchors), holdout=n, seed=seed)
            for f, nm in hidden.items():
                got = {v[0] for v in res.get(f, {}).values()}
                if not got: miss += 1
                elif got == {nm}: ok += 1
                else: wrong += 1
        print(f'holdout x5: correct {ok}, wrong {wrong}, not matched {miss}')
        sys.exit()
    res, _, k = run_all(F, dict(anchors))
    out = open('matches2.tsv', 'w', encoding='utf-8', newline='')
    out.write('fw_entry\tsdk_name\tlib\tobj\tmethod\tscore\tversions\tcurrent_name\n')
    keep = conflict = 0
    for f, d in sorted(res.items()):
        nms = {v[0] for v in d.values()}
        if len(nms) > 1: conflict += 1; continue
        v = next(iter(d.values())); keep += 1
        out.write(f'{f}\t{v[0]}\t{v[1]}\t{v[2]}\t{v[3]}\t{v[4]}\t{"+".join(sorted(d))}\t{F[f]["name"]}\n')
    c = collections.Counter(next(iter(d.values()))[3] for d in res.values() if len({v[0] for v in d.values()}) == 1)
    print('size ratio', round(k, 2), 'kept', keep, 'version-conflicts', conflict, dict(c))
