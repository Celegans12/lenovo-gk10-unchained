"""Read only the paired GK10's standard Device Information service.

Default: local Windows device context/status only. --read requests the standard
Device Information service and its readable identity fields. No characteristic
writes, notification subscriptions, vendor requests, pairing, reset or OTA API.
Dependencies are isolated in ble-tools/.venv (WinRT projections from Bleak).
"""
import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import uuid
import winreg

from winrt.windows.devices.bluetooth import BluetoothLEDevice, BluetoothCacheMode
from winrt.windows.devices.bluetooth.genericattributeprofile import GattCommunicationStatus


HERE = Path(__file__).resolve().parent
STANDARD_FIELDS = {
    "2a23": "system_id",
    "2a25": "serial_number",
    "2a29": "manufacturer",
    "2a24": "model",
    "2a27": "hardware_revision",
    "2a26": "firmware_revision",
    "2a28": "software_revision",
    "2a50": "pnp_id",
}
DEVICE_INFO = uuid.UUID("0000180a-0000-1000-8000-00805f9b34fb")


def short_uuid(value):
    text = str(value).lower()
    return text[4:8] if text.startswith("0000") and text.endswith("-0000-1000-8000-00805f9b34fb") else text


def target_from_preserved_identity():
    # Bind to the already inspected target, not the first nearby BLE device.
    source = HERE.parent / "photos" / "identity" / "cached-bluetooth-controller-identity.json"
    saved = json.loads(source.read_text(encoding="utf-8-sig"))
    registry_path = saved["registryPath"].split("HKEY_LOCAL_MACHINE\\", 1)[1]
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, registry_path) as key:
        vid = winreg.QueryValueEx(key, "VID")[0]
        pid = winreg.QueryValueEx(key, "PID")[0]
        if (vid, pid) != (0x1A2C, 0xB001):
            raise RuntimeError("Preserved target registry identity no longer matches GK10")
    address = registry_path.rsplit("\\", 1)[1]
    if len(address) != 12:
        raise RuntimeError("Unexpected cached target Bluetooth address format")
    return int(address, 16)


async def collect(read):
    result = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "standard Device Information GATT reads" if read else "Windows Bluetooth device context only",
        "vendor_commands_sent": False,
        "characteristic_writes": False,
        "fields": {},
    }
    device = None
    service_objects = []
    try:
        device = await asyncio.wait_for(
            BluetoothLEDevice.from_bluetooth_address_async(target_from_preserved_identity()), 8
        )
        if device is None:
            raise RuntimeError("Windows could not obtain the preserved target device context")
        result["name"] = device.name
        result["connection_status"] = str(device.connection_status)
        result["paired"] = device.device_information.pairing.is_paired
        if device.name.strip().lower() != "lenovo gk10 lite":
            raise RuntimeError("Bluetooth name does not match the expected keyboard")
        if not read:
            return result
        if not result["paired"]:
            result["result"] = "pairing_required_before_live_read"
            return result
        services_result = await asyncio.wait_for(
            device.get_gatt_services_for_uuid_with_cache_mode_async(DEVICE_INFO, BluetoothCacheMode.UNCACHED), 12
        )
        result["service_discovery_status"] = str(services_result.status)
        if services_result.status != GattCommunicationStatus.SUCCESS:
            result["result"] = "device_information_service_unavailable"
            return result
        service_objects = list(services_result.services)
        if len(service_objects) != 1:
            raise RuntimeError("Expected exactly one standard Device Information service")
        service = service_objects[0]
        result["service_uuid"] = str(service.uuid)
        result["service_handle"] = service.attribute_handle
        chars_result = await asyncio.wait_for(service.get_characteristics_with_cache_mode_async(BluetoothCacheMode.UNCACHED), 8)
        result["characteristic_discovery_status"] = str(chars_result.status)
        if chars_result.status != GattCommunicationStatus.SUCCESS:
            result["result"] = "characteristic_discovery_failed"
            return result
        for char in chars_result.characteristics:
            field = STANDARD_FIELDS.get(short_uuid(char.uuid))
            if field is None:
                continue
            record = {"uuid": str(char.uuid), "handle": char.attribute_handle}
            result["fields"][field] = record
            try:
                value_result = await asyncio.wait_for(char.read_value_with_cache_mode_async(BluetoothCacheMode.UNCACHED), 4)
                record["status"] = str(value_result.status)
                if value_result.status != GattCommunicationStatus.SUCCESS:
                    continue
                payload = bytes(value_result.value)
                record["hex"] = payload.hex()
                if field not in {"pnp_id", "system_id"}:
                    record["text"] = payload.decode("utf-8", errors="replace").rstrip("\x00")
                elif len(payload) == 7:
                    record["decoded"] = {
                        "vendor_id_source": payload[0],
                        "vendor_id": f"{int.from_bytes(payload[1:3], 'little'):04X}",
                        "product_id": f"{int.from_bytes(payload[3:5], 'little'):04X}",
                        "product_version": f"{int.from_bytes(payload[5:7], 'little'):04X}",
                    }
            except Exception as exc:
                record["error"] = f"{type(exc).__name__}: {exc}"
        result["result"] = "standard_identity_reads_completed"
        result["connection_status_after"] = str(device.connection_status)
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        for service in service_objects:
            service.close()
        if device is not None:
            device.close()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read", action="store_true", help="Read the six standard identity fields on the paired keyboard")
    args = parser.parse_args()
    result = asyncio.run(collect(args.read))
    output = HERE / ("ble-identity-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json")
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(f"Saved: {output}")


if __name__ == "__main__":
    main()
