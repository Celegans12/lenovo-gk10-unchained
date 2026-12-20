"""Build an offline plaintext diagnostic app only. No device or raw image output.

Uses a saved post-write image solely as input, the pinned manufacturer
assembler/disassembler, and files in this new diagnostic directory.
"""
from pathlib import Path
import binascii
import hashlib
import json
import re
import struct
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TOOLS = ROOT / "research/persistent-extraction-20261020/pi32-tooling/official-toolchain/C$/JL/pi32/bin"
SOURCE = ROOT / "research/safe-flash-20261020/direct32-writer-active-host-offline/live-direct32-real-write-20261020-d32w1.post1.bin.partial"
RAW_SHA = "17e716509e73614981dadc781a1fceeaf1e190359a25defe0212eb68adfdbced"
APP_SHA = "26a58178904957df5b91d91fbe5e6a956520145b53c3b925c5d564e71325c273"
EXPECTED_BODY = bytes.fromhex("44e0800105f8ba00b4e0901704ecb6106990991d548e")
START, END, COPY, RETURN = 0x2071C, 0x20732, 0x2088E, 0x20898
PINNED_TOOLS = {
    "clang.exe": "d4bc97cf421c1ccc373dd8924ce88720ff7457b3f1478d15df4aeda6ae923bce",
    "llvm-objdump.exe": "9decdd87822ab10a034eff692bc2564e5cd75810818fccfcda1f9201dbe08892",
}
sha = lambda b: hashlib.sha256(b).hexdigest()
crc = lambda b: binascii.crc_hqx(b, 0)


def save(name, data):
    path = HERE / name
    data = data.encode("utf-8") if isinstance(data, str) else data
    if path.exists():
        assert path.read_bytes() == data, "Refusing to replace a different prior output: " + name
    else:
        path.write_bytes(data)
    return path


def elf_sections(blob):
    assert blob[:7] == b"\x7fELF\x01\x01\x01"
    off = struct.unpack_from("<I", blob, 32)[0]
    size, count, index = struct.unpack_from("<HHH", blob, 46)
    rows = [struct.unpack_from("<10I", blob, off + i * size) for i in range(count)]
    names = blob[rows[index][4]:rows[index][4] + rows[index][5]]
    for row in rows:
        name = names[row[0]:].split(b"\0", 1)[0].decode()
        yield name, row, blob[row[4]:row[4] + row[5]]


def analysis_elf(app):
    text_off = 0x100
    names = b"\0.text\0.shstrtab\0"
    names_off = text_off + len(app)
    section_off = (names_off + len(names) + 3) & ~3
    ident = b"\x7fELF" + bytes((1, 1, 1, 0)) + bytes(8)
    header = ident + struct.pack("<HHIIIIIHHHHHH", 2, 241, 1, 0, 0,
                                section_off, 0, 52, 0, 0, 40, 3, 2)
    sections = bytes(40)
    sections += struct.pack("<10I", 1, 1, 6, 0, text_off, len(app), 0, 0, 2, 0)
    sections += struct.pack("<10I", 7, 3, 0, 0, names_off, len(names), 0, 0, 1, 0)
    return (header.ljust(text_off, b"\0") + app + names).ljust(section_off, b"\0") + sections


def decoded_rows(listing):
    result = []
    for line in listing.splitlines():
        m = re.match(r"\s*([0-9a-f]+):\s+((?:[0-9a-f]{2} )*[0-9a-f]{2})\s+(.+)", line)
        if m:
            result.append((int(m[1], 16), bytes.fromhex(m[2]), m[3].strip()))
    return result


def main():
    for name, wanted in PINNED_TOOLS.items():
        assert sha((TOOLS / name).read_bytes()) == wanted, "Tool drift: " + name
    raw = SOURCE.read_bytes()
    assert len(raw) == 524288 and sha(raw) == RAW_SHA
    area = bytearray(raw[0x3000:0x3000 + 184544])
    for block in range(0, len(area), 32):
        state = 0x8947 ^ (block >> 2)
        for i in range(block, min(block + 32, len(area))):
            area[i] ^= state & 255
            state = ((state << 1) ^ (0x1021 if state & 0x8000 else 0)) & 65535
    app = bytes(area[0x120:0x120 + 183340])
    assert sha(app) == APP_SHA and crc(app) == 0x68C1
    assert app[0x20662:0x20668] == bytes.fromhex("c6ff60750000"), "r6 prologue drift"
    assert app[START:0x20734].hex() == "442407fcbb0605f8b900b4e0901701fcb50870180993548d"

    commands = []
    def run(args):
        args = list(map(str, args))
        result = subprocess.run(args, cwd=HERE, capture_output=True, text=True)
        commands.append({"args": args, "returncode": result.returncode,
                         "stdout": result.stdout, "stderr": result.stderr})
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    obj = HERE / "ae10.analysis.o"
    run([TOOLS / "clang.exe", "-target", "pi32v2", "-mcpu=r3", "-integrated-as",
         "-c", HERE / "ae10.S", "-o", obj])
    sections = list(elf_sections(obj.read_bytes()))
    assert all(not row[5] for _, row, _ in sections if row[1] in (4, 9)), "Unexpected relocations"
    text = next(data for name, _, data in sections if name == ".text")
    assert text[:22] == EXPECTED_BODY and text[22:] == bytes(len(text) - 22)
    object_listing = run([TOOLS / "llvm-objdump.exe", "-d", "--start-address=0",
                          "--stop-address=24", obj])

    candidate = bytearray(app)
    candidate[START:END] = EXPECTED_BODY
    candidate = bytes(candidate)
    assert candidate[:START] == app[:START] and candidate[END:] == app[END:]
    assert candidate[0x20808:0x2089C] == app[0x20808:0x2089C], "BatteryLevel/copy changed"
    assert candidate[0x20734:0x20808] == app[0x20734:0x20808], "Adjacent cases changed"
    save("installed-patched-baseline.app.bin", app)
    candidate_path = save("GK10-Lite-98-ae10-wide-diagnostic-app-only.bin", candidate)
    elf = save("candidate.analysis.elf", analysis_elf(candidate))
    listing = run([TOOLS / "llvm-objdump.exe", "-d", "--start-address=0x2064c",
                   "--stop-address=0x2089c", elf])
    rows = decoded_rows(listing)
    body_rows = [row for row in rows if START <= row[0] < END]
    assert [(off, code.hex()) for off, code, _ in body_rows] == [
        (0x2071C, "44e08001"), (0x20720, "05f8ba00"), (0x20724, "b4e09017"),
        (0x20728, "04ecb610"), (0x2072C, "6990"),
        (0x2072E, "991d"), (0x20730, "548e")]
    assert [insn for _, _, insn in body_rows] == [
        "r4 = 384", "if (r5 == 0) goto 372", "r1 = r9 + r7",
        "if (r1 > r4) goto 364", "r1 = r6 + 16", "r1 = r1 + r7", "goto 348"]
    branch_targets = []
    for off, code, insn in body_rows:
        m = re.search(r"\bgoto (-?\d+)", insn)
        if m:
            target = off + len(code) + int(m[1])
            assert target in (COPY, RETURN)
            branch_targets.append({"source": hex(off), "target": hex(target)})

    # Primary ABI: both arguments are uint16_t, so their full 32-bit sum is
    # at most 131070. No wrapped positive size/offset can pass sum <= 384.
    # Enumerate each possible uint16_t offset plus all accepted sizes and
    # neighboring/relevant rejected sizes; the arithmetic proof covers all.
    semantic_checks = 0
    for offset in range(65536):
        sizes = set((0, 1, 383, 384, 385, 65535))
        sizes.update(range(max(0, 384 - offset) + 1))
        for size in sizes:
            total = offset + size
            assert total <= 131070
            if total <= 384:
                assert 0 <= offset <= 384 and 0 <= size <= 384 - offset
                assert 0x7570 <= 0x7570 + offset <= 0x76F0
                assert 0x7570 + offset + size <= 0x76F0
            semantic_checks += 1

    # Bounded inbound audit. Includes verified static direct branches and
    # the actual read callback's TBH table; cannot prove all computed targets.
    original_listing = (ROOT / "research/battery-debug-20261020/GK10-Lite-98-app.disasm.txt").read_text()
    inbound = []
    for off, code, insn in decoded_rows(original_listing):
        if app[off:off + len(code)] != code:
            continue
        m = re.search(r"\b(?:goto|call) (-?\d+)", insn)
        if m:
            target = off + len(code) + int(m[1])
            if START <= target < 0x20734:
                inbound.append({"source": hex(off), "target": hex(target), "instruction": insn})
    tbh_targets = [0x20670 + 2 * struct.unpack_from("<H", app, 0x20670 + 2 * i)[0]
                   for i in range(32)]
    assert all(not END <= int(row["target"], 16) < 0x20734 for row in inbound)
    assert all(not END <= target < 0x20734 for target in tbh_targets)
    absolute_pointer_occurrences = {}
    for target in (END, END + 1):
        pattern = struct.pack("<I", target + 0x01E00120)
        found = [i for i in range(len(app) - 3) if app[i:i + 4] == pattern]
        absolute_pointer_occurrences[hex(target)] = list(map(hex, found))
        assert not found

    diffs = [{"app_offset": hex(i), "installed": f"{a:02x}", "candidate": f"{b:02x}"}
             for i, (a, b) in enumerate(zip(app, candidate)) if a != b]
    manifest = {
        "status": "OFFLINE APP-ONLY DIAGNOSTIC; not a flash package or battery fix",
        "source_raw_path": str(SOURCE), "source_raw_sha256": RAW_SHA,
        "installed_app_sha256": APP_SHA, "candidate_app_path": str(candidate_path),
        "candidate_app_sha256": sha(candidate), "app_length": len(candidate),
        "installed_app_crc16": hex(crc(app)), "candidate_app_crc16": hex(crc(candidate)),
        "crc_compensation_applied": False, "raw_flash_image_created": False,
        "device_accessed": False, "writer_created_or_modified": False,
        "assembler_source_sha256": sha((HERE / "ae10.S").read_bytes()),
        "builder_source_sha256": sha(Path(__file__).read_bytes()), "tool_sha256": PINNED_TOOLS,
        "replacement_start_app": hex(START), "replacement_end_exclusive_app": hex(END),
        "replacement_hex": EXPECTED_BODY.hex(), "replacement_length": 22,
        "read_value_handle": "0x5f", "read_address": "0x7570", "read_length": 384,
        "battery_level_callback_unchanged": True, "adjacent_cases_unchanged": True,
        "r6_prologue": {"app_offset": "0x20662", "bytes": "c6ff60750000", "value": "0x7560", "ae10_source": "r6+16+offset"},
        "branch_targets": branch_targets, "byte_diff": diffs,
        "abi_primary_source": {
            "commit": "fdc018de81629e21e594d677cf05f87d288be0f0",
            "file": "include_lib/btstack/le/att.h", "line": 123,
            "typedef": "uint16_t (*att_read_callback_t)(uint16_t con_handle, uint16_t attribute_handle, uint16_t offset, uint8_t *buffer, uint16_t buffer_size)",
            "argument_sum_maximum": 131070,
            "note": "Primary SDK contract; independent exact-binary caller review remains separate."},
        "bounds_model_checks": semantic_checks,
        "padding_review": {
            "app_start": hex(END), "length": 2, "current_bytes": app[END:0x20734].hex(),
            "unchanged_in_candidate": True,
            "unconditional_branch_before": "0x20730 -> 0x2088e",
            "original_verified_direct_inbound_to_case": inbound,
            "callback_tbh_targets": list(map(hex, tbh_targets)),
            "absolute_app_pointer_occurrences": absolute_pointer_occurrences,
            "claim": "No fallthrough or identified direct/table/literal inbound to these two bytes. This is a bounded static audit, not a proof excluding arbitrary computed jumps."},
        "limitations": [
            "Live-memory copy is not proven atomic against interrupts.",
            "384 bytes normally use ATT long-read fragments; collection is not atomic across callbacks.",
            "Retains existing callback convention: null query returns full length; rejected nonnull range returns declared length without copying. Actual stack behavior needs independent review.",
            "Offset384,size0 reaches zero-byte memcpy at one-past-end; accesses no source bytes.",
            "Exports target and counters but not the raw ADC queue or trim; does not repair gauge behavior.",
            "App CRC differs; no container headers or physical flash were modified.",
            "Not compatible with historical single32 program-only writer."],
    }
    save("assembler-disassembly.txt", object_listing)
    save("candidate-read-callback.disassembly.txt", listing)
    save("build-commands.json", json.dumps(commands, indent=2) + "\n")
    save("manifest.json", json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"candidate_sha256": sha(candidate), "body_length": 22,
                      "changed_bytes": len(diffs), "candidate_app_crc16": hex(crc(candidate)),
                      "bounds_checks": semantic_checks, "manifest": str(HERE / "manifest.json")}, indent=2))


if __name__ == "__main__":
    main()
