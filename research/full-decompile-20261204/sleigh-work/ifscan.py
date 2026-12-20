import pickle,re,collections
rows=pickle.load(open('corpus.pkl','rb'))
def w(b,i): return b[2*i]|b[2*i+1]<<8
def sx(v,n): return v-(1<<n) if v>>(n-1)&1 else v
def packed(w2):
    i1623=w2&0xff; i2427=(w2>>8)&0xf; i1622=w2&0x7f; i2325=(w2>>7)&7; i2627=(w2>>10)&3
    if i2427==0: return i1623
    if i2427==3: return i1623*0x01010101
    if i2427==1: return (i1623<<24)|(i1623<<8)
    if i2627==1: return ((0x80|i1622)<<24)>>i2325
    if i2627==2: return ((0x80|i1622)<<16)>>i2325
    if i2627==3: return ((0x80|i1622)<<8)>>i2325
    return None
res=collections.defaultdict(collections.Counter)
for a,b,t in rows:
    if len(b)!=4: continue
    w1=w(b,0); w2=w(b,1)
    if w1>>13!=7: continue
    m=re.match(r'(ifs?) \((.*)\) \{$',t)
    if not m: continue
    op=(w1>>4)&0xff
    cond=m.group(2)
    tmpl=re.sub(r'-?\d+','N',re.sub(r'\br\d+\b','R',cond))
    nums=re.findall(r'(?<![r\d])(-?\d+)',cond)
    kind='reg'
    if nums and not cond.endswith(' 0') or (nums and '&' not in cond):
        v=int(nums[0]); i12=w2&0xfff; kinds=[]
        if v==sx(i12,12): kinds.append('s')
        if v==i12: kinds.append('u')
        p=packed(w2)
        if p is not None and (v&0xffffffff)==p: kinds.append('p')
        kind=''.join(kinds) or 'NONE'
    hi=w2>>12
    res[op][f'{m.group(1)} {tmpl} :{kind}']+=1
for op in sorted(res): print(hex(op), dict(res[op]))
