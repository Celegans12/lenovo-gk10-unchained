"""Offline only: extract boot-chain blobs from saved dumps and wrap them in analysis ELFs.
No device access. Inputs are read-only."""
import hashlib, json, struct, sys, binascii
from pathlib import Path
K = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(K / "research/persistent-extraction-20261020/flash-decrypt-audit"))
import inspect_raw_dump as jl
H = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
crc = lambda b: binascii.crc_hqx(b, 0)
raw = (K / "firmware/GK10-Lite-98-original-read1.bin").read_bytes()
rom = (K / "firmware/GK10-Lite-98-mask-rom-110000-1127FF.bin").read_bytes()
ldr = (K / "research/persistent-extraction-20261020/br23-helper-side-effect-review/candidate.qe-bypass.decoded.analysis.bin").read_bytes()
out = {"raw_sha256": sha(raw), "rom_sha256": sha(rom), "loader_qe_bypass_decoded_sha256": sha(ldr)}
# flash header 0x00..0x1F and top directory entries 0x20.. (key FFFF, each 32-byte record restarts)
recs = []
for off in range(0, 0xA0, 0x20):
    d = jl.enc(raw[off:off+32], 0xFFFF)
    recs.append({"raw": hex(off), "hex": d.hex(), "crc_ok": crc(d[2:]) == int.from_bytes(d[:2], "little")})
out["top_records"] = recs
# uboot bank: header 16 B at 0xA0, body at 0xB0 (both key FFFF, independent)
hdr = jl.enc(raw[0xA0:0xB0], 0xFFFF)
bank, size, runaddr, bodyoff, dcrc, hcrc = struct.unpack("<HHIIHH", hdr)
body = jl.enc(raw[0xB0:0xB0 + size], 0xFFFF)
out["uboot_bank"] = dict(count=bank, size=size, run=hex(runaddr), body_off=bodyoff, data_crc=hex(dcrc),
    data_crc_ok=crc(body) == dcrc, hdr_crc=hex(hcrc), hdr_crc_ok=crc(hdr[:14]) == hcrc, body_sha256=sha(body))
(H / "uboot-body-4000.bin").write_bytes(body)
def wrap(body, vma, name):
    names = b"\x00.text\x00.shstrtab\x00"; t = 0x100; no = t + len(body); sh = (no + len(names) + 3) & ~3
    hd = b"\x7fELF" + bytes([1, 1, 1, 0]) + bytes(8) + struct.pack("<HHIIIIIHHHHHH", 2, 241, 1, vma, 0, sh, 0, 52, 0, 0, 40, 3, 2)
    s = bytes(40) + struct.pack("<IIIIIIIIII", 1, 1, 6, vma, t, len(body), 0, 0, 2, 0) + struct.pack("<IIIIIIIIII", 7, 3, 0, 0, no, len(names), 0, 0, 1, 0)
    w = (hd.ljust(t, b"\0") + body + names); w = w.ljust(sh, b"\0") + s
    (H / name).write_bytes(w); return sha(w)
out["elf"] = {"rom.elf": wrap(rom, 0x110000, "rom.elf"), "uboot.elf": wrap(body, runaddr, "uboot.elf"),
              "loader.elf": wrap(ldr, 0x12000, "loader.elf")}
(H / "extract-manifest.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out, indent=1))
