"""Read one wide 384-byte AE10 value from the pinned GK10; default is offline.

No scan, pairing, GATT write, subscription, authentication, vendor-command or
OTA API is implemented. This reader does not install diagnostic firmware.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import struct
from types import SimpleNamespace
import uuid

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[2]
IDENTITY_FILE = RESEARCH / "photos/identity/cached-bluetooth-controller-identity.json"
IDENTITY_SHA256 = "8596245fb5581c1a294e9c5e6cabcda33898e58348dc7c31e93ae6e083f7fc25"
SERVICES_FILE = RESEARCH / "no-adapter-20261020/ble-services-20261019T221144524024Z.json"
SERVICES_SHA256 = "f60763b4a0de9e4398aedef540d4cefa7b967ec303cb2a54ad0442f9bc25108f"
FIELD_MAP_SOURCE = RESEARCH / "battery-discharge-20261024/retained-snapshot/decode_capture.py"
FIELD_MAP_SOURCE_SHA256 = "54ed7e758ca2ae48e9fa93da04bf23b129a60e17d79f4983c551515ff3827722"
EXPECTED_NAME = "Lenovo GK10 Lite"
def _local_device(key):
    """This unit's identifiers live in local/device.json (never committed); see local/device.example.json."""
    import json
    p = Path(__file__).resolve().parents[4] / "local" / "device.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError):
        return None


EXPECTED_ADDRESS = int(_local_device("bt_address_hex") or "0", 16)   # local/device.json
REGISTRY_PATH = "SYSTEM\\CurrentControlSet\\Services\\BTHPORT\\Parameters\\Devices\\" + (_local_device("bt_address_hex") or "").lower()
DIAGNOSTIC_SERVICE = uuid.UUID("0000ae30-0000-1000-8000-00805f9b34fb")
DIAGNOSTIC_CHARACTERISTIC = uuid.UUID("0000ae10-0000-1000-8000-00805f9b34fb")
SERVICE_HANDLE = 0x50
# The saved WinRT characteristic handle is the declaration, not the ATT value.
CHARACTERISTIC_HANDLE = 0x5E
ATT_VALUE_HANDLE = 0x5F
CHARACTERISTIC_PROPERTIES = 10
PAYLOAD_BASE = 0x7570
PAYLOAD_LENGTH = 384
# (output name, RAM address, little-endian struct format, retained decoder name)
# Read only these known fields; preserve every other byte solely in payload_hex.
FIELD_MAP = (
    ("connection_mode_raw", 0x7576, "B", "connection_mode_raw"),
    ("target_percent_raw", 0x7578, "B", "target_percent"),
    ("sample_count_raw", 0x758B, "B", "sample_count"),
    ("smoothing_count_raw", 0x758E, "B", "smoothing_count"),
    ("producer_counter_raw", 0x75BA, "B", "producer_counter"),
    ("adc_reference_raw", 0x75E0, "H", "adc_reference_raw"),
    ("adc_last_hardware_result_raw", 0x75E2, "H", "adc_last_hardware_result_raw"),
    ("restored_percent_raw", 0x75FE, "B", "restored_percent"),
    ("initialization_holdoff_raw", 0x7602, "H", "initialization_holdoff"),
    ("report_guard_raw", 0x7606, "H", "report_guard"),
    ("irq_startup_holdoff_raw", 0x761E, "H", "irq_startup_holdoff"),
    ("latest_main_sample_calibrated_accessor_units", 0x76C8, "I", "latest_main_sample_accessor_units"),
    ("sample_accumulator_calibrated_accessor_units_sum", 0x76CC, "I", "sample_accumulator"),
    ("initialized_measurement_flag_raw", 0x76D0, "B", "initialized_measurement_flag"),
    ("low_input_flag_raw", 0x76D4, "B", "low_input_flag"),
    ("charge_direction_flag_raw", 0x76D8, "B", "charge_direction_flag"),
    ("direction_transition_latch_raw", 0x76DC, "B", "direction_transition_latch"),
)
TIMEOUTS = {"device": 8.0, "service": 10.0, "characteristic": 8.0, "read": 5.0}
INTERPRETATION_LIMIT = (
    "Latest sample is in calibrated accessor units, not established pack voltage "
    "or state of charge. The accumulator is an unnormalized sum of accessor "
    "samples. Flag bytes are preserved as raw integers. This RAM copy is not "
    "proven atomic or internally coherent: 384 bytes may span 18 ATT response "
    "fragments at MTU 23, with actual MTU/fragmentation unobserved. Count and sum "
    "may describe different instants; no average is calculated. Target is an "
    "internal target, not the reported percentage at RAM 4340, which is outside "
    "this export. Raw ADC cache slots, calibration trim and the internal VBAT "
    "array are also outside this export. One read does not identify a root cause "
    "or attest the firmware.")


class DiagnosticFirmwareNotPresent(ValueError):
    """The response matches the original four-zero-byte AE10 implementation."""


def checked_json(path, expected_hash):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise ValueError(f"Preserved evidence changed; stop for review: {path.name}")
    return json.loads(raw.decode("utf-8-sig"))


def preserved_identity():
    saved = checked_json(IDENTITY_FILE, IDENTITY_SHA256)
    if saved["registryPath"] != "Registry::HKEY_LOCAL_MACHINE\\" + REGISTRY_PATH:
        raise ValueError("Preserved registry target mismatch")
    values = saved["values"]
    if (values["VID"], values["PID"], values["Name"], values["LEName"]) != (
        0x1A2C, 0xB001, EXPECTED_NAME, EXPECTED_NAME
    ):
        raise ValueError("Preserved identity fields mismatch")
    return {
        "name": EXPECTED_NAME, "address_hex": f"{EXPECTED_ADDRESS:012X}",
        "source_sha256": IDENTITY_SHA256, "vid": "1A2C", "pid": "B001",
    }


def preserved_service_definition():
    saved = checked_json(SERVICES_FILE, SERVICES_SHA256)
    if saved["name"] != EXPECTED_NAME or saved["paired"] is not True:
        raise ValueError("Preserved service discovery identity mismatch")
    services = [s for s in saved["services"] if s["uuid"] == str(DIAGNOSTIC_SERVICE)]
    if len(services) != 1:
        raise ValueError("Preserved AE30 service missing or ambiguous")
    service = services[0]
    if service["attribute_handle"] != SERVICE_HANDLE or str(service["status"]) != "0":
        raise ValueError("Preserved AE30 service definition mismatch")
    chars = [c for c in service["characteristics"]
             if c["uuid"] == str(DIAGNOSTIC_CHARACTERISTIC)]
    if len(chars) != 1 or chars[0]["attribute_handle"] != CHARACTERISTIC_HANDLE or \
            chars[0]["properties"] != CHARACTERISTIC_PROPERTIES:
        raise ValueError("Preserved AE10 characteristic definition mismatch")
    return {
        "source_sha256": SERVICES_SHA256,
        "service_uuid": str(DIAGNOSTIC_SERVICE), "service_handle_hex": "0050",
        "characteristic_uuid": str(DIAGNOSTIC_CHARACTERISTIC),
        "winrt_characteristic_declaration_handle_hex": "005E",
        "diagnostic_att_value_handle_hex": "005F",
        "characteristic_properties": CHARACTERISTIC_PROPERTIES,
    }


def field_map_provenance():
    # Read as data, never import or execute the earlier capture/decoder workflow.
    if hashlib.sha256(FIELD_MAP_SOURCE.read_bytes()).hexdigest() != FIELD_MAP_SOURCE_SHA256:
        raise ValueError("Retained decoder field-map source changed; stop for review")
    return {
        "source_relative_to_research": str(FIELD_MAP_SOURCE.relative_to(RESEARCH)).replace("\\", "/"),
        "source_sha256": FIELD_MAP_SOURCE_SHA256,
        "mapping_basis": "RAM addresses and integer widths inspected in the pinned retained decoder",
        "payload_base_hex": "7570", "payload_end_exclusive_hex": "76F0",
        "fields": [
            {"name": name, "ram_address_hex": f"{address:04X}",
             "payload_offset": address - PAYLOAD_BASE,
             "type": {"B": "uint8", "H": "uint16_le", "I": "uint32_le"}[fmt],
             "source_field": source_name}
            for name, address, fmt, source_name in FIELD_MAP
        ],
    }


def verify_current_registry():
    # This local registry read is only reached in the explicitly gated live path.
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, REGISTRY_PATH, 0, winreg.KEY_READ) as key:
        actual = tuple(winreg.QueryValueEx(key, item)[0] for item in ("VID", "PID"))
        if actual != (0x1A2C, 0xB001):
            raise ValueError("Current Windows pairing identity mismatch")


def live_api():
    # No WinRT or Bluetooth imports occur on default invocation or fake-API tests.
    from winrt.windows.devices.bluetooth import (
        BluetoothLEDevice, BluetoothCacheMode, BluetoothConnectionStatus,
    )
    from winrt.windows.devices.bluetooth.genericattributeprofile import (
        GattCommunicationStatus, GattCharacteristicProperties,
    )
    return SimpleNamespace(
        open_device=BluetoothLEDevice.from_bluetooth_address_async,
        uncached=BluetoothCacheMode.UNCACHED,
        success=GattCommunicationStatus.SUCCESS,
        connected=BluetoothConnectionStatus.CONNECTED,
        read_property=GattCharacteristicProperties.READ,
    )


def decode_payload(payload: bytes):
    if payload == b"\x00" * 4:
        raise DiagnosticFirmwareNotPresent(
            "Original four-zero-byte AE10 response: diagnostic firmware not present")
    if len(payload) != PAYLOAD_LENGTH:
        raise ValueError(f"Wide AE10 diagnostic payload must be exactly 384 bytes; received {len(payload)}")
    return {name: struct.unpack_from("<" + fmt, payload, address - PAYLOAD_BASE)[0]
            for name, address, fmt, _source_name in FIELD_MAP}


def status_record(response):
    record = {"status": int(response.status)}
    protocol_error = getattr(response, "protocol_error", None)
    if protocol_error is not None:
        record["protocol_error"] = int(protocol_error)
    return record


async def observe(api, timeouts=None):
    """One exact-service discovery, one exact-characteristic discovery, one read.

    The supplied API allows offline tests. The CLI alone provides the live gate.
    No retries or attempts to connect an initially disconnected device are made.
    """
    limits = TIMEOUTS if timeouts is None else timeouts
    result = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "one uncached wide AE10 diagnostic RAM read",
        "cache_mode_requested": "UNCACHED", "gatt_value_read_attempts": 0,
        "explicit_gatt_writes": 0, "subscriptions": 0, "vendor_commands": 0,
        "timeouts_seconds": dict(limits),
        "payload_schema": "ae10-ram-7570-76f0-wide-v1", "expected_payload_bytes": PAYLOAD_LENGTH,
        "ram_start_hex": "7570", "ram_end_exclusive_hex": "76F0",
        "interpretation_limit": INTERPRETATION_LIMIT,
    }
    device = None
    services = []
    try:
        device = await asyncio.wait_for(api.open_device(EXPECTED_ADDRESS), limits["device"])
        if device is None:
            result["result"] = "device_context_unavailable"
            return result
        if device.bluetooth_address != EXPECTED_ADDRESS or device.name != EXPECTED_NAME:
            result["result"] = "live_device_identity_mismatch_no_gatt_request"
            return result
        result["paired"] = bool(device.device_information.pairing.is_paired)
        result["connection_status"] = int(device.connection_status)
        if not result["paired"]:
            result["result"] = "not_already_paired_no_gatt_request"
            return result
        if device.connection_status != api.connected:
            result["result"] = "not_connected_no_gatt_request"
            return result
        found = await asyncio.wait_for(
            device.get_gatt_services_for_uuid_with_cache_mode_async(DIAGNOSTIC_SERVICE, api.uncached),
            limits["service"])
        # Retain and dispose every returned service even on a failed operation.
        services = list(found.services)
        result["service_discovery"] = status_record(found)
        if found.status != api.success:
            result["result"] = "diagnostic_service_discovery_failed"
            return result
        if len(services) != 1 or services[0].uuid != DIAGNOSTIC_SERVICE or \
                int(services[0].attribute_handle) != SERVICE_HANDLE:
            result["result"] = "missing_ambiguous_or_wrong_diagnostic_service"
            return result
        service = services[0]
        result["service_handle"] = int(service.attribute_handle)
        found_chars = await asyncio.wait_for(
            service.get_characteristics_for_uuid_with_cache_mode_async(
                DIAGNOSTIC_CHARACTERISTIC, api.uncached), limits["characteristic"])
        result["characteristic_discovery"] = status_record(found_chars)
        if found_chars.status != api.success:
            result["result"] = "diagnostic_characteristic_discovery_failed"
            return result
        chars = list(found_chars.characteristics)
        if len(chars) != 1 or chars[0].uuid != DIAGNOSTIC_CHARACTERISTIC or \
                int(chars[0].attribute_handle) != CHARACTERISTIC_HANDLE:
            result["result"] = "missing_ambiguous_or_wrong_diagnostic_characteristic"
            return result
        char = chars[0]
        properties = int(char.characteristic_properties)
        result["winrt_characteristic_declaration_handle"] = int(char.attribute_handle)
        result["att_value_handle_expected_from_firmware"] = ATT_VALUE_HANDLE
        result["characteristic_properties"] = properties
        if properties != CHARACTERISTIC_PROPERTIES or not properties & api.read_property:
            result["result"] = "diagnostic_characteristic_properties_mismatch"
            return result
        result["gatt_value_read_attempts"] = 1
        read = await asyncio.wait_for(
            char.read_value_with_cache_mode_async(api.uncached), limits["read"])
        result["value_read"] = status_record(read)
        if read.status != api.success:
            result["result"] = "diagnostic_read_failed"
            return result
        payload = bytes(read.value)
        result["payload_hex"] = payload.hex()
        result["payload_bytes"] = len(payload)
        result["decoded"] = decode_payload(payload)
        result["result"] = "uncached_diagnostic_read_completed"
    except DiagnosticFirmwareNotPresent as exc:
        result["result"] = "diagnostic_firmware_not_present"
        result["error"] = str(exc)
    except asyncio.TimeoutError:
        result["result"] = "timeout_no_retry"
    except Exception as exc:
        result["result"] = "read_failed_no_retry"
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        cleanup_errors = []
        closed_ids = set()
        for obj in [*services, *([device] if device is not None else [])]:
            if id(obj) in closed_ids:
                continue
            closed_ids.add(id(obj))
            try:
                obj.close()
            except Exception as exc:
                cleanup_errors.append(f"{type(exc).__name__}: {exc}")
        if cleanup_errors:
            result["cleanup_errors"] = cleanup_errors
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-once", action="store_true", help="Explicitly enable one live AE10 read")
    parser.add_argument("--bt-mode-confirmed", action="store_true",
                        help="Record current owner confirmation of BT mode and Windows connection")
    parser.add_argument("--usb-unplugged-confirmed", action="store_true",
                        help="Record current owner confirmation that USB is unplugged")
    args = parser.parse_args(argv)
    if args.read_once and not (args.bt_mode_confirmed and args.usb_unplugged_confirmed):
        parser.error("Live read requires both --bt-mode-confirmed and --usb-unplugged-confirmed")
    # Hash-pinned local evidence is checked before any registry or WinRT access.
    try:
        identity = preserved_identity()
        definition = preserved_service_definition()
        field_map = field_map_provenance()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"result": "offline_preflight_failed", "device_contacted": False,
                          "error": f"{type(exc).__name__}: {exc}"}, indent=2))
        return 2
    if not args.read_once:
        print(json.dumps({
            "mode": "offline_plan_only", "device_contacted": False,
            "target": identity, "gatt_definition": definition,
            "field_map_provenance": field_map,
            "live_read_preconditions": (
                "Current owner confirmation of unplugged USB and BT mode; "
                "exact saved device already paired and connected in Windows"),
            "planned_operations": (
                "Uncached AE30 discovery, uncached AE10 discovery, one uncached AE10 value read"),
            "required_live_flags": ["--read-once", "--bt-mode-confirmed", "--usb-unplugged-confirmed"],
            "interpretation_limit": INTERPRETATION_LIMIT,
        }, indent=2))
        return 0
    try:
        verify_current_registry()
        api = live_api()
    except Exception as exc:
        print(json.dumps({"result": "live_preflight_failed_no_device_contact", "device_contacted": False,
                          "error": f"{type(exc).__name__}: {exc}"}, indent=2))
        return 2
    result = asyncio.run(observe(api))
    result["target"] = identity
    result["gatt_definition"] = definition
    result["field_map_provenance"] = field_map
    result["owner_bt_mode_confirmed"] = True
    result["owner_usb_unplugged_confirmed"] = True
    result["reader_source_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    output = HERE / ("observation-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json")
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps(result, indent=2))
    print(f"Saved: {output}")
    return 0 if result["result"] == "uncached_diagnostic_read_completed" and \
        not result.get("cleanup_errors") else 2


if __name__ == "__main__":
    raise SystemExit(main())
