"""Mode-14 renderer patch, PAD variant (offline only; writes files, never touches a device).

Same hook as build_patch.py, but the 38-byte blob (mode14-pad.bin, linked at 0x1E2CD24) goes into app.bin's own 40-byte
FF pad (runtime 0x1E2CD24-0x1E2CD4B, raw 0x2FD24-0x2FD4B), which decrypts exactly like the rest of the app (proven), and
the last 2 pad bytes are solved to keep app CRC 0x68C1 (so area CRC F2A7 and all headers stay valid). Needs two 512-byte
erases: block 0x21800 (hook) and block 0x2FC00 (pad; also holds the end of the .data image and the start of cfg_tool.bin,
rewritten unchanged). Nothing outside app.bin changes.
Outputs: patched-pad-full.bin, plan-pad.json, emu-image-pad.bin.  Usage: python build_patch_pad.py <readback.bin>
"""
import sys, json, binascii, hashlib
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0] / "persistent-extraction-20261020" / "flash-decrypt-audit"))
import inspect_raw_dump as jl

RT, AREA = 0x1E00120, 0x3000
HOOK, BLOB, PAD = 0x1E1E812, 0x1E2CD24, (0x2CC04, 0x2CC2C)      # PAD = app.bin offsets
crc = lambda b: binascii.crc_hqx(b, 0)

src = Path(sys.argv[1]); raw = bytearray(src.read_bytes()); assert len(raw) == 0x80000
man, files, region = jl.decode(bytes(raw)); key = int(man["chip_key"], 16)
app = bytearray(files["app.bin"]); assert crc(app) == 0x68C1
assert BLOB - RT == PAD[0] and app[PAD[0]:PAD[1]] == b"\xff" * 40
blob = (HERE / "mode14-pad.bin").read_bytes(); assert len(blob) == 38

o = HOOK - RT
assert app[o:o + 6] == bytes.fromhex("08ff0d00a70a")
off = (BLOB - (HOOK + 6)) // 2; assert 0 < off < 0x8000
app[o + 4:o + 6] = off.to_bytes(2, "little")
app[PAD[0]:PAD[0] + 38] = blob
# solve the last two pad bytes (any value allowed: the block is erased and rewritten)
c0 = PAD[0] + 38
sol = [v for v in range(65536) if crc(bytes(app[:c0]) + v.to_bytes(2, "big") + bytes(app[c0 + 2:])) == 0x68C1]
assert len(sol) == 1, sol
app[c0:c0 + 2] = sol[0].to_bytes(2, "big"); assert crc(app) == 0x68C1

reg = bytearray(region); reg[0x120:0x120 + len(app)] = app
new = bytearray(raw); new[AREA:AREA + len(reg)] = jl.sfc(bytes(reg), key)
m2, f2, r2 = jl.decode(bytes(new))
assert f2["app.bin"] == bytes(app) and f2.get("cfg_tool.bin") == files.get("cfg_tool.bin")
diff = [{"raw": hex(i), "runtime": hex(i - AREA + 0x1E00000), "old": f"{raw[i]:02x}", "new": f"{new[i]:02x}",
         "program_only": new[i] & ~raw[i] & 0xFF == 0, "block512": hex(i & ~0x1FF)}
        for i in range(len(raw)) if raw[i] != new[i]]
assert {d["block512"] for d in diff} == {"0x21800", "0x2fc00"}
plan = {"source": str(src), "source_sha256": hashlib.sha256(raw).hexdigest(), "variant": "pad", "blob_addr": hex(BLOB),
        "blob_hex": blob.hex(), "crc_fix_bytes": app[c0:c0 + 2].hex(), "hook_new_halfword": hex(off),
        "patched_sha256": hashlib.sha256(new).hexdigest(), "changed_bytes": len(diff),
        "erase_blocks": sorted({d["block512"] for d in diff}),
        "blocks_after": {b: new[int(b, 16):int(b, 16) + 512].hex() for b in ("0x21800", "0x2fc00")},
        "blocks_before_sha256": {b: hashlib.sha256(raw[int(b, 16):int(b, 16) + 512]).hexdigest() for b in ("0x21800", "0x2fc00")},
        "blocks_after_sha256": {b: hashlib.sha256(new[int(b, 16):int(b, 16) + 512]).hexdigest() for b in ("0x21800", "0x2fc00")},
        "diff": diff}
(HERE / "patched-pad-full.bin").write_bytes(new)
(HERE / "plan-pad.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
(HERE / "emu-image-pad.bin").write_bytes(bytes(app))
print(json.dumps({k: v for k, v in plan.items() if k not in ("diff", "blocks_after")}, indent=2))
for d in diff: print(d["raw"], d["old"], "->", d["new"], "program-only" if d["program_only"] else "erase")
