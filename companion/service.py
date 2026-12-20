"""Application boundary: preview first, serialized reads and explicit settings.

No device access occurs at import or construction. No firmware update API exists.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import threading

import protocol
import hid_transport
import telemetry
from store import Store


HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parent


class CompanionError(RuntimeError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


class CompanionService:
    def __init__(self, demo=False, data_dir=None):
        self.demo = bool(demo)
        self.data_dir = Path(data_dir) if data_dir else HERE / "data" / ("demo" if self.demo else "live")
        self.store = Store(self.data_dir)
        self._lock = threading.Lock()
        self._demo_index = 0
        self._memory_activity = []

    def _log(self, level, message, **details):
        """A local log failure must never turn a completed write into a retry."""
        try:
            self.store.log(level, message, **details)
            return None
        except Exception as exc:
            warning = f"Local activity log unavailable: {exc}"
            self._memory_activity.append(dict(timestamp=now(), level=level.upper(),
                                              message=message + " — " + warning, details=details))
            self._memory_activity = self._memory_activity[-200:]
            return warning

    def _operation(self):
        service = self

        class Operation:
            def __enter__(self):
                if not service._lock.acquire(blocking=False):
                    raise CompanionError("Another device operation is still running. Wait for it to finish.")

            def __exit__(self, *args):
                service._lock.release()

        return Operation()

    def discover(self):
        with self._operation():
            if self.demo:
                return [dict(id="demo-usb", name="Demo GK10 USB — simulated", transport="usb", vid=0x1A2C,
                             pid=0xB001, serial="DEMO"),
                        dict(id="demo-receiver", name="Demo receiver — simulated", transport="receiver", vid=0x1A2C,
                             pid=0x8FFF, serial="DEMO")]
            devices = hid_transport.discover()
            self._log("info", f"Found {len(devices)} matching USB/receiver interfaces.", action="discover")
            return devices

    def history(self, limit=120):
        if type(limit) is not int or not 0 <= limit <= 2000:
            raise ValueError("History limit must be an integer from 0 to 2000.")
        if limit == 0:
            return []
        if self.demo:
            return telemetry.demo_observations()[-limit:]
        records = self.store.history(limit=limit)
        combined = telemetry.saved_observations() + records
        unique = {(row.get("timestamp"), row.get("source")): row for row in combined}
        return sorted(unique.values(), key=lambda row: row.get("timestamp", ""))[-limit:]

    def read_bluetooth(self, confirm_bt, confirm_unplugged):
        with self._operation():
            if self.demo:
                samples = telemetry.demo_observations()
                if not samples:
                    raise CompanionError("No demo observations are available.")
                record = dict(samples[self._demo_index % len(samples)])
                self._demo_index += 1
                record.update(timestamp=now(), source="demo")
            else:
                if confirm_bt is not True or confirm_unplugged is not True:
                    raise CompanionError("Confirm BT mode and unplugged USB before an unplugged battery reading.")
                devices = hid_transport.discover()
                if any(d.get("transport") == "usb" for d in devices):
                    raise CompanionError("The keyboard's USB interface is present. Unplug its cable for this battery reading.")
                try:
                    record = telemetry.read_once(confirm_bt=True, confirm_unplugged=True)
                except Exception as exc:
                    self._log("error", f"Bluetooth read failed: {exc}", action="bluetooth_read")
                    raise
                if record.get("source") != "live":
                    raise CompanionError("The Bluetooth reader did not return a live observation.")
            record = dict(record, warnings=list(record.get("warnings", [])))
            wide_result = record.get("raw", {}).get("wide", {}).get("result")
            measured = self.demo or wide_result == "uncached_diagnostic_read_completed"
            record["ok"] = measured
            record["status"] = "demo_only" if self.demo else ("read_completed" if measured else "read_incomplete")
            record["message"] = ("Demo observation generated." if self.demo else
                                 "Bluetooth diagnostic read completed." if measured else
                                 "The diagnostic measurement did not complete. See the saved warning details.")
            try:
                self.store.append_history(record)
                record["history_saved"] = True
            except Exception as exc:
                record["history_saved"] = False
                record["warnings"].append(f"The read result could not be saved locally: {exc}")
            self._log("info" if measured else "warning", record["message"],
                      action="bluetooth_read", source=record.get("source"))
            return record

    def read_usb(self, device_id):
        with self._operation():
            if self.demo:
                result = dict(status="demo_only", source="demo", battery_percent=92,
                              link_raw=3, charging_raw=0, message="Simulated status; no device contacted.")
            else:
                result = hid_transport.read_status(device_id)
                result = dict(result, source="live")
            self._log("info", "Device status read completed.", action="status", device_id=device_id,
                           source=result.get("source"))
            return result

    def preview(self, action, values):
        plan = protocol.compile_action(action, values)
        result = dict(plan)
        result["reports"] = [bytes(report).hex(" ").upper() for report in plan["reports"]]
        result["device_contacted"] = False
        return result

    def apply(self, action, values, device_id, allow_experimental=False):
        with self._operation():
            plan = protocol.compile_action(action, values)
            if action == "status":
                raise CompanionError("Use Read device status for a query; it is not a setting to apply.")
            if plan.get("experimental") and allow_experimental is not True:
                raise CompanionError("This setting has firmware support but limited device testing. Enable experimental settings to apply it.")
            if not isinstance(device_id, str) or not device_id:
                raise CompanionError("Select the keyboard's USB interface or verified receiver first.")
            if self.demo:
                if device_id not in ("demo-usb", "demo-receiver"):
                    raise CompanionError("Select a demo interface in demo mode.")
                result = dict(status="demo_only", report_count=len(plan["reports"]),
                              message="Simulated application only; no device commands were sent.")
            else:
                try:
                    result = hid_transport.send_plan(device_id, plan)
                except Exception as exc:
                    self._log("error", f"Setting stopped: {exc}", action=action,
                                   completed_reports=getattr(exc, "completed_reports", 0),
                                   device_id=device_id)
                    raise
            result = dict(result, action=action, summary=plan["summary"], experimental=plan.get("experimental", False),
                          timestamp=now(), ok=True)
            log_warning = self._log("info", result.get("message", "Settings reports sent without verified readback."),
                           action=action, summary=plan["summary"], device_id=device_id,
                           status=result.get("status"), report_count=result.get("report_count"))
            if log_warning:
                result["message"] += " " + log_warning
            return result

    def list_profiles(self):
        return self.store.list_profiles()

    def save_profile(self, name, data):
        profile = self.store.save_profile(name, data)
        self._log("info", f"Saved local draft: {profile['name']}", action="save_profile")
        return profile

    def load_profile(self, profile_id):
        return self.store.load_profile(profile_id)

    def export_profile(self, profile_id, path):
        return self.store.export_profile(profile_id, path)

    def import_profile(self, path):
        result = self.store.import_profile(path)
        self._log("info", f"Imported local draft: {result['name']}. Nothing was applied.", action="import_profile")
        return result

    def activity(self, limit=200):
        if type(limit) is not int or not 0 <= limit <= 2000:
            raise ValueError("Activity limit must be an integer from 0 to 2000.")
        if limit == 0:
            return []
        try:
            stored = self.store.activity(limit=limit)
        except Exception:
            stored = []
        return sorted(stored + self._memory_activity, key=lambda row: row.get("timestamp", ""))[-limit:]
