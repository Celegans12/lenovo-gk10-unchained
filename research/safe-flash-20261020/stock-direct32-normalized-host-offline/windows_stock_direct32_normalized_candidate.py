"""Disabled Windows plan for one 32-byte stock-helper READ03 trial.

Import and default invocation read local files only. This host reads a separately
reviewed no-NOR target and verifies its permit-only delta; it never generates an
enabled target. A double-read snapshot may derive exactly two native-ROM RAM
writes to normalize retained config parity; it never substitutes stale contents.
Physical use remains disabled pending independent review of this new host.
"""
from __future__ import annotations

import argparse
import binascii
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[3]   # project root
SAFE = ROOT / "research/safe-flash-20261020"
HERE = SAFE / "stock-direct32-normalized-host-offline"
TARGET = SAFE / "stock-direct32-surrogate-offline"
LIVE_SESSION_UNLOCKED = False
APPROVED_ACTIVE_SHA256 = "e00db8fcfa25803a409db49d6ef1f3e30563f4c130d2d427e0be2453c6a79257"
ACTIVE_FILE = TARGET / "enabled-nonnor/ENABLED-DIRECT32-NO-NOR-SURROGATE.plaintext.bin"
ACTIVE_MANIFEST_SHA = "29a8d0c5ae3a04908a4fdedacc83c103b7048b2980f4b884a1bf6e49548010e6"
ACTIVE_ENCRYPTED_SHA = "742251a6e7f9d5a7df2a75fab42204253154cac11d17766d3e9d42810f93a06d"
ACTIVE_REVIEW_SHA = "ca896ee4ac7bf5b2752e7b185f828881d95137c273bbad00a4ef227b8c001e19"
EXPECTED_LIVE_NAME = "windows_stock_direct32_normalized_live_20261020_stock32n_1.py"
READINESS = "READY STOCK32N e00db8fcfa25"
CLAIM_PATH = HERE / "stock-direct32-normalized-owner-once.claim.json"
CALLBACK_PATH = HERE / "stock-direct32-normalized-owner-once.callback.json"
RESET_PATH = HERE / "stock-direct32-normalized-owner-once.reset.json"
OUTPUT_PREFIX = HERE / "live-stock-direct32-normalized-20261020-root2"
ORIGINAL_SHA = "3c67cbd96d02e8654e98d55d6b3cb7a913b87b9e73e78be2087be675441897b9"
ROM_SHA = "98010231a4650a7c43d5334b9572070ae517f294653abd6d69e15d888540b8e6"
MANIFEST_SHA = "e3547479ab8cfe8230c0ae70faccc69be37cc011a52abf32391fad29bc4da27c"
LOCKED_SHA = "6fe9aa9401b13810d175ce5f0d0497b3b9632782f2d66e55901b70d8fdcfddb0"
MASK_SHA = "28c488f9cf8a116e2f241981882dac1bceaa394562f982c0a58022a52ee80161"
P32_SHA = "d294df8e97b0803268c4cefebad881cec1ae95203c2e04cc980d700f26fad293"
PERMIT_ADDRESS, PERMIT_VALUE = 0x14BD8, 0x4F52534D
DATA_OUT, DATA_IN = 0, 1
LOAD, LENGTH, BLOCK, CAPACITY = 0x12000, 11264, 256, 0x80000
INITIAL_PLAN_COUNT, MIN_PLAN_COUNT, MAX_PLAN_COUNT = 6363, 6368, 6372
INQUIRY = bytes.fromhex("120000002400")
PROBE = bytes.fromhex("fc0bffffffffffffffffffffffffffff")
INVOKE = bytes.fromhex("fb040001cc400020a5ffffffffffffff")
STATUS = bytes.fromhex("fb040001cc40002051ffffffffffffff")
RESET = bytes.fromhex("fc0c00000001ffffffffffffffffffff")
PAYLOAD = bytes.fromhex("ffffffe8fffffffffff5ffffffffeffdfffffffffffeffffffff7fffffffffff")
CONFIG_SLOTS = (0x14C00, 0x15C00)
CONFIG_SENTINEL = bytes.fromhex("55494d4d5441472d12789be8ca311b61")
NATIVE_MARKER = bytes.fromhex("fd07000108040008ffffffffffffffff")
NATIVE_MARKER_REPLY = bytes.fromhex("2fa481cc4ec15dea")
PINS = {
    "base": (SAFE/"windows_br23_safe_rom_session.py",
             "ec777aa96f8be67496f41ddbfb7eed17010556c7330ecaca50649072bb3d26f8"),
    "boot": (SAFE/"gk10_boot_entry_guarded.ps1",
             "f7ed5a9621278db46ac6bba675b4bde76f33c046b80ba0eab22484c96c6b8f9a"),
    "inert": (SAFE/"future-writer-offline/readonly-spi48-exercise/windows_br23_inert_spi48_session.py",
              "a24bdf07e9a2866e4297ce268cc3147c32ca4e70dcf5de9d89f18729c271587f"),
    "presence": (SAFE/"pnp-presence-race-fix-offline/simple_presence_v2.py",
                 "797319e4b4c16e72738ad5e6ab2c64c459f0f670857b4eb55a3bd14d64e66f50"),
    "transport": (ROOT/"research/persistent-extraction-20261020/br23-dump/windows_br23_acquire_v2.py",
                  "7047ea1ef46bc3b076f21f27b4b2caaad000efb42dc73493d764282e3bf83d6c"),
    "reset": (SAFE/"windows_br23_reset_v3_guarded.py",
              "da57df185641d827497245411af44ba7e4549279e539e9e25fe59e15cc79e367"),
}
_ISSUED = {}


class Refused(RuntimeError):
    pass


def require(ok, message):
    if not ok:
        raise Refused(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def checked(path, digest):
    require(type(digest) is str and len(digest) == 64, "No approved artifact pin")
    raw = path.read_bytes()
    require(sha(raw) == digest, "Pinned file changed: " + str(path))
    return raw


def module(key):
    path, digest = PINS[key]
    raw = checked(path, digest)
    name = "stock_surrogate_frozen_" + key
    mod = importlib.util.module_from_spec(importlib.util.spec_from_file_location(name, path))
    sys.modules[name] = mod
    exec(compile(raw, str(path), "exec", dont_inherit=True), mod.__dict__)
    return mod


def evidence():
    manifest = json.loads(checked(TARGET/"build/manifest.json", MANIFEST_SHA))
    locked = checked(TARGET/"build/NONUPLOADABLE-DIRECT32-SURROGATE.plaintext-analysis.bin", LOCKED_SHA)
    require(manifest["plaintext_analysis_sha256"] == LOCKED_SHA and
            manifest["surrogate_permit"] == 0 and manifest["real_program_path_present"] is False and
            manifest["hardware_access"] is False,
            "Hardlocked target manifest contract")
    require(manifest["fixed_flash_address"] == "0x1cc40" and manifest["fixed_payload_length"] == 32 and
            manifest["fixed_payload_sha256"] == MASK_SHA and manifest["modeled_complete_P32_sha256"] == P32_SHA and
            manifest["symbol_addresses"]["surrogate_permit"] == hex(PERMIT_ADDRESS) and
            manifest["symbol_addresses"]["fixed_payload"] == "0x14ba0",
            "Exact direct32 profile and layout")
    require(set(manifest["source_sha256"]) ==
            {"hook.S", "fixed_guard.c", "status_probe.c", "fixed.ld", "build_offline.py",
             "protocol.py", "test_target_host.py", "test_protocol.py"}, "Exact target source closure")
    for name, digest in manifest["source_sha256"].items():
        checked(TARGET/name, digest)
    checked(TARGET/"build/HARDLOCKED-DIRECT32-SURROGATE.analysis.elf", manifest["elf_sha256"])
    require(len(locked) == LENGTH and locked[0x2BD8:0x2BE8] == bytes(16) and
            locked[0x18F2:0x18F4] == bytes.fromhex("4025") and
            locked[0x1AB8:0x1ABA] == bytes.fromhex("4023") and
            locked[0x2BA0:0x2BC0] == PAYLOAD, "Exact read-surrogate bytes and zero permit")
    original = checked(ROOT/"firmware/GK10-Lite-98-original-read1.bin", ORIGINAL_SHA)
    require(len(original) == CAPACITY and original ==
            checked(ROOT/"firmware/GK10-Lite-98-original-read2.bin", ORIGINAL_SHA),
            "Two exact original 512 KiB preservation images")
    require(len(PAYLOAD) == 32 and sha(PAYLOAD) == MASK_SHA, "Fixed sparse32 mask")
    p32 = bytearray(original)
    p32[0x1CC40:0x1CC60] = bytes(a & b for a,b in zip(original[0x1CC40:0x1CC60],PAYLOAD))
    require(sha(p32) == P32_SHA, "Exact intended complete direct P32 image")
    rom = checked(ROOT/"firmware/GK10-Lite-98-mask-rom-110000-1127FF.bin", ROM_SHA)
    require(len(rom) == 0x2800, "Exact ROM extent")
    for path, digest in PINS.values():
        checked(path, digest)
    reset = module("reset")
    require(reset.RESET == RESET, "Exact inherited inactive-session reset CDB")
    reset_rows = tuple(reset.ResetPolicy().records)
    require(len(reset_rows) == 10, "Exact reset preflight")
    for row in reset_rows:
        if LOAD <= row["address"] < LOAD+LENGTH:
            off = row["address"]-LOAD
            require(locked[off:off+row["count"]] == row["expected"], "Surrogate preserves reset fragment")
    return {"locked": locked, "original": original, "rom": rom, "reset_rows": reset_rows}


def approved_active(data):
    """Read only a separately approved artifact; never synthesize activation."""
    manifest = json.loads(checked(TARGET/"enabled-nonnor/manifest.json", ACTIVE_MANIFEST_SHA))
    review = json.loads(checked(TARGET/"independent-enabled-checks.json", ACTIVE_REVIEW_SHA))
    require(manifest["hardware_access"] is False and manifest["real_program_path_present"] is False and
            manifest["permit_address"] == hex(PERMIT_ADDRESS) and manifest["permit"] == hex(PERMIT_VALUE) and
            manifest["fixed_flash_address"] == "0x1cc40" and manifest["fixed_length"] == 32 and
            manifest["fixed_payload_sha256"] == MASK_SHA and
            review["verdict"] == "PASS enabled DIRECT32 read-surrogate identity and independent cipher checks" and
            review["hardware_access"] is False and review["private_rebuild_all_outputs_equal"] is True and
            review["independent_bitwise_crc_cipher_matches_enabled_output"] is True,
            "Pinned independent enabled no-NOR target contract")
    require(manifest["outputs"] == review["outputs"] and
            manifest["outputs"]["ENABLED-DIRECT32-NO-NOR-SURROGATE.plaintext.bin"] == APPROVED_ACTIVE_SHA256 and
            manifest["outputs"]["ENABLED-DIRECT32-NO-NOR-SURROGATE.encrypted.bin"] == ACTIVE_ENCRYPTED_SHA,
            "Enabled output manifest identity")
    for name, digest in manifest["outputs"].items():
        require(name in {"ENABLED-DIRECT32-NO-NOR-SURROGATE.plaintext.bin",
                         "ENABLED-DIRECT32-NO-NOR-SURROGATE.encrypted.bin",
                         "ENABLED-DIRECT32-NO-NOR-SURROGATE.overlay.elf"}, "Exact enabled output set")
        checked(TARGET/"enabled-nonnor"/name, digest)
    raw = checked(ACTIVE_FILE, APPROVED_ACTIVE_SHA256)
    before = data["locked"]
    permit = PERMIT_ADDRESS - LOAD
    require(len(raw) == LENGTH and raw[:permit] == before[:permit] and
            raw[permit+4:] == before[permit+4:] and
            raw[permit:permit+4] == struct.pack("<I", PERMIT_VALUE),
            "Only the reviewed no-NOR surrogate permit may differ")
    encrypted = checked(TARGET/"enabled-nonnor/ENABLED-DIRECT32-NO-NOR-SURROGATE.encrypted.bin",
                        ACTIVE_ENCRYPTED_SHA)
    require(cipher(raw) == encrypted and cipher(encrypted) == raw, "Exact reviewed wire image")
    return raw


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


def normalization_records(normalized, needed):
    """Fixed two-address writes or no writes; complete pair readback either way."""
    selected_slot(normalized)
    rows = []
    if needed:
        for off in (0, 512):
            address = 0x14C00 + off
            wire = cipher(normalized[0x14C00][off:off+512])
            cdb = (b"\xfb\x06" + struct.pack(">IH", address, 512) + b"\0" +
                   struct.pack("<H", binascii.crc_hqx(wire, 0))).ljust(16, b"\xff")
            rows.append(Step("config_normalize", cdb, DATA_OUT, 512, wire, b"", address))
            rows.append(Step("config_normalize_readback", read_cdb(b"\xfd\x07", address, 512),
                             DATA_IN, 512, expected=wire, address=address))
    for address in CONFIG_SLOTS:
        for off in (0, 512):
            rows.append(Step("config_prelaunch", read_cdb(b"\xfd\x07", address+off, 512),
                             DATA_IN, 512, expected=cipher(normalized[address][off:off+512]),
                             address=address+off))
    rows.append(Step("native_marker_after", NATIVE_MARKER, DATA_IN, 8, expected=NATIVE_MARKER_REPLY))
    require(len(rows) == (9 if needed else 5), "Exact bounded normalization branch")
    return tuple(rows)


def read_cdb(op, address, size):
    return (op + struct.pack(">IH", address, size)).ljust(16, b"\xff")


@dataclass(frozen=True)
class Step:
    name: str
    cdb: bytes
    direction: int
    size: int
    payload: bytes = b""
    expected: bytes | None = None
    address: int | None = None


def records(data, image):
    """Fixed recipe. The physical caller must supply approved_active(data)."""
    require(type(image) is bytes and len(image) == LENGTH, "Exact helper extent")
    original, rom = data["original"], data["rom"]
    encrypted = cipher(image)
    rows = [Step("inquiry", INQUIRY, DATA_IN, 36)]
    for off in range(0, LENGTH, 512):
        chunk = encrypted[off:off+512]
        cdb = (b"\xfb\x06" + struct.pack(">IH", LOAD+off, 512) +
               b"\0" + struct.pack("<H", binascii.crc_hqx(chunk, 0))).ljust(16, b"\xff")
        rows.append(Step("upload", cdb, DATA_OUT, 512, chunk, b"", LOAD+off))
        rows.append(Step("upload_readback", read_cdb(b"\xfd\x07", LOAD+off, 512),
                         DATA_IN, 512, expected=chunk, address=LOAD+off))
    rows.append(Step("native_marker_before", NATIVE_MARKER, DATA_IN, 8, expected=NATIVE_MARKER_REPLY))
    for name in ("config_first", "config_second"):
        for address in CONFIG_SLOTS:
            for off in (0, 512):
                rows.append(Step(name, read_cdb(b"\xfd\x07", address+off, 512),
                                 DATA_IN, 512, address=address+off))
    rows.append(Step("jump", read_cdb(b"\xfb\x08", LOAD, 1), DATA_IN, 16))
    rows.append(Step("inquiry", INQUIRY, DATA_IN, 36))
    rows.append(Step("probe", PROBE, DATA_IN, 16))

    def memory(name, address, raw):
        rows.append(Step(name, read_cdb(b"\xfd\x07", address, len(raw)), DATA_IN,
                         len(raw), expected=raw, address=address))

    def area(name, address, raw):
        for off in range(0, len(raw), BLOCK):
            memory(name, address+off, raw[off:off+BLOCK])

    area("helper_before", LOAD, image)
    area("rom", 0x110000, rom)
    for address in CONFIG_SLOTS:
        for off in range(0, 1024, BLOCK):
            rows.append(Step("config_after", read_cdb(b"\xfd\x07", address+off, BLOCK),
                             DATA_IN, BLOCK, address=address+off))
    for address, raw in (
        (0x16130, bytes.fromhex("1370cd00")), (0x16134, struct.pack("<I", CAPACITY)),
        (0x1612C, b"\0"), (0x1610C, bytes(4)), (0x16142, b"\3"),
        (0x16144, bytes(4)), (PERMIT_ADDRESS, struct.pack("<I", PERMIT_VALUE)+bytes(12)),
    ):
        memory("runtime_precondition", address, raw)
    # FD05 is restricted to three contiguous complete O images plus one
    # explicit original-patch-window check. No FD05 OUT is ever admitted.
    def full(phase):
        for address in range(0, CAPACITY, BLOCK):
            rows.append(Step(phase, read_cdb(b"\xfd\x05", address, BLOCK), DATA_IN, BLOCK,
                             expected=original[address:address+BLOCK], address=address))
    full("pre")
    rows.append(Step("original_patch_window", read_cdb(b"\xfd\x05", 0x1CC40, 32),
                     DATA_IN, 32, expected=original[0x1CC40:0x1CC60], address=0x1CC40))
    rows.append(Step("invoke", INVOKE, DATA_IN, 96))
    rows.append(Step("status", STATUS, DATA_IN, 96))
    memory("fixed_payload_after", 0x14BA0, PAYLOAD)
    memory("guard_after", PERMIT_ADDRESS, struct.pack("<IIII", PERMIT_VALUE, 1, 2, 32))
    memory("inactive_session_after", 0x1610C, bytes(4))
    full("post1")
    full("post2")
    after = bytearray(image)
    after[PERMIT_ADDRESS-LOAD+4:PERMIT_ADDRESS-LOAD+16] = struct.pack("<III", 1, 2, 32)
    area("helper_after", LOAD, bytes(after))
    rows.append(Step("inquiry", INQUIRY, DATA_IN, 36))
    rows.append(Step("probe", PROBE, DATA_IN, 16))
    for row in data["reset_rows"]:
        memory("reset_precondition", row["address"], row["expected"])
    rows.append(Step("reset", RESET, DATA_IN, 16))
    require(len(rows) == INITIAL_PLAN_COUNT and sum(r.name == "invoke" for r in rows) == 1 and
            sum(r.name == "reset" for r in rows) == 1, "Exact finite rehearsal plan")
    return tuple(rows)


def response_status(raw, action):
    require(type(raw) is bytes and len(raw) == 96, "Complete SFOR96 response")
    w = struct.unpack("<24I", raw)
    require(w[:8] == (0x524F4653, 1, 6 if action == 0xA5 else 7, action,
                      1, 2, 32, PERMIT_VALUE), "Exact returned/consumed surrogate trace")
    s = w[8:]
    require(s[0] == 0x31525347 and s[1] == 1 and s[3] == 0,
            "Successful complete SR1 byte exactly00")
    require(1 <= s[4] <= 65536 and 1 <= s[5] <= 65536 and s[6] in (0, 1) and
            s[8] == 0xFFFFFFFF and s[9] == 0 and s[11] == 0,
            "Exact bounded status-capture ABI")
    require(s[2] & 0xFFFFE000 == 0 and s[2] & 0xFFF in (0x21, 0x29),
            "Admitted SPI0 state")
    bit = 0x2000 if s[6] else 8
    require(s[7] & bit and not (s[13] & bit) and (s[12] >> 16) & 3 == s[6],
            "Idle chip-select route")
    return {"action": action, "status": s[3], "phase": w[5], "stock_return": w[6]}


def outputs(prefix):
    return {name: Path(str(prefix)+suffix) for name, suffix in (
        ("entry", ".entry.json"), ("journal", ".journal.jsonl"), ("receipt", ".receipt.json"),
        ("pre", ".pre.bin.partial"), ("post1", ".post1.bin.partial"), ("post2", ".post2.bin.partial"))}


def physical_gate(source_hash, owner_ready):
    require(LIVE_SESSION_UNLOCKED, "Physical execution is disabled in source")
    require(APPROVED_ACTIVE_SHA256 is not None, "No separately approved active no-NOR artifact")
    require(Path(__file__).resolve() == (HERE/EXPECTED_LIVE_NAME).resolve(),
            "Only an independently approved named host derivative")
    require(owner_ready == READINESS and sys.platform == "win32", "Fresh owner readiness and Windows")
    checked(Path(__file__).resolve(), source_hash)


@dataclass(frozen=True)
class Claim:
    path: Path
    marker: Path
    reset_marker: Path
    prefix: Path
    digest: str
    synthetic: bool
    owner: tuple


def reserve(source_hash, *, synthetic, owner_ready=None, test_directory=None):
    if synthetic:
        require(test_directory is not None and owner_ready is None, "Synthetic claims use test directories")
        location = Path(test_directory).resolve()
        require(location.is_dir() and location != HERE.resolve(), "Separate synthetic directory")
        path, marker, prefix = location/CLAIM_PATH.name, location/CALLBACK_PATH.name, location/OUTPUT_PREFIX.name
        reset_marker = location/RESET_PATH.name
    else:
        require(test_directory is None, "Physical paths cannot be overridden")
        physical_gate(source_hash, owner_ready)
        path, marker, prefix = CLAIM_PATH, CALLBACK_PATH, OUTPUT_PREFIX
        reset_marker = RESET_PATH
    require(type(synthetic) is bool and not path.exists() and not marker.exists() and not reset_marker.exists() and
            not any(p.exists() for p in outputs(prefix).values()), "Unused one-shot paths")
    raw = canonical(dict(schema="stock-surrogate-once-v1", synthetic=synthetic, source_sha256=source_hash,
                         original_sha256=ORIGINAL_SHA, locked_target_sha256=LOCKED_SHA,
                         active_target_sha256=APPROVED_ACTIVE_SHA256, manifest_sha256=MANIFEST_SHA,
                         state="consumed_before_entry", output_prefix=str(prefix),
                         owner_readiness=owner_ready))
    with path.open("xb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    claim = Claim(path, marker, reset_marker, prefix, sha(raw), synthetic, (os.getpid(), threading.get_ident()))
    _ISSUED[id(claim)] = (claim, "reserved")
    return claim


def claim_state(claim, expected=None):
    record = _ISSUED.get(id(claim))
    require(type(claim) is Claim and record is not None and record[0] is claim and
            claim.owner == (os.getpid(), threading.get_ident()), "Fresh process-owned claim")
    if expected is not None:
        require(record[1] == expected, "Claim state already consumed")
    return record[1]


class Policy:
    def __init__(self, data, image, claim):
        claim_state(claim, "reserved")
        checked(claim.path, claim.digest)
        if not claim.synthetic:
            require(image == approved_active(data), "Only approved active target in a physical plan")
        self.rows, self.claim = records(data, image), claim
        self.index, self.inflight, self.failed = 0, None, False
        self.owner = claim.owner
        self.count = len(self.rows)
        self.reset_consumed = False
        self.callback_consumed = False
        self.sr1 = []
        self.config_raw = {name: {address: bytearray() for address in CONFIG_SLOTS}
                           for name in ("config_first", "config_second")}
        self.config_prelaunch = {address: bytearray() for address in CONFIG_SLOTS}
        self.config_expected = None
        self.config_normalized = None
        self.config_snapshot = None
        self.config_decision_frozen = False
        self.config_verified = False
        self.normalization_needed = False
        self.normalization_write_attempts = 0
        self.normalization_completed_writes = 0
        self.helper_jump_attempted = False
        self.helper_jump_completed = False
        self.captures = {name: bytearray() for name in ("pre", "post1", "post2")}
        _ISSUED[id(claim)] = (claim, "bound")

    def pending(self):
        try:
            require(self.owner == (os.getpid(), threading.get_ident()) and not self.failed and
                    self.inflight is None and self.index < self.count, "No next command")
            return self.rows[self.index]
        except BaseException:
            self.failed = True
            raise

    def validate(self, cdb, direction, size, payload):
        try:
            item = self.pending()
            require(type(cdb) is bytes and type(payload) is bytes and type(direction) is int and
                    type(size) is int and (cdb, direction, size, payload) ==
                    (item.cdb, item.direction, item.size, item.payload), "Outside finite exact command plan")
            if item.name == "jump":
                require(self.config_expected is not None and self.config_verified and
                        self.config_decision_frozen, "Closed verified startup configuration before launch")
                self.helper_jump_attempted = True
            if item.name == "config_normalize":
                require(self.config_decision_frozen and not self.config_verified and
                        self.normalization_needed and not self.helper_jump_attempted and
                        self.normalization_write_attempts < 2 and
                        item.address == 0x14C00 + self.normalization_write_attempts * 512,
                        "Only two ordered prelaunch native-ROM configuration writes")
                self.normalization_write_attempts += 1
            if item.name == "invoke":
                claim_state(self.claim, "bound")
                checked(self.claim.path, self.claim.digest)
                self.callback_consumed = True
                _ISSUED[id(self.claim)] = (self.claim, "callback_consumed")
                raw = canonical(dict(schema="stock-surrogate-callback-v1", claim_sha256=self.claim.digest,
                                     synthetic=self.claim.synthetic, state="consumed_before_dispatch"))
                with self.claim.marker.open("xb") as f:
                    f.write(raw)
                    f.flush()
                    os.fsync(f.fileno())
            if item.name == "reset":
                claim_state(self.claim, "data_verified")
                self.reset_consumed = True
                _ISSUED[id(self.claim)] = (self.claim, "reset_consumed")
                with self.claim.reset_marker.open("xb") as f:
                    f.write(canonical(dict(schema="stock-surrogate-reset-v1",
                                           claim_sha256=self.claim.digest, synthetic=self.claim.synthetic,
                                           state="consumed_before_reset", cdb=RESET.hex())))
                    f.flush()
                    os.fsync(f.fileno())
            self.inflight = self.index
        except BaseException:
            self.failed = True
            raise

    def accept(self, cdb, result, transferred):
        try:
            require(self.owner == (os.getpid(), threading.get_ident()) and not self.failed and
                    self.inflight == self.index, "No valid outstanding command")
            item = self.rows[self.index]
            require(type(result) is bytes and type(transferred) is int and cdb == item.cdb and
                    transferred == item.size and len(result) == (item.size if item.direction else 0),
                    "Complete exact response")
            if item.expected is not None:
                require(result == item.expected, "Exact readback differs: " + item.name)
            if item.name in ("config_first", "config_second"):
                address = max(a for a in CONFIG_SLOTS if a <= item.address)
                capture = self.config_raw[item.name]
                require(not self.config_decision_frozen and len(capture[address]) == item.address-address,
                        "Contiguous prelaunch configuration")
                capture[address].extend(cipher(result))
                if item.name == "config_second" and all(len(v) == 1024 for v in capture.values()):
                    first = {a: bytes(v) for a, v in self.config_raw["config_first"].items()}
                    second = {a: bytes(v) for a, v in capture.items()}
                    require(first == second, "Fresh complete configuration snapshots differ")
                    normalized, predicted, needed = normalize_config(first)
                    branch = normalization_records(normalized, needed)
                    require(self.rows[self.index+1].name == "jump",
                            "Normalization inserted only at the native-ROM startup boundary")
                    self.rows = self.rows[:self.index+1] + branch + self.rows[self.index+1:]
                    self.count = len(self.rows)
                    require(self.count == (MAX_PLAN_COUNT if needed else MIN_PLAN_COUNT),
                            "Exact resolved finite command budget")
                    self.config_snapshot, self.config_normalized = first, normalized
                    self.config_expected, self.normalization_needed = predicted, needed
                    self.config_decision_frozen = True
            if item.name == "config_normalize":
                self.normalization_completed_writes += 1
            if item.name == "config_prelaunch":
                address = max(a for a in CONFIG_SLOTS if a <= item.address)
                require(self.config_decision_frozen and
                        len(self.config_prelaunch[address]) == item.address-address,
                        "Contiguous whole-pair normalization readback")
                self.config_prelaunch[address].extend(cipher(result))
            if item.name == "native_marker_after":
                observed = {a: bytes(v) for a, v in self.config_prelaunch.items()}
                require(observed == self.config_normalized and
                        predict_config(observed) == self.config_expected and
                        self.normalization_write_attempts == self.normalization_completed_writes ==
                        (2 if self.normalization_needed else 0),
                        "Exact full configuration closure before helper launch")
                self.config_verified = True
            if item.name == "config_after":
                address = max(a for a in CONFIG_SLOTS if a <= item.address)
                require(self.config_expected is not None and result ==
                        self.config_expected[address][item.address-address:item.address-address+item.size],
                        "Exact startup configuration readback")
            if item.name == "inquiry":
                identity = tuple(result[a:b].decode("ascii").strip() for a,b in ((8,16),(16,32),(32,36)))
                require(identity == ("BR23", "UBOOT1.00", "1.00"), "Exact BR23 identity")
            if item.name == "jump":
                require(result[:2] == b"\xfb\x08", "Helper jump response opcode")
                self.helper_jump_completed = True
            if item.name == "probe":
                require(result[:5] == bytes.fromhex("fc0b00cd70"), "Exact cached chip ID prefix")
            if item.name in ("invoke", "status"):
                self.sr1.append(response_status(result, 0xA5 if item.name == "invoke" else 0x51))
            if item.name in self.captures:
                require(len(self.captures[item.name]) == item.address, "Contiguous full flash read")
                self.captures[item.name].extend(result)
            self.index += 1
            self.inflight = None
        except BaseException:
            self.failed = True
            raise

    def finish_data(self):
        require(not self.failed and self.inflight is None and self.index == self.count-1 and
                self.callback_consumed and len(self.sr1) == 2, "Complete one-use surrogate sequence")
        require(all(len(v) == CAPACITY and sha(v) == ORIGINAL_SHA for v in self.captures.values()),
                "Three exact unchanged original images")
        _ISSUED[id(self.claim)] = (self.claim, "data_verified")
        return {"full_reads": 3, "original_sha256_each": ORIGINAL_SHA, "callback_limit": 1,
                "status_query_limit": 1, "command_count": self.count, "sr1": self.sr1,
                "normal_return_verified": False, "typing_verified": False, "flash_write_qualified": False,
                "configuration": self.configuration_report()}

    def configuration_report(self):
        def slots(value):
            return None if value is None else {
                hex(a): {"sha256": sha(value[a]), "hex": value[a].hex()} for a in CONFIG_SLOTS}
        return dict(decision_frozen=self.config_decision_frozen,
                    needed=self.normalization_needed, verified_before_jump=self.config_verified,
                    attempted_ram_writes=self.normalization_write_attempts,
                    completed_ram_writes=self.normalization_completed_writes,
                    helper_jump_attempted=self.helper_jump_attempted,
                    helper_jump_completed=self.helper_jump_completed,
                    snapshot=slots(self.config_snapshot), normalized=slots(self.config_normalized),
                    expected_after_startup=slots(self.config_expected))


def native_types(inert, presence, native, max_checkpoints, claim=None):
    """Factories only: constructing returned native classes is gated elsewhere."""
    class Presence(presence.EventCustodyProvider):
        def __enter__(self):
            require(LIVE_SESSION_UNLOCKED and claim is not None and claim.synthetic is False,
                    "Native presence entry is source-locked")
            claim_state(claim, "bound")
            return super().__enter__()
        # The inherited 2048 cap is for tiny probes. Three full FD05 captures
        # require 12k+ checkpoints; preserve identical checks with a finite cap.
        def _record(self, pair):
            self._owner()
            require(len(self.records) < max_checkpoints, "Fixed rehearsal checkpoint limit")
            row = dict(monotonic=time.monotonic(), stage=self.stage,
                       boot_present=pair[0], normal_present=pair[1])
            self.records.append(row)
            return row

    parent = inert.exclusive_transport_type(native)
    class Transport(parent):
        def __init__(self, *args):
            require(LIVE_SESSION_UNLOCKED and claim is not None and claim.synthetic is False,
                    "Native transport construction is source-locked")
            claim_state(claim, "bound")
            super().__init__(*args)
            self.checked_close_attempted = False
            self.checked_close_succeeded = False
            self.checked_close_error = None
        def log(self, row):
            super().log(row)
            if "ok" in row:
                require(not any(bytes.fromhex(row["sense_hex"])), "Any nonzero raw sense stops")
        def __exit__(self, *args):
            self.poisoned = True
            require(self.checked_close_error is None, "Earlier checked close failed; no retry")
            if self.handle is not None:
                handle, self.handle = self.handle, None
                self.checked_close_attempted = True
                try:
                    require(bool(self.api.CloseHandle(handle)), "Checked close failed; discarded, never retried")
                    self.checked_close_succeeded = True
                except BaseException as error:
                    self.checked_close_error = str(error)
                    raise
    return Presence, Transport


class Journal:
    def __init__(self, file):
        self.file = file
    def write(self, value):
        return self.file.write(value)
    def flush(self):
        self.file.flush()
        os.fsync(self.file.fileno())


def drive(port, policy, files, outcome):
    """Single finite loop; a transport error permanently stops this policy."""
    try:
        while policy.index < policy.count-1:
            step = policy.pending()
            value = port.command(step.cdb, step.direction, step.size, step.payload)
            if step.name in files:
                files[step.name].write(value)
        outcome["verification"] = policy.finish_data()
        outcome["state"] = "surrogate_and_original_reads_verified_reset_pending"
        outcome["reset_attempted"] = True
        step = policy.pending()
        try:
            reply = port.command(step.cdb, step.direction, step.size, step.payload)
            outcome["reset_transport"] = {"reply_hex": reply.hex(), "normal_return_proven": False}
        except (OSError, RuntimeError) as error:
            if not policy.reset_consumed:
                raise
            policy.failed = True
            outcome["reset_transport"] = {"error": str(error), "normal_return_proven": False}
        outcome["state"] = "surrogate_and_original_reads_verified_reset_attempted"
    except BaseException:
        policy.failed = True
        outcome["state"] = "stopped_no_retry_or_reset"
        raise
    finally:
        outcome.update(completed_commands=policy.index, callback_consumed=policy.callback_consumed,
                       policy_failed=policy.failed, reset_consumed=policy.reset_consumed,
                       manual_return_required=True, typing_verified=False)


def execute_physical(source_hash, owner_ready):
    physical_gate(source_hash, owner_ready)
    data = evidence()
    active = approved_active(data)
    claim = reserve(source_hash, synthetic=False, owner_ready=owner_ready)
    policy = Policy(data, active, claim)
    paths = outputs(claim.prefix)
    outcome = dict(schema="stock-surrogate-session-v1", synthetic=False, device_contacted=False,
                   source_sha256=source_hash, active_target_sha256=APPROVED_ACTIVE_SHA256,
                   original_sha256=ORIGINAL_SHA, manifest_sha256=MANIFEST_SHA,
                   state="claim_consumed", reset_attempted=False, typing_verified=False,
                   manual_return_required=False, handle_closed=False,
                   inherited_p33_write={"register": "0x94", "value": 0},
                   inherited_helper_timer_reset=True, native_watchdog_feed=True)
    port, custody = None, None
    with ExitStack() as stack:
        receipt = stack.enter_context(paths["receipt"].open("x", encoding="utf-8"))
        try:
            log = Journal(stack.enter_context(paths["journal"].open("x", encoding="utf-8")))
            files = {name: stack.enter_context(paths[name].open("xb")) for name in ("pre","post1","post2")}
            base, inert, presence, native = (module(k) for k in ("base","inert","presence","transport"))
            Presence, Transport = native_types(inert, presence, native, 2*MAX_PLAN_COUNT+32, claim)
            custody = Presence(log, base.NORMAL_HID, base.BOOT_USB, native.DISK_INSTANCE)
            custody.__enter__()
            custody.arm_entry()
            outcome.update(device_contacted=True, state="entry_attempted", manual_return_required=True)
            outcome["entry"] = base.enter_once(paths["entry"])
            outcome["boot_transition"] = custody.wait_boot(timeout_s=30)
            port = Transport(policy, log, custody, RESET)
            port.__enter__()
            drive(port, policy, files, outcome)
            for f in files.values():
                f.flush()
                os.fsync(f.fileno())
        except BaseException as error:
            policy.failed = True
            outcome.update(state="stopped_no_retry_or_reset", stopped_error=str(error))
            raise
        finally:
            close_error = None
            if port is not None:
                try:
                    port.__exit__()
                    outcome["handle_closed"] = port.checked_close_succeeded
                except BaseException as error:
                    close_error = error
                    outcome.update(state="stopped_close_failure", close_error=str(error))
            if custody is not None:
                if policy.reset_consumed and outcome["handle_closed"]:
                    try:
                        outcome["normal_return"] = custody.wait_normal(timeout_s=30)
                        outcome["normal_return_verified"] = True
                    except BaseException as error:
                        outcome["normal_return_verified"] = False
                        outcome["normal_return_error"] = str(error)
                outcome["presence"] = custody.snapshot()
                custody.__exit__()
            outcome.update(completed_commands=policy.index, callback_consumed=policy.callback_consumed,
                           policy_failed=policy.failed, reset_consumed=policy.reset_consumed, typing_verified=False,
                           checked_close_attempted=getattr(port,"checked_close_attempted",False),
                           checked_close_error=getattr(port,"checked_close_error",None),
                           configuration=policy.configuration_report(),
                           observed_helper_startup_attempted=policy.helper_jump_attempted,
                           observed_helper_jump_reply=policy.helper_jump_completed)
            json.dump(outcome, receipt, indent=2)
            receipt.flush()
            os.fsync(receipt.fileno())
            if close_error is not None:
                raise Refused("Handle close failed; no retry. Wait for process termination.") from close_error
    return outcome


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--script-sha256")
    p.add_argument("--owner-ready")
    args = p.parse_args(argv)
    if args.execute:
        result = execute_physical(args.script_sha256, args.owner_ready)
        print(json.dumps(result, indent=2))
        return 0
    data = evidence()
    # Count only using the independently reviewed target; no wire files emitted.
    active = approved_active(data)
    plan = records(data, active)
    print(json.dumps(dict(source_sha256=sha(Path(__file__).read_bytes()),
        source_locked=not LIVE_SESSION_UNLOCKED, physical_execution=False,
        active_target_admitted=APPROVED_ACTIVE_SHA256 is not None,
        active_target_sha256=APPROVED_ACTIVE_SHA256, active_manifest_sha256=ACTIVE_MANIFEST_SHA,
        active_review_sha256=ACTIVE_REVIEW_SHA, readiness=READINESS,
        locked_target_sha256=LOCKED_SHA, manifest_sha256=MANIFEST_SHA,
        provisional_commands=len(plan), resolved_command_range=[MIN_PLAN_COUNT,MAX_PLAN_COUNT],
        optional_config_ram_writes=2, normalization_addresses=["0x14c00","0x14e00"],
        callback_limit=1, status_query_limit=1, full_flash_reads=3, host_reset_limit=1,
        command_payloads_emitted=False, owner_typing_observation_required=True,
        claim_exists=CLAIM_PATH.exists(), callback_exists=CALLBACK_PATH.exists(),
        inherited_p33_write={"register":"0x94","value":0}, inherited_helper_timer_reset=True,
        risks="Stock controller wait can stall; host timeout does not bound device execution"),
        indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as error:
        print("STOPPED: "+str(error), file=sys.stderr)
        raise SystemExit(1)
