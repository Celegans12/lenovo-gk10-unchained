"""Explicit, serialized HID operations for normal GK10 configuration only.

Imports perform no HID enumeration/open/read/write. hidapi is imported lazily.
The API is intentionally not a generic report writer. Native paths never appear
in public device records or routine errors. All tests replace the HID API.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import importlib
import json
import threading
import time

import protocol

def _local_device(key):
    """This unit's identifiers live in local/device.json (never committed); see local/device.example.json."""
    import json
    from pathlib import Path as _P
    p = _P(__file__).resolve().parents[1] / "local" / "device.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError):
        return None



VID = 0x1A2C
USB_PID = 0xB001
RECEIVER_PID = 0x8FFF
RECEIVER_SERIAL = _local_device("receiver_serial")
_IO_LOCK = threading.Lock()
_STATUS_TIMEOUT_MS = 1000
_STATUS_MAX_READS = 8


class TransportError(RuntimeError):
    """Discovery, identity, handle or status error; no automatic retry."""


class PartialWriteError(TransportError):
    """A report may have reached the device; stop the whole group."""

    def __init__(self, completed_reports, total_reports):
        self.completed_reports = completed_reports
        self.total_reports = total_reports
        self.attempted_reports = completed_reports + 1
        super().__init__(
            f"Stopped after {completed_reports} of {total_reports} complete host writes. "
            "The next write was partial or uncertain and was not retried. "
            "Settings may be partially changed; inspect the device before trying again."
        )


def _get_hid_api():
    try:
        return importlib.import_module("hid")
    except ImportError as exc:
        raise TransportError("The required hidapi runtime is unavailable.") from exc


def _qualified(entry):
    """Reject sibling devices sharing VID/PID, keyboard/mouse collections, and
    incomplete metadata. Exact interface/usage evidence: live-hid-inventory.json.
    """
    if not isinstance(entry, dict):
        return False
    if (entry.get("vendor_id") != VID or entry.get("product_id") not in (USB_PID, RECEIVER_PID)
            or entry.get("usage_page") != 0xFF02 or entry.get("usage") != 2
            or entry.get("interface_number") != 0):
        return False
    if type(entry.get("path")) is not bytes or not entry["path"]:
        return False
    if entry["product_id"] == RECEIVER_PID and entry.get("serial_number") != RECEIVER_SERIAL:
        return False
    return entry.get("serial_number") is None or type(entry.get("serial_number")) is str


def _identifier(entry):
    identity = json.dumps([entry["vendor_id"], entry["product_id"], entry.get("serial_number") or "",
                           entry["usage_page"], entry["usage"], entry["interface_number"]]).encode("ascii")
    return "gk10-" + hashlib.sha256(identity + b"\x00" + entry["path"]).hexdigest()[:24]


def _entries(api):
    try:
        found = api.enumerate(VID, 0)
    except Exception as exc:
        raise TransportError("HID metadata discovery failed; no device was opened.") from exc
    result = {}
    for entry in found:
        if _qualified(entry):
            result[_identifier(entry)] = dict(entry)
    return result


def _public(device_id, entry):
    receiver = entry["product_id"] == RECEIVER_PID
    return {"id": device_id, "name": "GK10 Lite 98 " + ("receiver" if receiver else "USB"),
            "transport": "receiver" if receiver else "usb", "vid": VID,
            "pid": entry["product_id"], "serial": entry.get("serial_number") or ""}


def discover():
    """Enumerate metadata only; never open a handle or send a report."""
    with _IO_LOCK:
        return [_public(key, value) for key, value in sorted(_entries(_get_hid_api()).items())]


def _resolve(api, device_id):
    if type(device_id) is not str or not device_id.startswith("gk10-"):
        raise TransportError("Choose a device from a fresh discovery result.")
    entry = _entries(api).get(device_id)
    if entry is None:
        raise TransportError("The selected GK10 device is absent or its identity changed. Discover devices again.")
    return entry


@contextmanager
def _open_verified(api, device_id):
    entry = _resolve(api, device_id)
    device = None
    try:
        device = api.device()
        device.open_path(entry["path"])
        # Re-enumeration checks VID/PID/interface/usage/serial after opening the
        # exact path. hidapi0.15.0 has no get_device_info method on this binding.
        current = _resolve(api, device_id)
        if current["path"] != entry["path"]:
            raise TransportError("The selected device changed during open; nothing was sent.")
        if entry["product_id"] == RECEIVER_PID:
            if device.get_serial_number_string() != RECEIVER_SERIAL:
                raise TransportError("Receiver serial verification failed; nothing was sent.")
    except TransportError:
        if device is not None:
            try:
                device.close()
            except Exception:
                pass
        raise
    except Exception as exc:
        if device is not None:
            try:
                device.close()
            except Exception:
                pass
        raise TransportError("The selected device could not be opened and verified; nothing was sent.") from exc
    try:
        yield device, entry
    finally:
        try:
            device.close()
        except Exception:
            # Do not mask a write error or imply that close changes whether a
            # completed write was acknowledged (none of these settings are).
            pass


def _write_once(device, report, completed, total):
    try:
        count = device.write(report)
    except Exception as exc:
        raise PartialWriteError(completed, total) from exc
    if type(count) is not int or count != len(report):
        raise PartialWriteError(completed, total)


def send_plan(device_id, plan):
    """Validate and send each packet exactly once; stop on uncertain completion."""
    reports, delays = protocol.validate_plan(plan)
    with _IO_LOCK:
        with _open_verified(_get_hid_api(), device_id) as (device, _):
            for completed, (report, delay) in enumerate(zip(reports, delays)):
                _write_once(device, report, completed, len(reports))
                if delay:
                    time.sleep(delay / 1000)
    return {"status": "sent_unacknowledged", "report_count": len(reports),
            "message": f"{len(reports)} host writes completed. Device acceptance and persistence are unverified."}


def parse_status(report):
    """Decode exact-target fields only, accepting HID buffers with/without ID00.

    Exact app19AD8..19C0C fills only header/opcode/battery/link. The remaining
    bytes are zero-filled; charging/version meanings from sibling devices are
    not applied here. Input snapshots cannot acknowledge a settings plan.
    """
    try:
        report = bytes(report)
    except (ValueError, TypeError) as exc:
        raise TransportError("Malformed status bytes.") from exc
    if len(report) == 65 and report[0] == 0:
        payload = report[1:]
    elif len(report) == 64:
        payload = report
    else:
        raise TransportError("A status reply must be a complete 64/65-byte HID report.")
    if payload[:5] != bytes.fromhex("AA55CC330E"):
        raise TransportError("The input report is not a GK10 command 0E status reply.")
    battery = payload[5]
    if battery > 100:
        raise TransportError("The status reply contains an invalid battery percentage.")
    return {"battery_percent": battery, "link_raw": payload[6], "charging_raw": payload[7],
            "charging": None, "raw_hex": report.hex(), "source": "live",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "warnings": ["Charging is unknown: this firmware does not establish a charging field in command 0E.",
                         "A status reply is not a settings acknowledgement or a guaranteed fresh battery measurement."]}


def read_status(device_id):
    """Send only read-only query0E once, then read for at most1000ms/eight frames."""
    report = protocol.compile_action("status", {})["reports"][0]
    with _IO_LOCK:
        with _open_verified(_get_hid_api(), device_id) as (device, entry):
            _write_once(device, report, 0, 1)
            deadline = time.monotonic() + _STATUS_TIMEOUT_MS / 1000
            for _ in range(_STATUS_MAX_READS):
                remaining = int((deadline - time.monotonic()) * 1000)
                if remaining <= 0:
                    break
                try:
                    data = device.read(65, timeout_ms=remaining)
                except Exception as exc:
                    raise TransportError("Status read failed after one query; it was not retried.") from exc
                if not data:
                    break
                try:
                    parsed = parse_status(data)
                except TransportError:
                    continue
                parsed["transport"] = "receiver" if entry["product_id"] == RECEIVER_PID else "usb"
                return parsed
    raise TransportError("No valid command 0E reply arrived within the bounded read; the query was not retried.")
