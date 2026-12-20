"""SDK app-layer functions (in sdk.elf, not in any library) vs firmware app-range functions: best pairs for review."""
import json, collections
import fuzzy as Z
FW = Z.parse_fw()
libnames = set()
for t in ('v2.4.0', 'v2.3.0'): libnames |= {v['name'] for v in json.load(open(f'ir-{t}.json')).values()}
app = {k[0]: v for k, v in Z.parse_sdk('../sdkapp/v2.4.0.dis.txt').items() if k[0] not in libnames and len(v) >= 6}
names = {l.split('\t')[0]: l.split('\t')[1] for l in open('../output/functions.tsv', encoding='utf-8').read().splitlines()[1:]}
fw = [a for a in FW if 0x1E16000 <= a < 0x1E22000 and len(FW[a]) >= 6]
print('sdk app functions', len(app), 'firmware app-range functions', len(fw))
pairs = []
for a in fw:
    best = sorted(((Z.ratio(FW[a], s), n) for n, s in app.items()), reverse=True)[:2]
    if best and best[0][0] >= 0.6:
        pairs.append((best[0][0], f'{a:08x}', names.get(f'{a:08x}'), best[0][1], round(best[1][0], 2) if len(best) > 1 else 0))
pairs.sort(reverse=True)
with open('app-pairs.tsv', 'w', encoding='utf-8', newline='') as f:
    f.write('ratio\tfw\tcurrent\tsdk_app_function\tsecond_best\n')
    for p in pairs: f.write('\t'.join(str(x) for x in p) + '\n')
print('pairs >= 0.6:', len(pairs), ' >= 0.85:', sum(p[0] >= 0.85 for p in pairs))
for p in pairs[:40]: print(round(p[0], 2), p[1], p[2], '->', p[3], p[4])
