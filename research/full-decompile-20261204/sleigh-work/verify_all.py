"""Run all decode checks against JieLi's objdump (run after any change to the JieLi SLEIGH files + rebuild).

1. alignment: every Ghidra instruction starts where the objdump starts one, same length
2. crosscheck.py: registers/constants of non-branch instructions
3. brcheck.py: condition/regs/constant/target of every branch
4. opcheck.py: each Ghidra mnemonic maps to one consistent objdump operation (manual review of the list)
Usage (from sleigh-work/):  python verify_all.py      (needs corpus.pkl: python corpus.py <objdump listing>)
"""
import pickle, subprocess, sys, collections
def foff(v):
    """runtime address -> app file offset (flash code or the RAM-code load image)"""
    return v - 0x1E00120 if v < 0x2000000 else 0x286FC + v - 0x2000000
def rt(o):
    return o + 0x1E00120 if o < 0x286FC else 0x2000000 + o - 0x286FC
rows = pickle.load(open('corpus.pkl', 'rb'))
obj = {a: len(b) for a, b, t in rows}
B = 0x1E00120; c = collections.Counter()
for l in open('../output/instructions.tsv', encoding='utf-8'):
    a, n, t = l.rstrip('\n').split('\t', 2); a = foff(int(a, 16))
    if not (0 <= a < 0x286FC + 0x4508): continue
    c['same' if obj.get(a) == int(n) else ('length-differs' if a in obj else 'not-an-objdump-start')] += 1
print('1 alignment:', dict(c))
cc = subprocess.run([sys.executable, 'crosscheck.py', '-a'], capture_output=True, text=True).stdout.strip().splitlines()
print('2 crosscheck: mismatching mnemonic families:', len(cc), '(expected: 4-5 display-only `--=` lines)')
for l in cc: print('   ', l[:150])
print('3 brcheck:', subprocess.run([sys.executable, 'brcheck.py'], capture_output=True, text=True).stdout.strip().splitlines()[0])
op = subprocess.run([sys.executable, 'opcheck.py'], capture_output=True, text=True).stdout
open('opcheck-result.txt', 'w').write(op)
print('4 opcheck: written to opcheck-result.txt (', len(op.splitlines()), 'multi-shape mnemonics; review for operation mix-ups)')
