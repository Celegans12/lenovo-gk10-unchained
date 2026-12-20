"""exact.tsv + fuzzy.tsv -> naming/sdk-exact.tsv, naming/sdk-fuzzy.tsv (+ new function-start seeds).
Rules: unique byte-exact match = high (beats every guessed name); identical-code or multi-site exact = medium,
only for unnamed functions; fuzzy similarity >= 0.95 high, >= 0.85 medium, lower only for unnamed functions."""
import re
F = {l.split('\t')[0]: l.split('\t')[1] for l in open('../output/functions.tsv', encoding='utf-8').read().splitlines()[1:]}
exact = [l.split('\t') for l in open('exact-all.tsv', encoding='utf-8').read().splitlines()[1:]]
fuzzy = {l.split('\t')[0]: l.split('\t') for l in open('fuzzy.tsv', encoding='utf-8').read().splitlines()[1:]}
IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,62}$')
unnamed = lambda n: n.startswith(('FUN_', 'thunk')) or n.endswith('_thunk')
import json
home = {}
for t in ('v2.4.0', 'v2.3.0'):
    for d in json.load(open(f'ir-{t}.json')).values(): home.setdefault(d['name'], (d['lib'], d['obj']))
ex_rows, fz_rows, seeds = [], [], set()
for a, nm, lib, obj, sz, v, nh, st in exact:
    if lib.startswith('v2.') and nm.split('|')[0] in home:        # full-LTO build: real library/object from the IR
        lib, obj = home[nm.split('|')[0]]; v = v + ' full-LTO'
    cur = F.get(a)
    if cur is None:
        if st == 'unique': seeds.add(a)
        continue
    was = '' if unnamed(cur) else f'; was {cur}'
    if st == 'unique' and IDENT.match(nm):
        ex_rows.append(f'{a}\tfunction\t{nm}\thigh\tbyte-exact match to JieLi SDK {lib}.a:{obj} compiled with JieLi clang 4.0.1 (per-module or full-LTO build, {v}){was}')
    elif unnamed(cur):
        names = [n for n in nm.split('|') if IDENT.match(n)]
        if not names: continue
        suffix = '' if st == 'same-code-names' else f'_{a}'
        also = (': also ' + ', '.join(names[1:])) if len(names) > 1 else ''
        ex_rows.append(f'{a}\tfunction\t{names[0]}{suffix}\tmedium\tbyte-exact JieLi SDK code {lib}.a:{obj} ({st}{also})')
done = {r.split('\t')[0] for r in ex_rows}
for a, (a_, nm, lib, obj, ratio, how, v) in fuzzy.items():
    if how == 'exact' or a in done or a not in F or not IDENT.match(nm): continue
    r = float(ratio); cur = F[a]
    conf = 'high' if r >= 0.95 else 'medium' if (r >= 0.85 or unnamed(cur)) else None
    if not conf: continue
    was = '' if unnamed(cur) else f'; was {cur}'
    fz_rows.append(f'{a}\tfunction\t{nm}\t{conf}\tJieLi SDK {lib}.a:{obj}, compiled-code similarity {ratio} ({how}, {v}){was}')
H = 'address\tkind\tname\tconfidence\tevidence\n'
open('../naming/sdk-exact.tsv', 'w', encoding='utf-8', newline='').write(H + '\n'.join(ex_rows) + '\n')
open('../naming/sdk-fuzzy.tsv', 'w', encoding='utf-8', newline='').write(H + '\n'.join(fz_rows) + '\n')
s = set(open('../scripts/seeds.txt').read().split()); before = len(s)
s |= {'%x' % int(a, 16) for a in seeds}
open('../scripts/seeds.txt', 'w').write('\n'.join(sorted(s)))
print('exact rows', len(ex_rows), 'fuzzy rows', len(fz_rows), 'new seeds', len(s) - before)
