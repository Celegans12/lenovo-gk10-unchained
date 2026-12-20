import pickle,re,collections
rows=pickle.load(open('corpus.pkl','rb'))
def w(b,i): return b[2*i]|b[2*i+1]<<8
def sx(v,n): return v-(1<<n) if v>>(n-1)&1 else v
def dec(k,w1,w2):
    A=w2>>12; C=(w2>>8)&15; B=(w2>>4)&15; L=w2&15
    s9=sx(((w1&1)<<8)|(C<<4)|L,9)
    if k in (0xe58,0xe59): return f'r{A} = b[++r{B}={s9}] (u)'
    if k in (0xe5c,0xe5d): return f'r{A} = b[++r{B}={s9}] (s)'
    if k in (0xe5a,0xe5b): return f'b[++r{B}={s9}] = r{A}'
    if k in (0xe50,0xe51): return f'r{A} = b[r{B}+{s9}] (u)'
    if k in (0xe54,0xe55): return f'r{A} = b[r{B}+{s9}] (s)'
    if k in (0xe52,0xe53): return f'b[r{B}+{s9}] = r{A}'
    if k in (0xed0,0xed1): return f'r{A} = b[r{B}++={s9}] (u)'
    if k in (0xed4,0xed5): return f'r{A} = b[r{B}++={s9}] (s)'
    if k in (0xed2,0xed3): return f'b[r{B}++={s9}] = r{A}'
    h=((w1&1)<<8)|(C<<4)|(L&0xe)
    if k in (0xd58,0xd59): return f'h[++r{B}={h}] = r{A}' if L&1 else f'r{A} = h[++r{B}={h}] (u)'
    if k in (0xd5c,0xd5d): return f'h[++r{B}={h}] = r{A}' if L&1 else f'r{A} = h[++r{B}={h}] (s)'
    return None
ok=collections.Counter(); bad=collections.defaultdict(list)
for a,b,t in rows:
    if len(b)!=4: continue
    w1=w(b,0)
    if w1>>13!=7 or (w1>>12)&1: continue
    k=w1&0xfff
    d=dec(k,w1,w(b,1))
    if d is None: continue
    t2=t.replace('  #','').strip()
    if d==t2: ok[hex(k)]+=1
    else: bad[hex(k)].append((b.hex(' '),t2,d))
print('ok',dict(ok))
for k,v in bad.items(): print(k,len(v),v[:4])
