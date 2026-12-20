"""One standard, uncached GK10 Battery Level read; default is entirely offline.

No device scan, pairing, GATT write, subscription, vendor command or OTA call.
Live execution is reserved for a later owner-attended BT-mode observation.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import uuid

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[1]
IDENTITY_FILE = RESEARCH / "photos/identity/cached-bluetooth-controller-identity.json"
IDENTITY_SHA256 = "8596245fb5581c1a294e9c5e6cabcda33898e58348dc7c31e93ae6e083f7fc25"
EXPECTED_NAME = "Lenovo GK10 Lite"
def _local_device(key):
    """This unit's identifiers live in local/device.json (never committed); see local/device.example.json."""
    import json
    p = Path(__file__).resolve().parents[3] / "local" / "device.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError):
        return None


EXPECTED_ADDRESS = int(_local_device("bt_address_hex") or "0", 16)   # local/device.json
REGISTRY_PATH = "SYSTEM\\CurrentControlSet\\Services\\BTHPORT\\Parameters\\Devices\\" + (_local_device("bt_address_hex") or "").lower()
BATTERY_SERVICE = uuid.UUID("0000180f-0000-1000-8000-00805f9b34fb")
BATTERY_LEVEL = uuid.UUID("00002a19-0000-1000-8000-00805f9b34fb")
TIMEOUTS = {"device": 8.0, "service": 10.0, "characteristic": 8.0, "read": 5.0}


def preserved_identity():
    raw = IDENTITY_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != IDENTITY_SHA256:
        raise ValueError("Preserved identity file changed; stop for review")
    saved = json.loads(raw.decode("utf-8-sig"))
    if saved["registryPath"] != "Registry::HKEY_LOCAL_MACHINE\\" + REGISTRY_PATH:
        raise ValueError("Preserved registry target mismatch")
    values = saved["values"]
    if (values["VID"], values["PID"], values["Name"]) != (0x1A2C, 0xB001, EXPECTED_NAME):
        raise ValueError("Preserved identity fields mismatch")
    return {"name": EXPECTED_NAME, "address_hex": f"{EXPECTED_ADDRESS:012X}",
            "source_sha256": IDENTITY_SHA256, "vid": "1A2C", "pid": "B001"}


def verify_current_registry():
    # This is a local registry read. Never import previous scripts with live mains.
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, REGISTRY_PATH, 0, winreg.KEY_READ) as key:
        actual = tuple(winreg.QueryValueEx(key, item)[0] for item in ("VID", "PID"))
        if actual != (0x1A2C, 0xB001):
            raise ValueError("Current Windows pairing identity mismatch")


def live_api():
    # Lazy imports keep default invocation and unit tests free of Bluetooth APIs.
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


def decode_level(payload: bytes):
    if len(payload) != 1 or payload[0] > 100:
        raise ValueError("Battery Level must be exactly one byte in range 0..100")
    return payload[0]


def status_record(response):
    record = {"status": int(response.status)}
    protocol_error = getattr(response, "protocol_error", None)
    if protocol_error is not None:
        record["protocol_error"] = int(protocol_error)
    return record


async def observe(api, display_percent=None, timeouts=None):
    """Execute only three GATT read/discovery operations using the supplied API."""
    limits = TIMEOUTS if timeouts is None else timeouts
    result = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "one uncached standard Battery Level observation",
        "cache_mode_requested": "UNCACHED",
        "explicit_gatt_writes": 0, "subscriptions": 0, "vendor_commands": 0,
        "observed_display_percent": display_percent,
        "timeouts_seconds": dict(limits),
    }
    device = None
    services = []
    try:
        device = await asyncio.wait_for(api.open_device(EXPECTED_ADDRESS), limits["device"])
        if device is None:
            result["result"] = "device_context_unavailable"
            return result
        if device.bluetooth_address != EXPECTED_ADDRESS or device.name != EXPECTED_NAME:
            raise ValueError("Live device identity mismatch")
        result["paired"] = bool(device.device_information.pairing.is_paired)
        result["connection_status"] = int(device.connection_status)
        if not result["paired"]:
            result["result"] = "not_already_paired"
            return result
        if device.connection_status != api.connected:
            result["result"] = "not_connected_no_gatt_request"
            return result
        found = await asyncio.wait_for(
            device.get_gatt_services_for_uuid_with_cache_mode_async(BATTERY_SERVICE, api.uncached),
            limits["service"])
        # Close every returned service even if Windows reports a failed operation.
        services = list(found.services)
        result["service_discovery"] = status_record(found)
        if found.status != api.success:
            result["result"] = "battery_service_discovery_failed"
            return result
        if not services:
            result["result"] = "battery_service_not_exposed_in_this_discovery"
            return result
        if len(services) != 1 or services[0].uuid != BATTERY_SERVICE:
            result["result"] = "ambiguous_or_wrong_battery_service"
            return result
        service = services[0]
        result["service_handle"] = int(service.attribute_handle)
        found_chars = await asyncio.wait_for(
            service.get_characteristics_for_uuid_with_cache_mode_async(BATTERY_LEVEL, api.uncached),
            limits["characteristic"])
        result["characteristic_discovery"] = status_record(found_chars)
        if found_chars.status != api.success:
            result["result"] = "battery_characteristic_discovery_failed"
            return result
        chars = list(found_chars.characteristics)
        if not chars:
            result["result"] = "battery_characteristic_not_exposed_in_this_discovery"
            return result
        if len(chars) != 1 or chars[0].uuid != BATTERY_LEVEL:
            result["result"] = "ambiguous_or_wrong_battery_characteristic"
            return result
        char = chars[0]
        result["characteristic_handle"] = int(char.attribute_handle)
        result["characteristic_properties"] = int(char.characteristic_properties)
        if not char.characteristic_properties & api.read_property:
            result["result"] = "battery_characteristic_not_readable"
            return result
        read = await asyncio.wait_for(
            char.read_value_with_cache_mode_async(api.uncached), limits["read"])
        result["value_read"] = status_record(read)
        if read.status != api.success:
            result["result"] = "battery_read_failed"
            return result
        payload = bytes(read.value)
        result["value_hex"] = payload.hex()
        result["battery_percent_reported_by_gatt"] = decode_level(payload)
        result["result"] = "uncached_battery_read_completed"
        if display_percent is not None:
            result["same_as_observed_display"] = payload[0] == display_percent
        result["interpretation_limit"] = (
            "This is the firmware's GATT percentage, not a raw ADC reading or proof "
            "that the firmware updated its own battery state. One sample cannot "
            "prove battery accuracy, display causality, or that a patch will fix it.")
    except asyncio.TimeoutError:
        result["result"] = "timeout_no_retry"
    except Exception as exc:
        result["result"] = "read_failed_no_retry"
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        cleanup_errors = []
        for obj in [*services, *([device] if device is not None else [])]:
            try:
                obj.close()
            except Exception as exc:
                cleanup_errors.append(f"{type(exc).__name__}: {exc}")
        if cleanup_errors:
            result["cleanup_errors"] = cleanup_errors
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-once", action="store_true",
                        help="Perform the single live GATT read after the owner switches to BT")
    parser.add_argument("--bt-mode-confirmed", action="store_true",
                        help="Record the owner's current confirmation of BT mode and connection")
    parser.add_argument("--display-percent", type=int,
                        help="Optional display value observed at this same time; never inferred")
    args = parser.parse_args(argv)
    if args.display_percent is not None and not 0 <= args.display_percent <= 100:
        parser.error("--display-percent must be 0..100")
    if args.read_once and not args.bt_mode_confirmed:
        parser.error("Live read requires a current owner confirmation via --bt-mode-confirmed")
    identity = preserved_identity()
    if not args.read_once:
        print(json.dumps({
            "mode": "offline_plan_only", "device_contacted": False, "target": identity,
            "service": str(BATTERY_SERVICE), "characteristic": str(BATTERY_LEVEL),
            "live_read_preconditions": "Owner has switched to BT; Windows shows paired and connected",
            "planned_operations": "Uncached 180F discovery, uncached 2A19 discovery, one uncached read",
        }, indent=2))
        return 0
    verify_current_registry()
    result = asyncio.run(observe(live_api(), args.display_percent))
    result["target"] = identity
    result["owner_bt_mode_confirmed"] = True
    output = HERE / ("observation-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json")
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps(result, indent=2))
    print(f"Saved: {output}")
    return 0 if result["result"] == "uncached_battery_read_completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
