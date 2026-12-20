"""Measure the app's TIMER3 tick rate from the installed AE10 diagnostic (read-only), 2026-12-05.

AE10 (AE30 service) returns RAM 0x7570..0x76EF. sys_tick_timer_isr adds 1 to g_pwr_idle_counter (0x76E0, u32) every
tick until the lights-off threshold (0x76BC, 120000 by default); key presses and host output clear it. With the keyboard
untouched, counter / PC time = ticks per second. Each read is timestamped before and after (perf_counter); the midpoint
is used and a least-squares line is fitted. Only GATT reads: no write, no subscription, no vendor command.
Without --execute it prints the plan. Run with research/no-adapter-20261020/ble-tools/.venv.
"""
import argparse, asyncio, json, sys, time, uuid
from datetime import datetime, timezone
from pathlib import Path
from winrt.windows.devices.bluetooth import BluetoothLEDevice, BluetoothCacheMode, BluetoothConnectionStatus
from winrt.windows.devices.bluetooth.genericattributeprofile import GattCommunicationStatus

HERE = Path(__file__).resolve().parent
def _local_device(key):
    """This unit's identifiers live in local/device.json (never committed); see local/device.example.json."""
    import json
    from pathlib import Path as _P
    p = _P(__file__).resolve().parents[2] / "local" / "device.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError):
        return None


ADDRESS = int(_local_device("bt_address_hex") or "0", 16)   # from local/device.json
AE30 = uuid.UUID("0000ae30-0000-1000-8000-00805f9b34fb")
AE10 = uuid.UUID("0000ae10-0000-1000-8000-00805f9b34fb")
BASE = 0x7570


def u32(b, a):
    return int.from_bytes(b[a - BASE:a - BASE + 4], "little")


async def run(n, gap):
    r = {"start_utc": datetime.now(timezone.utc).isoformat(), "samples": []}
    device = service = None
    try:
        device = await asyncio.wait_for(BluetoothLEDevice.from_bluetooth_address_async(ADDRESS), 8)
        if device is None or device.name != "Lenovo GK10 Lite" or not device.device_information.pairing.is_paired:
            raise RuntimeError("paired GK10 not found")
        if device.connection_status != BluetoothConnectionStatus.CONNECTED:
            raise RuntimeError("keyboard not connected over Bluetooth")
        found = await asyncio.wait_for(device.get_gatt_services_for_uuid_with_cache_mode_async(AE30, BluetoothCacheMode.UNCACHED), 8)
        if found.status != GattCommunicationStatus.SUCCESS or len(found.services) != 1 or found.services[0].attribute_handle != 0x50:
            raise RuntimeError("AE30 layout mismatch")
        service = found.services[0]
        chars = await asyncio.wait_for(service.get_characteristics_for_uuid_with_cache_mode_async(AE10, BluetoothCacheMode.UNCACHED), 5)
        ch = list(chars.characteristics)
        if len(ch) != 1 or ch[0].attribute_handle != 0x5E or int(ch[0].characteristic_properties) != 10:
            raise RuntimeError("AE10 layout mismatch")
        ch = ch[0]
        t0 = time.perf_counter()
        for i in range(n):
            a = time.perf_counter()
            rd = await asyncio.wait_for(ch.read_value_with_cache_mode_async(BluetoothCacheMode.UNCACHED), 5)
            b = time.perf_counter()
            if rd.status != GattCommunicationStatus.SUCCESS:
                r["samples"].append({"i": i, "error": str(rd.status)}); continue
            p = bytes(rd.value)
            if len(p) != 384:
                raise RuntimeError(f"payload length {len(p)} (AE10 diagnostic missing?)")
            r["samples"].append({"i": i, "t_mid": (a + b) / 2 - t0, "read_s": b - a, "idle": u32(p, 0x76E0),
                                 "threshold": u32(p, 0x76BC), "link_mode": p[0x7576 - BASE], "payload_hex": p.hex()})
            await asyncio.sleep(gap)
    except Exception as e:
        r["error"] = f"{type(e).__name__}: {e}"
    finally:
        if service is not None: service.close()
        if device is not None: device.close()
    s = [x for x in r["samples"] if "idle" in x]
    # keep the longest run where the counter rises and stays below the threshold
    run_, best = [], []
    for x in s:
        if run_ and (x["idle"] <= run_[-1]["idle"] or x["idle"] >= x["threshold"]):
            best = max(best, run_, key=len); run_ = []
        if x["idle"] < x["threshold"]:
            run_.append(x)
    best = max(best, run_, key=len)
    if len(best) >= 3:
        xs = [x["t_mid"] for x in best]; ys = [x["idle"] for x in best]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        k = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
        res = [y - (my + k * (x - mx)) for x, y in zip(xs, ys)]
        r["fit"] = {"samples_used": len(best), "span_s": xs[-1] - xs[0], "ticks_per_s": k,
                    "residual_max_ticks": max(abs(v) for v in res),
                    "max_read_s": max(x["read_s"] for x in best)}
    return r


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("-n", type=int, default=30)
    ap.add_argument("--gap", type=float, default=4.0)
    a = ap.parse_args()
    if not a.execute:
        print(f"PLAN ONLY: {a.n} AE10 reads, {a.gap} s apart, one connection, no writes"); sys.exit(0)
    res = asyncio.run(run(a.n, a.gap))
    out = HERE / ("tick-rate-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + ".json")
    out.write_text(json.dumps(res, indent=2), encoding="utf-8")
    short = {k: v for k, v in res.items() if k != "samples"}
    short["idle_series"] = [(round(x["t_mid"], 2), x["idle"]) for x in res["samples"] if "idle" in x]
    print(json.dumps(short, indent=2)); print("Saved:", out)
