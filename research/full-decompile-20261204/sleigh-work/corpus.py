import re,pickle,sys
rows=[]
for l in open(sys.argv[1],encoding='utf-8',errors='replace'):
    m=re.match(r'\s*([0-9a-f]+):\s+((?:[0-9a-f]{2} )+)\s*(.*)$',l)
    if not m: continue
    a=int(m.group(1),16); b=bytes.fromhex(m.group(2).replace(' ','')); t=m.group(3).strip()
    rows.append((a,b,t))
pickle.dump(rows,open('corpus.pkl','wb'))
print(len(rows))
