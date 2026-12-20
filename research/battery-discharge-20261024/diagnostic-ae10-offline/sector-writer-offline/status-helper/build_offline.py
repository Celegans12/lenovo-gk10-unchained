"""Reproducible file-only PI32 analysis build. No uploader, cipher, or live mode.

The output includes untouched native mutation handlers and is not protected by
a target mutation lock. Only offline plaintext/ELF analysis output is emitted.
No full raw firmware image, encrypted helper, or transport module is produced.
"""
from pathlib import Path
import hashlib
import json
import os
import re
import struct
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[4]
BUILD=HERE/'build'
TOOLS=ROOT/'research/persistent-extraction-20261020/pi32-tooling/official-toolchain/C$/JL/pi32/bin'
PARENT=ROOT/'research/persistent-extraction-20261020/br23-helper-side-effect-review/candidate.qe-bypass.decoded.analysis.bin'
BASE,SIZE,HOOK,OVERLAY=0x12000,0x2c00,0x12c0c,0x14978
HOST_ACTUAL_WRITE_PERMIT=False
PARENT_SHA='841d46c3030e8a3ad0f830b4b2e88b4f3dc55225106e3f2a53ffa6b05dd38e7a'
PROBE_SHA='93c6b49f87514488d9ec45eb211f00c5e7dc1b326dba588d2662a28a7ce0aaef'
TOOL_PINS={
 'clang.exe':'d4bc97cf421c1ccc373dd8924ce88720ff7457b3f1478d15df4aeda6ae923bce',
 'pi32v2-lto-wrapper.exe':'ff78492bbc19f0f2a1751319e332fdcba43a368319685d58da6c5e15e16f9bb7',
 'llvm-objdump.exe':'9decdd87822ab10a034eff692bc2564e5cd75810818fccfcda1f9201dbe08892',
 'llvm-nm.exe':'12eb85d0d2f890e7ee425ed50646910fd344ae311d4f7b9e9848594f74fcf519',
}

def sha(b): return hashlib.sha256(b).hexdigest()

def sections(b):
    assert b[:7]==b'\x7fELF\x01\x01\x01'
    h=struct.unpack_from('<HHIIIIIHHHHHH',b,16)
    assert h[1]==241 and h[10]==40
    rows=[struct.unpack_from('<10I',b,h[5]+i*40) for i in range(h[11])]
    strings=rows[h[12]];names=b[strings[4]:strings[4]+strings[5]]
    return {names[r[0]:].split(b'\0',1)[0].decode():r for r in rows}

def full_elf(data):
    names=b'\0.text\0.shstrtab\0';offset=0x100;no=offset+len(data);so=(no+len(names)+3)&~3
    ident=b'\x7fELF'+bytes([1,1,1,0])+bytes(8)
    h=ident+struct.pack('<HHIIIIIHHHHHH',2,241,1,BASE,0,so,0,52,0,0,40,3,2)
    sec=bytes(40)+struct.pack('<10I',1,1,6,BASE,offset,len(data),0,0,2,0)
    sec+=struct.pack('<10I',7,3,0,0,no,len(names),0,0,1,0)
    return (h.ljust(offset,b'\0')+data+names).ljust(so,b'\0')+sec

def annotate(text):
    out=[]
    for line in text.splitlines():
        m=re.match(r'\s*([0-9a-f]+):\s+((?:[0-9a-f]{2}\s+)+)\s*(.*)',line)
        if m:
            branch=re.search(r'\b(?:call|goto) (-?\d+)(?:\s|$)',m[3])
            if branch:line+=f' ; target=0x{int(m[1],16)+len(m[2].split())+int(branch[1]):x}'
        out.append(line)
    return '\n'.join(out)+'\n'

def main():
    if sys.argv[1:]:raise ValueError('No arguments, activation, encryption, or device mode')
    assert HOST_ACTUAL_WRITE_PERMIT is False
    original=PARENT.read_bytes()
    assert sha(original)==PARENT_SHA and len(original)==SIZE
    assert original[HOOK-BASE:HOOK-BASE+14]==bytes.fromhex('d0eca000911642167316bfea86fe')
    assert original[0x1e42:0x1e48]==bytes.fromhex('c1ffc7d82081')
    assert original[OVERLAY-BASE:]==bytes(0x288)
    assert sha((HERE/'status_probe.c').read_bytes())==PROBE_SHA
    for name,pin in TOOL_PINS.items():assert sha((TOOLS/name).read_bytes())==pin,name
    BUILD.mkdir(exist_ok=True)
    env=os.environ.copy();env['PATH']=str(TOOLS)+os.pathsep+env['PATH'];commands=[]
    def run(args):
        p=subprocess.run([str(a) for a in args],cwd=HERE,env=env,capture_output=True,text=True)
        commands.append(dict(args=[str(a) for a in args],returncode=p.returncode,stdout=p.stdout,stderr=p.stderr))
        (BUILD/'commands.json').write_text(json.dumps(commands,indent=2)+'\n')
        if p.returncode:raise RuntimeError(p.stdout+p.stderr)
        return p.stdout
    flags=['-target','pi32v2','-mcpu=r3','-integrated-as','-flto','-Oz','-ffreestanding',
           '-fno-builtin','-fno-common','-ffunction-sections','-fdata-sections','-Wall','-Wextra','-Werror']
    for name in ('hook.S','selector.c','status_probe.c'):
        run([TOOLS/'clang.exe',*flags,'-c',HERE/name,'-o',BUILD/(name+'.o')])
    elf=BUILD/'FD05-512-ANALYSIS-ONLY.elf'
    run([TOOLS/'pi32v2-lto-wrapper.exe','-o',elf,'--gc-sections','--dont-complain-call-overflow',
         '--plugin-opt=mcpu=r3','--plugin-opt=-mattr=+fprev1','-Tselector.ld',
         '-M='+str(BUILD/'linker.map'),*[BUILD/(n+'.o') for n in ('hook.S','selector.c','status_probe.c')]])
    blob=elf.read_bytes();sec=sections(blob)
    image=bytearray(original);placements=[]
    for name,addr,limit in (('.hook',HOOK,14),('.selector',OVERLAY,0x288)):
        r=sec[name];data=blob[r[4]:r[4]+r[5]]
        assert r[3]==addr and 0<len(data)<=limit and (name!='.hook' or len(data)==14)
        image[addr-BASE:addr-BASE+len(data)]=data
        placements.append(dict(name=name,address=hex(addr),bytes=len(data),sha256=sha(data)))
    assert not sec.get('.bss',(0,0,0,0,0,0))[5]
    assert all(n in ('.hook','.selector') or not r[5] for n,r in sec.items() if r[2]&2)
    image[0x1e46]=0x8a
    changes=[i for i,(x,y) in enumerate(zip(original,image)) if x!=y]
    assert 0x1e46 in changes
    assert all(HOOK-BASE<=i<HOOK-BASE+14 or OVERLAY-BASE<=i<OVERLAY-BASE+placements[1]['bytes'] or i==0x1e46 for i in changes)
    assert image[0x18fe:0x1900]==bytes.fromhex('8000')
    # Exact unchanged code: native send/chunk loop, ioctl/erase flow excluding
    # the one immediate byte, program path and native read adapter/driver.
    for a,z in ((0x12c1a,0x12c2c),(0x12ca6,0x12d0c),(0x12d0c,0x12d6c),
                (0x12926,0x1293a),(0x1360e,0x13630),(0x13d76,0x13e12)):
        assert image[a-BASE:z-BASE]==original[a-BASE:z-BASE]
    plaintext=BUILD/'HELPER-PLAINTEXT-ANALYSIS-ONLY.bin'
    plaintext.write_bytes(image)
    whole=BUILD/'HELPER-ANALYSIS-ONLY.elf';whole.write_bytes(full_elf(image))
    symbols=run([TOOLS/'llvm-nm.exe','-n',elf]);(BUILD/'symbols.txt').write_text(symbols)
    assert not any(re.search(r'\bU\b',line) for line in symbols.splitlines())
    assert any(re.search(r'^0001360e\s+A\s+stock_flash_read$',line) for line in symbols.splitlines())
    (BUILD/'selector.disassembly.txt').write_text(annotate(run([TOOLS/'llvm-objdump.exe','-d','-r',elf])))
    (BUILD/'helper.disassembly.txt').write_text(annotate(run([TOOLS/'llvm-objdump.exe','-d',whole])))
    manifest=dict(
        status='OFFLINE ANALYSIS ONLY; contains reachable stock mutation handlers; never uploaded',
        hardware_access=False,host_actual_write_permit=False,encrypted_helper_emitted=False,
        uploader_supplied=False,raw_firmware_emitted=False,target_mutation_hardlock=False,
        parent_sha256=PARENT_SHA,probe_source_sha256=PROBE_SHA,tool_sha256=TOOL_PINS,
        source_sha256={n:sha((HERE/n).read_bytes()) for n in ('selector.c','status_probe.c','hook.S','selector.ld','build_offline.py')},
        plaintext_analysis_sha256=sha(image),linked_overlay_elf_sha256=sha(blob),
        full_analysis_elf_sha256=sha(whole.read_bytes()),placement=placements,
        overlay_capacity=0x288,overlay_remaining=0x288-placements[1]['bytes'],
        changed_byte_count=len(changes),changed_decoded_offsets=[hex(i) for i in changes],
        erase_substitution=dict(instruction_address='0x13e42',instruction_before='c1ffc7d82081',
            instruction_after='c1ffc7d88a81',decoded_offset='0x1e46',runtime_address='0x13e46',
            old_constant='0x8120d8c7',new_constant='0x818ad8c7',kind=2,opcode_before='20',opcode_after='8a',
            global_effect='All kind2 calls change, including FB02/ioctl202 magic AFD3B653 capacity-minus4096 path; host must exclude FB02.'),
        fd05_contract=dict(native_header_bytes=23,cdb_bytes=16,direction='DATA_IN 0x80',lun=0,
            status=dict(length=64,addresses={'0':'SR1 opcode05','1':'SR2 opcode35'}),
            flash=dict(length=256,min_address='0x0',max_address='0x7ff00',alignment_required=False,
                       native_target='0x1360e',native_abi='r0=0 unused; r1=out; r2=256; r3=raw address'),
            rejection='Fill all256 scratch bytes with FF; no SPI/callback; unchanged outer FD05 still sends chunk and may return SCSI success.',
            outer_chunk_guard='Current r4/r7 must equal exact full CDB address/length and native wire count; no partial status dispatch.'),
        limits=['No live activation, erase, program, or firmware payload was performed or emitted.',
            'Stock FB01/FB04 and other mutation routes remain callable; this is not a target-side allowlist.',
            'Native read/program/erase, USB transfer, watchdog and timing behavior remain stock and are not proven bounded.',
            '65536 controller polls bound each status byte in software, not wall-clock time.',
            'No post-erase completion proof is provided by FB01 acknowledgement; external status/readback contract remains required.',
            '512-byte erase is documented/advertised but no physical test or unambiguous numeric512-byte timing is established.',
            'No reset/release integration or active host accompanies this artifact.'])
    (BUILD/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps({k:manifest[k] for k in ('status','plaintext_analysis_sha256','placement','overlay_remaining','changed_byte_count')},indent=2))

if __name__=='__main__':main()
