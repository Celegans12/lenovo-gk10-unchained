"""Offline telemetry tests. Fake modules/APIs; no Bluetooth or registry calls."""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import telemetry


def payload_hex(target=100, sensor=2669):
    payload = bytearray(384)
    payload[8] = target
    payload[12] = 3
    payload[27] = 16
    payload[30] = 2
    payload[142] = 99
    struct.pack_into("<H", payload, 112, 338)
    struct.pack_into("<III", payload, 332, 120000, 900000, 0)
    struct.pack_into("<I", payload, 344, sensor)
    struct.pack_into("<I", payload, 368, 123456)
    return payload.hex()


def decode(payload):
    return {"target_percent_raw": payload[8], "restored_percent_raw": payload[142],
            "latest_main_sample_calibrated_accessor_units": struct.unpack_from("<I", payload, 344)[0],
            "charge_direction_flag_raw": payload[360], "sample_count_raw": payload[27],
            "smoothing_count_raw": payload[30], "adc_reference_raw": struct.unpack_from("<H", payload, 112)[0]}


def wide_receipt(timestamp="2026-10-24T00:00:00+00:00"):
    return {"captured_at_utc": timestamp, "payload_schema": "ae10-ram-7570-76f0-wide-v1",
            "result": "uncached_diagnostic_read_completed", "payload_hex": payload_hex(),
            "target": dict(telemetry._IDENTITY), "reader_source_sha256": telemetry.WIDE_READER_SHA256,
            "decoded": {"target_percent_raw": 7}}


def battery_receipt(timestamp="2026-10-24T00:00:09+00:00", percent=82):
    return {"captured_at_utc": timestamp, "result": "uncached_battery_read_completed",
            "battery_percent_reported_by_gatt": percent, "value_hex": bytes([percent]).hex(),
            "target": dict(telemetry._IDENTITY)}


def fake_readers(events, wide_result=None, battery_result=None):
    def sync(name, value=None):
        def operation():
            events.append(name)
            return value
        return operation

    async def read_wide(api):
        events.append("wide.observe")
        assert api == "wide.api"
        return wide_receipt() if wide_result is None else wide_result.copy()

    async def read_battery(api):
        events.append("battery.observe")
        assert api == "battery.api"
        return battery_receipt() if battery_result is None else battery_result.copy()

    wide = SimpleNamespace(preserved_identity=sync("wide.identity", dict(telemetry._IDENTITY)),
                           preserved_service_definition=sync("wide.service", {}),
                           field_map_provenance=sync("wide.fields", {}),
                           verify_current_registry=sync("wide.registry"),
                           live_api=sync("wide.api", "wide.api"), observe=read_wide, decode_payload=decode)
    battery = SimpleNamespace(preserved_identity=sync("battery.identity", dict(telemetry._IDENTITY)),
                              verify_current_registry=sync("battery.registry"),
                              live_api=sync("battery.api", "battery.api"), observe=read_battery)
    return wide, battery


class TelemetryTests(unittest.TestCase):
    def test_module_import_does_not_read_files_or_import_device_apis(self):
        import builtins
        original_import = builtins.__import__

        def guarded_import(name, *args, **kwargs):
            if name.startswith(("winrt", "winreg", "hid")):
                raise AssertionError("Unexpected device import")
            return original_import(name, *args, **kwargs)

        spec = importlib.util.spec_from_file_location("test_inert_telemetry", telemetry.__file__)
        module = importlib.util.module_from_spec(spec)
        with patch("builtins.__import__", side_effect=guarded_import), \
                patch.object(Path, "read_bytes", side_effect=AssertionError("Unexpected file read")):
            spec.loader.exec_module(module)

    def test_checked_loader_uses_original_file_and_non_main_without_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fake_reader.py"
            source = b"from pathlib import Path\nHERE = Path(__file__).resolve().parent\nassert __name__ != '__main__'\nVALUE = 7\n"
            path.write_bytes(source)
            module = telemetry._load_pinned(path, hashlib.sha256(source).hexdigest(), "fake_pinned_reader")
            self.assertEqual(module.__file__, str(path.resolve()))
            self.assertEqual(module.HERE, path.parent)
            self.assertEqual(module.VALUE, 7)
            self.assertFalse((path.parent / "__pycache__").exists())

    def test_hash_change_stops_before_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fake_reader.py"
            path.write_text("raise AssertionError('must never execute')", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Preserved reader changed"):
                telemetry._load_pinned(path, "0" * 64, "changed_reader")

    def test_confirmations_are_required_before_reader_loading(self):
        with patch.object(telemetry, "_load_readers") as loader:
            for bt, unplugged in [(False, True), (True, False), (1, True), (True, "yes")]:
                with self.subTest(bt=bt, unplugged=unplugged), self.assertRaises(ValueError):
                    telemetry.read_once(bt, unplugged)
            loader.assert_not_called()

    def test_sequence_runs_preflights_and_exactly_one_read_per_reader(self):
        events = []
        modules = fake_readers(events)
        with patch.object(telemetry, "_load_readers", return_value=modules):
            result = telemetry.read_once(True, True)
        self.assertEqual(events, ["wide.identity", "wide.service", "wide.fields", "battery.identity",
                                  "wide.registry", "battery.registry", "wide.api", "wide.observe",
                                  "battery.api", "battery.observe"])
        self.assertEqual(result["source"], "live")
        self.assertEqual(result["reported_percent"], 82)
        self.assertEqual(result["target_percent"], 100)
        self.assertEqual(result["sensor_sample"], 2669)
        self.assertEqual(result["reference"], 338)
        self.assertEqual(result["timestamp"], "2026-10-24T00:00:00+00:00")
        self.assertEqual(result["fields"]["reported_time_delta_seconds"], 9)
        self.assertEqual(result["raw"]["wide"]["reader_source_sha256"], telemetry.WIDE_READER_SHA256)
        self.assertTrue(result["raw"]["battery"]["owner_usb_unplugged_confirmed"])
        self.assertTrue(any("not proven atomic" in text for text in result["warnings"]))
        self.assertTrue(any("not established battery voltage" in text for text in result["warnings"]))

    def test_preserved_preflight_failure_blocks_both_live_apis_and_unlocks(self):
        events = []
        modules = fake_readers(events)
        modules[1].preserved_identity = lambda: (_ for _ in ()).throw(ValueError("evidence changed"))
        with patch.object(telemetry, "_load_readers", return_value=modules), self.assertRaises(ValueError):
            telemetry.read_once(True, True)
        self.assertFalse(any("registry" in event or "api" in event for event in events))
        self.assertTrue(telemetry._LIVE_LOCK.acquire(blocking=False))
        telemetry._LIVE_LOCK.release()

    def test_overlapping_read_is_rejected_before_loading(self):
        telemetry._LIVE_LOCK.acquire()
        try:
            with patch.object(telemetry, "_load_readers") as loader, self.assertRaises(RuntimeError):
                telemetry.read_once(True, True)
            loader.assert_not_called()
        finally:
            telemetry._LIVE_LOCK.release()

    def test_extra_fields_use_exact_offsets_and_widths(self):
        self.assertEqual(telemetry.extra_fields(payload_hex()),
                         {"brightness_raw": 3, "idle_threshold_raw": 120000,
                          "sleep_interval_raw": 900000, "idle_counter_raw": 123456})
        for malformed in [None, "00" * 4, "00" * 383, "00" * 385, "zz" * 384, " " * 768]:
            with self.subTest(malformed=str(malformed)[:20]), self.assertRaises(ValueError):
                telemetry.extra_fields(malformed)

    def test_normalization_does_not_promote_internal_percent_or_invalid_standard(self):
        for standard in [None, battery_receipt("2026-10-24T00:01:00+00:00"),
                         {**battery_receipt(), "value_hex": "ff"},
                         {**battery_receipt(), "battery_percent_reported_by_gatt": True}]:
            row = telemetry._normalize(wide_receipt(), standard, SimpleNamespace(decode_payload=decode), "saved")
            self.assertIsNone(row["reported_percent"])
            self.assertEqual(row["target_percent"], 100)
            self.assertEqual(row["fields"]["restored_percent_raw"], 99)

    def test_failure_receipts_and_cleanup_are_disclosed(self):
        events = []
        bad = {"captured_at_utc": "2026-10-24T00:00:00+00:00", "result": "timeout_no_retry",
               "cleanup_errors": ["close failed"]}
        modules = fake_readers(events, wide_result=bad)
        with patch.object(telemetry, "_load_readers", return_value=modules):
            row = telemetry.read_once(True, True)
        self.assertIsNone(row["sensor_sample"])
        self.assertEqual(row["reported_percent"], 82)
        self.assertTrue(any("timeout_no_retry" in text for text in row["warnings"]))
        self.assertTrue(any("close failed" in text for text in row["warnings"]))

    def test_saved_receipts_use_nearest_30_seconds_and_preserve_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            wide_dir, battery_dir = Path(directory) / "wide", Path(directory) / "battery"
            wide_dir.mkdir()
            battery_dir.mkdir()
            for name, value in [("one", wide_receipt()),
                                ("two", wide_receipt("2026-10-24T00:02:00+00:00")),
                                ("naive", wide_receipt("2026-10-24T00:03:00")),
                                ("wrong", {**wide_receipt(), "reader_source_sha256": "wrong"})]:
                (wide_dir / f"observation-{name}.json").write_text(json.dumps(value), encoding="utf-8")
            for name, value in [("near", battery_receipt()),
                                ("far", battery_receipt("2026-10-24T00:00:27+00:00", 81))]:
                (battery_dir / f"observation-{name}.json").write_text(json.dumps(value), encoding="utf-8")
            with patch.object(telemetry, "WIDE_OBSERVATION_DIR", wide_dir), \
                    patch.object(telemetry, "BATTERY_OBSERVATION_DIR", battery_dir), \
                    patch.object(telemetry, "_load_readers", return_value=fake_readers([])):
                rows = telemetry.saved_observations()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["reported_percent"], 82)
            self.assertIsNone(rows[1]["reported_percent"])
            self.assertEqual(rows[0]["timestamp"], "2026-10-24T00:00:00+00:00")
            self.assertTrue(all(row["source"] == "saved" for row in rows))
            self.assertIn("saved_receipt_path", rows[0]["raw"]["wide"])

    def test_demo_never_reads_files_or_loads_devices(self):
        with patch.object(telemetry, "_load_readers", side_effect=AssertionError("No readers")), \
                patch.object(Path, "read_bytes", side_effect=AssertionError("No files")):
            rows = telemetry.demo_observations()
        self.assertEqual(len(rows), 12)
        self.assertTrue(all(row["source"] == "demo" for row in rows))
        self.assertTrue(all(row["raw"] == {"demo": True} for row in rows))


if __name__ == "__main__":
    unittest.main()
