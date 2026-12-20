"""Regenerate the QE-bypass BR23 RAM helper from JieLi's official loader (offline only).

The October helper files were lost; this rebuilds them byte for byte (checked 2026-12-20):
  input   br23loader.bin, JieLi's official BR23 USB loader, 11,264 B, SHA-256 7384429e…6ddf
          (in kagaimiq/jl-uboot-tool data/loaderblobs/usb/, and fw-AC63_BT_SDK cpu/br23/tools/)
  decode  the loader is stored with JieLi's upload cipher (CRC-16 over the "MengLi" GB2312 key, 512-B blocks);
          XOR is its own inverse, so cipher() both decodes and encodes
  patch   decoded offset 0x18FE (RAM 0x138FE): 7A 04 -> 80 00 (rts), skipping the QE status-register setter that
          can issue WREN+WRSR at helper start-up
  output  candidate.qe-bypass.decoded.analysis.bin  SHA-256 841d46c3…8e7a  (parent of the status/8A helper)
          candidate.qe-bypass.encrypted.bin         SHA-256 9b93bd58…13ea  (what windows_br23_acquire_v2 uploads)
Usage: python regenerate_helper.py <path to br23loader.bin>
"""
import binascii, hashlib, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOADER_SHA = "7384429e33ee1f340fbffe46aa928a0099c163e1374a40f6f9f27468a6f16ddf"
DECODED_SHA = "841d46c3030e8a3ad0f830b4b2e88b4f3dc55225106e3f2a53ffa6b05dd38e7a"
ENCRYPTED_SHA = "9b93bd58058519da099eb1fedcbff0d9017ed98e659c739084c78a6e9df413ea"


def cipher(data, continuous=False):
    magic = "孟黎我爱你，玉林".encode("gb2312")
    out = bytearray(data)
    width = len(out) if continuous else 512
    for start in range(0, len(out), width):
        crc = binascii.crc_hqx(b"\xff\xff", 0xFFFF)
        for j in range(min(width, len(out) - start)):
            crc = binascii.crc_hqx(magic[j % len(magic):j % len(magic) + 1], crc)
            out[start + j] ^= crc & 0xFF
    return bytes(out)


def main(argv):
    if len(argv) != 2:
        print(__doc__); return 2
    official = Path(argv[1]).read_bytes()
    sha = lambda b: hashlib.sha256(b).hexdigest()
    assert sha(official) == LOADER_SHA, "not the official br23loader.bin"
    decoded = bytearray(cipher(official))
    assert decoded[0x18FE:0x1900] == bytes.fromhex("7a04"), "unexpected bytes at the QE setter"
    decoded[0x18FE:0x1900] = bytes.fromhex("8000")
    encrypted = cipher(bytes(decoded))
    assert sha(bytes(decoded)) == DECODED_SHA and sha(encrypted) == ENCRYPTED_SHA
    (HERE / "candidate.qe-bypass.decoded.analysis.bin").write_bytes(bytes(decoded))
    (HERE / "candidate.qe-bypass.encrypted.bin").write_bytes(encrypted)
    print("wrote both helper files; SHA-256 verified")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
