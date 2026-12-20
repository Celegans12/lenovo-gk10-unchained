"""Keep the wiki's `code` names in step with names.tsv.

Builds worklists/rename-map.tsv (old name -> current name) from every naming source and the "was X"/"replaces X"
notes in the evidence, then replaces `old` with `new` inside backticks in wiki/*.md (not log.md / history-2026-10.md).
Run after merge_names.py whenever names change.
"""
import glob, os, re
from pathlib import Path
H = Path(__file__).resolve().parent
cur = {l.split('\t')[0]: l.split('\t')[2] for l in (H / 'names.tsv').read_text(encoding='utf-8').splitlines()[1:]}
old = {}
for p in H.glob('*.tsv'):
    if p.name == 'names.tsv': continue
    for l in p.read_text(encoding='utf-8').splitlines()[1:]:
        r = l.split('\t')
        if len(r) < 3: continue
        a = r[0].lower().removeprefix('0x').zfill(8)
        if a in cur and r[2] != cur[a]: old.setdefault(r[2], cur[a])
for l in (H / 'names.tsv').read_text(encoding='utf-8').splitlines()[1:]:
    r = l.split('\t')
    for m in re.finditer(r'(?:; was|replaces) (\w+)', r[4]):
        if m.group(1) != r[2]: old.setdefault(m.group(1), r[2])
curset = set(cur.values())
rm = {o: n for o, n in old.items() if o not in curset}
(H / 'worklists' / 'rename-map.tsv').write_text('old\tnew\n' + ''.join(f'{o}\t{n}\n' for o, n in sorted(rm.items())), encoding='utf-8')
wiki = H.parents[2] / 'wiki'
total = 0
for p in wiki.rglob('*.md'):
    if p.name in ('log.md', 'history-2026-10.md'): continue
    s = p.read_text(encoding='utf-8'); n = 0
    def f(m):
        nonlocal_n = rm.get(m.group(1))
        return '`' + nonlocal_n + '`' if nonlocal_n else m.group(0)
    s2 = re.sub(r'`([A-Za-z_]\w*)`', f, s)
    if s2 != s:
        changed = sum(1 for a, b in zip(re.findall(r'`(\w+)`', s), re.findall(r'`(\w+)`', s2)) if a != b)
        p.write_text(s2, encoding='utf-8'); total += changed; print(p.relative_to(wiki), changed)
print('rename map', len(rm), 'wiki names updated', total)
