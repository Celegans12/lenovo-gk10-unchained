import pickle,re,collections
rows=pickle.load(open('corpus.pkl','rb'))
def w(b,i): return b[2*i]|b[2*i+1]<<8
def sx(v,n): return v-(1<<n) if v>>(n-1)&1 else v
def P(n): n&=7; return f'r{2*n+1}_r{2*n}'
def dec(k,w2):
    A=w2>>12; C=(w2>>8)&15; B=(w2>>4)&15; L=w2&15
    if k==0x1d0:
        if B: return 'B!=0'
        t=(w2>>10)&3; n=((w2>>8)&3)<<4|L
        op={0:'<<=',2:'>>=',3:'>>>='}.get(t)
        return op and f'{P(w2>>13)} {op} {n}'
    if k==0x1d8:
        op={0:'<<=',2:'>>=',3:'>>>='}.get(L)
        return op and B==0 and f'{P(w2>>13)} {op} r{C}'
    if k==0x1f6 and L==0 and not (w2>>4)&1:
        return f'{P(w2>>13)} = {P(w2>>5)} / r{C} (u)'
    if k==0x434: return f"r{A} = {'smax' if L==1 else 'umax'}(r{B}, r{C})"
    if k==0x8f0: return (w2>>13)==0 and f'sp += {sx(w2&0x1fff,13)}'
    if k==0x864:
        op={0:'|=',1:'^=',2:'&=',3:'&= ~'}[w2&3]
        return f'[r{A}+{((w2>>2)&63)*4}] {op}{"" if op.endswith("~") else " "}r{C}'
    if k==0x86c: return f'[r{A}+{((w2>>2)&63)*4}] {">>=" if w2&3==2 else "?"} {C}'
    if k==0x870: return w2==0 and 'trigger'
ok=collections.Counter(); bad=collections.defaultdict(list)
for a,b,t in rows:
    if len(b)!=4: continue
    w1=w(b,0)
    if w1>>13!=7 or (w1>>12)&1: continue
    k=w1&0xfff
    if k not in (0x1d0,0x1d8,0x1f6,0x434,0x8f0,0x864,0x86c,0x870): continue
    d=dec(k,w(b,1)); t2=t.replace('  #','').strip()
    if d==t2: ok[hex(k)]+=1
    else: bad[hex(k)].append((b.hex(' '),t2,d))
print('ok',dict(ok))
for k,v in bad.items(): print(k,len(v),v[:5])
