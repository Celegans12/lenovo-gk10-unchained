"""Merge the per-subsystem naming TSVs into names.tsv and report problems.

Sources: every *.tsv in this folder except names.tsv. Columns:
address  kind  name  confidence  evidence
Rules: a function address must be a function entry in output/functions.tsv;
names must be valid C identifiers and unique; when two sources name the same
address differently, the high-confidence row wins (else the first source) and
the clash is listed in merge-report.txt for review. overrides.tsv (read last)
wins over guesses: it holds the reviewed decisions for clashes. sdk-exact.tsv (byte-exact match to the
JieLi SDK compiled with JieLi's clang) beats everything; sdk-fuzzy.tsv
(names from the JieLi SDK matched by compiled code) beat the guessed names from the other files.
"""
import csv, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENTRIES = {l.split('\t')[0] for l in (HERE.parent / 'output' / 'functions.tsv').read_text(encoding='utf-8').splitlines()[1:]}
IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,62}$')
RANK = {'high': 2, 'medium': 1}

rows, problems, clashes = {}, [], []
PRIO = {'auto-types.tsv': 9, 'sdk-exact.tsv': 4, 'sdk-globals.tsv': 4, 'overrides.tsv': 3, 'final-pass.tsv': 3, 'sdk-fuzzy.tsv': 2, 'sdk-app.tsv': 2}   # read order: higher priority read later, wins (exact SDK code match beats everything)
for src in sorted(HERE.glob('*.tsv'), key=lambda p: PRIO.get(p.name, 0)):
    if src.name == 'names.tsv':
        continue
    for n, r in enumerate(csv.reader(src.open(encoding='utf-8'), delimiter='\t')):
        if n == 0 or not r or not ''.join(r).strip():
            continue
        if len(r) < 5:
            problems.append(f'{src.name}:{n+1}: short row {r}'); continue
        addr, kind, name, conf, ev = (x.strip() for x in r[:5])
        addr = addr.lower().removeprefix('0x').zfill(8)
        if kind not in ('function', 'data') or conf not in RANK or not IDENT.match(name):
            problems.append(f'{src.name}:{n+1}: bad kind/confidence/name {r[:4]}'); continue
        if kind == 'function' and addr not in ENTRIES:
            problems.append(f'{src.name}:{n+1}: {addr} is not a function entry ({name})'); continue
        typ = r[5].strip() if len(r) > 5 and kind == 'data' else ''      # optional C type for data rows
        row = (addr, kind, name, conf, f'{ev} ({src.stem})'.replace('\t', ' '), typ)
        key = (addr, kind)
        if key in rows:
            old = rows[key]
            if src.name == 'auto-types.tsv':                     # only contributes a type to an existing name
                if not old[5] and typ: rows[key] = old[:5] + (typ,)
                continue
            if old[2] != name and PRIO.get(src.name, 0) == 0:
                clashes.append(f'{addr} {kind}: {old[2]} [{old[3]}, {old[4]}]  vs  {name} [{conf}, {row[4]}]')
            oldsrc = old[4].rsplit('(', 1)[-1].rstrip(')') + '.tsv'
            if PRIO.get(src.name, 0) > PRIO.get(oldsrc, 0) or (PRIO.get(src.name, 0) == PRIO.get(oldsrc, 0) and RANK[conf] > RANK[old[3]]):
                rows[key] = row
        elif src.name != 'auto-types.tsv':
            rows[key] = row

# unique names: suffix later duplicates
seen = {}
for key in sorted(rows):
    r = rows[key]
    if r[2] in seen:
        new = f'{r[2]}_{key[0]}'
        problems.append(f'duplicate name {r[2]} at {seen[r[2]]} and {key[0]}; renamed second to {new}')
        rows[key] = (r[0], r[1], new, r[3], r[4], r[5])
    seen[rows[key][2]] = key[0]

with (HERE / 'names.tsv').open('w', encoding='utf-8', newline='') as f:
    f.write('address\tkind\tname\tconfidence\tevidence\ttype\n')
    for key in sorted(rows):
        f.write('\t'.join(rows[key]) + '\n')
clashes = [c for c in clashes if not rows[(c.split()[0], c.split()[1].rstrip(':'))][4].endswith(('(overrides)', '(final-pass)', '(sdk-exact)', '(sdk-fuzzy)', '(sdk-globals)', '(sdk-app)'))]
report = [f'rows={len(rows)} functions={sum(k[1]=="function" for k in rows)} data={sum(k[1]=="data" for k in rows)}',
          '', 'CLASHES (same address, different names):', *clashes, '', 'PROBLEMS:', *problems]
(HERE / 'merge-report.txt').write_text('\n'.join(report) + '\n', encoding='utf-8')
print('\n'.join(report[:1]), f'clashes={len(clashes)} problems={len(problems)}')
