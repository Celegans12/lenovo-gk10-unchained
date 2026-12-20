"""Native UI checks against a recording service; no HID or Bluetooth imports."""
from __future__ import annotations

import copy
import threading
import time
import tkinter as tk
import unittest

import gui
import protocol


class FakeService:
    demo = True

    def __init__(self):
        self.calls = []
        self.profiles = {}
        self.apply_started = threading.Event()
        self.apply_release = None
        self.bt_incomplete = False

    def record(self, method, *args):
        self.calls.append((method, copy.deepcopy(args), threading.get_ident()))

    def history(self, limit=120):
        self.record("history", limit)
        return [{"timestamp": "2026-10-24T12:00:00+00:00", "source": "demo", "reported_percent": 92,
                 "target_percent": 94, "sensor_sample": 3120, "warnings": []}]

    def activity(self, limit=200):
        self.record("activity", limit)
        return []

    def list_profiles(self):
        self.record("list_profiles")
        return list(copy.deepcopy(self.profiles).values())

    def discover(self):
        self.record("discover")
        return [{"id": "fake-usb", "name": "Fake GK10", "transport": "usb", "serial": "FAKE"}]

    def preview(self, action, values):
        self.record("preview", action, values)
        result = protocol.compile_action(action, values)
        result["reports"] = [report.hex(" ") for report in result["reports"]]
        return result

    def apply(self, action, values, device_id, allow_experimental=False):
        self.record("apply", action, values, device_id, allow_experimental)
        self.apply_started.set()
        if self.apply_release:
            self.apply_release.wait(3)
        return {"status": "sent_unacknowledged", "report_count": 1, "message": "Fake transport only."}

    def read_bluetooth(self, confirm_bt, confirm_unplugged):
        self.record("read_bluetooth", confirm_bt, confirm_unplugged)
        return {"timestamp": "2026-10-24T13:00:00+00:00", "source": "demo",
                "reported_percent": None, "target_percent": None, "sensor_sample": None,
                "ok": not self.bt_incomplete, "message": "Measurement incomplete.", "warnings": ["Fake diagnostic"]}

    def read_usb(self, device_id):
        self.record("read_usb", device_id)
        return {"battery_percent": 92, "charging_raw": 0, "source": "demo"}

    def save_profile(self, name, data):
        self.record("save_profile", name, data)
        result = {"id": "profile-1", "name": name, "updated_at": "2026-10-24T12:00:00+00:00",
                  "schema_version": 1, "data": copy.deepcopy(data)}
        self.profiles[result["id"]] = result
        return result

    def load_profile(self, profile_id):
        self.record("load_profile", profile_id)
        return copy.deepcopy(self.profiles[profile_id])


class GuiTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.service = FakeService()
        self.app = gui.CompanionApp(self.root, self.service)
        self.pump()

    def tearDown(self):
        if self.service.apply_release:
            self.service.apply_release.set()
        self.app.shutdown()
        self.app.worker.join(timeout=2)
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def pump(self, condition=None):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            self.root.update()
            if condition() if condition else not self.app._pending:
                return
            time.sleep(.01)
        self.fail("UI work did not finish before timeout")

    def calls(self, name):
        return [call for call in self.service.calls if call[0] == name]

    def select_device(self):
        self.app._discover()
        self.pump()
        self.assertEqual(self.app.device_var.get(), "No device selected")
        self.app.device_var.set(next(iter(self.app._devices)))

    def test_startup_is_local_and_all_service_work_uses_one_worker(self):
        self.assertEqual([call[0] for call in self.service.calls], ["history", "list_profiles", "activity"])
        self.assertEqual(len(self.app.notebook.tabs()), 8)
        self.assertEqual(self.app.metrics["source"].get(), "DEMO")
        worker_ids = {call[2] for call in self.service.calls}
        self.assertEqual(len(worker_ids), 1)
        self.assertNotIn(threading.get_ident(), worker_ids)
        self.assertFalse(self.app.experimental_var.get())
        self.assertFalse(self.app.bt_var.get())
        self.assertFalse(self.app.unplugged_var.get())

    def test_selected_device_and_fresh_preview_are_required(self):
        self.app._apply("remap", self.app._mapping_values, "keys")
        self.assertFalse(self.calls("apply"))
        self.select_device()
        self.app._apply("remap", self.app._mapping_values, "keys")
        self.pump()
        self.assertFalse(self.calls("apply"))
        self.assertIn("00 aa 55 cc 33", self.app._plan_widgets["keys"][1].get("1.0", "end").lower())
        self.app.key_destination.set(self.app._key_labels[6])
        self.app._apply("remap", self.app._mapping_values, "keys")
        self.pump()
        self.assertFalse(self.calls("apply"))
        self.app._apply("remap", self.app._mapping_values, "keys")
        self.pump()
        self.assertEqual(len(self.calls("apply")), 1)
        self.assertEqual(self.calls("apply")[0][1][1]["destination"], 6)
        self.assertIn("UNVERIFIED", self.app._plan_widgets["keys"][0].get())
        # An acknowledged-looking UI state or replay of an old preview is forbidden.
        self.assertNotIn("success", self.app._plan_widgets["keys"][0].get().lower())
        self.app._apply("remap", self.app._mapping_values, "keys")
        self.pump()
        self.assertEqual(len(self.calls("apply")), 1)

    def test_experimental_gate_and_macro_balance(self):
        self.select_device()
        self.app.key_bank.set("2")
        self.app._preview("remap", self.app._mapping_values, "keys")
        self.pump()
        self.app._apply("remap", self.app._mapping_values, "keys")
        self.assertFalse(self.calls("apply"))
        self.app.experimental_var.set(True)
        self.app._apply("remap", self.app._mapping_values, "keys")
        self.pump()
        self.assertEqual(len(self.calls("apply")), 1)
        self.app._add_events("down")
        self.app._preview("macro", self.app._macro_values, "macros")
        self.pump()
        self.assertNotIn("macros", self.app._plans)
        self.app._clear_events()
        self.app._add_events("tap")
        self.app._preview("macro", self.app._macro_values, "macros")
        self.pump()
        self.assertEqual(len(self.app._plans["macros"][2]["reports"]), 4)
        self.app._remove_event()
        for _ in range(29):
            self.app._add_events("tap")
        self.assertEqual(len(self.app._events), 60)
        self.app._add_events("tap")
        self.assertEqual(len(self.app._events), 60)

    def test_profile_stage_save_load_are_local(self):
        self.app._stage("remap", self.app._mapping_values, "keys")
        self.pump()
        self.app._save_profile()
        self.pump()
        self.app._clear_draft()
        self.app.profile_tree.selection_set("profile-1")
        self.app._load_profile()
        self.pump()
        self.assertEqual(len(self.app._draft["mappings"]), 1)
        self.assertFalse(self.calls("apply"))
        self.assertFalse(self.calls("discover"))
        self.assertFalse(self.app._plans)
        partial = {"id": "partial-power", "name": "Sleep only", "data": {"power": {"sleep": 3}}}
        self.app._populate_profile(partial)
        self.assertEqual(self.app._power_values(), {"sleep": 3})
        self.assertEqual(self.app.debounce_var.get(), "Unchanged")
        self.assertFalse(self.calls("apply"))

    def test_bluetooth_confirmations_and_incomplete_measurement(self):
        self.app._read_bt()
        self.assertFalse(self.calls("read_bluetooth"))
        self.app.bt_var.set(True)
        self.app._read_bt()
        self.assertFalse(self.calls("read_bluetooth"))
        self.app.unplugged_var.set(True)
        self.service.bt_incomplete = True
        self.app._read_bt()
        self.pump()
        self.assertEqual(len(self.calls("read_bluetooth")), 1)
        self.assertTrue(self.app.bt_var.get())
        self.assertTrue(self.app.unplugged_var.get())
        self.assertEqual(self.app.status_var.get(), "Measurement incomplete.")
        self.assertEqual(self.app.metrics["reported_percent"].get(), "—")

    def test_close_finishes_current_group_and_cancels_queued_work(self):
        self.select_device()
        self.app._preview("remap", self.app._mapping_values, "keys")
        self.pump()
        self.service.apply_release = threading.Event()
        self.app._apply("remap", self.app._mapping_values, "keys")
        self.pump(self.service.apply_started.is_set)
        self.app._read_usb()
        self.app._close()
        self.assertTrue(self.root.winfo_exists())
        self.service.apply_release.set()
        self.app.worker.join(timeout=2)
        self.assertFalse(self.calls("read_usb"))
        self.assertEqual(len(self.calls("apply")), 1)

    def test_minimum_size_has_accessible_scrollable_pages(self):
        self.root.geometry("1000x700")
        self.root.deiconify()
        self.pump(lambda: self.app.notebook.winfo_width() > 850)
        for name, page in self.app.tabs.items():
            self.app.notebook.select(page)
            self.root.update()
            canvas = self.app._page_canvases[str(page)]
            self.assertGreater(canvas.winfo_width(), 850, name)
            self.assertGreater(canvas.winfo_height(), 300, name)
            bbox = canvas.bbox("all")
            self.assertGreaterEqual(bbox[3], canvas.winfo_height(), name)
            canvas.yview_moveto(1)
            self.root.update_idletasks()
            self.assertAlmostEqual(canvas.yview()[1], 1.0, places=2, msg=name)
        self.root.withdraw()


if __name__ == "__main__":
    unittest.main(verbosity=2)
