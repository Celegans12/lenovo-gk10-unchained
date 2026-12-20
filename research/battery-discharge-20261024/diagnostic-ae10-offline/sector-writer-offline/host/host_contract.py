"""Pure offline contract for a fixed 512-byte 8A erase + two FB04 transaction.

No IO, device, transport, uploader, status-command encoding, or execution path.
Status observations are explicitly ABSTRACT: no compatible binding is known.
The journal is reconstructed by this host model, never a target reply/ABI.
"""
from dataclasses import dataclass
import binascii
import hashlib
import json

CAPACITY = 0x80000
SECTOR = 0x23800
SECTOR_END = 0x23A00
ERASE_BYTES = 512
ERASE_OPCODE = 0x8A
PAGE_SIZE = 256
PAGE_COUNT = 2
STATIC_END = 0x31000
VM_END = 0x35000
HISTORICAL_SHA = "17e716509e73614981dadc781a1fceeaf1e190359a25defe0212eb68adfdbced"
HELPER_SHA = "841d46c3030e8a3ad0f830b4b2e88b4f3dc55225106e3f2a53ffa6b05dd38e7a"
# HELPER_SHA pins ONLY the unmodified stock provenance fixture. It is NOT an
# admitted 8A/status wrapper identity. Neither source fixture can execute here.
PATCHED_HELPER_SHA = None
ORIGINAL_RANGE_SHA = "b75ba6748bd20e6a9a91ac8275386bb7debf2a036bb2b28b18dcbeebd4f5fcf9"
STATUS_BINDING = None
PHYSICAL_EXECUTION_ENABLED = False


@dataclass(frozen=True)
class ReferenceProfile:
    """No address/range knobs. Reviewed report content is admitted by exact hash."""
    name: str
    direction: str
    report_sha256: str
    historical_target_sha256: str
    target_sector_sha256: str
    app_sha256: str
    compensation_hex: str


# Exactly two named profiles; geometry is fixed above, never caller supplied.
# Both pin the independently analyzed WIDE candidate. Rollback uses that exact
# candidate as preimage and the original historical 512 bytes as its target.
FORWARD_PROFILE = ReferenceProfile(
    "ae10-wide-fixed512-forward-pending-helper", "forward",
    "c60c467c01072607d794e6e6997452157d9d974e1e31bb73521bee08b43e5505",
    "21b274da55a3643a13ffe7722ffccb47b8d2ceede5225cfb8bbb588f645e135a",
    "45906a7e3938b9dd92a08ed3b68c988757abf47cb55ad52cdbf485384284762d",
    "0d6661315d36cb812f412eafb549f9fb98fae947f6412480431cccf4fdcf04d5",
    "b954",
)
ROLLBACK_PROFILE = ReferenceProfile(
    "ae10-wide-fixed512-rollback-pending-helper", "rollback",
    FORWARD_PROFILE.report_sha256, FORWARD_PROFILE.historical_target_sha256,
    FORWARD_PROFILE.target_sector_sha256, FORWARD_PROFILE.app_sha256,
    FORWARD_PROFILE.compensation_hex,
)
RELEASED_PROFILES = ()


class Refused(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Refused(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def full_bytes(raw):
    require(type(raw) is bytes and len(raw) == CAPACITY, "Exact immutable 512 KiB image required")


def reference_image(historical, report_bytes, profile=FORWARD_PROFILE):
    """Reconstruct only in memory from the pinned independent-analysis report."""
    full_bytes(historical)
    require(sha(historical) == HISTORICAL_SHA, "Historical patched image pin")
    require(profile is FORWARD_PROFILE or profile is ROLLBACK_PROFILE, "Only two source-pinned named profiles admitted")
    require(sha(historical[SECTOR:SECTOR_END]) == ORIGINAL_RANGE_SHA, "Exact original 512-byte pin")
    require(type(report_bytes) is bytes and sha(report_bytes) == profile.report_sha256, "Analysis report pin")
    report = json.loads(report_bytes)
    ref = report["reference"]
    require(ref["raw_sha256"] == profile.historical_target_sha256 and ref["app_sha256"] == profile.app_sha256,
            "Reference identity")
    require(report["crc"]["compensation_after_hex"] == profile.compensation_hex, "CRC compensation identity")
    require(ref["replacement_raw_range"] == ["0x2383c", "0x23854"], "Exact replacement span")
    rows = ref["byte_differences"]
    require(len(rows) == 23, "Exact wide-candidate changed-byte count")
    target, seen = bytearray(historical), set()
    for row in rows:
        address = int(row["raw_offset"], 16)
        old, new = bytes.fromhex(row["old_raw"]), bytes.fromhex(row["new_raw"])
        require(0x2383C <= address < 0x23854 and address not in seen, "Unique bounded delta")
        require(len(old) == len(new) == 1 and old != new and historical[address:address+1] == old,
                "Exact nonempty delta preimage")
        target[address] = new[0]
        seen.add(address)
    target = bytes(target)
    require(target[:SECTOR] == historical[:SECTOR] and target[SECTOR_END:] == historical[SECTOR_END:],
            "Only fixed 512-byte range may change")
    require(sha(target) == profile.historical_target_sha256 and
            sha(target[SECTOR:SECTOR_END]) == profile.target_sector_sha256,
            "Reconstructed full candidate and fixed 512-byte pins")
    return target


def coherent_vm(image):
    """Conservative pure equivalent of the reviewed fresh-baseline parser.

    A/B banks are 0x31000/0x33000, each 8192 bytes. This checks structure and
    the stored low CRC byte, not record meanings or genuine physical freshness.
    """
    full_bytes(image)
    halves = {a: image[a:a+0x2000] for a in (STATIC_END, 0x33000)}
    active = [a for a, raw in halves.items() if raw[:4] == bytes.fromhex("55aaaa55")]
    require(len(active) == 1, "Exactly one final VM marker required")
    address = active[0]
    require(all(raw == b"\xff" * 0x2000 for a, raw in halves.items() if a != address),
            "Inactive VM bank must be entirely erased")
    raw, offset, count = halves[address], 4, 0
    while offset < 0x2000:
        if raw[offset:] == b"\xff" * (0x2000-offset):
            break
        require(offset+4 <= 0x2000, "Truncated VM header")
        header = raw[offset:offset+4]
        length = int.from_bytes(header[2:4], "little") >> 4
        key = header[1] | ((header[2] & 15) << 8)
        end = offset+4+length
        require(0 < length <= 0xFFF and end <= 0x2000 and 1 <= key <= 127,
                "Bounded nonempty VM record with supported key")
        require((binascii.crc_hqx(raw[offset+4:end], 0) & 255) == header[0], "VM payload CRC")
        offset, count = end, count+1
    require(count > 0, "Populated VM chain required")
    return (address, count, offset)


@dataclass(frozen=True)
class AbstractHelperEntry:
    """Fresh known-helper entry REQUIREMENT, with no live binding or evidence."""
    session: str
    profile_name: str
    stock_source_sha256: str
    fresh_entry: bool


@dataclass(frozen=True)
class AbstractStatus:
    """Simulation evidence only; no known stock command produces this record."""
    session: str
    phase: str
    helper_sha256: str
    sr1: int
    sr2: int
    bus_idle: bool = True


@dataclass(frozen=True)
class TransferEvidence:
    """Synthetic exact transport count; never proof of physical programming."""
    session: str
    page: int
    helper_sha256: str
    transferred: int
    application_reply: bytes


class OfflineContract:
    """One-use in-memory model. No executor or physical authorization is supplied.

    accept() records synthetic observations in exact order. commit() consumes the
    sole symbolic transaction before returning. It has no address/payload args.
    Reconstructing another instance is NOT a durable one-shot lock; a future
    reviewed binding would also need persistent ownership and live provenance.
    """
    def __init__(self, historical, report_bytes, helper_bytes, *, session, profile=FORWARD_PROFILE):
        require(type(session) is str and 1 <= len(session) <= 128 and session.isascii(), "Session label")
        self._reference = reference_image(historical, report_bytes, profile)
        require(type(helper_bytes) is bytes and sha(helper_bytes) == HELPER_SHA, "Exact stock QE source fixture pin")
        self._historical, self.session, self._profile = historical, session, profile
        self._pre_reference = historical if profile is FORWARD_PROFILE else self._reference
        self._target_reference = self._reference if profile is FORWARD_PROFILE else historical
        self.baseline = self.expected = None
        self._index, self._commits, self._resets = 0, 0, 0
        self.failed = False
        self.state = "BASELINE"
        self._journal = []
        self._pages = []
        self._post_images = []
        events = [("ABSTRACT_FRESH_HELPER_ENTRY",), ("BASELINE", 0), ("BASELINE", 1),
                  ("ABSTRACT_IDLE_STATUS", "preflight"),
                  ("COMMIT_FIXED_TRANSACTION",), ("FB01_ACCEPTANCE", 16),
                  ("ABSTRACT_IDLE_STATUS", "erase"), ("ERASED_FULL_IMAGE",)]
        for page in range(PAGE_COUNT):
            events.extend([("PROGRAM_FIXED_PAGE", page), ("FB04_TRANSFER_COMPLETE", page),
                           ("ABSTRACT_IDLE_STATUS", "page_"+str(page)), ("PAGE_READBACK", page)])
        events.extend([("TARGET_SECTOR",), ("POST_IMAGE", 0), ("POST_IMAGE", 1),
                       ("ABSTRACT_IDLE_STATUS", "final"),
                       ("FINAL_HOST_JOURNAL",), ("RESET_SYMBOLIC",)])
        self._events = tuple(events)

    @property
    def profile(self):
        return self._profile

    def next_event(self):
        require(not self.failed and self._index < len(self._events), "No further events")
        return self._events[self._index]

    def journal_snapshot(self):
        """Host-owned canonical transcript, not a core journal or device reply."""
        return canonical({"schema": "ae10-fixed512-offline-host-v2", "session": self.session,
                          "stock_helper_source_sha256": HELPER_SHA, "patched_helper_sha256": PATCHED_HELPER_SHA,
                          "profile": self.profile.name, "direction": self.profile.direction,
                          "report_sha256": self.profile.report_sha256, "events": self._journal})

    def commit(self):
        self.accept(("COMMIT_FIXED_TRANSACTION",))
        return ("FIXED_512_TRANSACTION_CONSUMED",)

    def reset(self):
        self.accept(("RESET_SYMBOLIC",))
        return ("RESET_SYMBOLIC_CONSUMED",)

    def accept(self, event, data=b"", *, terminal_complete=True):
        """Every rejected observation/order/record permanently poisons this model."""
        if self.failed:
            raise Refused("Already poisoned; no retries or reset")
        try:
            expected_event = self.next_event()
            require(type(event) is tuple and event == expected_event and
                    tuple(map(type, event)) == tuple(map(type, expected_event)), "Wrong event/order")
            require(terminal_complete is True, "Uncertain or incomplete transfer")
            kind = event[0]
            evidence = None
            if kind == "ABSTRACT_FRESH_HELPER_ENTRY":
                require(type(data) is AbstractHelperEntry and type(data.session) is str and type(data.profile_name) is str and
                        type(data.stock_source_sha256) is str and type(data.fresh_entry) is bool,
                        "Exact abstract fresh-entry record types")
                require(data == AbstractHelperEntry(self.session, self.profile.name, HELPER_SHA, True),
                        "Fresh same-session known-helper entry required; no resume")
                evidence = {"binding": "UNRESOLVED_ABSTRACT_ONLY", "fresh_entry_required": True,
                            "stock_helper_source_sha256": HELPER_SHA, "patched_helper_sha256": PATCHED_HELPER_SHA}
            elif kind == "BASELINE":
                full_bytes(data)
                require(data[:STATIC_END] == self._pre_reference[:STATIC_END],
                        "Exact profile preimage prefix required; partial or unknown state refused")
                require(data[VM_END:] == self._historical[VM_END:], "Unexplained bytes outside two VM banks")
                vm = coherent_vm(data)
                if event[1] == 0:
                    self.baseline = data
                else:
                    require(data == self.baseline, "Full baseline pair disagrees")
                    self.expected = (data[:SECTOR] + self._target_reference[SECTOR:SECTOR_END] + data[SECTOR_END:])
                evidence = {"bytes": len(data), "sha256": sha(data), "vm": vm}
            elif kind == "ABSTRACT_IDLE_STATUS":
                require(type(data) is AbstractStatus and type(data.session) is str and type(data.phase) is str
                        and type(data.helper_sha256) is str and type(data.sr1) is int and type(data.sr2) is int
                        and type(data.bus_idle) is bool,
                        "Exact abstract status record types")
                require(data == AbstractStatus(self.session, event[1], HELPER_SHA, 0, 0),
                        "Wrong status phase/session/helper or nonidle/protected status")
                evidence = {"binding": "UNRESOLVED_ABSTRACT_ONLY", "phase": data.phase,
                            "helper_sha256": data.helper_sha256, "sr1": 0, "sr2": 0, "bus_idle": True}
            elif kind == "COMMIT_FIXED_TRANSACTION":
                require(type(data) is bytes and not data and self._commits == 0, "No commit arguments/retry")
                self._commits = 1
                self.state = "COMMITTED_UNVERIFIED"
                evidence = {"command": "FB01_WITH_PENDING_FIXED_8A_PATCH", "spi_opcode": ERASE_OPCODE,
                            "address": SECTOR, "direction": "DATA_IN", "bytes": 16,
                            "erase_bytes": ERASE_BYTES, "patched_helper_sha256": PATCHED_HELPER_SHA,
                            "baseline_sha256": sha(self.baseline),
                            "expected_sha256": sha(self.expected)}
            elif kind == "FB01_ACCEPTANCE":
                require(type(data) is bytes and len(data) == 16 and data[:3] == bytes.fromhex("fb0100"),
                        "FB01 DATA_IN16 accepted prefix required; not erase completion")
                evidence = {"reply_hex": data.hex(), "meaning": "accepted_only"}
            elif kind == "ERASED_FULL_IMAGE":
                full_bytes(data)
                erased = self.baseline[:SECTOR] + b"\xff"*ERASE_BYTES + self.baseline[SECTOR_END:]
                require(data == erased, "Erase snapshot or full complement mismatch")
                evidence = {"bytes": len(data), "sha256": sha(data), "erased_range_bytes": ERASE_BYTES}
            elif kind == "PROGRAM_FIXED_PAGE":
                require(type(data) is bytes and not data, "No caller-selected program payload")
                address = SECTOR + event[1]*PAGE_SIZE
                evidence = {"command": "FB04", "address": address, "direction": "DATA_OUT", "bytes": PAGE_SIZE,
                            "payload_sha256": sha(self.expected[address:address+PAGE_SIZE]), "crc_checked_by_helper": False}
            elif kind == "FB04_TRANSFER_COMPLETE":
                require(type(data) is TransferEvidence and type(data.session) is str and type(data.helper_sha256) is str
                        and type(data.page) is int and type(data.transferred) is int
                        and type(data.application_reply) is bytes, "Exact immutable transfer record types")
                require(data == TransferEvidence(self.session, event[1], HELPER_SHA, PAGE_SIZE, b""),
                        "Exact DATA_OUT256 count, session, helper and empty application reply")
                evidence = {"transport_complete": True, "transferred": PAGE_SIZE, "physical_completion_proven": False}
            elif kind == "PAGE_READBACK":
                address = SECTOR + event[1]*PAGE_SIZE
                require(type(data) is bytes and len(data) == PAGE_SIZE and
                        data == self.expected[address:address+PAGE_SIZE], "Exact page readback mismatch")
                self._pages.append(data)
                evidence = {"address": address, "bytes": PAGE_SIZE, "sha256": sha(data)}
            elif kind == "TARGET_SECTOR":
                require(type(data) is bytes and len(data) == ERASE_BYTES and len(self._pages) == PAGE_COUNT and
                        data == b"".join(self._pages) == self.expected[SECTOR:SECTOR_END], "Whole target sector mismatch")
                evidence = {"bytes": ERASE_BYTES, "sha256": sha(data)}
            elif kind == "POST_IMAGE":
                full_bytes(data)
                require(data == self.expected, "Exact full fresh expected image mismatch")
                self._post_images.append(data)
                evidence = {"bytes": len(data), "sha256": sha(data)}
            elif kind == "FINAL_HOST_JOURNAL":
                require(type(data) is bytes and data == self.journal_snapshot(), "Host journal changed/truncated/replayed")
                require(self._commits == 1 and len(self._pages) == PAGE_COUNT and
                        self._post_images == [self.expected, self.expected], "Incomplete verification")
                self.state = "VERIFIED_HOLD"
                evidence = {"host_journal_sha256": sha(data)}
            elif kind == "RESET_SYMBOLIC":
                require(self.state == "VERIFIED_HOLD" and self._resets == 0 and
                        type(data) is bytes and not data, "Reset gate/no arguments/no repeat")
                self._resets = 1
                self.state = "SYMBOLIC_RESET_CONSUMED"
                evidence = {"symbolic_only": True}
            else:
                raise Refused("Unknown contract event")
            self._journal.append({"sequence": self._index, "event": event, "evidence": evidence})
            self._index += 1
        except Exception:
            self.failed = True
            self.state = "UNCERTAIN_STOP"
            raise
