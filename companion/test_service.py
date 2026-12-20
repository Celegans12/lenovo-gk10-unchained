from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from service import CompanionService, CompanionError


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def service(self, demo=False):
        return CompanionService(demo=demo, data_dir=self.directory)

    def test_startup_history_and_preview_never_contact_hardware(self):
        with patch("hid_transport.discover", side_effect=AssertionError("native discovery")), \
             patch("hid_transport.send_plan", side_effect=AssertionError("device write")), \
             patch("hid_transport.read_status", side_effect=AssertionError("device query")), \
             patch("telemetry.saved_observations", return_value=[]), \
             patch("telemetry.read_once", side_effect=AssertionError("Bluetooth read")):
            service = self.service()
            service.history()
            plan = service.preview("remap", dict(bank=1, source=0x39, destination=0x29))
            self.assertFalse(plan["device_contacted"])
            self.assertTrue(all(len(bytes.fromhex(report)) == 65 for report in plan["reports"]))
            saved = service.save_profile("Draft", dict(mappings=[dict(bank=1, source=0x39, destination=0x29)]))
            service.load_profile(saved["id"])
            self.assertEqual(service.list_profiles()[0]["name"], "Draft")

    def test_demo_never_contacts_live_modules(self):
        with patch("hid_transport.discover", side_effect=AssertionError("native discovery")), \
             patch("hid_transport.send_plan", side_effect=AssertionError("device write")), \
             patch("hid_transport.read_status", side_effect=AssertionError("device query")), \
             patch("telemetry.read_once", side_effect=AssertionError("Bluetooth read")):
            service = self.service(demo=True)
            device = service.discover()[0]
            self.assertEqual(service.read_bluetooth(False, False)["source"], "demo")
            self.assertEqual(service.read_usb(device["id"])["source"], "demo")
            result = service.apply("remap", dict(bank=1, source=0x39, destination=0x29), device["id"])
            self.assertEqual(result["status"], "demo_only")

    def test_live_read_requires_confirmations_and_no_usb(self):
        service = self.service()
        with patch("telemetry.read_once") as reader, patch("hid_transport.discover", return_value=[]):
            for confirmations in ((False, True), (True, False), (1, True)):
                with self.assertRaises(CompanionError):
                    service.read_bluetooth(*confirmations)
            reader.assert_not_called()
        with patch("telemetry.read_once") as reader, \
             patch("hid_transport.discover", return_value=[dict(transport="usb")]):
            with self.assertRaisesRegex(CompanionError, "USB interface"):
                service.read_bluetooth(True, True)
            reader.assert_not_called()

    def test_live_record_preserves_missing_reported_percentage(self):
        service = self.service()
        record = dict(timestamp=datetime.now(timezone.utc).isoformat(), source="live", reported_percent=None,
                      target_percent=100, sensor_sample=2669, direction=0, sample_count=3,
                      smoothing_count=0, reference=338, fields={}, warnings=[], raw={})
        with patch("hid_transport.discover", return_value=[]), \
             patch("telemetry.read_once", return_value=record) as reader:
            result = service.read_bluetooth(True, True)
            reader.assert_called_once_with(confirm_bt=True, confirm_unplugged=True)
        self.assertIsNone(result["reported_percent"])
        self.assertIsNone(service.store.history()[0]["reported_percent"])

    def test_explicit_experimental_and_device_gates(self):
        service = self.service()
        with patch("hid_transport.send_plan") as sender:
            with self.assertRaisesRegex(CompanionError, "experimental"):
                service.apply("remap", dict(bank=2, source=0x39, destination=0x29), "device")
            with self.assertRaises(CompanionError):
                service.apply("remap", dict(bank=1, source=0x39, destination=0x29), "")
            with self.assertRaises(CompanionError):
                service.apply("status", {}, "device")
            sender.assert_not_called()

    def test_success_remains_sent_unacknowledged(self):
        service = self.service()
        with patch("hid_transport.send_plan", return_value=dict(status="sent_unacknowledged", report_count=2,
                                                                 message="Sent; not verified.")) as sender:
            result = service.apply("remap", dict(bank=1, source=0x39, destination=0x29), "device")
        sender.assert_called_once()
        self.assertEqual(result["status"], "sent_unacknowledged")
        self.assertNotIn("verified", result)

    def test_partial_transfer_is_not_retried_or_promoted(self):
        service = self.service()
        error = RuntimeError("Stopped after a partial transfer; device state is unverified")
        error.completed_reports = 1
        with patch("hid_transport.send_plan", side_effect=error) as sender:
            with self.assertRaisesRegex(RuntimeError, "partial"):
                service.apply("remap", dict(bank=1, source=0x39, destination=0x29), "device")
            sender.assert_called_once()
        self.assertIn("partial", service.activity()[-1]["message"])

    def test_flash_and_rgb_streaming_are_not_actions(self):
        service = self.service()
        with patch("hid_transport.send_plan") as sender:
            for action in ("flash", "reset", "rgb_stream", "bootloader", "raw"):
                with self.assertRaises(ValueError):
                    service.apply(action, {}, "device", allow_experimental=True)
            sender.assert_not_called()

    def test_only_one_device_operation_can_be_in_flight(self):
        service = self.service()
        with service._operation():
            with self.assertRaisesRegex(CompanionError, "still running"):
                service.discover()

    def test_zero_history_and_activity_never_return_all_records(self):
        for demo in (False, True):
            service = self.service(demo=demo)
            self.assertEqual(service.history(0), [])
            self.assertEqual(service.activity(0), [])

    def test_completed_write_survives_log_failure_without_retry(self):
        service = self.service()
        with patch.object(service.store, "log", side_effect=OSError("disk full")), \
             patch("hid_transport.send_plan", return_value=dict(status="sent_unacknowledged", report_count=2,
                                                                 message="Host writes completed; unverified.")) as sender:
            result = service.apply("remap", dict(bank=1, source=0x39, destination=0x29), "device")
        sender.assert_called_once()
        self.assertEqual(result["status"], "sent_unacknowledged")
        self.assertIn("log unavailable", result["message"])
        self.assertTrue(service.activity())

    def test_failed_ble_measurement_is_saved_without_claiming_success(self):
        service = self.service()
        record = dict(timestamp=datetime.now(timezone.utc).isoformat(), source="live", reported_percent=None,
                      target_percent=None, sensor_sample=None, direction=None, sample_count=None,
                      smoothing_count=None, reference=None, fields={}, warnings=["timeout"],
                      raw={"wide": {"result": "timeout_no_retry"}})
        with patch("hid_transport.discover", return_value=[]), patch("telemetry.read_once", return_value=record):
            result = service.read_bluetooth(True, True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "read_incomplete")
        self.assertTrue(result["history_saved"])


if __name__ == "__main__":
    unittest.main()
