"""Narrow Windows BR23 acquisition transport. Import and --plan never touch a device.

Live acquisition is pinned to the reviewed QE-bypass helper and this USB instance.
No generic CDB CLI. The first page requires operator review before two full reads.
"""
from __future__ import annotations

import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import queue
import struct
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from datetime import datetime, timezone

DEVICE = r"\\.\D:"
PHYSICAL_DEVICE = r"\\.\PhysicalDrive1"
DISK_INSTANCE = r"USBSTOR\DISK&VEN_BR23&PROD_UBOOT1.00&REV_1.00\6&234B13D3&0"
USB_INSTANCE = r"USB\VID_4C4A&PID_2342\5&9D65A2E&0&5"
LOADER_SHA256 = "9b93bd58058519da099eb1fedcbff0d9017ed98e659c739084c78a6e9df413ea"
LOADER_SIZE = 11264
LOADER_ADDRESS = 0x12000
LOADER_ARGUMENT = 0x0001
UPLOAD_BLOCK = 512
READ_BLOCK = 256
# Exact two-byte QE-bypass patch reviewed in ../br23-helper-side-effect-review/.
# This is bounded static evidence, not a guarantee for every silicon revision.
LOADER_AUDIT_APPROVED = True

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
IOCTL_SCSI_PASS_THROUGH_DIRECT = 0x4D014
IOCTL_SCSI_GET_ADDRESS = 0x41018
IOCTL_STORAGE_GET_DEVICE_NUMBER = 0x2D1080
DATA_OUT, DATA_IN = 0, 1
U8, U16, U32 = C.c_uint8, C.c_uint16, C.c_uint32


class Refused(RuntimeError):
    pass


class SPTD(C.Structure):
    _fields_ = [
        ("Length", U16), ("ScsiStatus", U8), ("PathId", U8),
        ("TargetId", U8), ("Lun", U8), ("CdbLength", U8),
        ("SenseInfoLength", U8), ("DataIn", U8),
        ("DataTransferLength", U32), ("TimeOutValue", U32),
        ("DataBuffer", C.c_void_p), ("SenseInfoOffset", U32),
        ("Cdb", U8 * 16),
    ]


class Packet(C.Structure):
    _fields_ = [("sptd", SPTD), ("sense", U8 * 32)]


class SCSIAddress(C.Structure):
    _fields_ = [("Length", U32), ("PortNumber", U8), ("PathId", U8),
                ("TargetId", U8), ("Lun", U8)]


class StorageDeviceNumber(C.Structure):
    _fields_ = [("DeviceType", U32), ("DeviceNumber", U32), ("PartitionNumber", U32)]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def crc16(data: bytes) -> int:
    """CRC-16/XMODEM: polynomial 0x1021, initial zero, no reflection/XOR."""
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
    return crc


def cdb16(prefix: bytes) -> bytes:
    if len(prefix) > 16:
        raise Refused("Oversized command")
    return prefix.ljust(16, b"\xFF")


INQUIRY = bytes.fromhex("12 00 00 00 24 00")
ID_COMMANDS = tuple(cdb16(bytes([0xFC, sub])) for sub in (0x0A, 0x0B))


def validate_loader(path: Path, supplied_hash: str) -> bytes:
    if supplied_hash.lower() != LOADER_SHA256:
        raise Refused("Explicit loader hash does not match the pinned BR23 helper")
    data = path.read_bytes()
    if len(data) != LOADER_SIZE or digest(data) != LOADER_SHA256:
        raise Refused("Loader bytes differ from the pinned 11264-byte helper")
    return data


class Policy:
    """Closed state machine checked immediately before every SCSI command.

    Upload payloads must be exact consecutive slices of the pinned helper.
    Neither an arbitrary RAM address nor an arbitrary byte payload is accepted.
    """
    def __init__(self, loader: bytes | None = None):
        if loader is not None and (len(loader) != LOADER_SIZE or digest(loader) != LOADER_SHA256):
            raise Refused("Unpinned loader")
        self.loader = loader
        self.inquired = False
        self.uploaded = 0
        self.verified = 0
        self.jumped = False
        self.id_index = 0
        self.flash_capacity = 0
        self.jedec = b""
        self.online_id = None

    def upload_command(self) -> tuple[bytes, bytes]:
        if self.loader is None or self.uploaded >= len(self.loader):
            raise Refused("No pending loader slice")
        chunk = self.loader[self.uploaded:self.uploaded + UPLOAD_BLOCK]
        command = cdb16(b"\xFB\x06" + struct.pack(">IH", LOADER_ADDRESS + self.uploaded, len(chunk))
                        + b"\0" + struct.pack("<H", crc16(chunk)))
        return command, chunk

    @staticmethod
    def jump_command() -> bytes:
        return cdb16(b"\xFB\x08" + struct.pack(">IH", LOADER_ADDRESS, LOADER_ARGUMENT))

    def verify_command(self) -> bytes:
        if self.jumped or self.uploaded - self.verified != UPLOAD_BLOCK:
            raise Refused("No exact uploaded RAM block awaiting verification")
        return cdb16(b"\xFD\x07" + struct.pack(">IH", LOADER_ADDRESS + self.verified, UPLOAD_BLOCK))

    def validate(self, command: bytes, direction: int, size: int, payload: bytes) -> None:
        if command == INQUIRY and direction == DATA_IN and size == 36 and not payload:
            return
        if not LOADER_AUDIT_APPROVED:
            raise Refused("Loader and flash commands are disabled pending independent audit")
        if not self.inquired or self.loader is None:
            raise Refused("Verified INQUIRY and pinned loader are required")
        if not self.jumped and self.uploaded == self.verified and self.uploaded < LOADER_SIZE:
            expected, data = self.upload_command()
            if command == expected and direction == DATA_OUT and size == len(data) and payload == data:
                return
        if not self.jumped and self.uploaded - self.verified == UPLOAD_BLOCK:
            if command == self.verify_command() and direction == DATA_IN and size == UPLOAD_BLOCK and not payload:
                return
        if not self.jumped and self.uploaded == self.verified == LOADER_SIZE:
            if command == self.jump_command() and direction == DATA_IN and size == 16 and not payload:
                return
        if self.jumped and self.id_index < len(ID_COMMANDS):
            if command == ID_COMMANDS[self.id_index] and direction == DATA_IN and size == 16 and not payload:
                return
        if self.jumped and self.id_index == len(ID_COMMANDS) and self.flash_capacity:
            if len(command) == 16 and command[:2] == b"\xFD\x05" and command[8:] == b"\xFF" * 8:
                address, count = struct.unpack(">IH", command[2:8])
                if direction == DATA_IN and not payload and size == count and 1 <= count <= READ_BLOCK:
                    if address + count <= self.flash_capacity:
                        return
        raise Refused("Command, state, direction, range, or exact payload is outside the allowlist")

    def accept(self, command: bytes, result: bytes, transferred: int) -> None:
        """Called only after Windows transport status/sense/length all pass."""
        if command == INQUIRY:
            identity = tuple(result[a:b].decode("ascii", errors="strict").strip()
                             for a, b in ((8, 16), (16, 32), (32, 36)))
            if identity != ("BR23", "UBOOT1.00", "1.00"):
                raise Refused(f"Unexpected INQUIRY identity: {identity!r}")
            self.inquired = True
        elif command[:2] == b"\xFB\x06":
            self.uploaded += transferred
        elif command[:2] == b"\xFD\x07":
            if result != self.loader[self.verified:self.uploaded]:
                raise Refused("Inactive RAM readback differs from the exact encrypted upload block")
            self.verified = self.uploaded
        else:
            if command[:2] != b"\xFD\x05" and result[:2] != command[:2]:
                raise Refused("Helper response opcode does not match; no compatibility fallback")
            if command[:2] == b"\xFB\x08":
                self.jumped = True
            elif command in ID_COMMANDS:
                if command[:2] == b"\xFC\x0A":
                    if result[2] not in (3, 0x16):
                        raise Refused("Helper did not identify SPI NOR flash")
                    self.online_id = int.from_bytes(result[4:8], "little")
                    if not 0 < self.online_id < 0xFFFFFF:
                        raise Refused("Unexpected online-device JEDEC ID")
                    self.jedec = self.online_id.to_bytes(3, "big")
                if command[:2] == b"\xFC\x0B":
                    # This helper's FC0B returns the online ID shifted right8.
                    # The complete JEDEC ID/density comes from FC0A bytes4..7 LE.
                    if self.online_id is None or int.from_bytes(result[2:5], "big") != self.online_id >> 8:
                        raise Refused("FC0B does not cross-check the FC0A online-device ID")
                    exponent = self.jedec[2]
                    if not 16 <= exponent <= 24:
                        raise Refused("Unexpected JEDEC capacity; review the raw ID before reading")
                    self.flash_capacity = 1 << exponent
                self.id_index += 1


def validate_identity(snapshot: dict) -> None:
    if snapshot.get("device", "").upper() != PHYSICAL_DEVICE.upper() or snapshot.get("index") != 1:
        raise Refused("PhysicalDrive1 mapping changed")
    if snapshot.get("pnp", "").upper() != DISK_INSTANCE.upper():
        raise Refused("Disk PnP instance differs from the captured GK10 BR23 UBOOT instance")
    if USB_INSTANCE.upper() not in [str(x).upper() for x in snapshot.get("ancestors", [])]:
        raise Refused("Exact USB VID_4C4A&PID_2342 parent instance is absent")
    if snapshot.get("size") not in (None, 0):
        raise Refused("Disk now reports real media; refusing changed device state")


def identity_snapshot() -> dict:
    """Windows metadata only. Fixed script; no user text is interpolated."""
    if sys.platform != "win32":
        raise Refused("Live operations require Windows")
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


def sense_info(raw: bytes) -> dict:
    if not raw or not any(raw):
        return {"key": 0, "asc": 0, "ascq": 0, "raw": raw.hex()}
    response = raw[0] & 0x7F
    if response in (0x70, 0x71) and len(raw) >= 14:
        return {"key": raw[2] & 15, "asc": raw[12], "ascq": raw[13], "raw": raw.hex()}
    if response in (0x72, 0x73) and len(raw) >= 4:
        return {"key": raw[1] & 15, "asc": raw[2], "ascq": raw[3], "raw": raw.hex()}
    raise Refused(f"Unrecognized sense data: {raw.hex()}")


def check_completion(status: int, actual: int, requested: int, sense: bytes) -> dict:
    parsed = sense_info(sense)
    if status != 0 or parsed["key"] or parsed["asc"] or parsed["ascq"]:
        raise Refused(f"SCSI failure: status={status:#x}, sense={parsed}")
    if actual != requested:
        raise Refused(f"Short/invalid transfer: requested={requested}, actual={actual}")
    return parsed


class WindowsTransport:
    def __init__(self, policy: Policy, journal):
        if sys.platform != "win32" or C.sizeof(C.c_void_p) != 8 or C.sizeof(SPTD) != 56:
            raise Refused("Requires 64-bit Windows Python and the expected 56-byte SPTD ABI")
        self.policy, self.journal, self.handle = policy, journal, None
        self.api = C.WinDLL("kernel32", use_last_error=True)
        self.api.CreateFileW.argtypes = [C.c_wchar_p, U32, U32, C.c_void_p, U32, U32, C.c_void_p]
        self.api.CreateFileW.restype = C.c_void_p
        self.api.DeviceIoControl.argtypes = [C.c_void_p, U32, C.c_void_p, U32,
                                            C.c_void_p, U32, C.POINTER(U32), C.c_void_p]
        self.api.DeviceIoControl.restype = C.c_int
        self.api.CloseHandle.argtypes = [C.c_void_p]
        self.api.CloseHandle.restype = C.c_int
        self.api.VirtualAlloc.argtypes = [C.c_void_p, C.c_size_t, U32, U32]
        self.api.VirtualAlloc.restype = C.c_void_p
        self.api.VirtualFree.argtypes = [C.c_void_p, C.c_size_t, U32]
        self.api.VirtualFree.restype = C.c_int

    def log(self, entry: dict) -> None:
        self.journal.write(json.dumps({"utc": datetime.now(timezone.utc).isoformat(), **entry}) + "\n")
        self.journal.flush()

    def __enter__(self):
        self.log({"identity_before_open": identity_snapshot()})
        self.handle = self.api.CreateFileW(DEVICE, GENERIC_READ | GENERIC_WRITE, 3, None, 3, 0, None)
        if self.handle == C.c_void_p(-1).value:
            self.handle = None
            raise C.WinError(C.get_last_error())
        try:
            number = StorageDeviceNumber()
            returned = U32()
            if not self.api.DeviceIoControl(self.handle, IOCTL_STORAGE_GET_DEVICE_NUMBER, None, 0,
                    C.byref(number), C.sizeof(number), C.byref(returned), None):
                raise C.WinError(C.get_last_error())
            if returned.value != C.sizeof(number) or number.DeviceType != 7 or number.DeviceNumber != 1:
                raise Refused("Opened D: handle does not map to physical disk 1")
            self.log({"opened_volume": DEVICE, "device_type": number.DeviceType,
                      "disk_number": number.DeviceNumber, "partition_number": number.PartitionNumber})
            self.log({"identity_after_open": identity_snapshot()})
            self.address = SCSIAddress()
            self.address.Length = C.sizeof(self.address)
            returned = U32()
            if not self.api.DeviceIoControl(self.handle, IOCTL_SCSI_GET_ADDRESS, None, 0,
                    C.byref(self.address), C.sizeof(self.address), C.byref(returned), None):
                raise C.WinError(C.get_last_error())
            if returned.value < C.sizeof(self.address):
                raise Refused("Incomplete SCSI address metadata")
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *args):
        if self.handle is not None:
            self.api.CloseHandle(self.handle)
            self.handle = None

    def command(self, cdb: bytes, direction: int, size: int, payload: bytes = b"") -> bytes:
        self.policy.validate(cdb, direction, size, payload)
        if self.handle is None:
            raise Refused("Transport is closed")
        # VirtualAlloc gives page/allocation-granularity-aligned storage for DMA.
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
            self.log({"send": cdb.hex(), "direction": direction, "requested": size,
                      "payload_sha256": digest(payload) if payload else None})
            ok = self.api.DeviceIoControl(self.handle, IOCTL_SCSI_PASS_THROUGH_DIRECT,
                    C.byref(packet), C.sizeof(packet), C.byref(packet), C.sizeof(packet),
                    C.byref(returned), None)
            error = C.get_last_error() if not ok else 0
            sense_length = int(p.SenseInfoLength)
            sense = bytes(packet.sense[:min(sense_length, 32)])
            result = C.string_at(buffer, min(int(p.DataTransferLength), size)) if direction == DATA_IN else b""
            self.log({"ok": bool(ok), "win32_error": error, "ioctl_bytes": returned.value,
                      "scsi_status": p.ScsiStatus, "actual": p.DataTransferLength,
                      "sense_hex": sense.hex(), "response_hex": result.hex()})
            if not ok:
                raise C.WinError(error)
            if returned.value < C.sizeof(SPTD) or returned.value > C.sizeof(packet):
                raise Refused("Invalid returned SPTD packet length")
            if sense_length > 32 or (any(sense) and returned.value < Packet.sense.offset + sense_length):
                raise Refused("Truncated/invalid returned sense buffer")
            check_completion(p.ScsiStatus, p.DataTransferLength, size, sense)
            self.policy.accept(cdb, result, size)
            return result
        finally:
            self.api.VirtualFree(buffer, 0, 0x8000)


def flash_command(address: int, size: int) -> bytes:
    return cdb16(b"\xFD\x05" + struct.pack(">IH", address, size))


def wait_for_review(transport: WindowsTransport, first_page: bytes, token: str) -> None:
    """Serial USB keepalive reads while only stdin uses a daemon thread."""
    lines = queue.Queue()
    def read_line():
        try:
            lines.put(sys.stdin.readline())
        except BaseException as error:
            lines.put(error)
    threading.Thread(target=read_line, daemon=True).start()
    print("REVIEW FIRST PAGE. To continue the two full reads, enter this exact token:", flush=True)
    print(token, flush=True)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            line = lines.get(timeout=0.5)
        except queue.Empty:
            reread = transport.command(flash_command(0, READ_BLOCK), DATA_IN, READ_BLOCK)
            if reread != first_page:
                raise Refused("First page changed while awaiting review")
            continue
        if not isinstance(line, str) or line.strip() != token:
            raise Refused("Review token absent or incorrect; full reads were not started")
        return
    raise Refused("First-page review timed out after 180 seconds")


def run(args) -> None:
    script_hash = digest(Path(__file__).read_bytes())
    plan = {"device": DEVICE, "physical_device": PHYSICAL_DEVICE,
            "disk_pnp": DISK_INSTANCE, "usb_parent": USB_INSTANCE,
            "action": args.action, "script_sha256": script_hash,
            "loader_sha256": LOADER_SHA256, "loader_audit_approved": LOADER_AUDIT_APPROVED}
    print(json.dumps(plan, indent=2))
    if not args.execute:
        print("PLAN ONLY: no Windows API, device enumeration, or device I/O performed.")
        return
    if args.script_sha256 is None or args.script_sha256.lower() != script_hash:
        raise Refused("Supply --script-sha256 with the reviewed script's exact SHA-256")
    loader = None
    if args.action != "inquiry":
        if not LOADER_AUDIT_APPROVED:
            raise Refused("Loader execution remains source-locked pending independent audit")
        if args.loader is None or args.loader_sha256 is None:
            raise Refused("Loader operations require --loader and --loader-sha256")
        loader = validate_loader(args.loader, args.loader_sha256)
    if args.action == "acquire" and args.output is None:
        raise Refused("Acquisition requires a new --output prefix")
    policy = Policy(loader)
    with ExitStack() as stack:
        # Reserve all destinations BEFORE opening the device or uploading anything.
        journal = stack.enter_context(args.journal.open("x", encoding="utf-8"))
        if args.action == "acquire":
            prefix = args.output
            first_path = prefix.with_name(prefix.name + ".first-page.bin")
            final_paths = [prefix.with_name(prefix.name + f".read{i}.bin") for i in (1, 2)]
            partial_paths = [p.with_name(p.name + ".partial") for p in final_paths]
            receipt_path = prefix.with_name(prefix.name + ".receipt.json")
            if any(p.exists() for p in [first_path, receipt_path, *final_paths, *partial_paths]):
                raise Refused("One or more acquisition destinations already exist")
            first_file = stack.enter_context(first_path.open("xb"))
            destinations = [stack.enter_context(p.open("xb")) for p in partial_paths]
            receipt_file = stack.enter_context(receipt_path.open("x", encoding="utf-8"))
        with WindowsTransport(policy, journal) as transport:
            inquiry = transport.command(INQUIRY, DATA_IN, 36)
            print("Verified BR23 UBOOT1.00 inquiry:", inquiry.hex())
            if args.action == "inquiry":
                return
            while policy.uploaded < LOADER_SIZE:
                cdb, chunk = policy.upload_command()
                transport.command(cdb, DATA_OUT, len(chunk), chunk)
                transport.command(policy.verify_command(), DATA_IN, UPLOAD_BLOCK)
            transport.command(policy.jump_command(), DATA_IN, 16)
            for cdb in ID_COMMANDS:
                print(cdb[:2].hex(), transport.command(cdb, DATA_IN, 16).hex())
            first_page = transport.command(flash_command(0, READ_BLOCK), DATA_IN, READ_BLOCK)
            repeated = transport.command(flash_command(0, READ_BLOCK), DATA_IN, READ_BLOCK)
            if first_page != repeated or len(set(first_page)) <= 1:
                raise Refused("First-page reads differ or are uniform; no full read started")
            first_file.write(first_page)
            first_file.flush()
            os.fsync(first_file.fileno())
            first_receipt = {"jedec": policy.jedec.hex(), "capacity": policy.flash_capacity,
                             "first_page_sha256": digest(first_page), "first_64_hex": first_page[:64].hex()}
            transport.log({"first_page_review": first_receipt})
            print(json.dumps(first_receipt, indent=2), flush=True)
            token = f"READ {policy.jedec.hex()} {policy.flash_capacity} {digest(first_page)}"
            wait_for_review(transport, first_page, token)
            hashes = []
            for run_index, destination in enumerate(destinations, 1):
                accumulator = hashlib.sha256()
                for address in range(0, policy.flash_capacity, READ_BLOCK):
                    data = transport.command(flash_command(address, READ_BLOCK), DATA_IN, READ_BLOCK)
                    if address == 0 and data != first_page:
                        raise Refused("Full-read first page differs from the reviewed page")
                    destination.write(data)
                    accumulator.update(data)
                    if (address + READ_BLOCK) % 65536 == 0:
                        print(f"Read {run_index}: {address + READ_BLOCK}/{policy.flash_capacity}", flush=True)
                destination.flush()
                os.fsync(destination.fileno())
                destination.close()
                hashes.append(accumulator.hexdigest())
            if hashes[0] != hashes[1]:
                raise Refused("Two full reads differ; partial files retained, no complete receipt")
            for partial, final in zip(partial_paths, final_paths):
                partial.rename(final)  # Windows refuses a pre-existing destination.
            receipt = {"outputs": [str(p.resolve()) for p in final_paths],
                       "size_each": policy.flash_capacity, "sha256_each": hashes,
                       "first_page": first_receipt, **plan}
            json.dump(receipt, receipt_file, indent=2)
            receipt_file.flush()
            os.fsync(receipt_file.fileno())
            transport.log({"completed": receipt})
            print(json.dumps(receipt, indent=2), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inquiry", "acquire"))
    parser.add_argument("--execute", action="store_true", help="Live I/O; omitted means offline plan only")
    parser.add_argument("--script-sha256")
    parser.add_argument("--loader", type=Path)
    parser.add_argument("--loader-sha256")
    parser.add_argument("--journal", type=Path, default=Path("br23-transport.jsonl"))
    parser.add_argument("--output", type=Path, help="New acquisition filename prefix; capacity comes from JEDEC")
    args = parser.parse_args()
    try:
        run(args)
    except (Refused, OSError, subprocess.SubprocessError, ValueError) as error:
        print(f"STOPPED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
