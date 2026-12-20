import pickle,re,collections,sys
def foff(v):
    """runtime address -> app file offset (flash code or the RAM-code load image)"""
    return v - 0x1E00120 if v < 0x2000000 else 0x286FC + v - 0x2000000
def rt(o):
    return o + 0x1E00120 if o < 0x286FC else 0x2000000 + o - 0x286FC
rows=pickle.load(open('corpus.pkl','rb'))
obj={a:(len(b),t) for a,b,t in rows}
B=0x1E00120
def norm(s, ghidra):
    s=s.replace('  #','')
    regs=collections.Counter(re.findall(r'\b(r\d+|sp|rets|psr|reti|pc)\b',s))
    s2=re.sub(r'\b(r\d+)\b',' ',s)
    nums=[]
    for x in re.findall(r'-?0x[0-9a-fA-F]+|-?\d+',s2):
        v=int(x,16) if 'x' in x.lower() else int(x)
        v&=0xffffffff
        if v: nums.append(v)
    return regs,collections.Counter(nums)
fam=collections.defaultdict(lambda:[0,0]); bad=collections.defaultdict(list)
for l in open('../output/instructions.tsv',encoding='utf-8'):
    a,n,t=l.rstrip('\n').split('\t',2); a=foff(int(a,16)); n=int(n)
    if a not in obj or obj[a][0]!=n: continue
    o=obj[a][1]
    if re.search(r'goto|call|rep |loop|\[--sp\]|\[sp\+\+\]|= \[sp|\] = \{|\{.*\} = ',o) or t.startswith(('call','goto','push','pop','b','j','rep')): continue
    m=t.split()[0]
    k=m if not m.startswith('if') else m+' '+re.sub(r'#?-?0x[0-9a-f]+|r\d+','X',t)
    gr,gn=norm(t,1); orr,on=norm(o,0)
    good = gr==orr and gn==on
    fam[k][0 if good else 1]+=1
    if not good: bad[k].append((hex(a+B),t,o))
mine=re.compile(r'^(lb\.[zs]|sb|lh\.z|sh|ifs?|lsl|lsr|asr|div|umax|smax|add|trigger|xor)')
for k,(g,b_) in sorted(fam.items(), key=lambda x:-x[1][1]):
    if b_ and (mine.match(k) or '-a' in sys.argv): print(f'{k:40s} ok={g} bad={b_}', bad[k][:3])
