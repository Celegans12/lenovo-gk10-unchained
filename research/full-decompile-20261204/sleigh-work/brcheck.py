import pickle,re,collections
def foff(v):
    """runtime address -> app file offset (flash code or the RAM-code load image)"""
    return v - 0x1E00120 if v < 0x2000000 else 0x286FC + v - 0x2000000
def rt(o):
    return o + 0x1E00120 if o < 0x286FC else 0x2000000 + o - 0x286FC
rows=pickle.load(open('corpus.pkl','rb'))
obj={a:(len(b),t) for a,b,t in rows}
B=0x1E00120
MN={'je':'==','jne':'!=','ja':'>','jae':'>=','jb':'<','jbe':'<=','jg':'>','jge':'>=','jl':'<','jle':'<=','jz':'==','jnz':'!=','jmz':'==','jmnz':'!=','decjnz':'!='}
def parse_obj(t,a,n):
    m=re.search(r'goto (-?\d+)$',t)
    if not m: return None
    tgt=rt(a)+n+int(m.group(1))
    cond=t[:m.start()]
    op=re.findall(r'(==|!=|<=|>=|<|>)',cond)
    regs=re.findall(r'\br\d+\b',cond); nums=[(int(x,16) if 'x' in x else int(x))&0xffffffff for x in re.findall(r'-?0x[0-9A-Fa-f]+|(?<![r\w])-?\d+',cond)]
    return (op[-1] if op else None, regs, sorted(nums), tgt)
def parse_g(t):
    m=re.search(r'0x0*([0-9a-f]{7,8})$',t)
    if not m: return None
    tgt=int(m.group(1),16); body=t[:m.start()]
    mn=t.split()[0]
    if mn.startswith('if'):
        op=re.findall(r'(==|!=|<=|>=|<|>)',body); op=op[-1] if op else None
    elif mn in MN: op=MN[mn]
    elif mn=='goto': op=None
    else: return ('?',mn)
    regs=re.findall(r'\br\d+\b',body); nums=[]
    for x in re.findall(r'#?-?0x[0-9a-f]+|(?<![r\w#])-?\d+',(body.split(None,1)+[''])[1]):
        x=x.lstrip('#'); nums.append((int(x,16) if 'x' in x else int(x))&0xffffffff)
    if mn in('jz','jnz'): nums.append(0)
    return (op, regs, sorted(nums), tgt)
c=collections.Counter(); bad=[]
for l in open('../output/instructions.tsv',encoding='utf-8'):
    a,n,t=l.rstrip('\n').split('\t',2); a0=foff(int(a,16))
    if a0 not in obj or 'goto' not in obj[a0][1] or 'goto r' in obj[a0][1]: continue
    o=parse_obj(obj[a0][1].replace('  #','').strip(),a0,int(n)); g=parse_g(t.lstrip('} ').strip())
    if g is None or o is None: c['unparsed']+=1; bad.append((a,t,obj[a0][1])); continue
    if o[0]==g[0] and o[3]==g[3] and sorted(o[1])==sorted(g[1]) and [x for x in o[2] if x]==[x for x in g[2] if x]: c['ok']+=1
    else: c['bad']+=1; bad.append((a,t,obj[a0][1]))
print(c); [print(x) for x in bad[:25]]
