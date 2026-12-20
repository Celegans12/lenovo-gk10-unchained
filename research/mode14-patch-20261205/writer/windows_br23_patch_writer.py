"""Guarded two-block mode-14 patch writer for the GK10 Lite 98 (JieLi BR23) over the USB ROM/loader.

Default (no arguments): offline plan only. It checks every pinned input and prints the byte plan, the
token and the live command line. It calls no Windows API and touches no device.

Live install needs ALL of: --execute, --script-sha256 <this file>, --plan-sha256 <plan-pad.json>,
--output <new absolute directory>, a fresh one-use claim (consumed before any device command), and the
token typed/piped on stdin after every pre-write check has passed. The ROM must already be entered with
probe-boot.ps1 (FF EE DD CC); this script sends no HID frame and no reset (no FC0C).

Transport, identity pins and upload/verify come from research/readback-20261205/windows_br23_acquire_v2_port5.py
(proven 2026-12-05 on this PC). Helper, cipher, config normalization, status parsing and the erase/program
formats come from the 2026-10-24 install (research/battery-discharge-20261024/.../install_once_20261024_01.py
on rehearsal_host.py), reproduced here and AST-checked against those pinned sources.

Only these vendor commands can pass: FB06 (helper/normalization RAM upload), FD07 (RAM read), FB08 (jump,
once), FC0B (cached ID), FD05 (flash read / SR1 / SR2 status), FB01 (512-B erase, ONLY 0x2FC00 then 0x21800),
FB04 (256-B program, ONLY the four plan pages with the plan's exact bytes). FB00/FB02/FB42/FC0A/FC0C/FC0D/
FC12/FC41 and everything else are refused by the allowlist; no builder exists for them.
Any unexpected reply, status, length, sense or mismatch stops everything: no retry, no further command.
"""
from __future__ import annotations

import argparse
import ast
import binascii
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import queue
import struct
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
R = ROOT / "research"

# ---------------------------------------------------------------- pinned inputs (all checked before any I/O)
PLAN_FILE = R / "mode14-patch-20261205/plan-pad.json"
PLAN_SHA = "04cb6a6f088999ca3eaf6dcf30dfebbfad1b57214b4e5b9e6978658525d91ab3"
HELPER_FILE = R / ("battery-discharge-20261024/diagnostic-ae10-offline/sector-writer-offline/status-helper/"
                   "build/HELPER-PLAINTEXT-ANALYSIS-ONLY.bin")
HELPER_SHA = "3bf41760aa3872fe136b8ef9a44aab1d403599ecca4119b519f3bdefda4bb97f"
STOCK_DECODED_FILE = R / "persistent-extraction-20261020/br23-helper-side-effect-review/candidate.qe-bypass.decoded.analysis.bin"
STOCK_DECODED_SHA = "841d46c3030e8a3ad0f830b4b2e88b4f3dc55225106e3f2a53ffa6b05dd38e7a"
STOCK_WIRE_FILE = R / "persistent-extraction-20261020/br23-helper-side-effect-review/candidate.qe-bypass.encrypted.bin"
STOCK_WIRE_SHA = "9b93bd58058519da099eb1fedcbff0d9017ed98e659c739084c78a6e9df413ea"
ROM_FILE = ROOT / "firmware/GK10-Lite-98-mask-rom-110000-1127FF.bin"
ROM_SHA = "98010231a4650a7c43d5334b9572070ae517f294653abd6d69e15d888540b8e6"
READBACK_FILE = R / "readback-20261205/gk10-readback-20261205c.read1.bin"
READBACK_SHA = "6c0400dcd2940d6d57236280f61368c5f926f5fe77ad28f19f9f733e99bc831e"
READBACK_PREFIX_SHA = "21803325fd0b4e0e4f74ab8cf71c40977175421006e21d6c0e8f26902df7a68f"   # readback[0:0x31000]
EXPECTED_PREFIX_SHA = "ac73673c9c04233e8eb051b3fe1fb1a700f6e3d684ac2538b05e9b0dc0a013b0"   # patched[0:0x31000]
DECODER_FILE = R / "persistent-extraction-20261020/flash-decrypt-audit/inspect_raw_dump.py"
DECODER_SHA = "99b6fab78a11d0e3a9044a265d98fbf0138c9a1bf923be4afb247d40707aeec3"
# Lineage sources: read as data only (AST comparison), never imported or executed.
NORMALIZATION_SOURCE = R / "safe-flash-20261020/stock-direct32-normalized-host-offline/windows_stock_direct32_normalized_candidate.py"
NORMALIZATION_SOURCE_SHA = "485d7fb608b8a311ba20a319362337d5d5109df068b684019c2c3e591467074d"
REHEARSAL_SOURCE = R / "battery-discharge-20261024/diagnostic-ae10-offline/sector-writer-offline/readonly-rehearsal/rehearsal_host.py"
REHEARSAL_SOURCE_SHA = "ca6c6e75286745399c1387dce25b9b5d81d339c8a1e59044ffe95101020160f8"
# October VM coherence parser: only the pure full_bytes/coherent_vm definitions are compiled (as rehearsal_host.evidence()).
VM_SOURCE = R / "battery-discharge-20261024/diagnostic-ae10-offline/sector-writer-offline/host/host_contract.py"
VM_SOURCE_SHA = "24d05a98b109e0c67a25a8e43a6a6fc604c7a75b5f843d7c875276f1ea63c6f9"

# ---------------------------------------------------------------- identities (2026-12-05, port ...&0&5)
DEVICE = r"\\.\D:"
PHYSICAL_DEVICE = r"\\.\PhysicalDrive1"
DISK_INDEX = 1
DISK_INSTANCE = r"USBSTOR\DISK&VEN_BR23&PROD_UBOOT1.00&REV_1.00\6&234B13D3&0"
USB_INSTANCE = r"USB\VID_4C4A&PID_2342\5&9D65A2E&0&5"

# ---------------------------------------------------------------- device constants
LOAD, LENGTH, CAPACITY, STATIC_END = 0x12000, 11264, 0x80000, 0x31000
PAGE, BLOCK = 256, 512
ERASE_ORDER = (0x2FC00, 0x21800)            # pad/code block first, hook block last
DATA_OUT, DATA_IN = 0, 1
FF8 = b"\xff" * 8
INQUIRY = bytes.fromhex("120000002400")
PROBE = bytes.fromhex("fc0bffffffffffffffffffffffffffff")
JUMP = bytes.fromhex("fb08000120000001ffffffffffffffff")
NATIVE_MARKER = bytes.fromhex("fd07000108040008ffffffffffffffff")
NATIVE_MARKER_REPLY = bytes.fromhex("2fa481cc4ec15dea")
CONFIG_SLOTS = (0x14C00, 0x15C00)
CONFIG_SENTINEL = bytes.fromhex("55494d4d5441472d12789be8ca311b61")
STATUS_CONTEXT = (0x16110, 0x1613C)
RUNTIME_ROWS = ((0x16108, bytes(4)), (0x14720, struct.pack("<I", 0x1E1C00)), (0x1612C, bytes(1)),
                (0x16130, bytes.fromhex("1370cd00")), (0x16134, struct.pack("<I", CAPACITY)),
                (0x1610C, bytes(4)), (0x16144, bytes(4)))
RAM_READ_WINDOWS = ((LOAD, LOAD + LENGTH), (0x10804, 0x1080C), (0x14C00, 0x15000), (0x15C00, 0x16000),
                    (0x16108, 0x16148), (0x110000, 0x112800))
NORMALIZATION_ADDRESSES = (0x14C00, 0x14E00)
# Host stop policies (October values), not measured silicon maxima.
POLL_SECONDS, POLL_PAIRS, POLL_INTERVAL = 120.0, 4096, 0.05
TOKEN_SECONDS, KEEPALIVE_INTERVAL = 180.0, 0.5
TOKEN = "INSTALL MODE14 2FC00 21800 plan " + PLAN_SHA[:16] + " image " + EXPECTED_PREFIX_SHA[:16]
HOLD_SECONDS = 1800.0            # HOLD after a post-erase refusal: keepalive while waiting for <output>/SALVAGE
SALVAGE_NAME = "SALVAGE"


class Refused(RuntimeError):
    pass


class TransportError(Refused):
    """The transfer itself failed (ok=False, WinError, sense, SCSI status, short transfer, disconnect)."""


def require(ok, message):
    if not ok:
        raise Refused(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def checked(path, digest):
    raw = Path(path).read_bytes()
    require(sha(raw) == digest, "Pinned input changed: " + str(path))
    return raw


# ---------------------------------------------------------------- October pure functions (verbatim; AST-checked)
def cipher(data, continuous=False):
    magic = "孟黎我爱你，玉林".encode("gb2312")
    result = bytearray(data)
    width = len(result) if continuous else 512
    for start in range(0, len(result), width):
        crc = binascii.crc_hqx(b"\xff\xff", 0xFFFF)
        for j in range(min(width, len(result)-start)):
            crc = binascii.crc_hqx(magic[j % len(magic):j % len(magic)+1], crc)
            result[start+j] ^= crc & 255
    return bytes(result)

def predict_config(raw):
    require(set(raw) == set(CONFIG_SLOTS) and all(len(v) == 1024 for v in raw.values()),
            "Complete two configuration slots")
    chosen = CONFIG_SLOTS[1] if raw[CONFIG_SLOTS[0]][:16] == CONFIG_SENTINEL else CONFIG_SLOTS[0]
    expected = dict(raw)
    expected[chosen] = cipher(raw[chosen], continuous=True)
    after = CONFIG_SLOTS[1] if expected[CONFIG_SLOTS[0]][:16] == CONFIG_SENTINEL else CONFIG_SLOTS[0]
    require(after == chosen and not 1 <= expected[chosen][34] <= 16,
            "Startup config selector/parser closure")
    return expected

def selected_slot(raw):
    require(set(raw) == set(CONFIG_SLOTS) and
            all(type(v) is bytes and len(v) == 1024 for v in raw.values()),
            "Complete immutable two-slot snapshot")
    return CONFIG_SLOTS[1] if raw[CONFIG_SLOTS[0]][:16] == CONFIG_SENTINEL else CONFIG_SLOTS[0]

def normalize_config(raw):
    """Preserve the fresh pair by involution; never invent configuration data."""
    chosen = selected_slot(raw)
    transformed = dict(raw)
    transformed[chosen] = cipher(raw[chosen], continuous=True)
    require(selected_slot(transformed) == chosen, "Startup selector changes slot")
    if not 1 <= transformed[chosen][34] <= 16:
        # Already closed: zero configuration writes, original startup model.
        return dict(raw), predict_config(raw), False
    require(chosen == 0x14C00, "Normalization is restricted to the reviewed first-slot addresses")
    require(not 1 <= raw[chosen][34] <= 16,
            "Current selected parser byte cannot be restored safely")
    normalized = transformed
    predicted = predict_config(normalized)
    require(selected_slot(normalized) == chosen and selected_slot(predicted) == chosen and
            predicted == raw and normalized[0x15C00] == raw[0x15C00],
            "Exact normalization involution and untouched alternate slot")
    return normalized, predicted, True

def parse_idle_status(raw, register):
    require(type(raw) is bytes and len(raw) == 64 and type(register) is int and register in (1,2), "Exact status record")
    s = struct.unpack("<16I", raw)
    require(s[0] == (0x31525347 if register == 1 else 0x32525347) and s[1] == 1 and s[3] == 0,
            "Correct GSR tag, completed result and exact idle/unprotected status00 required")
    require(1 <= s[4] <= 65536 and 1 <= s[5] <= 65536 and s[6] in (0,1) and
            s[8] == 0xFFFFFFFF and s[9] == 0 and s[11] == 0, "Bounded status ABI/controller prerequisites")
    require(s[2] & 0xFFFFE000 == 0 and s[2] & 0xFFF in (0x21,0x29), "Admitted SPI CON")
    bit = 0x2000 if s[6] else 8
    require(s[7] & bit and not s[13] & bit and (s[12] >> 16) & 3 == s[6], "Idle CS and consistent route")
    return s

LINEAGE = ((NORMALIZATION_SOURCE, NORMALIZATION_SOURCE_SHA, ("cipher", "predict_config", "selected_slot", "normalize_config")),
           (REHEARSAL_SOURCE, REHEARSAL_SOURCE_SHA, ("parse_idle_status",)))


def parse_poll_status(raw, register):
    """October install parse_poll_status: SR1 may be ready 00 or WIP 01/03; SR2 must be 00."""
    require(type(raw) is bytes and len(raw) == 64, "Exact GSR status record")
    words = list(struct.unpack("<16I", raw))
    flash_status = words[3]
    require(flash_status in ((0, 1, 3) if register == 1 else (0,)),
            "Only ready00 or WIP01/03; no protection, suspend, or idle WEL")
    words[3] = 0
    parse_idle_status(struct.pack("<16I", *words), register)
    return flash_status


CONTEXT_WORDS = (6, 9, 10, 11, 12, 14, 15)


# ---------------------------------------------------------------- CDB builders (the only ones that exist)
def read_cdb(op, address, size):
    require(op in (b"\xfd\x05", b"\xfd\x07"), "Read builders only")
    return (op + struct.pack(">IH", address, size)).ljust(16, b"\xff")


def upload_cdb(address, wire):
    require(type(wire) is bytes and len(wire) == 512 and
            (LOAD <= address < LOAD + LENGTH and (address - LOAD) % 512 == 0 or address in NORMALIZATION_ADDRESSES),
            "FB06 only to the helper slices or the two reviewed config addresses")
    return (b"\xfb\x06" + struct.pack(">IH", address, 512) + b"\0" +
            struct.pack("<H", binascii.crc_hqx(wire, 0))).ljust(16, b"\xff")


def erase_cdb(address):
    require(address in ERASE_ORDER, "FB01 only at the two plan blocks")
    return (b"\xfb\x01" + struct.pack(">I", address)).ljust(16, b"\xff")


def program_cdb(address, page, plan_pages):
    require(address in plan_pages and type(page) is bytes and page == plan_pages[address],
            "FB04 only for the four plan pages with their exact bytes")
    return (b"\xfb\x04" + struct.pack(">IH", address, PAGE) + b"\0" +
            struct.pack("<H", binascii.crc_hqx(page, 0))).ljust(16, b"\xff")


def allowlisted(cdb, direction, size, payload, plan_pages):
    """Static opcode/address allowlist, checked before the stateful plan for EVERY command."""
    require(type(cdb) is bytes and type(direction) is int and type(size) is int and type(payload) is bytes,
            "Typed command only")
    if cdb == INQUIRY:
        require(direction == DATA_IN and size == 36 and not payload, "INQUIRY form")
        return "inquiry"
    require(len(cdb) == 16, "16-byte vendor CDB only")
    op = cdb[:2]
    if op in (b"\xfd\x05", b"\xfd\x07"):
        address, length = struct.unpack(">IH", cdb[2:8])
        require(cdb[8:] == FF8 and direction == DATA_IN and not payload and size == length, "Read CDB form")
        if op == b"\xfd\x05":
            require((length == 64 and address in (0, 1)) or
                    (length == PAGE and address % PAGE == 0 and address + PAGE <= CAPACITY), "FD05 status/page form")
            return "status" if length == 64 else "flash_read"
        require(1 <= length <= 512 and any(lo <= address and address + length <= hi for lo, hi in RAM_READ_WINDOWS),
                "FD07 outside the fixed RAM/ROM windows")
        return "ram_read"
    if op == b"\xfb\x06":
        address, length = struct.unpack(">IH", cdb[2:8])
        require(direction == DATA_OUT and size == length == 512 and len(payload) == 512 and
                cdb == upload_cdb(address, payload), "FB06 form/address/CRC")
        return "ram_write"
    if cdb == JUMP:
        require(direction == DATA_IN and size == 16 and not payload, "FB08 form")
        return "jump"
    if cdb == PROBE:
        require(direction == DATA_IN and size == 16 and not payload, "FC0B form")
        return "probe"
    if op == b"\xfb\x01":
        address = struct.unpack(">I", cdb[2:6])[0]
        require(address in ERASE_ORDER and cdb == erase_cdb(address) and direction == DATA_IN and size == 16 and
                not payload, "FB01 only at 0x2FC00/0x21800")
        return "erase"
    if op == b"\xfb\x04":
        address = struct.unpack(">I", cdb[2:6])[0]
        require(address in plan_pages and direction == DATA_OUT and size == PAGE and
                cdb == program_cdb(address, payload, plan_pages), "FB04 only for the exact plan pages")
        return "program"
    raise Refused("Opcode outside the allowlist: " + cdb[:2].hex())


# ---------------------------------------------------------------- evidence
def load_decoder():
    """Hash-pinned import of the JieLi decoder (pure; reads bytes only)."""
    import types
    raw = checked(DECODER_FILE, DECODER_SHA)
    module = types.ModuleType("pinned_inspect_raw_dump")
    module.__file__ = str(DECODER_FILE)
    exec(compile(raw, str(DECODER_FILE), "exec", dont_inherit=True), module.__dict__)
    return module


def load_coherent_vm():
    """Exact pinned bytes; only the named pure function definitions are compiled (no decorators, nothing else)."""
    tree = ast.parse(checked(VM_SOURCE, VM_SOURCE_SHA))
    names = ("full_bytes", "coherent_vm")
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    require({n.name for n in nodes} == set(names) and all(not n.decorator_list for n in nodes), "Exact pure VM definitions")
    namespace = dict(require=require, Refused=Refused, binascii=binascii, CAPACITY=CAPACITY, STATIC_END=STATIC_END)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "<checked-pure-vm>", "exec"), namespace)
    return namespace["coherent_vm"]


def lineage_check():
    own = {n.name: ast.dump(n) for n in ast.parse(Path(__file__).read_text(encoding="utf-8")).body
           if isinstance(n, ast.FunctionDef)}
    for path, digest, names in LINEAGE:
        tree = ast.parse(checked(path, digest))
        theirs = {n.name: ast.dump(n) for n in tree.body if isinstance(n, ast.FunctionDef)}
        for name in names:
            require(name in theirs and own.get(name) == theirs[name], "Function differs from pinned October source: " + name)


def evidence():
    plan_raw = checked(PLAN_FILE, PLAN_SHA)
    plan = json.loads(plan_raw)
    helper = checked(HELPER_FILE, HELPER_SHA)
    stock = checked(STOCK_DECODED_FILE, STOCK_DECODED_SHA)
    stock_wire = checked(STOCK_WIRE_FILE, STOCK_WIRE_SHA)
    rom = checked(ROM_FILE, ROM_SHA)
    readback = checked(READBACK_FILE, READBACK_SHA)
    lineage_check()
    require(len(helper) == LENGTH and len(stock) == LENGTH and len(rom) == 0x2800 and len(readback) == CAPACITY,
            "Pinned sizes")
    require(cipher(stock) == stock_wire, "Cipher does not reproduce the proven stock upload bytes 9b93bd58")
    allowed = set(range(0xC0C, 0xC1A)) | set(range(0x2978, 0x2B3A)) | {0x1E46}
    require(all(a == b or i in allowed for i, (a, b) in enumerate(zip(stock, helper))),
            "Helper differs from stock outside the reviewed hook/overlay/erase byte")
    require(helper[0x1E46] == 0x8A and stock[0x1E46] == 0x20, "FB01 erase kind 2 = SPI 8A (512 B)")
    require(helper[0x2720:0x2724] == struct.pack("<I", 0x1E1C00), "Helper runtime word")
    # Plan
    require(plan["variant"] == "pad" and plan["source_sha256"] == READBACK_SHA, "Plan built from the pinned readback")
    require([int(b, 16) for b in plan["erase_blocks"]] == sorted(ERASE_ORDER), "Plan erase blocks")
    require(sha(readback[:STATIC_END]) == READBACK_PREFIX_SHA, "Readback prefix pin")
    blocks_after, plan_pages = {}, {}
    for block in ERASE_ORDER:
        key = hex(block)
        after = bytes.fromhex(plan["blocks_after"][key])
        require(len(after) == BLOCK and sha(after) == plan["blocks_after_sha256"][key], "blocks_after hash " + key)
        require(sha(readback[block:block + BLOCK]) == plan["blocks_before_sha256"][key], "blocks_before hash " + key)
        blocks_after[block] = after
        plan_pages[block], plan_pages[block + PAGE] = after[:PAGE], after[PAGE:]
    patched = bytearray(readback)
    for block, after in blocks_after.items():
        patched[block:block + BLOCK] = after
    patched = bytes(patched)
    require(sha(patched) == plan["patched_sha256"] and sha(patched[:STATIC_END]) == EXPECTED_PREFIX_SHA,
            "Plan blocks reproduce the reviewed patched image")
    diff = [i for i in range(CAPACITY) if patched[i] != readback[i]]
    require(len(diff) == plan["changed_bytes"] == 40 and
            [int(d["raw"], 16) for d in plan["diff"]] == diff and
            all(i & ~0x1FF in ERASE_ORDER for i in diff), "Exactly the 40 reviewed bytes in the two blocks")
    decoder = load_decoder()
    _, old_files, _ = decoder.decode(readback)
    manifest, new_files, _ = decoder.decode(patched)
    app = new_files["app.bin"]
    require(binascii.crc_hqx(app, 0) == 0x68C1 and len(app) == len(old_files["app.bin"]) == 183340 and
            new_files.get("cfg_tool.bin") == old_files.get("cfg_tool.bin"), "Decoded patched app: CRC 68C1, cfg_tool unchanged")
    app_diff = [i for i in range(len(app)) if app[i] != old_files["app.bin"][i]]
    require(app_diff and app_diff[0] == 0x1E1E816 - 0x1E00120 and
            all(i < 0x1E1E818 - 0x1E00120 or 0x2CC04 <= i < 0x2CC2C for i in app_diff), "Decoded change = hook + pad")
    coherent_vm = load_coherent_vm()
    require(coherent_vm(readback)[0] in (STATIC_END, 0x33000), "Pinned readback VM is coherent")
    return dict(plan=plan, helper=helper, wire=cipher(helper), rom=rom, readback=readback, coherent_vm=coherent_vm,
                blocks_after=blocks_after, plan_pages=plan_pages, patched_prefix=patched[:STATIC_END],
                decoded=dict(chip_key=manifest["chip_key"], app_sha256=sha(app), app_crc="68c1",
                             changed_app_bytes=len(app_diff), first_changed=hex(app_diff[0]), last_changed=hex(app_diff[-1])))


# ---------------------------------------------------------------- policy: finite plan + allowlist + write gating
@dataclass(frozen=True)
class Step:
    name: str
    cdb: bytes = b""
    direction: int = DATA_IN
    size: int = 0
    payload: bytes = b""
    expected: bytes | None = None
    address: int | None = None
    tag: str = ""
    gate: bool = False


class Policy:
    def __init__(self, ev, *, clock=time.monotonic, poll_seconds=POLL_SECONDS, poll_pairs=POLL_PAIRS):
        self.ev, self.clock = ev, clock
        self.poll_seconds, self.poll_pairs_limit = poll_seconds, poll_pairs
        self.plan_pages = ev["plan_pages"]
        self.index, self.inflight, self.failed = 0, None, False
        self.jumped = self.prelaunch_verified = self.baseline_sealed = self.armed = self.results_sealed = False
        self.normalized = self.predicted = self.normalization_needed = None
        self.config = {name: {a: bytearray() for a in CONFIG_SLOTS} for name in ("config_first", "config_second")}
        self.captures = {name: bytearray() for name in ("flash1", "flash2", "post1", "post2")}
        self.status_context, self.first_status, self.status_count = {}, None, 0
        self.ready, self.poll_sr1, self.poll_pairs, self.poll_started = set(), {}, {}, {}
        self.erase_sent, self.erase_verified, self.program_sent, self.pages_verified = [], set(), [], set()
        self.erased_pages, self.block_reads, self.blocks_verified = {}, {}, []
        self.expected = None
        self.keepalive_cycles = 0
        self.mutations = []
        self.vm_coherence = None
        self.hold_record = None
        rows = [Step("inquiry", INQUIRY, DATA_IN, 36)]
        wire = ev["wire"]
        for off in range(0, LENGTH, 512):
            chunk = wire[off:off + 512]
            rows += [Step("upload", upload_cdb(LOAD + off, chunk), DATA_OUT, 512, chunk, address=LOAD + off),
                     Step("upload_readback", read_cdb(b"\xfd\x07", LOAD + off, 512), DATA_IN, 512,
                          expected=chunk, address=LOAD + off)]
        rows.append(Step("marker_before", NATIVE_MARKER, DATA_IN, 8, expected=NATIVE_MARKER_REPLY))
        for phase in ("config_first", "config_second"):
            for address in CONFIG_SLOTS:
                for off in (0, 512):
                    rows.append(Step(phase, read_cdb(b"\xfd\x07", address + off, 512), DATA_IN, 512, address=address + off))
        rows += [Step("jump", JUMP, DATA_IN, 16), Step("inquiry", INQUIRY, DATA_IN, 36), Step("probe", PROBE, DATA_IN, 16)]
        rows += self._area("helper_before", LOAD, ev["helper"])
        rows += self._area("rom", 0x110000, ev["rom"]) + self._area("rom", 0x110000, ev["rom"])
        for address in CONFIG_SLOTS:
            for off in range(0, 1024, 256):
                rows.append(Step("config_after", read_cdb(b"\xfd\x07", address + off, 256), DATA_IN, 256, address=address + off))
        for address, raw in RUNTIME_ROWS:
            rows.append(Step("runtime", read_cdb(b"\xfd\x07", address, len(raw)), DATA_IN, len(raw), expected=raw, address=address))
        rows += self._idle_pair("before", context=True)
        for phase in ("flash1", "flash2"):
            rows += [Step(phase, read_cdb(b"\xfd\x05", a, PAGE), DATA_IN, PAGE, address=a) for a in range(0, CAPACITY, PAGE)]
        rows += self._area("helper_after", LOAD, ev["helper"])
        rows += self._idle_pair("after", context=True)
        rows += [Step("seal_baseline", gate=True), Step("token_gate", gate=True)]
        for block in ERASE_ORDER:
            rows += self._idle_pair("pre_%x" % block)
            rows.append(Step("erase", erase_cdb(block), DATA_IN, 16, address=block, tag="erase_%x" % block))
            rows += self._poll_pair("erase_%x" % block)
            rows += [Step("erased_readback", read_cdb(b"\xfd\x05", a, PAGE), DATA_IN, PAGE, expected=b"\xff" * PAGE,
                          address=a, tag="erase_%x" % block) for a in (block, block + PAGE)]
            for page in (block, block + PAGE):
                data = self.plan_pages[page]
                rows.append(Step("program", program_cdb(page, data, self.plan_pages), DATA_OUT, PAGE, data,
                                 address=page, tag="program_%x" % page))
                rows += self._poll_pair("program_%x" % page)
                rows.append(Step("page_readback", read_cdb(b"\xfd\x05", page, PAGE), DATA_IN, PAGE, expected=data,
                                 address=page, tag="program_%x" % page))
            rows += [Step("block_readback", read_cdb(b"\xfd\x05", a, PAGE), DATA_IN, PAGE, expected=self.plan_pages[a],
                          address=a) for a in (block, block + PAGE)]
        for phase in ("post1", "post2"):
            rows += [Step(phase, read_cdb(b"\xfd\x05", a, PAGE), DATA_IN, PAGE, address=a) for a in range(0, CAPACITY, PAGE)]
        rows += self._area("helper_post", LOAD, ev["helper"])
        rows += self._idle_pair("final")
        rows.append(Step("seal_results", gate=True))
        self.rows = rows

    # -- row factories
    @staticmethod
    def _area(name, address, raw):
        return [Step(name, read_cdb(b"\xfd\x07", address + off, len(raw[off:off + 256])), DATA_IN,
                     len(raw[off:off + 256]), expected=raw[off:off + 256], address=address + off)
                for off in range(0, len(raw), 256)]

    @staticmethod
    def _idle_pair(label, context=False):
        rows = []
        if context:
            rows += [Step("idle_ctx", read_cdb(b"\xfd\x07", a, 4), DATA_IN, 4, address=a, tag=label) for a in STATUS_CONTEXT]
        return rows + [Step("idle_sr%d" % r, read_cdb(b"\xfd\x05", r - 1, 64), DATA_IN, 64, tag=label) for r in (1, 2)]

    @staticmethod
    def _poll_pair(phase):
        return [Step("poll_sr%d" % r, read_cdb(b"\xfd\x05", r - 1, 64), DATA_IN, 64, tag=phase) for r in (1, 2)]

    # -- state helpers
    def fail(self):
        self.failed = True

    @property
    def finished(self):
        return not self.failed and self.index == len(self.rows)

    def pending(self):
        require(not self.failed and self.inflight is None and self.index < len(self.rows), "No further command")
        return self.rows[self.index]

    def _poll_clock(self, phase):
        now = self.clock()
        require(type(now) in (int, float) and now - self.poll_started[phase] <= self.poll_seconds,
                "Status wait exceeded %.0f s (host bound) in %s" % (self.poll_seconds, phase))

    # -- per command
    def validate(self, cdb, direction, size, payload):
        try:
            kind = allowlisted(cdb, direction, size, payload, self.plan_pages)
            row = self.pending()
            require(not row.gate and (cdb, direction, size, payload) == (row.cdb, row.direction, row.size, row.payload),
                    "Outside the finite command plan (expected %s)" % row.name)
            if kind == "ram_write":
                require(not self.jumped and (row.name == "upload" or self.normalized is not None), "RAM write state")
            elif kind == "jump":
                require(not self.jumped and self.prelaunch_verified, "Jump needs verified helper and config")
            elif kind in ("probe",) or (kind in ("status", "flash_read")):
                require(self.jumped, "Flash/status reads only after the helper jump")
            if kind in ("erase", "program") or row.name in ("erased_readback", "page_readback", "block_readback"):
                require(self.baseline_sealed and self.armed and self.expected is not None, "Write needs sealed baseline + token")
            if kind == "erase":
                block = row.address
                require(len(self.blocks_verified) < len(ERASE_ORDER) and block == ERASE_ORDER[len(self.blocks_verified)] and
                        block not in self.erase_sent and ("pre_%x" % block) in self.ready, "Erase order/idle prerequisite")
                self.erase_sent.append(block)            # consumed before I/O: never retried
                self.poll_started[row.tag] = self.clock()
            elif kind == "program":
                page = row.address
                block = page & ~0x1FF
                require(block in self.erase_verified and page not in self.program_sent and
                        ("erase_%x" % block) in self.ready, "Program needs a verified erased block")
                if page != block:
                    require(block in self.pages_verified and ("program_%x" % block) in self.ready, "Page order")
                self.program_sent.append(page)
                self.poll_started[row.tag] = self.clock()
            elif row.name in ("erased_readback", "page_readback"):
                require(row.tag in self.ready, "Readback before ready status")
            elif row.name == "poll_sr1":
                self.poll_pairs[row.tag] = self.poll_pairs.get(row.tag, 0) + 1
                require(self.poll_pairs[row.tag] <= self.poll_pairs_limit, "Status pair budget exhausted: " + row.tag)
                self._poll_clock(row.tag)
            if kind in ("erase", "program"):
                self.mutations.append(dict(kind=kind, cdb=cdb.hex(), address=hex(row.address),
                                           payload_sha256=sha(payload) if payload else None, completed=False))
            self.inflight = row
        except BaseException:
            self.failed = True
            raise

    def accept(self, cdb, result, transferred):
        try:
            row = self.inflight
            require(row is not None and cdb == row.cdb and type(result) is bytes and transferred == row.size and
                    len(result) == (row.size if row.direction == DATA_IN else 0), "Exact complete transfer required")
            if row.expected is not None:
                require(result == row.expected, "Mismatch in %s at %s" % (row.name, hex(row.address or 0)))
            name = row.name
            if name == "inquiry":
                require(tuple(result[a:b].decode("ascii", "strict").strip() for a, b in ((8, 16), (16, 32), (32, 36))) ==
                        ("BR23", "UBOOT1.00", "1.00"), "Unexpected INQUIRY identity")
            elif name in self.config:
                slot = max(a for a in CONFIG_SLOTS if a <= row.address)
                capture = self.config[name][slot]
                require(len(capture) == row.address - slot, "Contiguous config capture")
                capture.extend(cipher(result))
                if name == "config_second" and row.address == CONFIG_SLOTS[1] + 512:
                    first = {a: bytes(v) for a, v in self.config["config_first"].items()}
                    second = {a: bytes(v) for a, v in self.config["config_second"].items()}
                    require(first == second, "Two config snapshots differ")
                    self.normalized, self.predicted, self.normalization_needed = normalize_config(first)
                    branch = self._normalization_rows()
                    require(self.rows[self.index + 1].name == "jump", "Normalization branch position")
                    self.rows[self.index + 1:self.index + 1] = branch
            elif name == "marker_after":
                self.prelaunch_verified = True
            elif name == "jump":
                require(result[:2] == b"\xfb\x08", "FB08 reply prefix")
                self.jumped = True
            elif name == "probe":
                require(result[:5] == bytes.fromhex("fc0b00cd70"), "FC0B cached ID is not CD70 (JEDEC CD7013)")
            elif name == "config_after":
                slot = max(a for a in CONFIG_SLOTS if a <= row.address)
                require(result == self.predicted[slot][row.address - slot:row.address - slot + row.size],
                        "Post-startup config differs from the prediction")
            elif name == "idle_ctx":
                self.status_context[row.address] = struct.unpack("<I", result)[0]
            elif name in ("idle_sr1", "idle_sr2"):
                register = int(name[-1])
                s = parse_idle_status(result, register)
                if row.tag in ("before", "after"):
                    require(s[10] == self.status_context[0x16110] and s[15] == self.status_context[0x1613C],
                            "Status cached mode/config differs from RAM")
                self._context(s)
                if register == 2:
                    self.ready.add(row.tag)
            elif name in ("poll_sr1", "poll_sr2"):
                register = int(name[-1])
                self._poll_clock(row.tag)
                value = parse_poll_status(result, register)
                self._context(struct.unpack("<16I", result))
                if register == 1:
                    self.poll_sr1[row.tag] = value
                elif self.poll_sr1[row.tag] & 1:
                    require(self.poll_pairs[row.tag] < self.poll_pairs_limit, "Busy beyond the status pair budget: " + row.tag)
                    self.rows[self.index + 1:self.index + 1] = self._poll_pair(row.tag)
                else:
                    self.ready.add(row.tag)
            elif name in ("flash1", "flash2", "post1", "post2"):
                capture = self.captures[name]
                require(len(capture) == row.address, "Contiguous full read")
                a = row.address
                if name == "flash1" and a < STATIC_END:
                    require(result == self.ev["readback"][a:a + PAGE],
                            "Fresh flash below 0x31000 differs from the 2026-12-05 readback at " + hex(a))
                elif name == "flash2":
                    require(result == self.captures["flash1"][a:a + PAGE], "Two baseline reads differ at " + hex(a))
                elif name in ("post1", "post2"):
                    require(result == self.expected[a:a + PAGE], "Post-write image differs from expected at " + hex(a))
                capture.extend(result)
            elif name == "erase":
                require(result[:3] == b"\xfb\x01\x00", "FB01 reply prefix")
                self.mutations[-1]["completed"] = True
            elif name == "program":
                self.mutations[-1]["completed"] = True
            elif name == "erased_readback":
                block = row.address & ~0x1FF
                self.erased_pages.setdefault(block, set()).add(row.address)
                if len(self.erased_pages[block]) == 2:
                    self.erase_verified.add(block)
            elif name == "page_readback":
                self.pages_verified.add(row.address)
            elif name == "block_readback":
                block = row.address & ~0x1FF
                self.block_reads.setdefault(block, bytearray()).extend(result)
                if len(self.block_reads[block]) == BLOCK:
                    require(bytes(self.block_reads[block]) == self.ev["blocks_after"][block] and
                            sha(bytes(self.block_reads[block])) == self.ev["plan"]["blocks_after_sha256"][hex(block)],
                            "Block %x differs from blocks_after" % block)
                    self.blocks_verified.append(block)
            self.index += 1
            self.inflight = None
        except BaseException:
            self.failed = True
            raise

    def _context(self, s):
        if self.first_status is None:
            self.first_status = tuple(s)
        require(all(s[i] == self.first_status[i] for i in CONTEXT_WORDS), "Status route/controller/cache/IOMAP changed")
        self.status_count += 1

    def _normalization_rows(self):
        rows = []
        if self.normalization_needed:
            for off in (0, 512):
                address = 0x14C00 + off
                wire = cipher(self.normalized[0x14C00][off:off + 512])
                rows += [Step("config_normalize", upload_cdb(address, wire), DATA_OUT, 512, wire, address=address),
                         Step("config_normalize_readback", read_cdb(b"\xfd\x07", address, 512), DATA_IN, 512,
                              expected=wire, address=address)]
        for address in CONFIG_SLOTS:
            for off in (0, 512):
                rows.append(Step("config_prelaunch", read_cdb(b"\xfd\x07", address + off, 512), DATA_IN, 512,
                                 expected=cipher(self.normalized[address][off:off + 512]), address=address + off))
        rows.append(Step("marker_after", NATIVE_MARKER, DATA_IN, 8, expected=NATIVE_MARKER_REPLY))
        require(len(rows) == (9 if self.normalization_needed else 5), "Exact bounded normalization branch")
        return rows

    # -- gates
    def seal_baseline(self):
        try:
            row = self.pending()
            require(row.name == "seal_baseline" and {"before", "after"} <= self.ready, "Baseline gate state")
            b1, b2 = bytes(self.captures["flash1"]), bytes(self.captures["flash2"])
            require(len(b1) == CAPACITY and b1 == b2, "Two complete equal baseline reads")
            require(sha(b1[:STATIC_END]) == READBACK_PREFIX_SHA, "Baseline [0:0x31000] differs from the readback")
            expected = bytearray(b1)
            for block in ERASE_ORDER:
                require(sha(b1[block:block + BLOCK]) == self.ev["plan"]["blocks_before_sha256"][hex(block)],
                        "Target block %x differs from blocks_before" % block)
                expected[block:block + BLOCK] = self.ev["blocks_after"][block]
            expected = bytes(expected)
            require(expected[:STATIC_END] == self.ev["patched_prefix"] and sha(expected[:STATIC_END]) == EXPECTED_PREFIX_SHA and
                    expected[STATIC_END:] == b1[STATIC_END:], "Expected image = baseline with only the two blocks replaced")
            try:       # evidence only (October parser); the two equal reads are the enforced condition
                address, records, end = self.ev["coherent_vm"](b1)
                self.vm_coherence = dict(coherent=True, active_bank=hex(address), records=records, end_offset=hex(end))
            except Exception as exc:
                self.vm_coherence = dict(coherent=False, reason=str(exc))
            self.expected = expected
            self.baseline_sealed = True
            self.index += 1
            return dict(baseline_sha256=sha(b1), expected_sha256=sha(expected), vm_coherence=self.vm_coherence,
                        vm_differs_from_readback=b1[STATIC_END:] != self.ev["readback"][STATIC_END:])
        except BaseException:
            self.failed = True
            raise

    def insert_keepalive(self):
        try:
            row = self.pending()
            require(row.name == "token_gate" and self.baseline_sealed and not self.armed, "Keepalive only at the token gate")
            rows = self._idle_pair("keepalive")
            for block in ERASE_ORDER:
                rows += [Step("keepalive_page", read_cdb(b"\xfd\x05", a, PAGE), DATA_IN, PAGE,
                              expected=self.captures["flash1"][a:a + PAGE], address=a) for a in (block, block + PAGE)]
            self.rows[self.index:self.index] = rows
            self.keepalive_cycles += 1
            return len(rows)
        except BaseException:
            self.failed = True
            raise

    def arm(self, line, token):
        try:
            row = self.pending()
            require(row.name == "token_gate" and self.baseline_sealed, "Token gate state")
            require(type(line) is str and line != "", "No token on stdin (EOF); nothing was erased")
            require(not line.startswith("\ufeff"), "Token line starts with a BOM (PowerShell pipe); use Git Bash; nothing erased")
            require(line.strip() == token, "Token incorrect; nothing was erased")
            self.armed = True
            self.index += 1
        except BaseException:
            self.failed = True
            raise

    def seal_results(self):
        try:
            row = self.pending()
            require(row.name == "seal_results" and self.blocks_verified == list(ERASE_ORDER) and "final" in self.ready and
                    bytes(self.captures["post1"]) == self.expected == bytes(self.captures["post2"]) and
                    all(m["completed"] for m in self.mutations) and len(self.mutations) == 6,
                    "Installed image not fully verified")
            self.results_sealed = True
            self.index += 1
            return dict(post_sha256=sha(self.expected))
        except BaseException:
            self.failed = True
            raise

    def block_states(self):
        states = {}
        for block in ERASE_ORDER:
            pages = [p for p in (block, block + PAGE) if p in self.program_sent]
            if block in self.blocks_verified:
                state = "VERIFIED new content"
            elif block not in self.erase_sent:
                state = "untouched (original content)"
            elif not pages:
                state = "ERASED or erase uncertain (block may be all FF)" if block in self.erase_verified else \
                        "ERASE SENT, not verified (state unknown)"
            else:
                state = "PARTIALLY PROGRAMMED (%d of 2 pages sent)" % len(pages) if len(pages) < 2 else \
                        "programmed, final block check not passed"
            states[hex(block)] = state
        return states


# ---------------------------------------------------------------- transport-independent command port
@dataclass
class Completion:
    ok: bool
    win32_error: int
    ioctl_bytes: int
    scsi_status: int
    actual: int
    sense: bytes
    data: bytes


def sense_info(raw):
    if not raw or not any(raw):
        return {"key": 0, "asc": 0, "ascq": 0}
    response = raw[0] & 0x7F
    if response in (0x70, 0x71) and len(raw) >= 14:
        return {"key": raw[2] & 15, "asc": raw[12], "ascq": raw[13]}
    if response in (0x72, 0x73) and len(raw) >= 4:
        return {"key": raw[1] & 15, "asc": raw[2], "ascq": raw[3]}
    raise Refused("Unrecognized sense data: " + raw.hex())


def check_completion(c, direction, size):
    require(type(c) is Completion and c.ok is True and c.win32_error == 0, "Transfer failed: WinError %r" % (c.win32_error,))
    require(56 <= c.ioctl_bytes <= 88, "Invalid returned SPTD packet length %r" % (c.ioctl_bytes,))
    require(len(c.sense) <= 32 and not any(c.sense), "SCSI sense returned: %r" % (sense_info(c.sense),))
    require(c.scsi_status == 0, "SCSI status %#x" % c.scsi_status)
    require(c.actual == size, "Short/invalid transfer: requested %d, actual %d" % (size, c.actual))
    require(len(c.data) == (size if direction == DATA_IN else 0), "Returned data length")


class Journal:
    def __init__(self, stream, durable=True):
        self.stream, self.durable_ok, self.seq = stream, durable, 0
        self.lock = threading.Lock()

    def write(self, entry):
        line = json.dumps({"utc": datetime.now(timezone.utc).isoformat(), **entry}) + "\n"
        with self.lock:
            self.stream.write(line)
            self.stream.flush()

    def durable(self):
        # flush under the lock, fsync outside it, so a slow fsync never blocks a command's journal line
        with self.lock:
            self.stream.flush()
        if self.durable_ok:
            os.fsync(self.stream.fileno())


class Port:
    """Every command: static allowlist -> plan/state -> journal -> transfer -> strict completion -> accept.

    transport_failed is set ONLY when the transfer itself failed (exception from the backend, ok=False, WinError,
    sense, SCSI status, bad SPTD length, short transfer). Everything else (policy, parse, journal, fsync) is a
    non-transport refusal. In HOLD the port is non-sticky and journals best-effort."""
    def __init__(self, backend, policy, journal, *, sticky=True, best_effort_journal=False):
        self.backend, self.policy, self.journal = backend, policy, journal
        self.sticky, self.best_effort = sticky, best_effort_journal
        self.poisoned = self.transport_failed = False
        self.journal_errors = 0

    def _log(self, entry, durable=False):
        try:
            self.journal.write(entry)
            if durable:
                self.journal.durable()
        except Exception:
            if not self.best_effort:
                raise
            self.journal_errors += 1

    def command(self, cdb, direction, size, payload=b""):
        try:
            require(not self.poisoned and not self.transport_failed and not self.policy.failed,
                    "Session stopped; no further command")
            self.policy.validate(cdb, direction, size, payload)
            row = self.policy.inflight
            mutation = cdb[:2] in (b"\xfb\x01", b"\xfb\x04")
            if mutation:
                self._log({"before_mutation": cdb.hex()}, durable=True)
            self.journal.seq += 1
            self._log({"seq": self.journal.seq, "step": row.name, "tag": row.tag, "send": cdb.hex(),
                       "direction": direction, "requested": size, "payload_sha256": sha(payload) if payload else None})
            try:
                c = self.backend.exchange(cdb, direction, size, payload)
            except Exception as exc:
                self.transport_failed = True
                raise TransportError("Transport exception: %s: %s" % (type(exc).__name__, exc)) from exc
            verdict = None
            try:
                check_completion(c, direction, size)
            except Exception as exc:
                self.transport_failed = True
                verdict = TransportError(str(exc))
            self._log({"seq": self.journal.seq, "ok": c.ok, "win32_error": c.win32_error, "ioctl_bytes": c.ioctl_bytes,
                       "scsi_status": c.scsi_status, "actual": c.actual, "sense_hex": c.sense.hex(),
                       "response_sha256": sha(c.data), "response_hex": c.data.hex() if len(c.data) <= 64 else None})
            if verdict is not None:
                raise verdict
            self.policy.accept(cdb, c.data, size)
            if mutation:
                self._log({"after_mutation": cdb.hex()}, durable=True)
            return c.data
        except BaseException:
            if self.sticky or self.transport_failed:
                self.poisoned = True
                self.policy.failed = True
            raise


def run_steps(port, policy, count):
    for _ in range(count):
        step = policy.pending()
        port.command(step.cdb, step.direction, step.size, step.payload)


class Background:
    """Runs the baseline file write + fsync off the command thread so keepalive reads continue meanwhile."""
    def __init__(self, work):
        self.error, self.done = None, threading.Event()

        def body():
            try:
                work()
            except BaseException as exc:
                self.error = exc
            finally:
                self.done.set()
        threading.Thread(target=body, daemon=True).start()


def token_gate(port, policy, token, reader, clock, out, sealer):
    print("ALL PRE-WRITE CHECKS PASSED. To erase+program 0x2FC00 then 0x21800, enter this exact token:", file=out, flush=True)
    print(token, file=out, flush=True)
    deadline = clock() + TOKEN_SECONDS
    line = None
    while True:
        if line is None:
            line = reader(KEEPALIVE_INTERVAL)
        elif not sealer.done.wait(KEEPALIVE_INTERVAL):
            pass
        if line is not None and sealer.done.is_set():
            if sealer.error is not None:
                policy.fail()
                raise Refused("Baseline evidence write failed: %r; nothing was erased" % (sealer.error,))
            policy.arm(line, token)
            print("Token accepted.", file=out, flush=True)
            return
        if clock() >= deadline:
            policy.fail()
            raise Refused("No token (or baseline write unfinished) within %.0f s; nothing was erased" % TOKEN_SECONDS)
        run_steps(port, policy, policy.insert_keepalive())


def drive(port, policy, *, reader, on_baseline, on_results, salvage_probe, clock=time.monotonic, sleep=time.sleep,
          out=sys.stdout, hold_seconds=HOLD_SECONDS):
    """The single sequence used by the live run and by the offline simulator tests. No retry anywhere.

    Returns "installed", or "salvaged" after a HOLD + salvage. Raises when stopped."""
    try:
        sealer = None
        while not policy.finished:
            step = policy.pending()
            if step.gate:
                if step.name == "seal_baseline":
                    info = policy.seal_baseline()
                    sealer = Background(lambda: on_baseline(policy, info))
                    print("Baseline sealed: " + json.dumps(info), file=out, flush=True)
                elif step.name == "token_gate":
                    token_gate(port, policy, TOKEN, reader, clock, out, sealer)
                elif step.name == "seal_results":
                    info = policy.seal_results()
                    on_results(policy, info)
                continue
            if step.name == "poll_sr1" and policy.poll_pairs.get(step.tag, 0):
                sleep(POLL_INTERVAL)
            if step.name == "erase":
                print("ERASE %s ..." % hex(step.address), file=out, flush=True)
            port.command(step.cdb, step.direction, step.size, step.payload)
            if step.name == "block_readback" and step.address & 0x1FF:
                print("Block %s verified." % hex(step.address & ~0x1FF), file=out, flush=True)
        return "installed"
    except (Exception, KeyboardInterrupt) as exc:
        # Ctrl-C after an erase also goes to HOLD: closing the handle would let the loader reset into a 512-B hole.
        policy.failed = True
        if not policy.erase_sent or port.transport_failed:
            raise
        return hold(port, policy, exc, salvage_probe=salvage_probe, clock=clock, sleep=sleep, out=out,
                    hold_seconds=hold_seconds, on_results=on_results)


# ---------------------------------------------------------------- HOLD and one-shot salvage (only after an erase)
class HoldPolicy:
    """Read-only keepalive (SR1/SR2 + 256-B flash reads) plus, during the one salvage, FB04 of the exact plan pages of
    blocks that were erased by this session and read back all FF. No erase, RAM write, jump or reset can pass."""
    def __init__(self, ev, prior):
        require(prior.erase_sent, "HOLD exists only after an erase")
        self.plan_pages, self.prior = ev["plan_pages"], prior
        self.inflight, self.failed = None, False
        self.salvage_pages, self.program_sent, self.pages_verified = set(), [], set()
        self.ready_for_program = False
        self.mutations = []

    def validate(self, cdb, direction, size, payload):
        kind = allowlisted(cdb, direction, size, payload, self.plan_pages)
        require(self.inflight is None, "HOLD: transfer in flight")
        require(kind in ("status", "flash_read", "program"), "HOLD admits only reads and salvage programs, not " + kind)
        if kind == "program":
            page = struct.unpack(">I", cdb[2:6])[0]
            block = page & ~0x1FF
            require(page in self.salvage_pages and page not in self.program_sent and self.ready_for_program and
                    block in self.prior.erase_sent and (page == block or block in self.pages_verified),
                    "HOLD: program not authorized")
            self.program_sent.append(page)
            self.ready_for_program = False
            self.mutations.append(dict(kind="salvage_program", cdb=cdb.hex(), address=hex(page),
                                       payload_sha256=sha(payload), completed=False))
        self.inflight = Step("hold_" + kind, cdb, direction, size, payload, tag="hold")

    def accept(self, cdb, result, transferred):
        try:
            row = self.inflight
            require(row is not None and row.cdb == cdb and transferred == row.size and
                    len(result) == (transferred if row.direction == DATA_IN else 0), "HOLD: exact transfer")
            if cdb[:2] == b"\xfb\x04":
                self.mutations[-1]["completed"] = True
        finally:
            self.inflight = None


def hold(port, policy, cause, *, salvage_probe, clock, sleep, out, hold_seconds, on_results):
    record = policy.hold_record = dict(entered=True, cause="%s: %s" % (type(cause).__name__, cause),
                                       block_states_at_entry=policy.block_states(), keepalive_cycles=0,
                                       keepalive_errors=[], salvage_files_ignored=0, salvage_attempted=False,
                                       salvage_result=None, expired=False)
    hp = HoldPolicy(policy.ev, policy)
    hport = Port(port.backend, hp, port.journal, sticky=False, best_effort_journal=True)
    expected_salvage = "SALVAGE " + sha(Path(__file__).read_bytes())[:16]

    def say(text):
        try:
            print(text, file=out, flush=True)
        except Exception:
            pass

    def cycle():
        try:
            for r in (0, 1):
                hport.command(read_cdb(b"\xfd\x05", r, 64), DATA_IN, 64)
            for block in ERASE_ORDER:
                for a in (block, block + PAGE):
                    hport.command(read_cdb(b"\xfd\x05", a, PAGE), DATA_IN, PAGE)
            record["keepalive_cycles"] += 1
        except Exception as exc:
            if hport.transport_failed:
                raise
            if len(record["keepalive_errors"]) < 20:
                record["keepalive_errors"].append(str(exc))

    cycle()                                                     # commands flow again before anything slow
    summary = dict(hold=record["cause"], block_states=record["block_states_at_entry"], mutations=policy.mutations)
    hport._log({"hold_entered": summary}, durable=True)
    say("HOLD: stopped after an erase (%s). Keepalive running; handle kept open for up to %.0f min." %
        (record["cause"], hold_seconds / 60))
    say("Block states: " + json.dumps(record["block_states_at_entry"]))
    say("To attempt the one salvage (program blank erased blocks with their plan pages, never erase), create the file "
        "<output>/%s containing exactly: %s" % (SALVAGE_NAME, expected_salvage))
    first = salvage_probe()
    ignored_stamp = first[1] if first else None                 # a file that already exists now is never honoured
    deadline = clock() + hold_seconds
    while clock() < deadline:
        try:
            sleep(KEEPALIVE_INTERVAL)
        except KeyboardInterrupt:
            say("Ctrl-C ignored in HOLD (closing now would let the loader reset into an erased block).")
        cycle()
        if record["salvage_attempted"]:
            continue
        probe = salvage_probe()
        if probe is None or probe[1] == ignored_stamp:
            continue
        content, ignored_stamp = probe
        if type(content) is not str or content.startswith("\ufeff") or content.strip() != expected_salvage:
            record["salvage_files_ignored"] += 1
            hport._log({"salvage_file_ignored": repr(content)[:100]})
            say("SALVAGE file content is wrong; ignored.")
            continue
        record["salvage_attempted"] = True
        try:
            result = salvage(hport, hp, policy, clock, sleep, say)
        except Exception as exc:
            if hport.transport_failed:
                raise
            record["salvage_result"] = dict(ok=False, reason=str(exc), salvage_mutations=hp.mutations)
            hport._log({"salvage_refused_or_failed": record["salvage_result"]}, durable=True)
            say("SALVAGE did not complete (%s). Staying in HOLD; no further write will be attempted." % exc)
            continue
        record["salvage_result"] = dict(ok=True, salvage_mutations=hp.mutations, **result)
        hport._log({"salvage_completed": record["salvage_result"]}, durable=True)
        try:
            on_results(policy, dict(post_sha256=result["final_sha256"], salvaged=True))
        except Exception as exc:
            record["salvage_result"]["evidence_write_error"] = str(exc)
        say("SALVAGE complete: " + json.dumps(result["final_block_states"]))
        return "salvaged"
    record["expired"] = True
    hport._log({"hold_expired": True}, durable=True)
    raise Refused("HOLD ended after %.0f s without a completed salvage; original stop: %s" % (hold_seconds, record["cause"]))


def salvage(hport, hp, policy, clock, sleep, say):
    ev = policy.ev
    baseline = bytes(policy.captures["flash1"])

    def status_pair():
        sr1 = parse_poll_status(hport.command(read_cdb(b"\xfd\x05", 0, 64), DATA_IN, 64), 1)
        sr2_raw = hport.command(read_cdb(b"\xfd\x05", 1, 64), DATA_IN, 64)
        parse_poll_status(sr2_raw, 2)
        if policy.first_status is not None:
            s = struct.unpack("<16I", sr2_raw)
            require(all(s[i] == policy.first_status[i] for i in CONTEXT_WORDS), "Status context changed")
        return sr1

    def wait_ready(phase):
        start, pairs = clock(), 0
        while True:
            pairs += 1
            if not status_pair() & 1:
                return
            require(pairs < POLL_PAIRS and clock() - start <= POLL_SECONDS, "Salvage status wait bound: " + phase)
            sleep(POLL_INTERVAL)

    def read(address, size):
        return b"".join(hport.command(read_cdb(b"\xfd\x05", a, PAGE), DATA_IN, PAGE) for a in range(address, address + size, PAGE))

    wait_ready("start")
    classes, blank_pages = {}, {}
    for block in ERASE_ORDER:
        data = read(block, BLOCK)
        if data == ev["blocks_after"][block]:
            classes[block] = "done"
        elif block not in policy.erase_sent and data == baseline[block:block + BLOCK]:
            classes[block] = "original"
        elif block in policy.erase_sent:
            # Per page: a page already equal to its plan page is left alone; an all-FF page may be programmed;
            # anything else (partly programmed page, foreign bytes) makes the whole salvage refuse.
            pages = {}
            for page in (block, block + PAGE):
                got = data[page - block:page - block + PAGE]
                pages[page] = ("done" if got == ev["plan_pages"][page] else
                               "blank" if got == b"\xff" * PAGE else "unexpected")
            if "unexpected" in pages.values():
                classes[block] = "unexpected"
            else:
                classes[block] = "blank"
                blank_pages[block] = [p for p, c in pages.items() if c == "blank"]
        else:
            classes[block] = "unexpected"
    say("SALVAGE classification: " + json.dumps({hex(b): c for b, c in classes.items()}) +
        " blank pages: " + json.dumps({hex(b): [hex(p) for p in v] for b, v in blank_pages.items()}))
    require("unexpected" not in classes.values(),
            "Salvage refused: a target page is partly programmed or holds unexpected bytes; nothing written")
    for block in ERASE_ORDER:
        if classes[block] != "blank":
            continue
        hp.salvage_pages = set(blank_pages[block])
        if block not in blank_pages[block]:
            hp.pages_verified.add(block)          # first page already equals its plan page (read back above)
        for page in blank_pages[block]:
            data = ev["plan_pages"][page]
            hp.ready_for_program = True
            hport.command(program_cdb(page, data, ev["plan_pages"]), DATA_OUT, PAGE, data)
            wait_ready("program_%x" % page)
            require(read(page, PAGE) == data, "Salvage page readback mismatch at %x" % page)
            hp.pages_verified.add(block)
        got = read(block, BLOCK)
        require(got == ev["blocks_after"][block] and sha(got) == ev["plan"]["blocks_after_sha256"][hex(block)],
                "Salvage block %x differs from blocks_after" % block)
        classes[block] = "programmed by salvage"
    final = bytearray(baseline)
    for block, cls in classes.items():
        if cls != "original":
            final[block:block + BLOCK] = ev["blocks_after"][block]
    final = bytes(final)
    for name in ("post1", "post2"):
        policy.captures[name] = bytearray(read(0, CAPACITY))
        require(bytes(policy.captures[name]) == final, "Post-salvage full read %s differs from the salvage image" % name)
    for r in (1, 2):
        parse_idle_status(hport.command(read_cdb(b"\xfd\x05", r - 1, 64), DATA_IN, 64), r)
    states = {hex(b): ("VERIFIED new content" if c != "original" else "untouched (original content); patch inert")
              for b, c in classes.items()}
    return dict(classes={hex(b): c for b, c in classes.items()}, final_block_states=states, final_sha256=sha(final),
                patch_complete=all(c != "original" for c in classes.values()))


def build_receipt(policy, error, extra):
    hold_rec = policy.hold_record
    if error is None and policy.results_sealed:
        outcome = "installed_and_verified"
    elif error is None and hold_rec and (hold_rec.get("salvage_result") or {}).get("ok"):
        outcome = "SALVAGED_after_hold" + ("" if hold_rec["salvage_result"]["patch_complete"] else "_patch_inert")
    else:
        outcome = "STOPPED"
    return dict(outcome=outcome,
                error=None if error is None else dict(type=type(error).__name__, message=str(error)),
                block_states=(hold_rec["salvage_result"]["final_block_states"]
                              if hold_rec and (hold_rec.get("salvage_result") or {}).get("ok") else policy.block_states()),
                mutations=policy.mutations, hold=hold_rec,
                commands_planned_or_sent=policy.index, keepalive_cycles=policy.keepalive_cycles,
                normalization_needed=policy.normalization_needed, poll_pairs=policy.poll_pairs,
                status_records_checked=policy.status_count, vm_coherence=policy.vm_coherence,
                expected_sha256=sha(policy.expected) if policy.expected else None,
                capture_lengths={k: len(v) for k, v in policy.captures.items()},
                reset_sent=False, typing_verified=False, **extra)


# ---------------------------------------------------------------- Windows (live only; nothing below runs offline)
def validate_identity(snapshot):
    require(type(snapshot) is dict, "Identity snapshot")
    require(str(snapshot.get("device", "")).upper() == PHYSICAL_DEVICE.upper() and snapshot.get("index") == DISK_INDEX,
            "PhysicalDrive1 mapping changed")
    require(str(snapshot.get("pnp", "")).upper() == DISK_INSTANCE.upper(), "Disk PnP instance differs from the BR23 UBOOT instance")
    require(USB_INSTANCE.upper() in [str(x).upper() for x in snapshot.get("ancestors", [])], "USB 4C4A:2342 parent on port &0&5 absent")
    require(snapshot.get("size") in (None, 0), "Disk reports real media; refusing")


def identity_snapshot():
    """Windows metadata only (same fixed query as the 2026-12-05 acquire)."""
    import subprocess
    require(sys.platform == "win32", "Live operations require Windows")
    script = r'''
$ErrorActionPreference = 'Stop'
$disks = @(Get-CimInstance Win32_DiskDrive -Filter 'Index=1')
if ($disks.Count -ne 1) { throw 'Expected exactly one disk at Index 1' }
$disk = $disks[0]
$ancestors = @()
$instance = $disk.PNPDeviceID
for ($i = 0; $i -lt 8; $i++) {
    $parent = (Get-PnpDeviceProperty -InstanceId $instance -KeyName 'DEVPKEY_Device_Parent' -ErrorAction Stop).Data
    if (-not $parent) { break }
    $ancestors += [string]$parent
    $instance = [string]$parent
    if ($instance -like 'USB\VID_4C4A&PID_2342\*') { break }
}
[ordered]@{ device=$disk.DeviceID; index=[int]$disk.Index; pnp=$disk.PNPDeviceID;
            size=$disk.Size; ancestors=$ancestors } | ConvertTo-Json -Compress
'''
    exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    run = subprocess.run([str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, text=True, timeout=30, check=True)
    snapshot = json.loads(run.stdout.strip().lstrip("\ufeff"))
    validate_identity(snapshot)
    return snapshot


def windows_backend_type():
    import ctypes as C
    U8, U16, U32 = C.c_uint8, C.c_uint16, C.c_uint32

    class SPTD(C.Structure):
        _fields_ = [("Length", U16), ("ScsiStatus", U8), ("PathId", U8), ("TargetId", U8), ("Lun", U8),
                    ("CdbLength", U8), ("SenseInfoLength", U8), ("DataIn", U8), ("DataTransferLength", U32),
                    ("TimeOutValue", U32), ("DataBuffer", C.c_void_p), ("SenseInfoOffset", U32), ("Cdb", U8 * 16)]

    class Packet(C.Structure):
        _fields_ = [("sptd", SPTD), ("sense", U8 * 32)]

    class SCSIAddress(C.Structure):
        _fields_ = [("Length", U32), ("PortNumber", U8), ("PathId", U8), ("TargetId", U8), ("Lun", U8)]

    class StorageDeviceNumber(C.Structure):
        _fields_ = [("DeviceType", U32), ("DeviceNumber", U32), ("PartitionNumber", U32)]

    IOCTL_SCSI_PASS_THROUGH_DIRECT, IOCTL_SCSI_GET_ADDRESS, IOCTL_STORAGE_GET_DEVICE_NUMBER = 0x4D014, 0x41018, 0x2D1080

    class WindowsBackend:
        def __init__(self, journal):
            require(sys.platform == "win32" and C.sizeof(C.c_void_p) == 8 and C.sizeof(SPTD) == 56,
                    "Requires 64-bit Windows Python and the 56-byte SPTD ABI")
            self.journal, self.handle = journal, None
            api = self.api = C.WinDLL("kernel32", use_last_error=True)
            api.CreateFileW.argtypes = [C.c_wchar_p, U32, U32, C.c_void_p, U32, U32, C.c_void_p]
            api.CreateFileW.restype = C.c_void_p
            api.DeviceIoControl.argtypes = [C.c_void_p, U32, C.c_void_p, U32, C.c_void_p, U32, C.POINTER(U32), C.c_void_p]
            api.DeviceIoControl.restype = C.c_int
            api.CloseHandle.argtypes = [C.c_void_p]
            api.CloseHandle.restype = C.c_int
            api.VirtualAlloc.argtypes = [C.c_void_p, C.c_size_t, U32, U32]
            api.VirtualAlloc.restype = C.c_void_p
            api.VirtualFree.argtypes = [C.c_void_p, C.c_size_t, U32]
            api.VirtualFree.restype = C.c_int

        def open(self):
            self.journal.write({"identity_before_open": identity_snapshot()})
            # Exclusive (share mode 0) like the October writer. No fallback: a failed open stops before any command.
            self.handle = self.api.CreateFileW(DEVICE, 0x80000000 | 0x40000000, 0, None, 3, 0, None)
            if self.handle == C.c_void_p(-1).value:
                self.handle = None
                raise Refused("Exclusive open of %s failed (WinError %d); no command sent" % (DEVICE, C.get_last_error()))
            number, returned = StorageDeviceNumber(), U32()
            if not self.api.DeviceIoControl(self.handle, IOCTL_STORAGE_GET_DEVICE_NUMBER, None, 0, C.byref(number),
                                            C.sizeof(number), C.byref(returned), None):
                raise C.WinError(C.get_last_error())
            require(returned.value == C.sizeof(number) and number.DeviceType == 7 and number.DeviceNumber == DISK_INDEX,
                    "Opened D: does not map to physical disk 1")
            self.journal.write({"opened_volume": DEVICE, "disk_number": number.DeviceNumber})
            self.journal.write({"identity_after_open": identity_snapshot()})
            self.address, returned = SCSIAddress(), U32()
            self.address.Length = C.sizeof(self.address)
            if not self.api.DeviceIoControl(self.handle, IOCTL_SCSI_GET_ADDRESS, None, 0, C.byref(self.address),
                                            C.sizeof(self.address), C.byref(returned), None):
                raise C.WinError(C.get_last_error())
            require(returned.value >= C.sizeof(self.address) and self.address.Lun == 0, "SCSI address / LUN0")

        def close(self):
            if self.handle is not None:
                handle, self.handle = self.handle, None
                self.api.CloseHandle(handle)

        def exchange(self, cdb, direction, size, payload):
            require(self.handle is not None, "Transport closed")
            buffer = self.api.VirtualAlloc(None, max(4096, size), 0x3000, 0x04)
            if not buffer:
                raise C.WinError(C.get_last_error())
            try:
                if payload:
                    C.memmove(buffer, payload, size)
                packet = Packet()
                p = packet.sptd
                p.Length, p.CdbLength = C.sizeof(SPTD), len(cdb)
                p.PathId, p.TargetId, p.Lun = self.address.PathId, self.address.TargetId, self.address.Lun
                p.SenseInfoLength, p.SenseInfoOffset = 32, Packet.sense.offset
                p.DataIn, p.DataTransferLength, p.TimeOutValue = direction, size, 5
                p.DataBuffer = buffer
                p.Cdb[:len(cdb)] = cdb
                returned = U32()
                ok = self.api.DeviceIoControl(self.handle, IOCTL_SCSI_PASS_THROUGH_DIRECT, C.byref(packet),
                                              C.sizeof(packet), C.byref(packet), C.sizeof(packet), C.byref(returned), None)
                error = C.get_last_error() if not ok else 0
                sense = bytes(packet.sense[:min(int(p.SenseInfoLength), 32)])
                data = C.string_at(buffer, min(int(p.DataTransferLength), size)) if direction == DATA_IN else b""
                return Completion(bool(ok), error, returned.value, int(p.ScsiStatus), int(p.DataTransferLength), sense, data)
            finally:
                self.api.VirtualFree(buffer, 0, 0x8000)

    return WindowsBackend


def stdin_reader():
    lines = queue.Queue()
    started = []

    def read_line():
        try:
            lines.put(sys.stdin.readline())
        except BaseException as error:
            lines.put("<<stdin error %r>>" % (error,))

    def reader(timeout):
        if not started:
            threading.Thread(target=read_line, daemon=True).start()
            started.append(True)
        try:
            return lines.get(timeout=timeout)
        except queue.Empty:
            return None
    return reader


def run_live(args, ev):
    script_sha = sha(Path(__file__).read_bytes())
    require(args.script_sha256 == script_sha, "--script-sha256 must equal this file's SHA-256 " + script_sha)
    require(args.plan_sha256 == PLAN_SHA, "--plan-sha256 must equal plan-pad.json's SHA-256 " + PLAN_SHA)
    require(sys.platform == "win32", "Live install requires Windows")
    out = Path(args.output)
    require(out.is_absolute() and out.parent.is_dir() and not out.exists(), "--output must be a new absolute directory")
    claim_path = HERE / ("patch-attempt-" + script_sha + ".claim.json")
    with claim_path.open("x", encoding="utf-8") as claim:       # one use per script revision, never deleted
        claim.write(json.dumps(dict(script_sha256=script_sha, plan_sha256=PLAN_SHA, output=str(out),
                                    utc=datetime.now(timezone.utc).isoformat(), consumed_before_device=True), indent=2))
        claim.flush()
        os.fsync(claim.fileno())
    out.mkdir()
    names = ("baseline1.bin", "baseline2.bin", "post1.bin", "post2.bin")
    files = {n: (out / n).open("xb") for n in names}
    written = set()
    journal_file = (out / "journal.jsonl").open("x", encoding="utf-8")
    journal = Journal(journal_file)
    receipt_path = out / "receipt.json"
    policy = Policy(ev)
    backend = None
    error = None
    extra = dict(script_sha256=script_sha, plan_sha256=PLAN_SHA, claim=str(claim_path), output=str(out),
                 device=DEVICE, physical_device=PHYSICAL_DEVICE, disk_pnp=DISK_INSTANCE, usb_parent=USB_INSTANCE)

    put_lock = threading.Lock()

    def put(name, raw):
        with put_lock:
            if name in written:
                return
            files[name].write(raw)
            files[name].flush()
            os.fsync(files[name].fileno())
            written.add(name)

    def on_baseline(p, info):
        put("baseline1.bin", bytes(p.captures["flash1"]))
        put("baseline2.bin", bytes(p.captures["flash2"]))
        journal.write({"baseline_sealed": info})
        journal.durable()

    def on_results(p, info):
        put("post1.bin", bytes(p.captures["post1"]))
        put("post2.bin", bytes(p.captures["post2"]))
        journal.write({"results_sealed": info})
        journal.durable()

    salvage_path = out / SALVAGE_NAME

    def salvage_probe():
        try:
            stat = salvage_path.stat()
            return salvage_path.read_text(encoding="utf-8", errors="replace")[:200], (stat.st_mtime_ns, stat.st_size)
        except OSError:
            return None

    outcome = None
    try:
        backend = windows_backend_type()(journal)
        backend.open()
        outcome = drive(Port(backend, policy, journal), policy, reader=stdin_reader(), on_baseline=on_baseline,
                        on_results=on_results, salvage_probe=salvage_probe)
    except BaseException as exc:
        policy.failed = True
        error = exc
    finally:
        if backend is not None:
            backend.close()
        for name, key in zip(names, ("flash1", "flash2", "post1", "post2")):
            if name not in written:
                try:
                    put(name, bytes(policy.captures[key]))      # partial evidence, length recorded in the receipt
                except BaseException:
                    pass
            files[name].close()
        receipt = build_receipt(policy, error, extra)
        try:
            journal.write({"receipt": receipt})
            journal.durable()
            journal_file.close()
        except Exception as journal_error:
            receipt["journal_close_error"] = str(journal_error)
        with receipt_path.open("x", encoding="utf-8") as f:
            f.write(json.dumps(receipt, indent=2))
            f.flush()
            os.fsync(f.fileno())
    print(json.dumps(receipt, indent=2))
    if error is not None:
        raise error
    if outcome == "salvaged":
        print("SALVAGED after HOLD (see receipt block_states). No reset was sent. Owner: unplug >= 60 s, replug, confirm "
              "typing; report before testing mode 14.")
        return outcome
    print("DONE. No reset was sent. Owner: unplug the cable for at least 60 s, replug, confirm typing, then test Fn+Home.")
    return outcome


# ---------------------------------------------------------------- offline plan
def offline_plan(ev):
    script_sha = sha(Path(__file__).read_bytes())
    policy = Policy(ev)
    counts = {}
    for row in policy.rows:
        if not row.gate:
            counts[row.name] = counts.get(row.name, 0) + 1
    mutations = []
    for block in ERASE_ORDER:
        mutations.append(dict(op="FB01 erase 512 B (SPI 8A)", address=hex(block), cdb=erase_cdb(block).hex()))
        for page in (block, block + PAGE):
            data = ev["plan_pages"][page]
            mutations.append(dict(op="FB04 program 256 B", address=hex(page),
                                  cdb=program_cdb(page, data, ev["plan_pages"]).hex(), payload_sha256=sha(data)))
    return dict(status="OFFLINE PLAN ONLY: no Windows API, no device enumeration, no device I/O",
                script_sha256=script_sha, plan_sha256=PLAN_SHA, helper_sha256=HELPER_SHA,
                cipher_reproduces_stock_wire=STOCK_WIRE_SHA, readback_sha256=READBACK_SHA,
                readback_prefix_0_31000_sha256=READBACK_PREFIX_SHA, expected_prefix_0_31000_sha256=EXPECTED_PREFIX_SHA,
                decoded_patched_app=ev["decoded"], identity=dict(device=DEVICE, physical_device=PHYSICAL_DEVICE,
                disk_pnp=DISK_INSTANCE, usb_parent=USB_INSTANCE),
                order=[hex(b) for b in ERASE_ORDER], mutations=mutations,
                planned_commands_before_dynamic_parts=sum(counts.values()), per_step_counts=counts,
                dynamic=dict(normalization="0 or 2 RAM writes (+4 reads), decided from two fresh config snapshots",
                             status_polls="extra SR1/SR2 pairs while WIP, bound %d pairs / %.0f s per operation" % (POLL_PAIRS, POLL_SECONDS),
                             keepalive="SR1/SR2 + 4 target-page reads every %.1f s while waiting for the token (max %.0f s)" % (KEEPALIVE_INTERVAL, TOKEN_SECONDS),
                             hold="after any erase, a non-transport refusal keeps the handle open with the same keepalive for "
                                  "up to %.0f min; <output>/%s containing 'SALVAGE %s' allows ONE salvage: program only blocks "
                                  "this session erased that read all FF, never erase; transport failure always stops"
                                  % (HOLD_SECONDS / 60, SALVAGE_NAME, script_sha[:16])),
                token=TOKEN, reset="none (no FC0C); owner unplugs >= 60 s",
                live_command=("printf '%%s\\n' '%s' | py -3 -u windows_br23_patch_writer.py --execute --script-sha256 %s "
                              "--plan-sha256 %s --output <new absolute dir>" % (TOKEN, script_sha, PLAN_SHA)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--execute", action="store_true", help="Live install; omitted = offline plan only")
    parser.add_argument("--script-sha256")
    parser.add_argument("--plan-sha256")
    parser.add_argument("--output", help="New absolute evidence directory (live only)")
    args = parser.parse_args(argv)
    try:
        if not args.execute:
            require(args.output is None, "--output is only valid with --execute")
            print(json.dumps(offline_plan(evidence()), indent=2))
            print("PLAN ONLY: no Windows API, device enumeration, or device I/O performed.")
            return 0
        require(args.script_sha256 and args.plan_sha256 and args.output,
                "--execute needs --script-sha256, --plan-sha256 and --output")
        ev = evidence()
        return 0 if run_live(args, ev) == "installed" else 2
    except BaseException as error:
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        print("STOPPED: %s: %s" % (type(error).__name__, error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
