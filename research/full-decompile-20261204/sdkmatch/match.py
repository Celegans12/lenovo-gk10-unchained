"""Match firmware functions to JieLi SDK bitcode functions (IR features) by constants and call graph.

Inputs: ../output/{functions,callgraph,instructions}.tsv, ../naming/names.tsv, ir-v2.4.0.json, ir-v2.3.0.json
Output: matches.tsv (fw_entry, sdk_name, lib, obj, method, score, version) + a summary on stdout.
Method:
  1. anchors: existing firmware names equal to an SDK name, kept only if call/size features agree.
  2. rare-constant matching: constants >= 0x100 that occur in <= 3 SDK functions; unique best with margin.
  3. call-graph propagation from matched pairs: an unmatched SDK callee with exactly one size-compatible
     unmatched firmware callee left is matched (and callers likewise). Iterated to a fixed point.
"""
import json, re, collections, bisect, sys

B = 0x1E00120
IGNORE = re.compile(r'^(llvm\.|puts$|printf$|log_print$|put_buf$|put_u\d+hex|__assert|r_printf|put_u8hex|printf_buf)')
LIBC = {'llvm.memcpy.p0.p0.i32': 'memcpy', 'llvm.memset.p0.i32': 'memset', 'llvm.memmove.p0.p0.i32': 'memmove'}

def load_fw():
    F = {}
    for l in open('../output/functions.tsv', encoding='utf-8').read().splitlines()[1:]:
        a, n, sz, *_ = l.split('\t'); F[a] = dict(name=n, size=int(sz), calls=set(), callers=set(), consts=collections.Counter())
    for l in open('../output/callgraph.tsv', encoding='utf-8'):
        a, cs = (l.rstrip('\n').split('\t') + [''])[:2]
        for c in cs.split():
            if a in F and c in F: F[a]['calls'].add(c); F[c]['callers'].add(a)
    ents = sorted(int(a, 16) for a in F); keys = [f'{e:08x}' for e in ents]
    for l in open('../output/instructions.tsv', encoding='utf-8'):
        a, n, t = l.rstrip('\n').split('\t', 2); v = int(a, 16)
        i = bisect.bisect_right(ents, v) - 1
        if i < 0 or v >= ents[i] + max(F[keys[i]]['size'], 2) * 2: continue
        if re.match(r'(call|goto|j\w*|if|ifs)\b', t) and 'goto' in t or t.startswith(('call', 'goto')):
            vals = re.findall(r'#(-?0x[0-9a-f]+)', t)        # keep compare constants, drop targets
        else:
            vals = re.findall(r'(-?0x[0-9a-f]+)', t)
        for x in vals:
            c = int(x, 16) & 0xffffffff
            if c >= 0x100 and not (0x1E00000 <= c < 0x1E30000 or 0x2000000 <= c < 0x2120000):
                F[keys[i]]['consts'][c] += 1
    return F

def load_ir(tag):
    ir = json.load(open(f'ir-{tag}.json'))
    G = {}
    for k, v in ir.items():
        calls = [LIBC.get(c, c) for c in v['calls'] if not IGNORE.match(LIBC.get(c, c)) or c in LIBC]
        G[k] = dict(v, calls=set(calls), consts={c for c in v['consts'] if c >= 0x100}, callers=set())
    byname = collections.defaultdict(list)
    for k, v in G.items(): byname[v['name']].append(k)
    for k, v in G.items():
        for c in v['calls']:
            for t in byname.get(c, []): G[t]['callers'].add(k)
    return G, byname

def size_ok(fw, g):
    est = g['ninst'] * 3.0
    return fw['size'] == 0 or est == 0 or 0.2 <= fw['size'] / est <= 5

def run(tag, F, prior):
    G, byname = load_ir(tag)
    m = {}          # fw -> (irkey, method, score)
    r = {}          # irkey -> fw
    def add(f, g, how, score):
        if f in m or g in r: return False
        m[f] = (g, how, score); r[g] = f; return True
    # 1 anchors
    for f, n in prior.items():
        if n in byname and len(byname[n]) == 1:
            g = byname[n][0]
            if size_ok(F[f], G[g]): add(f, g, 'anchor', 1.0)
    # 2 rare constants
    df = collections.Counter(c for g in G.values() for c in g['consts'])
    rare = {c for c, k in df.items() if k <= 3}
    inv = collections.defaultdict(set)
    for k, g in G.items():
        for c in g['consts'] & rare: inv[c].add(k)
    for f, fw in F.items():
        if f in m: continue
        sc = collections.Counter()
        for c in fw['consts']:
            for k in inv.get(c, ()): sc[k] += 1.0 / df[c]
        if not sc: continue
        (best, s1), *rest = sc.most_common(2) + [(None, 0)]
        s2 = rest[0][1]
        n_shared = len(fw['consts'].keys() & G[best]['consts'])
        if s1 >= 1.5 and n_shared >= 2 and s1 >= 2 * s2 and size_ok(fw, G[best]) and best not in r:
            add(f, best, 'consts', round(s1, 2))
    # 3 propagation
    changed = True
    while changed:
        changed = False
        for f, (g, how, s) in list(m.items()):
            for rel_fw, rel_ir in (('calls', 'calls'), ('callers', 'callers')):
                fw_side = [x for x in F[f][rel_fw] if x not in m]
                ir_side = []
                for c in G[g][rel_ir]:
                    for k in (byname.get(c, []) if rel_ir == 'calls' else [c]):
                        if k not in r and not G[k]['name'].startswith('llvm.'): ir_side.append(k)
                ir_side = list(dict.fromkeys(ir_side))
                for k in ir_side:
                    cand = [x for x in fw_side if size_ok(F[x], G[k])]
                    if len(cand) == 1 and len([j for j in ir_side if size_ok(F[cand[0]], G[j])]) == 1:
                        if add(cand[0], k, 'graph-' + rel_fw, 0.5): changed = True
    return m, G

if __name__ == '__main__':
    F = load_fw()
    names = {l.split('\t')[0]: l.split('\t')[2] for l in open('../naming/names.tsv', encoding='utf-8').read().splitlines()[1:]
             if l.split('\t')[1] == 'function'}
    res = {}
    for tag in ('v2.4.0', 'v2.3.0'):
        m, G = run(tag, F, names)
        cnt = collections.Counter(h for _, h, _ in m.values())
        print(tag, 'matched', len(m), dict(cnt))
        for f, (g, how, s) in m.items():
            res.setdefault(f, []).append((G[g]['name'], G[g]['lib'], G[g]['obj'], how, s, tag))
    # agreement + check against existing names
    out = open('matches.tsv', 'w', encoding='utf-8', newline='')
    out.write('fw_entry\tsdk_name\tlib\tobj\tmethod\tscore\tversions\tcurrent_name\n')
    agree = disagree = 0
    for f, lst in sorted(res.items()):
        nm = {x[0] for x in lst}
        if len(nm) > 1: disagree += 1; continue
        agree += 1
        x = lst[0]; vers = '+'.join(sorted(y[5] for y in lst))
        out.write(f'{f}\t{x[0]}\t{x[1]}\t{x[2]}\t{x[3]}\t{x[4]}\t{vers}\t{F[f]["name"]}\n')
    print('combined: consistent', agree, 'version-conflicts', disagree)
