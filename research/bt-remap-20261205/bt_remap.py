"""Bluetooth remap test (2026-12-05): one AA 55 CC 33 04 command to AE41 over a plain Bluetooth LE link.

Only two fixed payloads exist (user-approved test: Caps->Esc on bank 1, then restore):
  apply   : AA 55 CC 33 04 01 39 29   (bank 1, src HID 0x39 Caps Lock, dst HID 0x29 Escape)
  restore : AA 55 CC 33 04 01 39 39   (dst = src restores the key)
Each is zero-padded to 20 bytes (one LL fragment without DLE) and sent once as an ATT Write Command.
No CCC change, no read of AE41 (a Read Request on 0x004C would be swallowed by the firmware intercept).
Without --execute it only prints the payload. Run with the venv research/no-adapter-20261020/ble-tools/.venv.
"""
import argparse, asyncio, json, sys, uuid
from datetime import datetime, timezone
from pathlib import Path
from winrt.windows.devices.bluetooth import BluetoothLEDevice, BluetoothCacheMode, BluetoothConnectionStatus
from winrt.windows.devices.bluetooth.genericattributeprofile import GattCommunicationStatus, GattWriteOption
from winrt.windows.storage.streams import Buffer

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "no-adapter-20261020"))
from read_ble_identity import target_from_preserved_identity, short_uuid

PAYLOADS = {"apply": bytes.fromhex("AA55CC33 04 01 39 29"), "restore": bytes.fromhex("AA55CC33 04 01 39 39")}


async def send(payload):
    r = {"payload_hex": payload.hex(), "sent": False}
    device = service = None
    try:
        device = await asyncio.wait_for(BluetoothLEDevice.from_bluetooth_address_async(target_from_preserved_identity()), 8)
        if device is None or device.name.strip().lower() != "lenovo gk10 lite" or not device.device_information.pairing.is_paired:
            raise RuntimeError("Paired GK10 not found")
        r["address"] = f"{device.bluetooth_address:012X}"
        found = await asyncio.wait_for(device.get_gatt_services_for_uuid_with_cache_mode_async(
            uuid.UUID("0000ae40-0000-1000-8000-00805f9b34fb"), BluetoothCacheMode.UNCACHED), 8)
        if found.status != GattCommunicationStatus.SUCCESS or len(found.services) != 1:
            raise RuntimeError(f"AE40 unavailable ({found.status}); is the keyboard connected over Bluetooth?")
        service = found.services[0]
        r["connected"] = device.connection_status == BluetoothConnectionStatus.CONNECTED
        r["ae40_handle"] = service.attribute_handle
        r["max_pdu_size"] = service.session.max_pdu_size
        chars = await asyncio.wait_for(service.get_characteristics_with_cache_mode_async(BluetoothCacheMode.UNCACHED), 5)
        by = {short_uuid(c.uuid): c for c in chars.characteristics}
        w = by["ae41"]
        r["ae41_handle"], r["ae41_props"] = w.attribute_handle, int(w.characteristic_properties)
        if (service.attribute_handle, w.attribute_handle, int(w.characteristic_properties)) != (74, 75, 4):
            raise RuntimeError("AE40/AE41 layout differs from the October discovery (74/75, write-without-response)")
        if r["max_pdu_size"] < 23:
            raise RuntimeError("ATT MTU too small")
        buf = Buffer(len(payload)); buf.length = len(payload)
        with memoryview(buf) as v:
            v[:] = payload
        st = await asyncio.wait_for(w.write_value_with_option_async(buf, GattWriteOption.WRITE_WITHOUT_RESPONSE), 5)
        r["write_status"] = str(st)
        r["sent"] = st == GattCommunicationStatus.SUCCESS
    except Exception as e:
        r["error"] = f"{type(e).__name__}: {e}"
    finally:
        if service is not None: service.close()
        if device is not None: device.close()
    return r


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("which", choices=sorted(PAYLOADS))
    ap.add_argument("--execute", action="store_true")
    a = ap.parse_args()
    payload = PAYLOADS[a.which] + bytes(20 - len(PAYLOADS[a.which]))
    if not a.execute:
        print("PLAN ONLY, no device access:", a.which, payload.hex(" ")); sys.exit(0)
    t = datetime.now(timezone.utc)
    res = {"utc": t.isoformat(), "which": a.which, **asyncio.run(send(payload))}
    out = HERE / f"bt-remap-{a.which}-{t.strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2)); print("Saved:", out)
