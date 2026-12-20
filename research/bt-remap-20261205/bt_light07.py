"""Command 07 lighting test over Bluetooth (2026-12-05), three fixed steps in the current profile (profile 1 after boot).

07 payload order: mode, brightness, speed, direction, colour.
  blue    : AA 55 CC 33 07 03 04 04 00 02   static (mode 3), full brightness, colour 2 blue      <- the test
  red     : AA 55 CC 33 07 03 04 04 00 00   static, colour 0 red = mode 3's saved values before the test (restores them)
  restore : AA 55 CC 33 07 00 04 02 00 07   wave (mode 0), brightness 4, speed 2, colour 7 = profile 1's values before
Values before the test come from the 2026-12-05 readback (VM item 2/3). Each step: one 20-byte Write Command to AE41.
Without --execute it only prints the payload. Uses bt_remap.send (same checks).
"""
import argparse, asyncio, json, sys
from datetime import datetime, timezone
from pathlib import Path
from bt_remap import send, HERE

PAYLOADS = {"blue": bytes.fromhex("AA55CC33 07 03 04 04 00 02"),
            "red": bytes.fromhex("AA55CC33 07 03 04 04 00 00"),
            "restore": bytes.fromhex("AA55CC33 07 00 04 02 00 07")}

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
    out = HERE / f"bt-light07-{a.which}-{t.strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2)); print("Saved:", out)
