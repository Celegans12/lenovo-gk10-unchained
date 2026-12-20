"""Read-only, explicitly gated telemetry using the preserved exact BLE readers.

Importing this module performs no file reads, registry access or Bluetooth I/O.
Saved timestamps describe observation start, not receipt-save time or read end.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import struct
import threading
from types import ModuleType


ROOT = Path(__file__).resolve().parent.parent
WIDE_READER_PATH = ROOT / "research/battery-discharge-20261024/diagnostic-ae10-wide-offline/reader/read_ae10_once.py"
BATTERY_READER_PATH = ROOT / "research/safe-flash-20261020/ble-battery-observation/read_battery_once.py"
WIDE_READER_SHA256 = "be3326404ab97411612efb67375703d527ed05b862ed0fd8ff24c2457a8bd400"
BATTERY_READER_SHA256 = "e12846d8a03895f2c58bfbbee95e6cdcb3a1d3f5e43e366e11faec832619641d"
WIDE_OBSERVATION_DIR = WIDE_READER_PATH.parent
BATTERY_OBSERVATION_DIR = BATTERY_READER_PATH.parent
NEARBY_SECONDS = 30
MAX_SAVED_OBSERVATIONS = 2000
_LIVE_LOCK = threading.Lock()
_SUCCESS_WIDE = "uncached_diagnostic_read_completed"
_SUCCESS_BATTERY = "uncached_battery_read_completed"
def _local_device(key):
    """This unit's identifiers live in local/device.json (never committed); see local/device.example.json."""
    import json
    from pathlib import Path as _P
    p = _P(__file__).resolve().parents[1] / "local" / "device.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError):
        return None


_IDENTITY = {"name": "Lenovo GK10 Lite", "address_hex": _local_device("bt_address_hex"),
             "vid": "1A2C", "pid": "B001"}
_BASE_WARNINGS = [
    "Sensor samples are calibrated accessor units, not established battery voltage or state of charge.",
    "Internal target and restored percentages are not the reported Battery Level percentage.",
    "The 384-byte fragmented RAM snapshot is not proven atomic or internally coherent; no sample average is calculated.",
    "Idle counts and sleep intervals use different raw firmware clocks; wall-clock units are unresolved.",
    "Timestamps mark the start of each reader operation. Sequential reads are separate observations.",
]

# Independently checked in research/firmware-mods-20261024/power-wireless.md
# and GK10-Lite-98-app.disasm.txt (SHA e974cf8707014d9387b375f4445304d112ea037712a90488501c60420119fd70):
# brightness byte store 0x17D82; idle threshold/sleep dual32 store 0x17E16;
# sleep32 read 0x1DB14; idle32 read/increment/store 0x1FF4C..0x1FF5A.
EXTRA_FIELD_MAP = (
    ("brightness_raw", 0x757C, "B"),
    ("idle_threshold_raw", 0x76BC, "I"),
    ("sleep_interval_raw", 0x76C0, "I"),
    ("idle_counter_raw", 0x76E0, "I"),
)


def _payload(payload_hex):
    if not isinstance(payload_hex, str) or len(payload_hex) != 768:
        raise ValueError("Wide payload must contain exactly 384 bytes of hexadecimal data")
    try:
        payload = bytes.fromhex(payload_hex)
    except ValueError as exc:
        raise ValueError("Wide payload contains invalid hexadecimal data") from exc
    if len(payload) != 384:
        raise ValueError("Wide payload must contain exactly 384 bytes")
    return payload


def extra_fields(payload_hex):
    """Four evidence-backed raw fields; no time/voltage conversion or inference."""
    payload = _payload(payload_hex)
    return {name: struct.unpack_from("<" + fmt, payload, address - 0x7570)[0]
            for name, address, fmt in EXTRA_FIELD_MAP}


def _load_pinned(path, expected_hash, module_name):
    path = Path(path).resolve()
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != expected_hash:
        raise ValueError(f"Preserved reader changed; live access stopped: {path.name}")
    module = ModuleType(module_name)
    module.__file__ = str(path)
    module.__package__ = ""
    # Compile the checked bytes, never a possibly stale/unverified .pyc file.
    # __name__ remains non-main, so the original CLI and receipt writer do not run.
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module


def _load_readers():
    wide = _load_pinned(WIDE_READER_PATH, WIDE_READER_SHA256, "_gk10_pinned_wide_reader")
    battery = _load_pinned(BATTERY_READER_PATH, BATTERY_READER_SHA256, "_gk10_pinned_battery_reader")
    return wide, battery


def _parsed_time(value):
    if not isinstance(value, str):
        raise ValueError("Observation must have a recorded ISO timestamp")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Observation timestamp is invalid") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Observation timestamp must include a timezone")
    return result.astimezone(timezone.utc)


def _correct_identity(receipt):
    target = receipt.get("target")
    return isinstance(target, dict) and all(target.get(key) == value for key, value in _IDENTITY.items())


def _battery_percent(receipt):
    if not isinstance(receipt, dict) or receipt.get("result") != _SUCCESS_BATTERY:
        return None
    percent = receipt.get("battery_percent_reported_by_gatt")
    if type(percent) is not int or not 0 <= percent <= 100:
        return None
    if receipt.get("value_hex") != bytes([percent]).hex():
        return None
    return percent


def _normalize(wide_receipt, battery_receipt, wide_module, source):
    observed = _parsed_time(wide_receipt.get("captured_at_utc"))
    fields = {}
    warnings = list(_BASE_WARNINGS)
    if wide_receipt.get("result") == _SUCCESS_WIDE:
        if wide_receipt.get("payload_schema") != "ae10-ram-7570-76f0-wide-v1":
            raise ValueError("Unsupported diagnostic receipt schema")
        payload = _payload(wide_receipt.get("payload_hex"))
        # Derive again from the checked reader rather than trusting saved decoded values.
        fields.update(wide_module.decode_payload(payload))
        fields.update(extra_fields(wide_receipt["payload_hex"]))
    else:
        warnings.append("Diagnostic read did not complete: " + str(wide_receipt.get("result", "unknown")))
    reported = None
    candidate_percent = _battery_percent(battery_receipt)
    if battery_receipt is not None:
        try:
            battery_time = _parsed_time(battery_receipt.get("captured_at_utc"))
            delta = (battery_time - observed).total_seconds()
            if candidate_percent is not None and abs(delta) <= NEARBY_SECONDS:
                reported = candidate_percent
                fields["reported_timestamp"] = battery_time.isoformat()
                fields["reported_time_delta_seconds"] = delta
                warnings.append(f"Reported percentage is a separate standard Battery Level observation {abs(delta):.1f} seconds from this RAM snapshot.")
            elif candidate_percent is not None:
                warnings.append("Standard Battery Level timestamp is outside the 30-second pairing window; reported percentage is unknown for this snapshot.")
        except ValueError:
            warnings.append("Standard Battery Level timestamp is unavailable; reported percentage is unknown.")
        if battery_receipt.get("result") != _SUCCESS_BATTERY:
            warnings.append("Standard Battery Level read did not complete: " + str(battery_receipt.get("result", "unknown")))
    if reported is None:
        warnings.append("No nearby valid standard Battery Level observation; reported percentage is unknown.")
    for label, receipt in (("Diagnostic", wide_receipt), ("Battery Level", battery_receipt)):
        if receipt and receipt.get("cleanup_errors"):
            warnings.append(label + " reader reported cleanup errors: " + "; ".join(map(str, receipt["cleanup_errors"])))
    target = fields.get("target_percent_raw")
    if type(target) is not int or not 0 <= target <= 100:
        target = None
    return {"timestamp": observed.isoformat(), "source": source,
            "reported_percent": reported, "target_percent": target,
            "sensor_sample": fields.get("latest_main_sample_calibrated_accessor_units"),
            "direction": fields.get("charge_direction_flag_raw"),
            "sample_count": fields.get("sample_count_raw"),
            "smoothing_count": fields.get("smoothing_count_raw"),
            "reference": fields.get("adc_reference_raw"),
            "fields": fields, "warnings": warnings,
            "raw": {"wide": deepcopy(wide_receipt), "battery": deepcopy(battery_receipt)}}


async def _observe_sequence(wide, battery, provenance):
    wide_receipt = await wide.observe(wide.live_api())
    wide_receipt.update(provenance["wide"])
    battery_receipt = await battery.observe(battery.live_api())
    battery_receipt.update(provenance["battery"])
    return wide_receipt, battery_receipt


def read_once(confirm_bt: bool, confirm_unplugged: bool):
    """One sequential read per reader, after current confirmations and preflights.

    Call from the GUI worker. This does not scan, pair, subscribe, write GATT,
    install firmware, or write receipts into the preserved research folders.
    """
    if confirm_bt is not True or confirm_unplugged is not True:
        raise ValueError("A current BT-mode/Windows-connected confirmation and USB-unplugged confirmation are both required")
    if not _LIVE_LOCK.acquire(blocking=False):
        raise RuntimeError("A Bluetooth observation is already running")
    try:
        wide, battery = _load_readers()
        # Complete BOTH readers' local evidence checks before any registry/WinRT use.
        wide_identity = wide.preserved_identity()
        definition = wide.preserved_service_definition()
        field_map = wide.field_map_provenance()
        battery_identity = battery.preserved_identity()
        wide.verify_current_registry()
        battery.verify_current_registry()
        confirmations = {"owner_bt_mode_confirmed": True, "owner_usb_unplugged_confirmed": True}
        provenance = {
            "wide": {**confirmations, "target": wide_identity, "gatt_definition": definition,
                     "field_map_provenance": field_map, "reader_source_sha256": WIDE_READER_SHA256},
            "battery": {**confirmations, "target": battery_identity,
                        "reader_source_sha256": BATTERY_READER_SHA256},
        }
        wide_receipt, battery_receipt = asyncio.run(_observe_sequence(wide, battery, provenance))
        return _normalize(wide_receipt, battery_receipt, wide, "live")
    finally:
        _LIVE_LOCK.release()


def _read_receipts(directory):
    receipts = []
    # Bound in-memory receipt count. Filenames are capture dates in this reader.
    for path in sorted(Path(directory).glob("observation-*.json"))[-MAX_SAVED_OBSERVATIONS:]:
        try:
            if path.is_symlink() or path.stat().st_size > 256 * 1024:
                continue
            receipt = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(receipt, dict) or not _correct_identity(receipt):
                continue
            _parsed_time(receipt.get("captured_at_utc"))
            receipt["saved_receipt_path"] = str(path.resolve())
            receipts.append(receipt)
        except (OSError, ValueError, TypeError, RecursionError):
            continue
    return receipts


def saved_observations():
    """Return historical wide receipts, always labelled saved and never re-dated."""
    wide, _battery = _load_readers()
    battery_receipts = [item for item in _read_receipts(BATTERY_OBSERVATION_DIR)
                        if _battery_percent(item) is not None]
    observations = []
    for receipt in _read_receipts(WIDE_OBSERVATION_DIR):
        if receipt.get("reader_source_sha256") != WIDE_READER_SHA256:
            continue
        timestamp = _parsed_time(receipt["captured_at_utc"])
        nearby = [(abs((_parsed_time(item["captured_at_utc"]) - timestamp).total_seconds()), item)
                  for item in battery_receipts]
        nearby = [pair for pair in nearby if pair[0] <= NEARBY_SECONDS]
        paired = min(nearby, key=lambda pair: pair[0])[1] if nearby else None
        try:
            observations.append(_normalize(receipt, paired, wide, "saved"))
        except (ValueError, KeyError, TypeError, struct.error):
            continue
    return sorted(observations, key=lambda item: item["timestamp"])


def demo_observations():
    """Illustrative, deterministic data; no files or devices are consulted."""
    anchor = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    rows = []
    for index in range(12):
        percent = 86 - index
        rows.append({"timestamp": (anchor + timedelta(minutes=5 * index)).isoformat(),
                     "source": "demo", "reported_percent": percent, "target_percent": percent - 1,
                     "sensor_sample": 2810 - 9 * index, "direction": 0,
                     "sample_count": 8 + index, "smoothing_count": index % 3,
                     "reference": 338,
                     "fields": {"brightness_raw": 3, "idle_counter_raw": index * 750,
                                "idle_threshold_raw": 120000, "sleep_interval_raw": 900000},
                     "warnings": ["Illustrative demo values; not measured on a keyboard.", *_BASE_WARNINGS],
                     "raw": {"demo": True}})
    return rows
