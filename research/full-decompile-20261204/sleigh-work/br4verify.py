import pickle,collections,re
rows=pickle.load(open('corpus.pkl','rb'))
def w(b,i): return b[2*i]|b[2*i+1]<<8
def sx(v,n): return v-(1<<n) if v>>(n-1)&1 else v
C={0:('if','=='),1:('if','!='),2:('if','>='),3:('if','<'),8:('if','>'),9:('if','<='),0xa:('ifs','>='),0xb:('ifs','<'),0xc:('ifs','>'),0xd:('ifs','<=')}
ok=collections.Counter(); bad=collections.defaultdict(list)
for a,b,t in rows:
    if len(b)!=4: continue
    w1,w2=w(b,0),w(b,1)
    if w1>>13!=7 or (w1>>12)&1==0 and False: pass
    if w1>>13!=7: continue
    op=(w1>>7)&0x3f; t2=t.replace('  #','').strip(); off=sx(w2&0x1ff,9)*2
    if 0x30<=op<=0x3d and (op&0xf) in C:
        kw,o=C[op&0xf]; raw=((w1>>4)&7)<<7|(w2>>9)
        v=sx(raw,10) if (kw=='ifs' or o in('==','!=')) else raw
        d=f'{kw} (r{w1&15} {o} {v}) goto {off}'
    elif 0x11<=op<=0x1d and (op&0xf) in C and op!=0x14:
        kw,o=C[op&0xf]; d=f'{kw} (r{w2>>12} {o} r{w1&15}) goto {off}'
        if (w1>>4)&7 or (w2>>9)&7: d='EXTRA_BITS '+d
    elif op==0x10:
        sub=(w1>>4)&7
        if sub==0: d=f'if (r{w2>>12} == r{w1&15}) goto {off}'
        else: d=f'sub{sub} w2hi={w2>>9:#x}'
    else: continue
    if d==t2: ok[hex(op)]+=1
    else: bad[hex(op)].append((b.hex(' '),t2,d))
print(sorted(ok.items()))
for k,v in bad.items(): print(k,len(v),v[:6])
