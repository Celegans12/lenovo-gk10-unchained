"""Offline protocol regressions: exact packets, source tables and safe bounds."""
import copy
import hashlib
from pathlib import Path
import unittest

import protocol as p


def tap(hid=4, delay=10):
    return [{"hid": hid, "release": False, "delay_ms": delay},
            {"hid": hid, "release": True, "delay_ms": delay}]


class ProtocolTests(unittest.TestCase):
    def test_key_table_matches_pinned_firmware(self):
        app = Path(__file__).resolve().parent.parent / "firmware/GK10-Lite-98-app.bin"
        data = app.read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), p.APP_SHA256)
        self.assertEqual(p._REVERSE_TABLE, data[0x26649:0x26749])
        self.assertEqual(len(p._REVERSE_TABLE), 256)
        self.assertEqual([p._REVERSE_TABLE[x] for x in (4, 0x29, 0x39, 0xE0, 0xE1, 0xE6)],
                         [1, 38, 53, 92, 93, 98])
        self.assertTrue(all(p._REVERSE_TABLE[hid] for hid in p.KEYS))

    def test_caps_to_escape_exact_packet_and_classification(self):
        plan = p.compile_action("remap", dict(bank=1, source=0x39, destination=0x29))
        self.assertEqual(plan["reports"], [bytes.fromhex("00aa55cc330601") + bytes(58),
                                           bytes.fromhex("00aa55cc3304013929") + bytes(56)])
        self.assertFalse(plan["experimental"])
        self.assertEqual(plan["delays_ms"], [100, 50])
        self.assertTrue(any("lighting profile 1" in w for w in plan["warnings"]))
        self.assertTrue(any("macro" in w for w in plan["warnings"]))

    def test_restore_only_changes_one_source_not_global_reset(self):
        plan = p.compile_action("restore_remap", dict(bank=2, source=0x39))
        self.assertEqual(plan["reports"][1][5:9], bytes.fromhex("04023939"))
        self.assertTrue(plan["experimental"])
        with self.assertRaises(p.ProtocolError):
            p.compile_action("restore_remap", dict(bank=1, source=57, destination=41))

    def test_unsupported_table_entries_and_fn_are_rejected_in_every_key_role(self):
        for hid in (0, 3, 0x32, 0x66, 0x85, 0x88, 0xDF, 0xE8, 0xF0, 0xFF):
            with self.subTest(hid=hid):
                self.assertNotIn(hid, p.KEYS)
                for values in (dict(bank=1, source=hid, destination=4), dict(bank=1, source=4, destination=hid)):
                    with self.assertRaises(p.ProtocolError):
                        p.compile_action("remap", values)
                with self.assertRaises(p.ProtocolError):
                    p.compile_action("macro", dict(bank=1, trigger=hid, repeats=1, events=tap()))
                with self.assertRaises(p.ProtocolError):
                    p.compile_action("macro", dict(bank=1, trigger=4, repeats=1, events=tap(hid)))

    def test_delay_boundaries_and_firmware_scale_correction(self):
        cases = {0: (1, 10), 9: (1, 10), 10: (1, 10), 11: (1, 10),
                 310: (31, 310), 311: (0x26, 300), 1550: (0x3F, 1550),
                 1551: (0x4F, 1500), 2000: (0x54, 2000), 3100: (0x5F, 3100),
                 3101: (0x63, 3000), 31000: (0x7F, 31000)}
        for requested, expected in cases.items():
            self.assertEqual(p.quantize_delay(requested), expected)
        for bad in (-1, 31001, 1.5, "10", True, None):
            with self.assertRaises(p.ProtocolError):
                p.quantize_delay(bad)

    def test_sixty_events_fill_124_bytes_with_sixteen_byte_last_chunk(self):
        plan = p.compile_action("macro", dict(bank=2, trigger=0x39, repeats=255, events=tap() * 30))
        self.assertEqual([r[5] for r in plan["reports"]], [6, 0, 1, 2])
        self.assertTrue(plan["experimental"])
        record = b"".join(r[6:60] for r in plan["reports"][1:])
        self.assertEqual(record[:4], bytes((2, 57, 255, 60)))
        self.assertEqual(record[4:124], bytes((4, 1, 4, 0x81)) * 30)
        self.assertEqual(record[124:], bytes(38))
        self.assertEqual(plan["reports"][-1][22:], bytes(43))
        self.assertEqual(p.validate_plan(plan), (tuple(plan["reports"]), tuple(plan["delays_ms"])))

    def test_macro_quantized_encoding_is_not_requantized_during_validation(self):
        for delay in (0, 311, 1551, 2000, 3101, 31000):
            plan = p.compile_action("macro", dict(bank=1, trigger=57, repeats=1, events=tap(delay=delay)))
            p.validate_plan(plan)
            code, nominal = p.quantize_delay(delay)
            self.assertEqual(plan["reports"][1][10:14], bytes((4, code, 4, code | 128)))
            self.assertTrue(any(str(nominal) in w for w in plan["warnings"]))

    def test_macro_balance_bounds_and_event_fields(self):
        bad_events = [[], tap() * 31, [tap()[0]], [tap()[1], tap()[0]],
                      [tap()[0], tap()[0], tap()[1], tap()[1]],
                      [dict(hid=4, release=0, delay_ms=10), tap()[1]],
                      [dict(hid=4, release=False, delay_ms=10, raw=1), tap()[1]]]
        for events in bad_events:
            with self.subTest(events=events), self.assertRaises(p.ProtocolError):
                p.compile_action("macro", dict(bank=1, trigger=57, repeats=1, events=events))
        for repeats in (0, 256, True, "1"):
            with self.assertRaises(p.ProtocolError):
                p.compile_action("macro", dict(bank=1, trigger=57, repeats=repeats, events=tap()))

    def test_macro_active_key_limit(self):
        for count in (10, 11):
            events = [dict(hid=hid, release=False, delay_ms=10) for hid in range(4, 4 + count)]
            events += [dict(hid=hid, release=True, delay_ms=10) for hid in range(4, 4 + count)]
            if count == 11:
                with self.assertRaises(p.ProtocolError):
                    p.compile_action("macro", dict(bank=1, trigger=57, repeats=1, events=events))
            else:
                p.validate_plan(p.compile_action("macro", dict(bank=1, trigger=57, repeats=1, events=events)))

    def test_lighting_bounds_and_exact_order(self):
        values = dict(profile=3, mode=12, brightness=4, speed=4, color=7)
        plan = p.compile_action("lighting", values)
        self.assertEqual(plan["reports"][0], bytes.fromhex("00aa55cc330603") + bytes(58))
        self.assertEqual(plan["reports"][1], bytes.fromhex("00aa55cc33070c04040007") + bytes(54))
        for key, bad in (("profile", 0), ("profile", 4), ("mode", 13), ("brightness", 5), ("speed", -1), ("color", 8)):
            with self.subTest(key=key, bad=bad), self.assertRaises(p.ProtocolError):
                p.compile_action("lighting", {**values, key: bad})

    def test_power_fn_and_status(self):
        for values, expected in ((dict(sleep=4), [bytes((0x0C, 4))]),
                                 (dict(debounce=1), [bytes((0x0D, 1))]),
                                 (dict(sleep=1, debounce=3), [bytes((0x0C, 1)), bytes((0x0D, 3))])):
            plan = p.compile_action("power", values)
            self.assertEqual([r[5:7] for r in plan["reports"]], expected)
            p.validate_plan(plan)
        for bad in ({}, dict(sleep=0), dict(sleep=5), dict(debounce=0), dict(debounce=4)):
            with self.assertRaises(p.ProtocolError):
                p.compile_action("power", bad)
        for latch in (False, True):
            plan = p.compile_action("fn_mode", dict(latch=latch))
            self.assertEqual(plan["reports"][0][5:7], bytes((0x10, int(latch))))
            p.validate_plan(plan)
        with self.assertRaises(p.ProtocolError):
            p.compile_action("fn_mode", dict(latch=1))
        plan = p.compile_action("status", {})
        self.assertEqual(plan["reports"], [bytes.fromhex("00aa55cc330e") + bytes(59)])
        self.assertFalse(plan["experimental"])

    def test_strict_schema_rejects_unknown_actions_fields_and_integer_bools(self):
        for action in ("raw", "flash", "reset", "boot", "F0", "F6", "", 4, None):
            with self.assertRaises(p.ProtocolError):
                p.compile_action(action, {})
        for values in (None, [], dict(bank=1, source=4), dict(bank=1, source=4, destination=5, command=15),
                       dict(bank=True, source=4, destination=5), dict(bank=3, source=4, destination=5)):
            with self.assertRaises(p.ProtocolError):
                p.compile_action("remap", values)
        with self.assertRaises(p.ProtocolError):
            p.compile_action("status", dict(raw=1))

    def test_transport_validator_rejects_injected_command_padding_order_and_metadata(self):
        original = p.compile_action("remap", dict(bank=1, source=57, destination=41))
        for position, value in ((0, 1), (1, 0), (5, 0xF0), (5, 0xF6), (5, 0x0F), (5, 9), (64, 1)):
            plan = copy.deepcopy(original)
            packet = bytearray(plan["reports"][1])
            packet[position] = value
            plan["reports"][1] = bytes(packet)
            with self.subTest(position=position, value=value), self.assertRaises(p.ProtocolError):
                p.validate_plan(plan)
        for key, value in (("experimental", True), ("delays_ms", [0, 0]), ("action", "status"),
                           ("reports", list(reversed(original["reports"]))), ("raw", 1)):
            with self.subTest(key=key), self.assertRaises(p.ProtocolError):
                p.validate_plan({**original, key: value})

    def test_transport_validator_rejects_macro_overflow_and_unbalanced_wire_events(self):
        original = p.compile_action("macro", dict(bank=1, trigger=57, repeats=1, events=tap()))
        for report_index, byte_index, value in ((1, 9, 61), (1, 9, 0), (1, 13, 1), (1, 11, 0),
                                              (1, 14, 5), (2, 64, 1), (3, 22, 1), (1, 7, 0xFF)):
            plan = copy.deepcopy(original)
            packet = bytearray(plan["reports"][report_index])
            packet[byte_index] = value
            plan["reports"][report_index] = bytes(packet)
            with self.subTest(report=report_index, byte=byte_index), self.assertRaises(p.ProtocolError):
                p.validate_plan(plan)


if __name__ == "__main__":
    unittest.main()
