"""Offline tests for windows_br23_patch_writer.py with a simulated BR23 loader + NOR flash.

No Windows API, no device: identity_snapshot and windows_backend_type are replaced by tripwires for the whole
run, so any accidental live path fails the test instead of touching hardware. The one test that exercises
WindowsBackend.open() replaces its kernel32 table with a recording fake before calling it.
Run: python -B test_writer.py   (from this directory)
"""
import binascii
import ctypes
import hashlib
import io
import json
from pathlib import Path
import struct
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import windows_br23_patch_writer as W   # noqa: E402

OCT_JOURNAL = W.R / ("battery-discharge-20261024/diagnostic-ae10-wide-offline/install-host-offline/"
                     "live-install512-20261024-01/install512.journal.jsonl")
OCT_POST = OCT_JOURNAL.parent / "post1.bin.partial"
STATUS_TEMPLATE = bytes.fromhex("4753523101000000291000000000000003000000030000000000000018000000"
                                "ffffffff0000000002000000000000000f000000e4ff00000000000800030100")  # October SR1 record
REAL = {}
SALVAGE_OK = "SALVAGE " + W.sha(Path(W.__file__).read_bytes())[:16]


def tripwire(*args, **kwargs):
    raise AssertionError("Live Windows path reached in an offline test")


def setUpModule():
    REAL["backend_type"], REAL["identity"] = W.windows_backend_type, W.identity_snapshot
    W.identity_snapshot = tripwire
    W.windows_backend_type = tripwire


def config_slot(parser_value):
    """Plain RAM slot whose startup transform (continuous cipher) yields byte 34 = parser_value."""
    x = bytearray((i * 7 + 3) & 255 for i in range(1024))
    x[34] = parser_value
    raw = W.cipher(bytes(x), continuous=True)
    assert raw[:16] != W.CONFIG_SENTINEL and not 1 <= raw[34] <= 16
    return raw


class Sim:
    """BR23 USB loader + helper + 512 KiB NOR model. RAM is plaintext; the ROM loader decrypts FB06 input and
    encrypts FD07 output before FB08; after FB08 the helper returns plain RAM. Erase sets FF, program ANDs bits,
    status shows WIP for a few SR1 polls. Faults are injected relative to the last mutation (op, address)."""

    def __init__(self, flash, rom, *, needs_normalization=True, erase_busy=3, program_busy=2, erase_fault=None,
                 program_fault_page=None, always_busy_after_erase=False, sense_on=None, status_fault=None,
                 transport_fault=None, config_flip=False, hooks=()):
        self.flash = bytearray(flash)
        self.rom = rom
        self.ram = bytearray(0x8000)          # 0x10000..0x18000
        self.put(0x14C00, config_slot(5 if needs_normalization else 0x80))
        self.put(0x15C00, bytes((i * 13) & 255 for i in range(1024)))
        self.jumped, self.busy, self.log = False, 0, []
        self.erase_busy, self.program_busy = erase_busy, program_busy
        self.erase_fault, self.program_fault_page = erase_fault, program_fault_page
        self.always_busy = False
        self.always_busy_after_erase = always_busy_after_erase
        self.sense_on = sense_on
        self.status_fault = status_fault          # (op, address, register, word, value): once, first status after it
        self.transport_fault = transport_fault    # (op, address, mode): the next command after that mutation fails
        self.config_flip, self.config_reads = config_flip, 0
        self.hooks = list(hooks)
        self.last_mutation = None
        self.parser_branch_taken = False

    def put(self, address, raw):
        self.ram[address - 0x10000:address - 0x10000 + len(raw)] = raw

    def get(self, address, n):
        return bytes(self.ram[address - 0x10000:address - 0x10000 + n])

    def done(self, data=b"", size=None):
        return W.Completion(True, 0, 56, 0, size if size is not None else len(data), b"", data)

    def exchange(self, cdb, direction, size, payload):
        self.log.append(cdb)
        for hook in self.hooks:
            hook(self, cdb)
        if self.transport_fault and self.last_mutation == self.transport_fault[:2] and cdb[:2] not in (b"\xfb\x01", b"\xfb\x04"):
            mode = self.transport_fault[2]
            self.transport_fault = None
            if mode == "oserror":
                raise OSError(121, "The semaphore timeout period has expired")
            return W.Completion(False, 31, 56, 0, 0, b"", b"")
        if self.sense_on is not None and cdb == self.sense_on:
            return W.Completion(True, 0, 88, 2, 0, bytes([0x70, 0, 5, 0, 0, 0, 0, 10, 0, 0, 0, 0, 0x24, 0]), bytes(size))
        if cdb == W.INQUIRY:
            d = bytearray(36)
            d[8:16], d[16:32], d[32:36] = b"BR23    ", b"UBOOT1.00       ", b"1.00"
            return self.done(bytes(d))
        op = cdb[:2]
        if op == b"\xfb\x06":
            assert not self.jumped
            address = struct.unpack(">I", cdb[2:6])[0]
            self.put(address, W.cipher(payload))
            return self.done(b"", size)
        if op == b"\xfd\x07":
            address, n = struct.unpack(">IH", cdb[2:8])
            if address >= 0x110000:
                return self.done(self.rom[address - 0x110000:address - 0x110000 + n])
            if not self.jumped and n == 512 and any(s <= address < s + 1024 for s in W.CONFIG_SLOTS):
                self.config_reads += 1
                if self.config_flip and self.config_reads == 5:
                    self.ram[0x14C10 - 0x10000] ^= 0x01        # RAM changes between the two snapshots
            plain = self.get(address, n)
            return self.done(plain if self.jumped else W.cipher(plain))
        if cdb == W.JUMP:
            self.jumped = True
            slots = {a: self.get(a, 1024) for a in W.CONFIG_SLOTS}
            chosen = W.selected_slot(slots)
            self.put(chosen, W.cipher(slots[chosen], continuous=True))
            self.parser_branch_taken = 1 <= self.get(chosen, 1024)[34] <= 16
            for address, raw in W.RUNTIME_ROWS:
                self.put(address, raw)
            self.put(0x16110, struct.pack("<I", 2))
            self.put(0x1613C, struct.pack("<I", 0x00010300))
            return self.done(b"\xfb\x08" + bytes(14))
        if cdb == W.PROBE:
            assert self.jumped
            return self.done(bytes.fromhex("fc0b00cd70") + bytes(11))
        if op == b"\xfd\x05":
            assert self.jumped
            address, n = struct.unpack(">IH", cdb[2:8])
            if n == 64 and address in (0, 1):
                rec = bytearray(STATUS_TEMPLATE)
                rec[0:4] = struct.pack("<I", 0x31525347 if address == 0 else 0x32525347)
                value = 0
                if address == 0:
                    if self.always_busy:
                        value = 3
                    elif self.busy:
                        self.busy -= 1
                        value = 3
                rec[12:16] = struct.pack("<I", value)
                f = self.status_fault
                if f and (f[0] is None or self.last_mutation == f[:2]) and address == f[2] - 1:
                    rec[4 * f[3]:4 * f[3] + 4] = struct.pack("<I", f[4])
                    self.status_fault = None
                return self.done(bytes(rec))
            self.busy = 0                         # the loader's flash read waits for WIP itself
            return self.done(bytes(self.flash[address:address + n]))
        if op == b"\xfb\x01":
            assert self.jumped
            address = struct.unpack(">I", cdb[2:6])[0]
            self.flash[address:address + 512] = b"\xff" * 512
            if self.erase_fault is not None:
                self.flash[address + self.erase_fault] = 0x7F
            self.busy = self.erase_busy
            self.always_busy = self.always_busy_after_erase
            self.last_mutation = ("fb01", address)
            return self.done(b"\xfb\x01\x00" + bytes.fromhex("929326fb4182bfc9922448274e"))
        if op == b"\xfb\x04":
            assert self.jumped
            address = struct.unpack(">I", cdb[2:6])[0]
            for i, b in enumerate(payload):
                self.flash[address + i] &= b
            if address == self.program_fault_page:
                self.flash[address + 17] ^= 0x01
            self.busy = self.program_busy
            self.last_mutation = ("fb04", address)
            return self.done(b"", size)
        return W.Completion(True, 0, 88, 2, 0, bytes([0x70, 0, 5, 0, 0, 0, 0, 10, 0, 0, 0, 0, 0x20, 0]), bytes(size))


class Clock:
    def __init__(self, step=0.001):
        self.now, self.step = 1000.0, step

    def __call__(self):
        self.now += self.step
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FailingStream(io.StringIO):
    fail = False

    def write(self, text):
        if self.fail:
            raise OSError(28, "No space left on device (injected)")
        return super().write(text)


def reader_from(items):
    items = list(items)

    def reader(timeout):
        return items.pop(0) if items else None
    return reader


def probe_from(items):
    """Scripted SALVAGE probe: one item per call (None or (content, stamp)); the last item repeats."""
    items = list(items) or [None]
    calls = []

    def probe():
        calls.append(1)
        return items.pop(0) if len(items) > 1 else items[0]
    probe.calls = calls
    return probe


MUTATION_OPS = (b"\xfb\x01", b"\xfb\x04", b"\xfb\x00", b"\xfb\x02", b"\xfb\x42", b"\xfc\x0a", b"\xfc\x0c",
                b"\xfc\x0d", b"\xfc\x12", b"\xfc\x41")


class WriterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ev = W.evidence()
        flash = bytearray(cls.ev["readback"])
        # VM changed since the readback (BT tests): append one CRC-valid record to the active bank (coherent).
        address, records, end = cls.ev["coherent_vm"](bytes(flash))
        payload, key = bytes(range(8)), 2
        header = bytes([binascii.crc_hqx(payload, 0) & 255, key & 255]) + ((len(payload) << 4) | (key >> 8)).to_bytes(2, "little")
        flash[address + end:address + end + 12] = header + payload
        assert cls.ev["coherent_vm"](bytes(flash))[1] == records + 1
        cls.flash = bytes(flash)
        cls.expected = cls.image(flash, ERASE_ALL)
        cls.pad_only = cls.image(flash, (0x2FC00,))

    @classmethod
    def image(cls, flash, blocks):
        out = bytearray(flash)
        for block in blocks:
            out[block:block + 512] = cls.ev["blocks_after"][block]
        return bytes(out)

    def run_session(self, sim, reader=None, probe=None, hold_seconds=5.0, journal_stream=None, on_baseline=None,
                    **policy_kwargs):
        clock = policy_kwargs.pop("clock", Clock())
        policy = W.Policy(self.ev, clock=clock, **policy_kwargs)
        journal_stream = journal_stream if journal_stream is not None else io.StringIO()
        journal = W.Journal(journal_stream, durable=False)
        out = io.StringIO()
        error = outcome = None
        port = W.Port(sim, policy, journal)
        try:
            outcome = W.drive(port, policy,
                              reader=reader or reader_from([None, None, W.TOKEN + "\n"]),
                              on_baseline=on_baseline or (lambda p, info: None),
                              on_results=lambda p, info: None, salvage_probe=probe or probe_from([None]),
                              clock=clock, sleep=clock.advance, out=out, hold_seconds=hold_seconds)
        except W.Refused as exc:
            error = exc
        receipt = W.build_receipt(policy, error, {})
        self.last_port = port
        return policy, error, receipt, out.getvalue(), journal_stream.getvalue(), outcome

    @staticmethod
    def mutations(sim):
        return [(c[:2].hex(), struct.unpack(">I", c[2:6])[0]) for c in sim.log if c[:2] in MUTATION_OPS]

    def assert_held_and_expired(self, policy, error, receipt, sim):
        self.assertIsNotNone(error)
        self.assertIn("HOLD ended", str(error))
        self.assertTrue(policy.hold_record["entered"] and policy.hold_record["expired"])
        self.assertGreater(policy.hold_record["keepalive_cycles"], 1)
        self.assertEqual(receipt["outcome"], "STOPPED")
        tail = sim.log[-6:]                       # keepalive was still running at the end: SR1, SR2, 4 pages
        self.assertEqual([c[:2] for c in tail], [b"\xfd\x05"] * 6)

    # ---------------------------------------------------------------- lineage
    def test_pins_cipher_and_lineage(self):
        self.assertEqual(self.ev["wire"], W.cipher(self.ev["helper"]))
        stock = W.checked(W.STOCK_DECODED_FILE, W.STOCK_DECODED_SHA)
        self.assertEqual(W.sha(W.cipher(stock)), W.STOCK_WIRE_SHA)
        W.lineage_check()
        self.assertEqual(self.ev["coherent_vm"](self.ev["readback"]), (0x31000, 384, 0x1671))

    def test_matches_october_wire_bytes(self):
        rows = [json.loads(line) for line in OCT_JOURNAL.read_text(encoding="utf-8").splitlines()]
        cmds, pending = [], None
        for r in rows:
            if "send" in r:
                pending = r
            elif "ok" in r and pending is not None:
                cmds.append((pending, r))
                pending = None
        policy = W.Policy(self.ev)
        ours = [(r.cdb.hex(), W.sha(r.payload)) for r in policy.rows if r.name == "upload"]
        october = [(s["send"], s["payload_sha256"]) for s, _ in cmds if s["send"].startswith("fb06")][:22]
        self.assertEqual(ours, october)
        snap = {a: b"" for a in W.CONFIG_SLOTS}
        for s, r in cmds:
            cdb = bytes.fromhex(s["send"])
            if cdb[:2] == b"\xfd\x07" and s["requested"] == 512:
                address = struct.unpack(">I", cdb[2:6])[0]
                for slot in W.CONFIG_SLOTS:
                    if slot <= address < slot + 1024 and len(snap[slot]) == address - slot:
                        snap[slot] += W.cipher(bytes.fromhex(r["response_hex"]))
            if all(len(v) == 1024 for v in snap.values()):
                break
        policy.normalized, policy.predicted, policy.normalization_needed = W.normalize_config(snap)
        self.assertTrue(policy.normalization_needed)
        branch = [(r.cdb.hex(), W.sha(r.payload)) for r in policy._normalization_rows() if r.name == "config_normalize"]
        october_norm = [(s["send"], s["payload_sha256"]) for s, _ in cmds if s["send"][:12] in ("fb0600014c00", "fb0600014e00")]
        self.assertEqual(branch, october_norm)
        oct_erase = [s["send"] for s, _ in cmds if s["send"].startswith("fb01")]
        self.assertEqual(oct_erase, [(b"\xfb\x01" + struct.pack(">I", 0x23800)).ljust(16, b"\xff").hex()])
        self.assertEqual(W.erase_cdb(0x2FC00), (b"\xfb\x01" + struct.pack(">I", 0x2FC00)).ljust(16, b"\xff"))
        post = OCT_POST.read_bytes()
        formula = lambda a, page: (b"\xfb\x04" + struct.pack(">IH", a, 256) + b"\0" +
                                   struct.pack("<H", binascii.crc_hqx(page, 0))).ljust(16, b"\xff")
        oct_prog = [s["send"] for s, _ in cmds if s["send"].startswith("fb04")]
        self.assertEqual(oct_prog, [formula(a, post[a:a + 256]).hex() for a in (0x23800, 0x23900)])
        for a, page in self.ev["plan_pages"].items():
            self.assertEqual(W.program_cdb(a, page, self.ev["plan_pages"]), formula(a, page))

    # ---------------------------------------------------------------- happy paths
    def test_happy_path_with_normalization(self):
        sim = Sim(self.flash, self.ev["rom"], needs_normalization=True)
        policy, error, receipt, out, journal, outcome = self.run_session(sim)
        self.assertIsNone(error, out)
        self.assertEqual(outcome, "installed")
        self.assertEqual(bytes(sim.flash), self.expected)
        self.assertEqual(W.sha(bytes(sim.flash)[:W.STATIC_END]), W.EXPECTED_PREFIX_SHA)
        self.assertEqual(bytes(sim.flash)[W.STATIC_END:], self.flash[W.STATIC_END:])
        self.assertEqual(self.mutations(sim), [("fb01", 0x2FC00), ("fb04", 0x2FC00), ("fb04", 0x2FD00),
                                               ("fb01", 0x21800), ("fb04", 0x21800), ("fb04", 0x21900)])
        self.assertEqual(sum(1 for c in sim.log if c == W.JUMP), 1)
        self.assertEqual([struct.unpack(">I", c[2:6])[0] for c in sim.log if c[:2] == b"\xfb\x06"][-2:], [0x14C00, 0x14E00])
        self.assertFalse(sim.parser_branch_taken)
        self.assertEqual(receipt["outcome"], "installed_and_verified")
        self.assertEqual(receipt["vm_coherence"]["coherent"], True)
        self.assertIsNone(receipt["hold"])
        self.assertTrue(all(v.startswith("VERIFIED") for v in receipt["block_states"].values()))
        self.assertGreaterEqual(policy.keepalive_cycles, 2)
        self.assertIn(W.TOKEN, out)
        self.assertTrue(all(p >= 2 for p in policy.poll_pairs.values()))
        self.assertFalse(any(c[:2] in (b"\xfc\x0c", b"\xfc\x0a") for c in sim.log))
        sends = [json.loads(line) for line in journal.splitlines() if '"send"' in line]
        self.assertEqual(len(sends), len(sim.log))

    def test_happy_path_without_normalization(self):
        sim = Sim(self.flash, self.ev["rom"], needs_normalization=False)
        policy, error, receipt, out, _, outcome = self.run_session(sim)
        self.assertIsNone(error, out)
        self.assertEqual(bytes(sim.flash), self.expected)
        self.assertFalse(policy.normalization_needed)
        self.assertEqual(sum(1 for c in sim.log if c[:2] == b"\xfb\x06"), 22)

    def test_incoherent_vm_is_evidence_only(self):
        flash = bytearray(self.flash)
        flash[0x31004] ^= 0x55                    # breaks the October VM parser; both fresh reads still equal
        sim = Sim(bytes(flash), self.ev["rom"])
        policy, error, receipt, *_ = self.run_session(sim)
        self.assertIsNone(error)
        self.assertEqual(receipt["vm_coherence"]["coherent"], False)
        self.assertEqual(bytes(sim.flash), self.image(flash, ERASE_ALL))

    # ---------------------------------------------------------------- refusals before any mutation
    def test_baseline_mismatch_below_31000_refuses_before_mutation(self):
        flash = bytearray(self.flash)
        flash[0x10000] ^= 0xFF
        sim = Sim(bytes(flash), self.ev["rom"])
        probe = probe_from([(SALVAGE_OK, 1)])     # a SALVAGE file present before any erase is never read
        policy, error, receipt, out, _, _ = self.run_session(sim, probe=probe)
        self.assertIn("differs from the 2026-12-05 readback", str(error))
        self.assertEqual(self.mutations(sim), [])
        self.assertNotIn(W.TOKEN, out)
        self.assertEqual(sim.log[-1], W.read_cdb(b"\xfd\x05", 0x10000, 256))
        self.assertIsNone(policy.hold_record)
        self.assertEqual(probe.calls, [])

    def test_config_snapshots_disagree_refuses_before_jump(self):
        sim = Sim(self.flash, self.ev["rom"], config_flip=True)
        policy, error, *_ = self.run_session(sim)
        self.assertIn("Two config snapshots differ", str(error))
        self.assertFalse(sim.jumped)
        self.assertEqual(self.mutations(sim), [])
        self.assertEqual(sum(1 for c in sim.log if c[:2] == b"\xfb\x06"), 22)

    def test_wrong_token_refuses(self):
        for line, text in (("INSTALL MODE14 something else\n", "Token incorrect"),
                           ("\ufeff" + W.TOKEN + "\n", "BOM"), ("", "EOF")):
            sim = Sim(self.flash, self.ev["rom"])
            policy, error, receipt, *_ = self.run_session(sim, reader=reader_from([None, line]))
            self.assertIn(text, str(error))
            self.assertEqual(self.mutations(sim), [])
            self.assertIsNone(policy.hold_record)
            self.assertEqual(receipt["block_states"], {"0x2fc00": "untouched (original content)",
                                                       "0x21800": "untouched (original content)"})

    def test_token_timeout_refuses(self):
        sim = Sim(self.flash, self.ev["rom"])
        policy, error, *_ = self.run_session(sim, reader=reader_from([]), clock=Clock(step=1.0))
        self.assertIn("No token", str(error))
        self.assertEqual(self.mutations(sim), [])

    def test_page_change_during_token_keepalive_refuses(self):
        holder = {}

        def reader(timeout):
            holder["n"] = holder.get("n", 0) + 1
            if holder["n"] == 2:
                holder["sim"].flash[0x21900] ^= 0x01
            return W.TOKEN + "\n" if holder["n"] > 3 else None
        sim = holder["sim"] = Sim(self.flash, self.ev["rom"])
        policy, error, *_ = self.run_session(sim, reader=reader)
        self.assertIn("keepalive_page", str(error))
        self.assertEqual(self.mutations(sim), [])

    def test_baseline_evidence_write_failure_refuses_before_mutation(self):
        def broken(p, info):
            raise OSError(28, "disk full (injected)")
        sim = Sim(self.flash, self.ev["rom"])
        policy, error, *_ = self.run_session(sim, on_baseline=broken)
        self.assertIn("Baseline evidence write failed", str(error))
        self.assertEqual(self.mutations(sim), [])

    def test_bad_status_before_erase_refuses_without_hold(self):
        for register, word, value in ((2, 3, 1), (1, 3, 2), (1, 9, 1)):        # SR2 nonzero, SR1 = 02 (WEL), bad word
            sim = Sim(self.flash, self.ev["rom"])
            hook_state = {}

            # inject at the pre-erase idle pair: arm the fault when the token is accepted
            def reader(timeout, s=sim, register=register, word=word, value=value):
                hook_state["n"] = hook_state.get("n", 0) + 1
                if hook_state["n"] == 2:
                    s.status_fault = (None, None, register, word, value)
                    return W.TOKEN + "\n"
                return None
            policy, error, *_ = self.run_session(sim, reader=reader)
            self.assertIsNotNone(error)
            self.assertEqual(self.mutations(sim), [], (register, word, value))
            self.assertIsNone(policy.hold_record)

    # ---------------------------------------------------------------- transport failures: stop, never HOLD
    def test_transport_failure_after_erase_stops_without_salvage(self):
        for mode in ("ok_false", "oserror"):
            sim = Sim(self.flash, self.ev["rom"], transport_fault=("fb01", 0x2FC00, mode))
            probe = probe_from([None, (SALVAGE_OK, 2)])
            policy, error, receipt, *_ = self.run_session(sim, probe=probe)
            self.assertIsInstance(error, W.TransportError)
            self.assertIsNone(policy.hold_record)
            self.assertEqual(self.mutations(sim), [("fb01", 0x2FC00)])
            self.assertEqual(sim.log[-2], W.erase_cdb(0x2FC00))            # exactly one command after the erase
            self.assertEqual(probe.calls, [])
            self.assertIn("ERASE", receipt["block_states"]["0x2fc00"])

    def test_scsi_sense_on_program_stops_without_hold(self):
        page = self.ev["plan_pages"][0x2FC00]
        bad = W.program_cdb(0x2FC00, page, self.ev["plan_pages"])
        sim = Sim(self.flash, self.ev["rom"], sense_on=bad)
        policy, error, *_ = self.run_session(sim, probe=probe_from([None, (SALVAGE_OK, 2)]))
        self.assertIsInstance(error, W.TransportError)
        self.assertIsNone(policy.hold_record)
        self.assertEqual(sim.log[-1], bad)

    # ---------------------------------------------------------------- HOLD + salvage
    def test_hold_after_journal_failure_then_salvage_programs_blank_block(self):
        stream = FailingStream()

        def hook(s, cdb):
            if cdb == W.erase_cdb(0x2FC00):
                stream.fail = True                 # the journal dies right after the first erase is sent
        sim = Sim(self.flash, self.ev["rom"], hooks=[hook])
        probe = probe_from([None, None, None, ("SALVAGE wrong", 3), ("SALVAGE wrong", 3), None, (SALVAGE_OK, 7)])
        policy, error, receipt, out, _, outcome = self.run_session(sim, probe=probe, hold_seconds=60, journal_stream=stream)
        self.assertIsNone(error, out)
        self.assertEqual(outcome, "salvaged")
        rec = policy.hold_record
        self.assertIn("No space left", rec["cause"])
        self.assertEqual(rec["salvage_files_ignored"], 1)
        self.assertGreaterEqual(rec["keepalive_cycles"], 6)
        self.assertEqual(rec["salvage_result"]["classes"], {"0x2fc00": "programmed by salvage", "0x21800": "original"})
        self.assertEqual(self.mutations(sim), [("fb01", 0x2FC00), ("fb04", 0x2FC00), ("fb04", 0x2FD00)])
        self.assertEqual(bytes(sim.flash), self.pad_only)                  # pad written, hook untouched: inert
        self.assertEqual(receipt["outcome"], "SALVAGED_after_hold_patch_inert")
        self.assertEqual(bytes(policy.captures["post1"]), self.pad_only)

    def test_hold_after_unexpected_status_word_then_salvage_completes_install(self):
        sim = Sim(self.flash, self.ev["rom"], status_fault=("fb01", 0x21800, 1, 9, 1))   # controller word 9 != 0
        probe = probe_from([None, None, (SALVAGE_OK, 1)])
        policy, error, receipt, out, journal, outcome = self.run_session(sim, probe=probe, hold_seconds=60)
        self.assertIsNone(error, out)
        self.assertEqual(outcome, "salvaged")
        self.assertIn("controller prerequisites", policy.hold_record["cause"])
        self.assertEqual(policy.hold_record["salvage_result"]["classes"],
                         {"0x2fc00": "done", "0x21800": "programmed by salvage"})
        self.assertEqual(bytes(sim.flash), self.expected)
        self.assertEqual(receipt["outcome"], "SALVAGED_after_hold")
        self.assertEqual(self.mutations(sim), [("fb01", 0x2FC00), ("fb04", 0x2FC00), ("fb04", 0x2FD00),
                                               ("fb01", 0x21800), ("fb04", 0x21800), ("fb04", 0x21900)])
        self.assertIn('"hold_entered"', journal)
        self.assertIn('"salvage_completed"', journal)

    def test_status_02_or_sr2_nonzero_while_polling_enters_hold(self):
        for fault in (("fb01", 0x2FC00, 1, 3, 2), ("fb01", 0x2FC00, 2, 3, 1)):
            sim = Sim(self.flash, self.ev["rom"], status_fault=fault)
            policy, error, receipt, *_ = self.run_session(sim)
            self.assertIn("WIP01/03", policy.hold_record["cause"])
            self.assert_held_and_expired(policy, error, receipt, sim)
            self.assertEqual(self.mutations(sim), [("fb01", 0x2FC00)])

    def test_hold_after_first_page_salvage_programs_only_the_blank_page(self):
        # first page of the pad block programmed and correct, then a bad status word: the second page is still FF.
        sim = Sim(self.flash, self.ev["rom"], status_fault=("fb04", 0x2FC00, 1, 3, 2))
        probe = probe_from([None, None, (SALVAGE_OK, 5)])
        policy, error, receipt, *_ = self.run_session(sim, probe=probe, hold_seconds=30)
        self.assertIsNone(error)
        result = policy.hold_record["salvage_result"]
        self.assertTrue(result["ok"])
        self.assertEqual(result["classes"], {"0x2fc00": "programmed by salvage", "0x21800": "original"})
        self.assertFalse(result["patch_complete"])
        # salvage wrote only the blank second page; it never erased and never touched the hook block
        self.assertEqual(self.mutations(sim), [("fb01", 0x2FC00), ("fb04", 0x2FC00), ("fb04", 0x2FD00)])
        inert = bytearray(self.flash); inert[0x2FC00:0x2FE00] = self.ev["blocks_after"][0x2FC00]
        self.assertEqual(bytes(sim.flash), bytes(inert))
        self.assertEqual(receipt["outcome"], "SALVAGED_after_hold_patch_inert")

    def test_hold_with_foreign_bytes_refuses_salvage(self):
        # a page that is neither FF nor its plan page (e.g. a torn program): salvage must not write anything
        sim = Sim(self.flash, self.ev["rom"], program_fault_page=0x2FC00)   # torn program: page != plan, != FF
        probe = probe_from([None, None, (SALVAGE_OK, 5)])
        policy, error, receipt, *_ = self.run_session(sim, probe=probe, hold_seconds=30)
        self.assert_held_and_expired(policy, error, receipt, sim)
        result = policy.hold_record["salvage_result"]
        self.assertFalse(result["ok"])
        self.assertIn("partly programmed", result["reason"])
        self.assertEqual(self.mutations(sim), [("fb01", 0x2FC00), ("fb04", 0x2FC00)])

    def test_salvage_file_already_present_at_hold_entry_is_ignored(self):
        sim = Sim(self.flash, self.ev["rom"], erase_fault=300)
        policy, error, receipt, *_ = self.run_session(sim, probe=probe_from([(SALVAGE_OK, 1)]), hold_seconds=20)
        self.assert_held_and_expired(policy, error, receipt, sim)
        self.assertFalse(policy.hold_record["salvage_attempted"])
        self.assertEqual(self.mutations(sim), [("fb01", 0x2FC00)])

    def test_erase_readback_not_ff_holds_and_salvage_refuses(self):
        sim = Sim(self.flash, self.ev["rom"], erase_fault=300)
        policy, error, receipt, *_ = self.run_session(sim, probe=probe_from([None, (SALVAGE_OK, 2)]))
        self.assertIn("erased_readback", policy.hold_record["cause"])
        self.assert_held_and_expired(policy, error, receipt, sim)
        self.assertIn("unexpected bytes", policy.hold_record["salvage_result"]["reason"])
        self.assertEqual(self.mutations(sim), [("fb01", 0x2FC00)])
        self.assertEqual(receipt["block_states"]["0x21800"], "untouched (original content)")

    def test_program_mismatch_holds_and_never_touches_second_block(self):
        for fault_page, sent in ((0x2FC00, [("fb01", 0x2FC00), ("fb04", 0x2FC00)]),
                                 (0x2FD00, [("fb01", 0x2FC00), ("fb04", 0x2FC00), ("fb04", 0x2FD00)])):
            sim = Sim(self.flash, self.ev["rom"], program_fault_page=fault_page)
            policy, error, receipt, *_ = self.run_session(sim, probe=probe_from([None, (SALVAGE_OK, 2)]))
            self.assertIn("page_readback", policy.hold_record["cause"])
            self.assert_held_and_expired(policy, error, receipt, sim)
            self.assertEqual(self.mutations(sim), sent)
            self.assertEqual(receipt["block_states"]["0x21800"], "untouched (original content)")

    def test_busy_beyond_bounds_holds(self):
        for kwargs, text in ((dict(poll_pairs=5), "budget"), (dict(clock=Clock(step=0.5), poll_seconds=3.0), "exceeded")):
            sim = Sim(self.flash, self.ev["rom"], always_busy_after_erase=True)
            policy, error, receipt, *_ = self.run_session(sim, probe=probe_from([None, (SALVAGE_OK, 2)]), **kwargs)
            self.assertIn(text, policy.hold_record["cause"])
            self.assert_held_and_expired(policy, error, receipt, sim)
            self.assertIn("status wait bound", policy.hold_record["salvage_result"]["reason"])
            self.assertEqual(self.mutations(sim), [("fb01", 0x2FC00)])

    # ---------------------------------------------------------------- allowlist
    def test_unexpected_opcodes_cannot_be_sent(self):
        pages = self.ev["plan_pages"]
        page = pages[0x2FC00]
        ff = lambda raw: raw.ljust(16, b"\xff")
        attempts = [
            (ff(bytes.fromhex("fb02fd982b43")), W.DATA_IN, 16, b""),
            (ff(bytes.fromhex("fb02afd3b653")), W.DATA_IN, 16, b""),
            (ff(bytes.fromhex("fb0000021800")), W.DATA_IN, 16, b""),
            (ff(bytes.fromhex("fb4200021800")), W.DATA_IN, 16, b""),
            (ff(bytes.fromhex("fc0a")), W.DATA_IN, 16, b""),
            (bytes.fromhex("fc0c00000001ffffffffffffffffffff"), W.DATA_IN, 16, b""),
            (ff(bytes.fromhex("fc0d")), W.DATA_IN, 16, b""),
            (ff(bytes.fromhex("fc12")), W.DATA_IN, 16, b""),
            (ff(bytes.fromhex("fc4101")), W.DATA_IN, 16, b""),
            (ff(bytes.fromhex("fb0100023800")), W.DATA_IN, 16, b""),
            (W.erase_cdb(0x2FC00), W.DATA_IN, 16, b""),
            (ff(b"\xfb\x04" + struct.pack(">IH", 0x2FC00, 256) + b"\0" +
                struct.pack("<H", binascii.crc_hqx(bytes(256), 0))), W.DATA_OUT, 256, bytes(256)),
            (ff(b"\xfb\x04" + struct.pack(">IH", 0x30000, 256) + b"\0" +
                struct.pack("<H", binascii.crc_hqx(page, 0))), W.DATA_OUT, 256, page),
            (ff(b"\xfb\x06" + struct.pack(">IH", 0x16000, 512) + b"\0" +
                struct.pack("<H", binascii.crc_hqx(bytes(512), 0))), W.DATA_OUT, 512, bytes(512)),
            (W.read_cdb(b"\xfd\x07", 0x20000, 256), W.DATA_IN, 256, b""),
            (W.read_cdb(b"\xfd\x05", 0, 512), W.DATA_IN, 512, b""),
            (ff(bytes.fromhex("fd0a")), W.DATA_IN, 16, b""),
        ]
        for cdb, direction, size, payload in attempts:
            sim = Sim(self.flash, self.ev["rom"])
            policy = W.Policy(self.ev)
            port = W.Port(sim, policy, W.Journal(io.StringIO(), durable=False))
            with self.assertRaises(W.Refused, msg=cdb.hex()):
                port.command(cdb, direction, size, payload)
            self.assertEqual(sim.log, [], cdb.hex())
            with self.assertRaises(W.Refused):
                port.command(W.INQUIRY, W.DATA_IN, 36, b"")
            self.assertEqual(sim.log, [])
        for bad in (lambda: W.erase_cdb(0x23800), lambda: W.erase_cdb(0x0),
                    lambda: W.program_cdb(0x21800, bytes(256), pages), lambda: W.program_cdb(0x30000, page, pages),
                    lambda: W.upload_cdb(0x16000, bytes(512)), lambda: W.read_cdb(b"\xfb\x02", 0, 16)):
            with self.assertRaises(W.Refused):
                bad()

    def test_hold_policy_never_erases_or_writes_ram(self):
        prior = W.Policy(self.ev)
        with self.assertRaises(W.Refused):
            W.HoldPolicy(self.ev, prior)                                   # no HOLD without an erase
        prior.erase_sent.append(0x2FC00)
        hp = W.HoldPolicy(self.ev, prior)
        page = self.ev["plan_pages"][0x2FC00]
        wire = self.ev["wire"][:512]
        for cdb, d, s, p in ((W.erase_cdb(0x2FC00), W.DATA_IN, 16, b""), (W.erase_cdb(0x21800), W.DATA_IN, 16, b""),
                             (W.upload_cdb(0x12000, wire), W.DATA_OUT, 512, wire), (W.JUMP, W.DATA_IN, 16, b""),
                             (W.PROBE, W.DATA_IN, 16, b""), (W.INQUIRY, W.DATA_IN, 36, b""),
                             (W.program_cdb(0x2FC00, page, self.ev["plan_pages"]), W.DATA_OUT, 256, page)):
            with self.assertRaises(W.Refused):
                hp.validate(cdb, d, s, p)                                  # program not authorized outside salvage
        hp.validate(W.read_cdb(b"\xfd\x05", 0, 64), W.DATA_IN, 64, b"")

    def test_no_command_after_completion(self):
        sim = Sim(self.flash, self.ev["rom"])
        policy, error, *_ = self.run_session(sim)
        self.assertIsNone(error)
        port = W.Port(sim, policy, W.Journal(io.StringIO(), durable=False))
        count = len(sim.log)
        for cdb, d, s in ((W.erase_cdb(0x2FC00), W.DATA_IN, 16), (W.JUMP, W.DATA_IN, 16), (W.INQUIRY, W.DATA_IN, 36)):
            with self.assertRaises(W.Refused):
                port.command(cdb, d, s, b"")
        self.assertEqual(len(sim.log), count)

    # ---------------------------------------------------------------- identity and exclusive open (fake kernel32)
    def test_identity_mismatch_refuses_before_any_command(self):
        good = dict(device=W.PHYSICAL_DEVICE, index=1, pnp=W.DISK_INSTANCE, size=None,
                    ancestors=[W.USB_INSTANCE.lower()])
        W.validate_identity(good)
        for change in (dict(device=r"\\.\PHYSICALDRIVE2"), dict(index=2), dict(pnp=W.DISK_INSTANCE[:-1] + "1"),
                       dict(ancestors=[r"USB\VID_4C4A&PID_2342\5&9D65A2E&0&10"]), dict(size=524288)):
            with self.assertRaises(W.Refused):
                W.validate_identity(dict(good, **change))

        class FakeKernel:
            def __init__(self):
                self.calls = []

            def CreateFileW(self, *args):
                self.calls.append(("CreateFileW", args))
                return ctypes.c_void_p(-1).value

            def __getattr__(self, name):
                raise AssertionError("unexpected kernel32 call " + name)
        Backend = REAL["backend_type"]()
        for snapshot, text in ((dict(good, index=2), "PhysicalDrive1"), (good, "Exclusive open")):
            def fake_identity(snapshot=snapshot):
                W.validate_identity(snapshot)
                return snapshot
            W.identity_snapshot = fake_identity
            try:
                backend = Backend.__new__(Backend)
                backend.journal, backend.handle, backend.api = W.Journal(io.StringIO(), durable=False), None, FakeKernel()
                with self.assertRaises(W.Refused) as caught:
                    backend.open()
                self.assertIn(text, str(caught.exception))
                if snapshot is good:
                    self.assertEqual(len(backend.api.calls), 1)                # no fallback open
                    self.assertEqual(backend.api.calls[0][1][2], 0)            # share mode 0 = exclusive
                else:
                    self.assertEqual(backend.api.calls, [])
            finally:
                W.identity_snapshot = tripwire

    # ---------------------------------------------------------------- CLI stays offline
    def test_cli_plan_and_refusals_stay_offline(self):
        out = io.StringIO()
        saved = sys.stdout
        try:
            sys.stdout = out
            self.assertEqual(W.main([]), 0)
        finally:
            sys.stdout = saved
        self.assertIn("PLAN ONLY", out.getvalue())
        self.assertIn(W.TOKEN, out.getvalue())
        claims_before = sorted(HERE.glob("patch-attempt-*.claim.json"))
        saved_err = sys.stderr
        try:
            sys.stderr = io.StringIO()
            self.assertEqual(W.main(["--execute"]), 1)
            self.assertEqual(W.main(["--execute", "--script-sha256", "0" * 64, "--plan-sha256", W.PLAN_SHA,
                                     "--output", str(HERE / "never-created")]), 1)
            self.assertEqual(W.main(["--execute", "--script-sha256", W.sha(Path(W.__file__).read_bytes()),
                                     "--plan-sha256", "0" * 64, "--output", str(HERE / "never-created")]), 1)
            self.assertEqual(W.main(["--output", "x"]), 1)
        finally:
            sys.stderr = saved_err
        self.assertEqual(sorted(HERE.glob("patch-attempt-*.claim.json")), claims_before)
        self.assertFalse((HERE / "never-created").exists())


ERASE_ALL = W.ERASE_ORDER

if __name__ == "__main__":
    unittest.main(verbosity=2)
