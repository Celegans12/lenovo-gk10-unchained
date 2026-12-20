"""Measure the scan-pass rate from the knob hold counter via AE10 (read-only), 2026-12-05.

While the knob button is held, kb_process_keys adds 1 per scan pass to g_knob_hold_counter (0x7614, u16, stops at 2001).
The owner holds the knob ~1 s (well under 2001 passes, so the knob mode does not toggle) and releases; in media mode the
release sends one Mute tap (press the knob again to unmute). This script reads AE10 back-to-back for --seconds, records
the counter with before/after timestamps, and fits passes/s over the samples where the counter rose.
Also records g_pwr_idle_counter (ticks) to compare passes with ticks over the same reads. Only GATT reads.
"""
import argparse, asyncio, json, sys, time
from datetime import datetime, timezone
from ae10_tick_rate import ADDRESS, AE30, AE10, HERE, u32
from winrt.windows.devices.bluetooth import BluetoothLEDevice, BluetoothCacheMode, BluetoothConnectionStatus
from winrt.windows.devices.bluetooth.genericattributeprofile import GattCommunicationStatus


async def run(seconds):
    r = {"start_utc": datetime.now(timezone.utc).isoformat(), "samples": []}
    device = service = None
    try:
        device = await asyncio.wait_for(BluetoothLEDevice.from_bluetooth_address_async(ADDRESS), 8)
        if device is None or device.connection_status != BluetoothConnectionStatus.CONNECTED:
            raise RuntimeError("keyboard not connected over Bluetooth")
        found = await asyncio.wait_for(device.get_gatt_services_for_uuid_with_cache_mode_async(AE30, BluetoothCacheMode.UNCACHED), 8)
        service = found.services[0]
        if service.attribute_handle != 0x50: raise RuntimeError("AE30 layout mismatch")
        ch = list((await service.get_characteristics_for_uuid_with_cache_mode_async(AE10, BluetoothCacheMode.UNCACHED)).characteristics)
        if len(ch) != 1 or ch[0].attribute_handle != 0x5E: raise RuntimeError("AE10 layout mismatch")
        ch = ch[0]
        print("SAMPLING: hold the knob now for about 1 second, then release", flush=True)
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < seconds:
            a = time.perf_counter()
            rd = await asyncio.wait_for(ch.read_value_with_cache_mode_async(BluetoothCacheMode.UNCACHED), 5)
            b = time.perf_counter()
            if rd.status != GattCommunicationStatus.SUCCESS: continue
            p = bytes(rd.value)
            r["samples"].append({"t_mid": (a + b) / 2 - t0, "read_s": b - a,
                                 "knob": int.from_bytes(p[0x7614 - 0x7570:0x7616 - 0x7570], "little"),
                                 "idle": u32(p, 0x76E0), "knob_media_mode": p[0x758A - 0x7570]})
    except Exception as e:
        r["error"] = f"{type(e).__name__}: {e}"
    finally:
        if service is not None: service.close()
        if device is not None: device.close()
    # split into holds (runs of nonzero counter), fit one slope with a separate intercept per hold
    holds, cur = [], []
    for x in r["samples"]:
        if x["knob"] > 0: cur.append(x)
        elif cur: holds.append(cur); cur = []
    if cur: holds.append(cur)
    holds = [h for h in holds if len(h) >= 2]
    num = den = 0.0
    for h in holds:
        mt = sum(x["t_mid"] for x in h) / len(h); mk = sum(x["knob"] for x in h) / len(h)
        num += sum((x["t_mid"] - mt) * (x["knob"] - mk) for x in h); den += sum((x["t_mid"] - mt) ** 2 for x in h)
    if den:
        r["passes_per_s"] = num / den
        r["holds"] = [{"samples": len(h), "from": h[0]["knob"], "to": h[-1]["knob"], "seconds": h[-1]["t_mid"] - h[0]["t_mid"]} for h in holds]
    return r


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--seconds", type=float, default=12)
    a = ap.parse_args()
    if not a.execute:
        print(f"PLAN ONLY: back-to-back AE10 reads for {a.seconds} s, no writes"); sys.exit(0)
    res = asyncio.run(run(a.seconds))
    out = HERE / ("knob-passes-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + ".json")
    out.write_text(json.dumps(res, indent=2), encoding="utf-8")
    short = {k: v for k, v in res.items() if k != "samples"}
    short["series"] = [(round(x["t_mid"], 2), x["knob"], x["idle"]) for x in res["samples"]]
    print(json.dumps(short)); print("Saved:", out)
