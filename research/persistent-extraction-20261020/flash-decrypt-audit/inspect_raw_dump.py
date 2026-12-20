"""Decode a raw 512 KiB GK10 (JieLi BR23) SPI-flash dump into its files. Offline only.

Rebuilt 2026-12-20 after the October original of this file was lost. Same interface as the scripts expect:
  enc(data, key=0xFFFF)   JieLi byte-stream cipher: XOR with a CRC-16-CCITT LFSR seeded with `key`
  sfc(data, key)          SFC (flash-controller) cipher: enc() per 32-byte block, seed key ^ (offset >> 2)
  crc(data)               CRC-16/XMODEM (binascii.crc_hqx, init 0), used by every header and file
  entry(b32)              parse a 32-byte directory entry
  decode(raw)             -> (manifest, files, region): manifest dict (chip_key, app_base, entries...),
                             files {name: bytes} for the files in the app area, region = decrypted app area

Layout (verified on the original dump and on the 2026-12-05 readback):
  raw 0x0000  flash header + top directory, 32-byte entries enciphered with enc(key 0xFFFF):
              uboot.boot, isd_config.ini, app_dir_head (offset 0x3000), key_mac
  raw 0x3000  app area, enciphered with sfc(chip key). Region offset 0 = app_area_head, then entries for
              app.bin, cfg_tool.bin and the VM / PRCT / BTIF / EXIF / USERIF reservations.
Entry: <HHIIBBH16s = header CRC (over bytes 2..31), data CRC, offset, size, flags, reserved, index, name.

The chip key is not stored in plain form; this decoder finds it by trying every 16-bit key until the
app_area_head header CRC and the app.bin data CRC both check (the GK10's key is 0x8947).
Usage: python inspect_raw_dump.py <dump.bin> [--out DIR]
"""
import binascii, hashlib, json, struct, sys
from pathlib import Path

CAPACITY = 0x80000


def enc(data, key=0xFFFF):
    out = bytearray(data)
    for i in range(len(out)):
        out[i] ^= key & 0xFF
        key = ((key << 1) ^ (0x1021 if key & 0x8000 else 0)) & 0xFFFF
    return bytes(out)


def sfc(data, key):
    return b"".join(enc(data[i:i + 32], key ^ (i >> 2)) for i in range(0, len(data), 32))


def crc(data):
    return binascii.crc_hqx(bytes(data), 0)


def entry(b):
    hdr_crc, data_crc, offset, size, flags, reserved, index, name = struct.unpack("<HHIIBBH16s", bytes(b[:32]))
    return dict(hdr_crc=hdr_crc, data_crc=data_crc, offset=offset, size=size, flags=flags, reserved=reserved,
                index=index, name=name.split(b"\0")[0].split(b"\xff")[0].decode("latin-1"),
                hdr_crc_ok=crc(b[2:32]) == hdr_crc)


def top_directory(raw):
    rows = []
    for off in range(32, 0x100, 32):
        e = entry(enc(raw[off:off + 32]))
        if not e["hdr_crc_ok"]:
            break
        rows.append(e)
    return rows


def find_key(raw, base):
    head = raw[base:base + 64]
    for key in range(0x10000):
        p = sfc(head, key)
        a = entry(p[:32])
        if not a["hdr_crc_ok"] or a["name"] != "app_area_head":
            continue
        b = entry(p[32:64])
        if b["hdr_crc_ok"]:
            return key
    raise ValueError("no chip key makes the app_area_head and first entry CRCs check")


def decode(raw):
    raw = bytes(raw)
    if len(raw) != CAPACITY:
        raise ValueError("expected a 512 KiB dump")
    top = top_directory(raw)
    dirs = [e for e in top if e["name"] == "app_dir_head"]
    base = dirs[0]["offset"] if dirs else 0x3000
    key = find_key(raw, base)
    head = entry(sfc(raw[base:base + 32], key))
    region = sfc(raw[base:base + head["size"]], key)
    if crc(region[32:]) != head["data_crc"]:
        raise ValueError("app area data CRC mismatch")
    entries, files = [head], {}
    for off in range(32, 0x200, 32):
        e = entry(region[off:off + 32])
        if not e["hdr_crc_ok"]:
            break
        entries.append(e)
        if e["offset"] + e["size"] <= len(region) and e["data_crc"] != 0xFFFF:
            data = region[e["offset"]:e["offset"] + e["size"]]
            e["data_crc_ok"] = crc(data) == e["data_crc"]
            files[e["name"]] = data
    manifest = dict(chip_key="%04x" % key, app_base=base, area_size=head["size"], entry_point=hex(head["offset"]),
                    top_directory=top, area_entries=entries,
                    files={n: dict(size=len(d), sha256=hashlib.sha256(d).hexdigest()) for n, d in files.items()})
    return manifest, files, region


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__); return 2
    raw = Path(argv[0]).read_bytes()
    manifest, files, region = decode(raw)
    if "--out" in argv:
        out = Path(argv[argv.index("--out") + 1]); out.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (out / name).write_bytes(data)
        (out / "decode-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
