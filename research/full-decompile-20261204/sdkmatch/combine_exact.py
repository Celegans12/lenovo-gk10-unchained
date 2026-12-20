"""Combine exact-match sets into exact-all.tsv. A unique hit wins over non-unique ones; two different unique names
at one address (tiny functions with identical code in different modules) become 'same-code-names'."""
import sys
files = sys.argv[1:] or ['exact.tsv', 'exact-lto.tsv', 'exact-lto-allext.tsv', 'exact-app.tsv']
H = open(files[0], encoding='utf-8').readline()
rows = {}
for p in files:
    for l in open(p, encoding='utf-8').read().splitlines()[1:]:
        r = l.split('\t'); a = r[0]
        if a not in rows: rows[a] = r; continue
        o = rows[a]
        if o[7] != 'unique' and r[7] == 'unique': rows[a] = r
        elif o[7] == 'unique' and r[7] == 'unique' and o[1].split('.')[0] != r[1].split('.')[0]:
            o[1] = o[1] + '|' + r[1]; o[7] = 'same-code-names'
open('exact-all.tsv', 'w', encoding='utf-8', newline='').write(H + ''.join('\t'.join(rows[a]) + '\n' for a in sorted(rows)))
import collections; print(collections.Counter(r[7] for r in rows.values()))
