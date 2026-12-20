"""Build the mode-14 renderer patch from a fresh readback (offline only; writes files, never touches a device).

Changes (plaintext, runtime addresses):
  1. hook: last halfword of `if (r0 > 13) goto 0x1E1FD66` at 0x1E1E812 (bytes 08 ff 0d 00 a7 0a) -> offset to BLOB
     (signed halfwords from 0x1E1E818), so modes >= 14 enter the blob instead of the common tail.
  2. blob (mode14.bin, built by build.sh for BLOB) in the erased tail after the app area (outside every CRC).
  3. CRC16 compensation inside app.bin's 40-byte FF pad (1->0 raw bits only), keeping app CRC 68C1 / area CRC F2A7.
Outputs: patched-full.bin (512 KiB raw image), emu-image.bin (plaintext from runtime 0x1E00120 to the blob end, for the
Ghidra emulator), plan.json (every changed raw byte, old/new, program-only or erase block).
Usage: python build_patch.py <readback.bin> [blob_addr]
"""
import sys, json, binascii, hashlib
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0] / "persistent-extraction-20261020" / "flash-decrypt-audit"))
import inspect_raw_dump as jl

RT, APPRAW, AREA = 0x1E00120, 0x3120, 0x3000
HOOK = 0x1E1E812
TAIL = 0x1E1FD66
crc = lambda b: binascii.crc_hqx(b, 0)
rt2raw = lambda a: a - 0x1E00000 + AREA

src = Path(sys.argv[1]); BLOB = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x1E2D100
raw = bytearray(src.read_bytes()); assert len(raw) == 0x80000
man, files, region = jl.decode(bytes(raw)); key = int(man["chip_key"], 16)
app = bytearray(files["app.bin"]); target = crc(app); assert target == 0x68C1, hex(target)
blob = (HERE / "mode14.bin").read_bytes()
assert 0x1E2D0E0 <= BLOB and BLOB + len(blob) <= 0x1E2DF00 and BLOB % 2 == 0

# 1. hook
o = HOOK - RT
assert app[o:o + 6] == bytes.fromhex("08ff0d00a70a"), app[o:o + 6].hex()
off = (BLOB - (HOOK + 6)) // 2
assert 0 < off < 0x8000
app[o + 4:o + 6] = off.to_bytes(2, "little")

# 3. CRC compensation over clearable raw bits of the pad (app offsets 0x2CC04..0x2CC2B)
assert app[0x2CC04:0x2CC2C] == b"\xff" * 40
eff = lambda o_, b: crc(bytes(o_) + bytes([1 << b]) + bytes(len(app) - o_ - 1))
cands = [(p, b) for p in range(0x2CC04, 0x2CC2C) for b in range(8) if raw[APPRAW + p] >> b & 1]
basis = {}
for ob in cands:
    v, c = eff(*ob), {ob}
    while v:
        h = v.bit_length() - 1
        if h not in basis: basis[h] = (v, c); break
        v ^= basis[h][0]; c ^= basis[h][1]
need, pick = crc(app) ^ target, set()
while need:
    h = need.bit_length() - 1; need ^= basis[h][0]; pick ^= basis[h][1]
for p, b in pick: app[p] ^= 1 << b
assert crc(app) == target

# re-encrypt the app region and the tail (continuous keystream from raw 0x3000 assumed for the tail)
reg = bytearray(region); reg[0x120:0x120 + len(app)] = app
new = bytearray(raw); new[AREA:AREA + len(reg)] = jl.sfc(bytes(reg), key)
tail_start = rt2raw(0x1E2D0E0) & ~31
tail_end = (rt2raw(BLOB + len(blob)) + 31) & ~31
plain_tail = bytearray(jl.sfc(bytes(raw[tail_start:tail_end]), key ^ 0) if False else b"")
# decrypt the existing tail with the region-continuous stream, insert the blob, encrypt back
seg_lo = tail_start - AREA
full = jl.sfc(bytes(raw[AREA:tail_end]), key)          # plaintext of raw 0x3000..tail_end (stream is per 32-B block)
plain = bytearray(full)
b0 = rt2raw(BLOB) - AREA
assert raw[rt2raw(BLOB):rt2raw(BLOB) + len(blob)] == b"\xff" * len(blob), "tail not erased"
plain[b0:b0 + len(blob)] = blob
enc = jl.sfc(bytes(plain[seg_lo:]), key) if False else None
# sfc() seeds by offset inside the buffer, so encrypt from the region start to keep offsets right
enc_all = jl.sfc(bytes(plain), key)
new[tail_start:tail_end] = enc_all[seg_lo:]
assert new[AREA:AREA + len(reg)] == jl.sfc(bytes(reg), key)   # region part untouched by the tail step

# checks
m2, f2, r2 = jl.decode(bytes(new))
assert f2["app.bin"] == bytes(app) and crc(f2["app.bin"]) == 0x68C1
assert m2.get("chip_key") == man.get("chip_key")
assert jl.sfc(bytes(new[AREA:tail_end]), key)[b0:b0 + len(blob)] == blob
diff = []
for i in range(len(raw)):
    if raw[i] != new[i]:
        diff.append({"raw": hex(i), "runtime": hex(i - AREA + 0x1E00000), "old": f"{raw[i]:02x}", "new": f"{new[i]:02x}",
                     "program_only": new[i] & ~raw[i] & 0xFF == 0, "block512": hex(i & ~0x1FF)})
erase = sorted({d["block512"] for d in diff if not d["program_only"]})
plan = {"source": str(src), "source_sha256": hashlib.sha256(raw).hexdigest(), "blob_addr": hex(BLOB),
        "blob_hex": blob.hex(), "hook_new_halfword": hex(off), "pad_bits_cleared": sorted(f"{hex(p)}.{b}" for p, b in pick),
        "patched_sha256": hashlib.sha256(new).hexdigest(), "changed_bytes": len(diff), "erase_blocks": erase,
        "diff": diff}
(HERE / "patched-full.bin").write_bytes(new)
(HERE / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
# emulator image: plaintext from runtime 0x1E00120 (raw 0x3120) to the blob end
emu = bytes(plain[0x120:b0 + len(blob)])
emu = bytearray(emu); emu[:len(app)] = app
(HERE / "emu-image.bin").write_bytes(bytes(emu))
print(json.dumps({k: v for k, v in plan.items() if k != "diff"}, indent=2))
for d in diff: print(d)
