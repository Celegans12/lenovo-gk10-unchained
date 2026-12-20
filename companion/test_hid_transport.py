"""Fake HID API only. These tests must never enumerate real devices."""
import copy
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import hid_transport as h
import protocol


def entry(pid=h.USB_PID, **changes):
    result = dict(path=b"fake-usb" if pid == h.USB_PID else b"fake-receiver", vendor_id=h.VID,
                  product_id=pid, serial_number=None if pid == h.USB_PID else h.RECEIVER_SERIAL,
                  usage_page=0xFF02, usage=2, interface_number=0)
    result.update(changes)
    return result


class FakeDevice:
    def __init__(self, api):
        self.api = api
        self.writes = []
        self.opened = []
        self.read_calls = []
        self.closed = False

    def open_path(self, path):
        self.opened.append(path)
        if self.api.open_error:
            raise OSError("fake open error")

    def get_serial_number_string(self):
        return self.api.serial

    def write(self, report):
        self.writes.append(report)
        result = self.api.write_results.pop(0) if self.api.write_results else 65
        if isinstance(result, Exception):
            raise result
        return result

    def read(self, length, timeout_ms):
        self.read_calls.append((length, timeout_ms))
        result = self.api.read_results.pop(0) if self.api.read_results else []
        if isinstance(result, Exception):
            raise result
        return result

    def close(self):
        self.closed = True


class FakeHid:
    def __init__(self, entries=None):
        self.entries = [entry()] if entries is None else entries
        self.enumeration_calls = []
        self.snapshots = []
        self.devices = []
        self.write_results = []
        self.read_results = []
        self.serial = h.RECEIVER_SERIAL
        self.open_error = False

    def enumerate(self, vid, pid):
        self.enumeration_calls.append((vid, pid))
        return self.snapshots.pop(0) if self.snapshots else self.entries

    def device(self):
        device = FakeDevice(self)
        self.devices.append(device)
        return device


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeHid()
        self.api_patch = patch.object(h, "_get_hid_api", return_value=self.api)
        self.api_patch.start()
        self.sleep_patch = patch.object(h.time, "sleep")
        self.sleep = self.sleep_patch.start()
        self.addCleanup(self.api_patch.stop)
        self.addCleanup(self.sleep_patch.stop)

    def select(self):
        return h.discover()[0]["id"]

    def test_imports_do_not_touch_hid(self):
        code = """
import sys, types
trap = types.ModuleType('hid')
def fail(*a, **k):
    raise RuntimeError('unexpected HID access during import')
trap.enumerate = fail
trap.device = fail
sys.modules['hid'] = trap
import protocol, hid_transport
print('offline imports ok')
"""
        result = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                                cwd=Path(__file__).resolve().parent, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("offline imports ok", result.stdout)

    def test_discovery_has_no_device_handle_and_hides_paths(self):
        self.api.entries = [entry(), entry(h.RECEIVER_PID)]
        found = h.discover()
        self.assertEqual(len(found), 2)
        self.assertEqual(self.api.devices, [])
        self.assertEqual({x["transport"] for x in found}, {"usb", "receiver"})
        for item in found:
            self.assertEqual(set(item), {"id", "name", "transport", "vid", "pid", "serial"})
            self.assertNotIn("fake-", str(item))
        self.assertEqual(self.api.enumeration_calls, [(h.VID, 0)])

    def test_filters_pid_collisions_wrong_usage_and_missing_identity(self):
        self.api.entries = [entry(vendor_id=0), entry(product_id=0xB000), entry(usage_page=1),
                            entry(usage=1), entry(interface_number=1), entry(interface_number=-1),
                            entry(path="string-path"), entry(path=b""), entry(h.RECEIVER_PID, serial_number=None),
                            entry(h.RECEIVER_PID, serial_number="other"), entry(h.RECEIVER_PID, usage_page=1)]
        self.assertEqual(h.discover(), [])
        self.assertEqual(self.api.devices, [])

    def test_sends_once_rechecks_identity_and_reports_unacknowledged(self):
        device_id = self.select()
        plan = protocol.compile_action("remap", dict(bank=1, source=57, destination=41))
        result = h.send_plan(device_id, plan)
        self.assertEqual(result["status"], "sent_unacknowledged")
        self.assertEqual(result["report_count"], 2)
        self.assertEqual(len(self.api.enumeration_calls), 3)
        device = self.api.devices[0]
        self.assertEqual(device.writes, plan["reports"])
        self.assertEqual(device.opened, [b"fake-usb"])
        self.assertEqual(device.read_calls, [])
        self.assertTrue(device.closed)
        self.assertEqual([x.args[0] for x in self.sleep.call_args_list], [0.1, 0.05])

    def test_receiver_requires_serial_after_open(self):
        self.api.entries = [entry(h.RECEIVER_PID)]
        device_id = self.select()
        self.api.serial = "different serial"
        with self.assertRaisesRegex(h.TransportError, "serial verification"):
            h.send_plan(device_id, protocol.compile_action("fn_mode", dict(latch=False)))
        self.assertEqual(self.api.devices[0].writes, [])
        self.assertTrue(self.api.devices[0].closed)

    def test_unplug_or_identity_change_before_open_sends_nothing(self):
        device_id = self.select()
        self.api.entries = [entry(usage_page=1)]
        with self.assertRaisesRegex(h.TransportError, "identity changed"):
            h.send_plan(device_id, protocol.compile_action("status", {}))
        self.assertEqual(self.api.devices, [])

    def test_identity_change_during_open_closes_without_writing(self):
        device_id = self.select()
        self.api.snapshots = [[entry()], [entry(product_id=0x8FFF, serial_number="wrong")]]
        with self.assertRaises(h.TransportError):
            h.send_plan(device_id, protocol.compile_action("status", {}))
        self.assertEqual(self.api.devices[0].writes, [])
        self.assertTrue(self.api.devices[0].closed)

    def test_arbitrary_path_and_malformed_plan_rejected_before_open(self):
        with self.assertRaises(h.TransportError):
            h.send_plan("fake-usb", protocol.compile_action("status", {}))
        device_id = self.select()
        count = len(self.api.enumeration_calls)
        for command in (0xF0, 0xF6, 0x0F, 9, 0xFF):
            plan = protocol.compile_action("status", {})
            packet = bytearray(plan["reports"][0])
            packet[5] = command
            plan["reports"][0] = bytes(packet)
            with self.assertRaises(protocol.ProtocolError):
                h.send_plan(device_id, plan)
        self.assertEqual(len(self.api.enumeration_calls), count)
        self.assertEqual(self.api.devices, [])

    def test_short_and_uncertain_write_stop_group_without_retry(self):
        device_id = self.select()
        plan = protocol.compile_action("macro", dict(bank=1, trigger=57, repeats=1,
            events=[dict(hid=4, release=False, delay_ms=10), dict(hid=4, release=True, delay_ms=10)]))
        for failure in (0, 64, -1, None, True, OSError("fake uncertain write")):
            self.api.write_results = [65, failure]
            with self.subTest(failure=failure), self.assertRaises(h.PartialWriteError) as caught:
                h.send_plan(device_id, plan)
            self.assertEqual(caught.exception.completed_reports, 1)
            self.assertEqual(caught.exception.attempted_reports, 2)
            self.assertEqual(caught.exception.total_reports, 4)
            self.assertIn("not retried", str(caught.exception))
            self.assertEqual(self.api.devices[-1].writes, plan["reports"][:2])
            self.assertTrue(self.api.devices[-1].closed)

    def test_open_error_sends_nothing(self):
        device_id = self.select()
        self.api.open_error = True
        with self.assertRaisesRegex(h.TransportError, "nothing was sent"):
            h.send_plan(device_id, protocol.compile_action("status", {}))
        self.assertEqual(self.api.devices[0].writes, [])
        self.assertTrue(self.api.devices[0].closed)

    def test_exact_status_fields_and_unknown_charging(self):
        payload = bytes.fromhex("aa55cc330e5a03") + bytes(57)
        for data in (payload, b"\x00" + payload, list(b"\x00" + payload)):
            parsed = h.parse_status(data)
            self.assertEqual(parsed["battery_percent"], 90)
            self.assertEqual(parsed["link_raw"], 3)
            self.assertEqual(parsed["charging_raw"], 0)
            self.assertIsNone(parsed["charging"])
            self.assertEqual(parsed["source"], "live")
            self.assertNotIn("firmware_version", parsed)

    def test_malformed_status_not_misread_as_battery(self):
        for data in (b"", bytes(65), bytes.fromhex("aa55cc330e5a03"),
                     bytes.fromhex("aa55cc330fff03") + bytes(57),
                     bytes.fromhex("aa55cc330e6503") + bytes(57), [256]):
            with self.subTest(data=data), self.assertRaises(h.TransportError):
                h.parse_status(data)

    def test_read_status_only_queries_once_then_bounded_read(self):
        device_id = self.select()
        self.api.read_results = [list(b"\x00" + bytes.fromhex("aa55cc330e5a03") + bytes(57))]
        result = h.read_status(device_id)
        self.assertEqual(result["battery_percent"], 90)
        self.assertEqual(result["transport"], "usb")
        device = self.api.devices[0]
        self.assertEqual(device.writes, protocol.compile_action("status", {})["reports"])
        self.assertEqual(len(device.read_calls), 1)
        self.assertEqual(device.read_calls[0][0], 65)
        self.assertTrue(0 < device.read_calls[0][1] <= 1000)
        self.assertTrue(device.closed)

    def test_status_timeout_or_unrelated_frames_never_retry_query(self):
        device_id = self.select()
        for frames, calls in (([], 1), ([list(bytes(65))] * 20, 8), ([OSError("read failed")], 1)):
            self.api.read_results = copy.deepcopy(frames)
            with self.assertRaises(h.TransportError):
                h.read_status(device_id)
            device = self.api.devices[-1]
            self.assertEqual(len(device.writes), 1)
            self.assertEqual(len(device.read_calls), calls)
            self.assertTrue(device.closed)


if __name__ == "__main__":
    unittest.main()
