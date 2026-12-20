import pickle,re,collections
def foff(v):
    """runtime address -> app file offset (flash code or the RAM-code load image)"""
    return v - 0x1E00120 if v < 0x2000000 else 0x286FC + v - 0x2000000
def rt(o):
    return o + 0x1E00120 if o < 0x286FC else 0x2000000 + o - 0x286FC
rows=pickle.load(open('corpus.pkl','rb'))
obj={a:(len(b),t,b) for a,b,t in rows}
B=0x1E00120
def shape(t):
    t=t.replace('  #','').strip()
    t=re.sub(r'-?0x[0-9A-Fa-f]+|-?\d+','N',t); t=re.sub(r'\br\d+(_r\d+)?\b','R',t)
    return t
m=collections.defaultdict(collections.Counter); ex={}
for l in open('../output/instructions.tsv',encoding='utf-8'):
    a,n,t=l.rstrip('\n').split('\t',2); a=foff(int(a,16))
    if a not in obj: continue
    g=t.lstrip('} ').split()[0] if t.strip()!='}' else '}'
    s=shape(obj[a][1]); k=(g, len(obj[a][2]))
    m[k][s]+=1; ex.setdefault((k,s),(hex(a+B),obj[a][2].hex(' '),t,obj[a][1]))
for k,c in sorted(m.items()):
    if len(c)>1:
        print(k, dict(c.most_common(8)))
