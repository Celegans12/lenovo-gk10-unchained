"""Minimal ar + ELF32 (pi32v2, machine 0xF1) reader: functions with bytes and relocation offsets."""
import struct, collections
def ar_members(path):
    d=open(path,'rb').read(); assert d[:8]==b'!<arch>\n'; i=8; longnames=b''
    while i+60<=len(d):
        h=d[i:i+60]; name=h[:16].decode().strip(); size=int(h[48:58]); body=d[i+60:i+60+size]
        if name=='//': longnames=body
        elif name not in ('/','/SYM64/'):
            if name.startswith('/') and name[1:].isdigit():
                o=int(name[1:]); name=longnames[o:longnames.index(b'/',o)].decode()
            yield name.rstrip('/'), body
        i+=60+size+(size&1)
def elf(o):
    if o[:4]!=b'\x7fELF': return None
    e_machine=struct.unpack_from('<H',o,18)[0]; shoff=struct.unpack_from('<I',o,32)[0]
    shentsize,shnum,shstrndx=struct.unpack_from('<HHH',o,46)
    S=[struct.unpack_from('<IIIIIIIIII',o,shoff+k*shentsize) for k in range(shnum)]
    strsec=S[shstrndx]; nm=lambda off,sec: o[sec[4]+off:o.index(b'\0',sec[4]+off)].decode('latin1')
    secs=[dict(name=nm(s[0],strsec),type=s[1],off=s[4],size=s[5],link=s[6],info=s[7],entsize=s[9]) for s in S]
    syms=[]; rels=collections.defaultdict(list)
    for k,s in enumerate(secs):
        if s['type']==2:
            strt=secs[s['link']]
            for j in range(s['size']//16):
                st_name,st_value,st_size,st_info,st_other,st_shndx=struct.unpack_from('<IIIBBH',o,s['off']+16*j)
                syms.append(dict(name=o[strt['off']+st_name:o.index(b'\0',strt['off']+st_name)].decode('latin1'),value=st_value,size=st_size,type=st_info&15,bind=st_info>>4,shndx=st_shndx))
    for k,s in enumerate(secs):
        if s['type'] in (9,4):
            es=8 if s['type']==9 else 12
            for j in range(s['size']//es):
                r_off,r_info=struct.unpack_from('<II',o,s['off']+es*j)
                add=struct.unpack_from('<i',o,s['off']+es*j+8)[0] if es==12 else 0
                rels[s['info']].append((r_off,r_info&255,r_info>>8,add))
    return dict(machine=e_machine,secs=secs,syms=syms,rels=rels,raw=o)
def functions(path):
    for mname,body in ar_members(path):
        E=elf(body)
        if not E: continue
        for s in E['syms']:
            if s['type']==2 and 0<s['shndx']<len(E['secs']) and s['size']>0:
                sec=E['secs'][s['shndx']]
                if sec['type']==8: continue
                code=E['raw'][sec['off']+s['value']:sec['off']+s['value']+s['size']]
                rel=[(r[0]-s['value'],r[1],r[2]) for r in E['rels'].get(s['shndx'],[]) if s['value']<=r[0]<s['value']+s['size']]
                yield dict(lib=path, obj=mname, name=s['name'], section=sec['name'], code=code, rels=rel, E=E, bind=s['bind'])
