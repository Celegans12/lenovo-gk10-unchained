"""Per-function features from JieLi SDK bitcode libraries (llvmlite). Output: ir-<tag>.json"""
import sys, re, json, os
sys.path.insert(0, os.path.dirname(__file__))
from jlar import ar_members
import llvmlite.binding as llvm
tag, libdir = sys.argv[1], sys.argv[2]
LIBS = ['system','btstack','btctrler','cpu','update','rcsp_stack','crypto_toolbox_Osize','math','agreement']
out = {}
os.environ.setdefault('LLVM_DISABLE_WARNINGS', '1')
for lib in LIBS:
    for obj, b in ar_members(f'{libdir}/{lib}.a'):
        if b[:4] != b'BC\xc0\xde': continue
        try: txt = str(llvm.parse_bitcode(b))
        except Exception as e: print('FAIL', lib, obj, str(e)[:80], file=sys.stderr); continue
        strings = {}
        for m in re.finditer(r'^(@[\w.$]+) = .*?c"((?:[^"\\]|\\.)*)"', txt, re.M):
            s = re.sub(r'\\([0-9A-Fa-f]{2})', lambda x: chr(int(x.group(1), 16)), m.group(2)).rstrip('\0')
            strings[m.group(1)] = s
        files = dict(re.findall(r'^(!\d+) = !DIFile\(filename: "([^"]*)"', txt, re.M))
        for m in re.finditer(r'^define ([^@]*)@([\w.$]+)\((.*?)\)(.*?)\{\n(.*?)^\}', txt, re.M | re.S):
            ret, name, args, attrs, body = m.groups()
            sec = re.search(r'section "([^"]*)"', attrs)
            calls = re.findall(r'call [^@]*@([\w.$]+)\(', body)
            consts = sorted({int(c) & 0xffffffff for c in re.findall(r'\bi(?:32|16|8|64) (-?\d+)\b', body) if abs(int(c)) > 1})
            refs = re.findall(r'(@[\w.$]+)', body)
            strs = sorted({strings[r] for r in refs if r in strings})
            glob = sorted({r[1:] for r in refs if r not in strings and r[1:] not in calls and not r.startswith('@llvm.')})
            ninst = body.count('\n  ') 
            key = name if name not in out else f'{name}@{lib}:{obj}'
            out[key] = dict(name=name, lib=lib, obj=obj, section=sec.group(1) if sec else '', static='internal' in ret,
                            nargs=0 if args.strip() in ('', 'void') else args.count(',') + 1,
                            calls=calls, consts=consts, strings=strs, globals=glob, ninst=ninst)
json.dump(out, open(f'ir-{tag}.json', 'w'), indent=0)
print(tag, 'functions', len(out), 'libs', {l: sum(1 for v in out.values() if v['lib'] == l) for l in LIBS})
