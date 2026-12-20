"""Offline actual-C tests for the FD05 selector and its unchanged status probe.

Compile the production C sources to host LLVM IR with only PROBE_HOST_TEST.
MMIO and the stock read primitive are checked callbacks; no device, driver,
transport, network, encrypted helper, or PI32 build is used by this script.
The host JIT does not establish PI32 hook/ABI correctness or hardware behavior.
"""

from pathlib import Path
import ctypes as C
import hashlib
import json
import runpy
import subprocess
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
BUILD = HERE / "build"
DEPS = ROOT / "research/persistent-extraction-20261020/ble-reader-prototype/host-test-deps"
TOOLS = ROOT / "research/persistent-extraction-20261020/pi32-tooling/official-toolchain/C$/JL/pi32/bin"
REFERENCE = ROOT / "research/safe-flash-20261020/direct32-writer-sr2-offline/status_probe.c"
sys.path.insert(0, str(DEPS))
from llvmlite import binding as llvm


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


sources = {name: HERE / name for name in ("selector.c", "status_probe.c")}
before_hashes = {name: sha(path) for name, path in sources.items()}
assert sources["status_probe.c"].read_bytes() == REFERENCE.read_bytes(), "status probe differs from audited combined reference"
BUILD.mkdir(exist_ok=True)
ir = BUILD / "host_selector.ll"
unit = '\n'.join('#include "' + path.as_posix() + '"' for path in sources.values()) + '\n'
compiler_args = [str(TOOLS / "clang.exe"), "-target", "x86_64-pc-windows-msvc",
                 "-DPROBE_HOST_TEST", "-S", "-emit-llvm", "-O1",
                 "-ffreestanding", "-fno-builtin", "-x", "c", "-", "-o", str(ir)]
subprocess.run(compiler_args, input=unit, text=True, check=True)
llvm.initialize_native_target()
llvm.initialize_native_asmprinter()
module = llvm.parse_assembly(ir.read_text())
module.verify()

CON, BUF = 0x1E1C00, 0x1E1C08
callbacks, regs, reads, writes, errors, sent, calls = [], {}, [], [], [], [], []
active, polls, ready, sr = None, 0, [1, 1], 0
expected_call, read_return = None, 256
case_count = 0
counts = {}


def read(address):
    global polls
    reads.append(address)
    if address not in regs:
        errors.append(("unexpected_mmio_read", hex(address)))
        return 0
    value = regs[address]
    if address == CON and active is not None:
        polls += 1
        if active >= len(ready):
            errors.append(("unexpected_transfer_index", active))
            return value
        if ready[active] is not None and polls >= ready[active]:
            value |= 0x8000
    return sr if address == BUF else value


def write(address, value):
    global active, polls
    writes.append((address, value))
    if address not in (CON, BUF, 0x1E5000, 0x1E50C0):
        errors.append(("unexpected_mmio_write", hex(address), value))
        return
    if address == BUF:
        sent.append(value)
        active, polls = len(sent) - 1, 0
        if sent not in ([5], [5, 255], [0x35], [0x35, 255]):
            errors.append(("unexpected_spi_bytes", sent[:]))
    elif address == CON:
        if value & 0x4000:
            active = None
        regs[address] = value & ~0xC000
    else:
        regs[address] = value


def flash_bytes(address):
    return bytes(((address >> 8) ^ (address + index * 37) ^ 0x5A) & 255 for index in range(256))


def stock_read(device, pointer, length, address):
    observed = (device, pointer, length, address)
    calls.append(observed)
    if observed != expected_call:
        errors.append(("unexpected_stock_read_arguments", observed, expected_call))
        return 0
    if C.string_at(pointer, 256) != b"\xff" * 256:
        errors.append(("scratch_not_ff_filled_before_stock_read",))
    if reads or writes:
        errors.append(("selector_mmio_before_stock_read",))
    C.memmove(pointer, flash_bytes(address), 256)
    return read_return


for name, restype, args, fn in (
    ("probe_rd", C.c_uint, [C.c_uint], read),
    ("probe_rd8", C.c_ubyte, [C.c_uint], read),
    ("probe_wr", None, [C.c_uint, C.c_uint], write),
    ("stock_flash_read", C.c_uint, [C.c_uint, C.c_void_p, C.c_uint, C.c_uint], stock_read),
):
    callback = C.CFUNCTYPE(restype, *args)(fn)
    callbacks.append(callback)
    llvm.add_symbol(name, C.cast(callback, C.c_void_p).value)

target = llvm.Target.from_default_triple().create_target_machine()
module.data_layout = str(target.target_data)
engine = llvm.create_mcjit_compiler(module, target)
engine.finalize_object()
selector = C.CFUNCTYPE(None, C.c_void_p, C.c_void_p, C.c_uint, C.c_uint)(
    engine.get_function_address("fd05_selector"))


def reset(route=0, con=0x1029, value=0, readiness=(1, 1)):
    global active, polls, ready, sr, expected_call, read_return
    regs.clear()
    regs.update({CON: con, BUF: 0, 0x1E5118: route << 16, 0x16108: 0,
                 0x14720: CON, 0x16144: 0, 0x16110: 2,
                 0x1E511C: 0xAABBCCDD, 0x1613C: 0x66778899,
                 0x1E5000: 0xAAAAEAAA, 0x1E50C0: 0xAAAAAAAF,
                 0x1E5008: 0, 0x1E50C8: 0})
    active, polls, ready, sr = None, 0, list(readiness), value
    expected_call, read_return = None, 256
    reads.clear()
    writes.clear()
    errors.clear()
    sent.clear()
    calls.clear()


def header(address=0, length=64, wire_length=None):
    if wire_length is None:
        wire_length = length
    return (wire_length.to_bytes(4, "little") + bytes.fromhex("800010fd05")
            + address.to_bytes(4, "big") + (length & 0xFFFF).to_bytes(2, "big")
            + b"\xff" * 8)


def issue(address=0, length=64, raw=None, expect_read=False):
    global expected_call, case_count
    raw = header(address, length) if raw is None else bytes(raw)
    assert len(raw) == 23
    # The hook supplies a 256-byte, aligned scratch area. Guard all 256 bytes,
    # not just the 64-byte status payload, and protect the immutable input.
    guarded_header = b"\xD3" * 16 + raw + b"\x6C" * 16
    incoming = (C.c_ubyte * len(guarded_header)).from_buffer_copy(guarded_header)
    out = (C.c_uint * 72)(*[0xA5A5A5A5] * 72)
    pointer = C.addressof(out) + 16
    if expect_read:
        expected_call = (0, pointer, 256, address)
    selector(C.byref(incoming, 16), pointer, address, length)
    case_count += 1
    assert list(out)[:4] == [0xA5A5A5A5] * 4 and list(out)[-4:] == [0xA5A5A5A5] * 4, "256-byte output canary overwritten"
    assert bytes(incoming) == guarded_header, "input header or canary changed"
    assert not errors, errors
    assert all(opcode in (0x05, 0x35, 0xFF) for opcode in sent), "write-related SPI byte emitted"
    return C.string_at(pointer, 256), list(out)[4:68]


def reject(address=0, length=64, raw=None):
    result, _ = issue(address, length, raw)
    assert result == b"\xff" * 256, "rejection did not fill the full scratch area with FF"
    assert not reads and not writes and not calls and not sent, "rejected request had side effects"


checks = []
parser_paths = [ROOT / "research/safe-flash-20261020" / folder / "windows_br23_status_read_guarded.py"
                for folder in ("nor-status-readonly-probe", "nor-status2-readonly-probe")]
# These existing modules define pure policy/parse functions. Do not construct
# StatusPolicy, load a session, or invoke any transport. run_path writes no pyc.
parsers = [runpy.run_path(str(path)) for path in parser_paths]
parser_checks = 0
for parser in parsers:
    try:
        parser["parse_status"](b"\xff" * 64)
    except parser["Refused"]:
        parser_checks += 1
    else:
        raise AssertionError("all-FF refusal accepted by existing GSR parser")
checks.append("Both existing pure 64-byte GSR1/GSR2 parsers reject all-FF64; this checks payload compatibility, not new-host transport integration")

start = case_count
for address, opcode in ((0, 0x05), (1, 0x35)):
    for route in (0, 1):
        for mode in (0x21, 0x29, 0x1021, 0x1029):
            for value in range(256):
                reset(route, mode, value)
                original = dict(regs)
                result, words = issue(address)
                cs = 0x1E5000 if route else 0x1E50C0
                assert words[:16] == [0x31525347 + (address << 24), 1, mode, value,
                    1, 1, route, original[cs], 0xFFFFFFFF, 0, 2, 0,
                    route << 16, 0, 0xAABBCCDD, 0x66778899], words[:16]
                assert result[64:] == b"\xff" * 192
                assert sent == [opcode, 255] and not calls and len(writes) == 9
                assert regs[CON] == mode and regs[cs] == original[cs]
                assert all(regs[key] == original[key] for key in original if key != BUF)
                decoded = parsers[address]["parse_status"](result[:64])
                assert decoded["sr" + str(address + 1)] == value
                parser_checks += 1
counts["status_matrix"] = case_count - start
checks.append("4096 status cases: both selectors, routes, four modes and every status byte; exact payload and SPI05/35+FF; controller/CS restored; remaining 192 bytes FF")

start = case_count
for address, length in ((0, 64), (1, 64), (0x2F123, 256)):
    good = header(address, length)
    for offset in range(23):
        for value in range(256):
            if value == good[offset]:
                continue
            bad = bytearray(good)
            bad[offset] = value
            reset()
            reject(address, length, bad)
counts["header_mutations"] = case_count - start
checks.append("17595 single-byte header mutations across SR1/SR2/read forms reject with zero MMIO and stock calls: wire length, direction, LUN, CDB length, FD05, address/length and all eight filler bytes")

start = case_count
for address, length in ((0, 64), (1, 64), (0x7FF00, 256)):
    good = header(address, length)
    for bit in range(32):
        reset()
        reject(address ^ (1 << bit), length, good)
        reset()
        reject(address, length ^ (1 << bit), good)
counts["argument_header_mismatches"] = case_count - start
checks.append("192 single-bit runtime address/length mismatches against intact headers reject before MMIO/read")

start = case_count
for address, chunk_length, declared_address, request_length in (
    (0, 64, 0, 320), (1, 64, 1, 320), (256, 64, 0, 320),
    (0, 256, 0, 512), (256, 256, 0, 512), (1, 256, 1, 320),
    (0, 64, 0, 256), (1, 64, 1, 256), (0, 64, 0, 0x10040),
):
    reset()
    reject(address, chunk_length, header(declared_address, request_length))
counts["whole_request_chunk_mismatches"] = case_count - start
checks.append("Nine explicit whole-request/current-chunk mismatches reject, including a longer request's final64-byte chunk and larger request's 256-byte prefix")

start = case_count
for address in (0, 1, 2, 0x35, 0xFF, 0x100, 0x7FEFF, 0x7FF00,
                0x7FF01, 0x7FFFF, 0x80000, 0xFFFF0000, 0xFFFFFF00, 0xFFFFFFFF):
    for length in (0, 1, 4, 32, 63, 64, 65, 128, 255, 256, 257,
                   512, 0xFFFF, 0x10000, 0x10040, 0x10100, 0xFFFFFFFF):
        if (length == 64 and address <= 1) or (length == 256 and address <= 0x7FF00):
            continue
        reset()
        reject(address, length)
counts["rejected_request_boundaries"] = case_count - start
checks.append("Partial and oversized reads, status aliases, 32-bit wraparound and last-page overruns reject with all-FF output and no MMIO/read")

start = case_count
read_addresses = sorted(set([0, 1, 2, 63, 64, 255, 256, 0x1CC40, 0x2F123,
                            0x7FEFF, 0x7FF00] + list(range(0, 0x80000, 0x1000))))
for address in read_addresses:
    for stock_result in (0, 1, 255, 256, 0xFFFFFFFF):
        reset()
        # Stock FD05 reads do not depend on status-probe hardware gates.
        regs[CON] = 0xFFFFFFFF
        read_return = stock_result
        result, _ = issue(address, 256, expect_read=True)
        assert result == flash_bytes(address) and len(calls) == 1
        assert not reads and not writes and not sent
counts["normal_reads"] = case_count - start
checks.append("256-byte reads at zero, one, unaligned addresses, every sector and final legal start dispatch exactly once to stock read(device=0, supplied output, length=256, address); stock return is not interpreted as status")

start = case_count
for address in (0, 1):
    for route in (0, 1):
        cs, bit = (0x1E5000, 0x2000) if route else (0x1E50C0, 8)
        gates = [(0x16108, 1), (0x16108, 0xFFFFFFFF), (0x14720, CON + 256),
                 (0x16144, 1), (0x16144, 255), (0x1E5118, 2 << 16),
                 (0x1E5118, 3 << 16), (cs, regs.get(cs, 0) & ~bit), (cs + 8, bit)]
        gates += [(CON, 0x1029 ^ (1 << position)) for position in range(32) if position not in (3, 12)]
        for mmio_address, value in gates:
            reset(route)
            regs[mmio_address] = value
            result, words = issue(address)
            assert words[0] == 0x31525347 + (address << 24) and words[1] == 2
            assert result[64:] == b"\xff" * 192 and not writes and not calls and not sent
counts["status_gate_refusals"] = case_count - start
checks.append("Both selectors/routes refuse invalid owner/table/continuous-read/route/CS/direction/controller values before any SPI write")

start = case_count
for address, opcode in ((0, 5), (1, 0x35)):
    for route in (0, 1):
        cs, bit = (0x1E5000, 0x2000) if route else (0x1E50C0, 8)
        for sequence, code in (((None, 1), 3), ((1, None), 4),
                               ((65537, 1), 3), ((1, 65537), 4)):
            reset(route, value=0xA6, readiness=sequence)
            result, words = issue(address)
            assert words[1] == code and words[3] == 0 and polls == 65537
            assert regs[CON] & 1 == 0 and regs[cs] & bit and not calls
            assert sent == ([opcode] if code == 3 else [opcode, 255])
            assert result[64:] == b"\xff" * 192
        for sequence in ((65536, 1), (1, 65536), (65536, 65536)):
            reset(route, value=0xA6, readiness=sequence)
            result, words = issue(address)
            assert words[1] == 1 and words[3] == 0xA6 and words[4:6] == list(sequence)
            assert regs[CON] == 0x1029 and regs[cs] & bit and not calls
            assert sent == [opcode, 255] and result[64:] == b"\xff" * 192
counts["status_poll_boundaries"] = case_count - start
checks.append("Both selectors/routes succeed at poll65536; never-ready/poll65537 failures stop after65536 wait polls, deassert CS and disable SPI without stock read")

after_hashes = {name: sha(path) for name, path in sources.items()}
assert before_hashes == after_hashes, "production C source changed during test"
report = {
    "hardware_access": False,
    "test_count": case_count,
    "pure_parser_checks": parser_checks,
    "case_counts": counts,
    "checks": checks,
    "source_sha256": after_hashes,
    "probe_reference_sha256": sha(REFERENCE),
    "parser_source_sha256": {str(path.relative_to(ROOT)): sha(path) for path in parser_paths},
    "host_ir_sha256": sha(ir),
    "host_compiler": str(TOOLS / "clang.exe"),
    "host_target": "x86_64-pc-windows-msvc",
    "production_sources_modified": False,
    "limitations": [
        "Host JIT executes production C control flow, not PI32 machine code; PI32 hook, calling convention, register preservation, fixed scratch address and absolute stock target need static/binary audit.",
        "Stock flash read is a checked-argument synthetic-data callback; its implementation, flash contents, DMA, USB return and hardware operation are not tested.",
        "Fake MMIO verifies requested accesses and bounded polling, not physical timing, controller completion or NOR acceptance.",
        "Caller must provide a readable 23-byte header and writable aligned 256-byte scratch buffer; invalid pointer handling is outside this contract.",
    ],
}
(BUILD / "same-c-selector-tests.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
