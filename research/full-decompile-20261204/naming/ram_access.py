"""Static RAM access table from output/instructions.tsv.

Linear per-function constant tracking: `mov rN,#C`, `add rN,rM,#C`, `add rN,#C`, `add rN,rM` (both known) give rN a
known value; any other instruction whose first operand is rN forgets it; branches/labels don't reset (heuristic).
Loads/stores `[rB + off]` / `[rB]` with known rB in RAM (< 0x30000) are recorded with width and direction.
Output: ram-access.tsv (address, widths, reads, writes, functions) for addresses in RAM.
"""
import re, bisect, collections
W = {'lb': 1, 'sb': 1, 'lh': 2, 'sh': 2, 'lw': 4, 'sw': 4, 'ldw': 8, 'sdw': 8}
funcs = sorted((int(l.split('\t')[0], 16), l.split('\t')[1]) for l in open('../output/functions.tsv', encoding='utf-8').read().splitlines()[1:])
ents = [f[0] for f in funcs]
acc = collections.defaultdict(lambda: dict(w=collections.Counter(), r=0, wr=0, f=collections.Counter()))
known = {}; curf = None
for line in open('../output/instructions.tsv', encoding='utf-8'):
    a, n, t = line.rstrip('\n').split('\t', 2); a = int(a, 16)
    i = bisect.bisect_right(ents, a) - 1
    f = funcs[i][1] if i >= 0 else '?'
    if f != curf: known = {}; curf = f
    t = t.lstrip('} ').strip()
    m = re.match(r'(\w+)(?:\.[zs])?\s+(r\d+),\[(r\d+)(?: \+ (-?0x[0-9a-f]+|-?\d+))?\]$', t)
    if m and m.group(1).lstrip('_') in W:
        mn, rd, rb, off = m.groups(); mn = mn.lstrip('_')
        if rb in known:
            addr = known[rb] + (int(off, 0) if off else 0)
            if 0 <= addr < 0x30000:
                e = acc[addr]; e['w'][W[mn]] += 1; e['f'][f] += 1
                if mn.startswith('s'): e['wr'] += 1
                else: e['r'] += 1
        if not mn.startswith('s'): known.pop(rd, None)
        continue
    m = re.match(r'mov (r\d+),#(-?0x[0-9a-f]+)$', t)
    if m: known[m.group(1)] = int(m.group(2), 16) & 0xffffffff; continue
    m = re.match(r'add (r\d+),(r\d+),#(-?0x[0-9a-f]+)$', t)
    if m:
        if m.group(2) in known: known[m.group(1)] = (known[m.group(2)] + int(m.group(3), 16)) & 0xffffffff
        else: known.pop(m.group(1), None)
        continue
    m = re.match(r'add (r\d+),#(-?0x[0-9a-f]+)$', t)
    if m:
        if m.group(1) in known: known[m.group(1)] = (known[m.group(1)] + int(m.group(2), 16)) & 0xffffffff
        continue
    m = re.match(r'(?:mov|add|sub|lsl|lsr|and|or|xor|not|uxt\w|sxt\w|lw|lb|lh|ldw|clr|mul|div\S*|asr|movs|insert|uextra|sextra)\S*\s+(r\d+)', t)
    if m: known.pop(m.group(1), None)
    if t.startswith(('call', 'rts')): known = {k: v for k, v in known.items() if int(k[1:]) >= 4}   # r0-r3 clobbered
with open('worklists/ram-access.tsv', 'w', encoding='utf-8', newline='') as o:
    o.write('address\twidths\treads\twrites\tfunctions\n')
    for addr in sorted(acc):
        e = acc[addr]
        o.write(f"{addr:08x}\t{','.join(f'{k}:{v}' for k, v in sorted(e['w'].items()))}\t{e['r']}\t{e['wr']}\t"
                f"{'; '.join(f'{k}({v})' for k, v in e['f'].most_common(6))}\n")
print('RAM addresses accessed', len(acc))
