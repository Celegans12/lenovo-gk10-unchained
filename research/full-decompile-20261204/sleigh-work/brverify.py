import pickle,collections,re
rows=pickle.load(open('corpus.pkl','rb'))
def w(b,i): return b[2*i]|b[2*i+1]<<8
def sx(v,n): return v-(1<<n) if v>>(n-1)&1 else v
def packed(w2):
    i1623=w2&0xff; i2427=(w2>>8)&0xf; i1622=w2&0x7f; i2325=(w2>>7)&7; i2627=(w2>>10)&3
    if i2427==0: return i1623
    if i2427==3: return i1623*0x01010101
    if i2427==1: return (i1623<<16)|i1623
    if i2427==2: return (i1623<<24)|(i1623<<8)
    return (((0x80|i1622)<<(8*(4-i2627)))>>i2325)&0xffffffff
C={0:('if','=='),1:('if','!='),2:('if','>='),3:('if','<'),8:('if','>'),9:('if','<='),0xa:('ifs','>='),0xb:('ifs','<'),0xc:('ifs','>'),0xd:('ifs','<=')}
ok=collections.Counter(); bad=[]
for a,b,t in rows:
    if len(b)!=6: continue
    w1,w2,w3=w(b,0),w(b,1),w(b,2)
    if w1>>8!=0xff or (w1&0xc0): continue
    code=w1&0x1f; pk=(w1>>5)&1
    if code not in C: bad.append((hex(a),b.hex(' '),t,'code')); continue
    kw,op=C[code]
    if pk: v=packed(w2); v=sx(v,32)
    else: v=sx(w2&0xfff,12) if (kw=='ifs' or op in('==','!=')) else w2&0xfff
    d=f'{kw} (r{w2>>12} {op} {v}) goto {sx(w3,16)*2}'
    if d==t.replace('  #','').strip(): ok[(code,pk)]+=1
    else: bad.append((hex(a),b.hex(' '),t,d))
print(sum(ok.values()),sorted(ok.items())); print(len(bad)); [print(x) for x in bad[:20]]
