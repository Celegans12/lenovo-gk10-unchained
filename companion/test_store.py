"""Device-free regression tests for bounded local state and untrusted profiles."""
from copy import deepcopy
from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock


def _fake_protocol():
    """Strict stand-in: validate arguments but never construct/send HID reports."""
    module = types.ModuleType("protocol")
    module.calls = []

    def integer(value, low, high):
        if type(value) is not int or not low <= value <= high:
            raise ValueError("Invalid integer argument")

    def fields(values, allowed, required=None):
        if not isinstance(values, dict) or set(values) - set(allowed):
            raise ValueError("Unexpected action fields")
        if not set(allowed if required is None else required) <= set(values):
            raise ValueError("Missing action fields")

    def compile_action(action, values):
        module.calls.append((action, deepcopy(values)))
        if action == "remap":
            fields(values, {"bank", "source", "destination"})
            integer(values["bank"], 1, 2)
            integer(values["source"], 4, 231)
            integer(values["destination"], 4, 231)
        elif action == "macro":
            fields(values, {"bank", "trigger", "repeats", "events"})
            integer(values["bank"], 1, 2)
            integer(values["trigger"], 4, 231)
            integer(values["repeats"], 1, 255)
            events = values["events"]
            if not isinstance(events, list) or not 1 <= len(events) <= 60:
                raise ValueError("Invalid events")
            pressed = set()
            for event in events:
                fields(event, {"hid", "release", "delay_ms"})
                integer(event["hid"], 4, 231)
                integer(event["delay_ms"], 0, 65535)
                if type(event["release"]) is not bool:
                    raise ValueError("release must be boolean")
                if event["release"]:
                    if event["hid"] not in pressed:
                        raise ValueError("Unmatched release")
                    pressed.remove(event["hid"])
                else:
                    if event["hid"] in pressed:
                        raise ValueError("Repeated key down")
                    pressed.add(event["hid"])
            if pressed:
                raise ValueError("Unreleased key")
        elif action == "lighting":
            fields(values, {"profile", "mode", "brightness", "speed", "color"})
            for key, low, high in (("profile", 1, 3), ("mode", 0, 12),
                                   ("brightness", 0, 4), ("speed", 0, 4),
                                   ("color", 0, 7)):
                integer(values[key], low, high)
        elif action == "power":
            fields(values, {"sleep", "debounce"}, set())
            if not values:
                raise ValueError("Empty power action")
            for key, value in values.items():
                integer(value, 1, 4 if key == "sleep" else 3)
        elif action == "fn_mode":
            fields(values, {"latch"})
            if type(values["latch"]) is not bool:
                raise ValueError("latch must be boolean")
        else:
            raise ValueError("Unexpected profile action")
        return {"action": action, "summary": "inert test validation",
                "experimental": True, "warnings": [], "reports": [],
                "delays_ms": []}

    module.compile_action = compile_action
    return module


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.directory = self.root / "data"
        self.protocol = _fake_protocol()
        self.device_calls = []
        forbidden_modules = {}
        for name, methods in {
                "hid_transport": ("discover", "send_plan", "read_status"),
                "telemetry": ("read_once",),
                "hid": ("enumerate", "device"),
        }.items():
            module = types.ModuleType(name)
            for method in methods:
                forbidden = mock.Mock(side_effect=AssertionError("Storage touched a device"))
                setattr(module, method, forbidden)
                self.device_calls.append(forbidden)
            forbidden_modules[name] = module
        spec = importlib.util.spec_from_file_location(
            "_companion_store_under_test", Path(__file__).with_name("store.py"))
        self.module = importlib.util.module_from_spec(spec)
        patches = {"protocol": self.protocol,
                   "_companion_store_under_test": self.module, **forbidden_modules}
        self.modules_patch = mock.patch.dict(sys.modules, patches)
        self.modules_patch.start()
        self.addCleanup(self.modules_patch.stop)
        spec.loader.exec_module(self.module)
        self.store = self.module.Store(self.directory)

    def tearDown(self):
        for operation in self.device_calls:
            operation.assert_not_called()

    @staticmethod
    def data():
        return {
            "mappings": [{"bank": 1, "source": 4, "destination": 5}],
            "macros": [{"bank": 2, "trigger": 6, "repeats": 2, "events": [
                {"hid": 7, "release": False, "delay_ms": 10},
                {"hid": 7, "release": True, "delay_ms": 20},
            ]}],
            "lighting": {"profile": 1, "mode": 2, "brightness": 3,
                         "speed": 4, "color": 5},
            "power": {"sleep": 2, "debounce": 1},
            "fn_mode": {"latch": False},
        }

    def document(self):
        return {"id": "1234567890abcdef1234567890abcdef", "name": "Imported plan",
                "updated_at": "2026-10-24T10:00:00+00:00", "schema_version": 1,
                "data": self.data()}

    def write_import(self, document):
        path = self.root / "incoming.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def assert_utc(self, timestamp):
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        self.assertIsNotNone(parsed.tzinfo)
        self.assertEqual(parsed.utcoffset(), timedelta(0))

    def state_path(self, marker):
        for path in self.directory.glob("*.json"):
            document = json.loads(path.read_text(encoding="utf-8"))
            if document.get("entries") and marker in document["entries"][0]:
                return path
        self.fail("No persisted state document contains the expected entry")

    def test_empty_store_and_module_import_are_inert(self):
        self.assertEqual(self.protocol.calls, [])
        self.assertEqual(self.store.history(), [])
        self.assertEqual(self.store.activity(), [])
        self.assertEqual(self.store.list_profiles(), [])

    def test_history_persists_tail_order_and_isolates_mutable_values(self):
        record = {"source": "live", "sequence": 0, "raw": {"values": [1, 2]}}
        returned = self.store.append_history(record)
        record["raw"]["values"].append(3)
        returned["raw"]["values"].append(4)
        for sequence in range(1, 4):
            self.store.append_history({"sequence": sequence})
        restarted = self.module.Store(self.directory)
        all_records = restarted.history()
        self.assertEqual([item["sequence"] for item in all_records], [0, 1, 2, 3])
        self.assertEqual(all_records[0]["raw"]["values"], [1, 2])
        self.assertEqual([item["sequence"] for item in restarted.history(2)], [2, 3])
        all_records[0]["raw"]["values"].append(5)
        self.assertEqual(restarted.history()[0]["raw"]["values"], [1, 2])

    def test_activity_has_timestamp_level_message_and_isolated_details(self):
        details = {"reports": [1, 2]}
        result = self.store.log("warning", "Sent without acknowledgement", device=details)
        self.assertEqual(set(result), {"timestamp", "level", "message", "details"})
        self.assert_utc(result["timestamp"])
        self.assertEqual(result["level"], "WARNING")
        details["reports"].append(3)
        result["details"]["device"]["reports"].append(4)
        self.store.log("INFO", "Another operation", sequence=2)
        restarted = self.module.Store(self.directory)
        entries = restarted.activity()
        self.assertEqual(entries[0]["details"]["device"]["reports"], [1, 2])
        self.assertEqual(restarted.activity(1)[0]["message"], "Another operation")
        entries[0]["details"].clear()
        self.assertIn("device", restarted.activity()[0]["details"])

    def test_persisted_history_and_activity_rotate_at_two_thousand(self):
        # Seed an existing full store, then exercise public reads and appends at
        # the actual 2000-entry boundary without thousands of redundant fsyncs.
        self.store.append_history({"sequence": 0})
        self.store.log("INFO", "Entry", sequence=0)
        history_path = self.state_path("sequence")
        activity_path = self.state_path("message")
        for path, make_entry in (
                (history_path, lambda i: {"sequence": i}),
                (activity_path, lambda i: {"timestamp": "2026-10-24T00:00:00Z",
                                          "level": "INFO", "message": "Entry",
                                          "details": {"sequence": i}})):
            document = json.loads(path.read_text(encoding="utf-8"))
            document["entries"] = [make_entry(i) for i in range(2000)]
            path.write_text(json.dumps(document), encoding="utf-8")
        for sequence in (2000, 2001):
            self.store.append_history({"sequence": sequence})
            self.store.log("INFO", "Entry", sequence=sequence)
        restarted = self.module.Store(self.directory)
        history = restarted.history(9999)
        activity = restarted.activity(9999)
        self.assertEqual(len(history), 2000)
        self.assertEqual(len(activity), 2000)
        self.assertEqual([history[0]["sequence"], history[-1]["sequence"]], [2, 2001])
        self.assertEqual([activity[0]["details"]["sequence"],
                          activity[-1]["details"]["sequence"]], [2, 2001])
        self.assertEqual(len(restarted.history()), 120)
        self.assertEqual(len(restarted.activity()), 200)
        for path in (history_path, activity_path):
            self.assertEqual(len(json.loads(path.read_text())["entries"]), 2000)

    def test_limits_are_nonnegative_integers(self):
        self.store.append_history({"sequence": 0})
        self.store.log("INFO", "Entry")
        for operation in (self.store.history, self.store.activity):
            self.assertEqual(operation(0), [])
            for limit in (-1, True, False, 1.0, "2", None):
                with self.subTest(operation=operation.__name__, limit=limit):
                    with self.assertRaises(ValueError):
                        operation(limit)

    def test_history_byte_limit_drops_oldest_and_keeps_newest(self):
        payload = "x" * (200 * 1024)
        for sequence in range(43):
            self.store.append_history({"sequence": sequence, "payload": payload})
        records = self.module.Store(self.directory).history(2000)
        self.assertLess(len(records), 43)
        self.assertEqual(records[-1]["sequence"], 42)
        self.assertEqual([entry["sequence"] for entry in records],
                         list(range(records[0]["sequence"], 43)))
        self.assertLessEqual(self.state_path("sequence").stat().st_size, 8 * 1024 * 1024)

    def test_non_json_and_oversized_entries_leave_state_unchanged(self):
        self.store.append_history({"sequence": 1})
        for record in ([], None, {"value": float("nan")}, {"value": float("inf")},
                       {"value": object()}, {"payload": "x" * (256 * 1024)}):
            with self.subTest(kind=type(record).__name__):
                with self.assertRaises(ValueError):
                    self.store.append_history(record)
                self.assertEqual(self.store.history(), [{"sequence": 1}])

    def test_profile_roundtrip_compiles_all_sections_and_copies_values(self):
        data = self.data()
        original = deepcopy(data)
        profile = self.store.save_profile("  Desk – work  ", data)
        self.assertEqual(set(profile), {"id", "name", "updated_at", "schema_version", "data"})
        self.assertRegex(profile["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(profile["name"], "Desk – work")
        self.assertIs(type(profile["schema_version"]), int)
        self.assertEqual(profile["schema_version"], 1)
        self.assert_utc(profile["updated_at"])
        self.assertCountEqual([action for action, _ in self.protocol.calls],
                              ["remap", "macro", "lighting", "power", "fn_mode"])
        data["macros"][0]["events"].clear()
        profile["data"]["power"]["sleep"] = 4
        restarted = self.module.Store(self.directory)
        loaded = restarted.load_profile(profile["id"])
        self.assertEqual(loaded["data"], original)
        loaded["data"]["lighting"].clear()
        self.assertEqual(restarted.load_profile(profile["id"])["data"], original)
        self.assertEqual([item["id"] for item in restarted.list_profiles()], [profile["id"]])

    def test_omitted_sections_and_name_boundary_are_allowed(self):
        profile = self.store.save_profile("x" * 80, {})
        self.assertEqual(self.store.load_profile(profile["id"])["data"], {})
        self.assertEqual(len(profile["name"]), 80)

    def test_names_reject_controls_and_path_characters(self):
        names = ["", "   ", "x" * 81, ".", "..", None, 123]
        names += ["bad" + char + "name" for char in '/\\:*?"<>|\x00\n\r\t\x1f\x7f']
        for name in names:
            with self.subTest(name=repr(name)):
                with self.assertRaises(ValueError):
                    self.store.save_profile(name, {})
        self.assertEqual(self.store.list_profiles(), [])

    def test_profile_ids_cannot_traverse_or_address_arbitrary_paths(self):
        victim = self.root / "victim.json"
        victim.write_text("preserve me", encoding="utf-8")
        output = self.root / "export.json"
        ids = ["", "..", "../victim", "..\\victim", str(victim),
               "a/b", "a\\b", "A" * 32, "a" * 31, "a" * 33, None, 7]
        for profile_id in ids:
            with self.subTest(profile_id=profile_id):
                with self.assertRaises(ValueError):
                    self.store.load_profile(profile_id)
                with self.assertRaises(ValueError):
                    self.store.export_profile(profile_id, output)
        self.assertEqual(victim.read_text(), "preserve me")
        self.assertFalse(output.exists())

    def test_unknown_sections_and_nested_action_errors_are_rejected(self):
        invalid = [[], {"raw": "aa55"}, {"mappings": {}}, {"mappings": [None]},
                   {"macros": "not a list"}, {"lighting": []}, {"power": {}},
                   {"fn_mode": {"latch": 1}},
                   {"mappings": [{"bank": True, "source": 4, "destination": 5}]},
                   {"mappings": [{"bank": 1, "source": 4, "destination": 5, "raw": 1}]},
                   {"lighting": {**self.data()["lighting"], "brightness": 5}},
                   {"power": {"sleep": 1, "reset": True}}]
        bad_event = self.data()["macros"]
        bad_event[0]["events"][0]["extra"] = 1
        invalid.append({"macros": bad_event})
        unbalanced = self.data()["macros"]
        unbalanced[0]["events"].pop()
        invalid.append({"macros": unbalanced})
        for data in invalid:
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    self.store.save_profile("Bad plan", data)
        self.assertEqual(self.store.list_profiles(), [])

    def test_protocol_is_resolved_at_validation_time(self):
        with mock.patch.object(self.protocol, "compile_action", side_effect=ValueError("blocked")):
            with self.assertRaisesRegex(ValueError, "blocked"):
                self.store.save_profile("Plan", {"fn_mode": {"latch": True}})
        self.assertEqual(self.store.list_profiles(), [])

    def test_export_and_import_preserve_plan_but_allocate_a_new_identity(self):
        original = self.store.save_profile("Travel", self.data())
        output = self.root / "travel.json"
        self.store.export_profile(original["id"], output)
        exported = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(exported, original)
        imported = self.store.import_profile(output)
        self.assertNotEqual(imported["id"], original["id"])
        self.assertRegex(imported["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(imported["data"], original["data"])
        self.assertEqual(imported["name"], original["name"])
        self.assert_utc(imported["updated_at"])
        self.assertEqual(len(self.store.list_profiles()), 2)
        self.assertEqual(self.store.load_profile(original["id"]), original)
        self.assertEqual(self.store.history(), [])
        self.assertEqual(self.store.activity(), [])

    def test_invalid_import_schema_never_creates_an_additional_profile(self):
        existing = self.store.save_profile("Existing", {})
        invalid_documents = []
        for key in self.document():
            document = self.document()
            del document[key]
            invalid_documents.append(document)
        for version in (True, False, 0, 2, 1.0, "1", None):
            invalid_documents.append({**self.document(), "schema_version": version})
        for key, value in (("unknown", 1), ("data", {"firmware": {}}),
                           ("id", "../escape"), ("id", "A" * 32),
                           ("name", "../escape"), ("updated_at", "yesterday"),
                           ("updated_at", "2026-10-24T12:00:00"), ("updated_at", 1)):
            invalid_documents.append({**self.document(), key: value})
        invalid_documents.extend([[], None, "profile"])
        for document in invalid_documents:
            with self.subTest(document=document):
                with self.assertRaises(ValueError):
                    self.store.import_profile(self.write_import(document))
                self.assertEqual([p["id"] for p in self.store.list_profiles()], [existing["id"]])

    def test_import_rejects_duplicate_fields_nonfinite_and_oversized_json(self):
        valid = json.dumps(self.document())
        documents = [valid.replace('"schema_version": 1',
                                   '"schema_version": 1, "schema_version": 1'),
                     valid.replace('"repeats": 2', '"repeats": NaN'),
                     valid + " " * (2 * 1024 * 1024), "{broken json"]
        path = self.root / "untrusted.json"
        for text in documents:
            with self.subTest(length=len(text)):
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.store.import_profile(path)
                self.assertEqual(self.store.list_profiles(), [])

    def test_corrupt_local_state_is_rejected_without_overwriting_it(self):
        self.store.append_history({"sequence": 1})
        path = self.state_path("sequence")
        invalid = ["[]", '{"schema_version":true,"entries":[]}',
                   '{"schema_version":1,"entries":[],"extra":1}',
                   '{"schema_version":1,"entries":[42]}', "{truncated"]
        for raw in invalid:
            with self.subTest(raw=raw):
                path.write_text(raw, encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.store.history()
                with self.assertRaises(ValueError):
                    self.store.append_history({"sequence": 2})
                self.assertEqual(path.read_text(), raw)

    def test_failed_atomic_replacements_preserve_published_files(self):
        self.store.append_history({"sequence": 1})
        self.store.log("INFO", "Original entry")
        profile = self.store.save_profile("Original plan", {})
        destination = self.root / "export.json"
        destination.write_text("previous export", encoding="utf-8")
        before = {path: path.read_bytes() for path in self.directory.rglob("*") if path.is_file()}
        operations = [lambda: self.store.append_history({"sequence": 2}),
                      lambda: self.store.log("INFO", "New entry"),
                      lambda: self.store.save_profile("New plan", {}),
                      lambda: self.store.export_profile(profile["id"], destination)]
        for operation in operations:
            with self.subTest(operation=operation):
                with mock.patch.object(self.module.os, "replace", side_effect=OSError("interrupted")):
                    with self.assertRaisesRegex(OSError, "interrupted"):
                        operation()
                after = {path: path.read_bytes() for path in self.directory.rglob("*") if path.is_file()}
                self.assertEqual(after, before)
                self.assertEqual(destination.read_text(), "previous export")
                self.assertFalse(list(self.root.rglob("*.tmp")))
        restarted = self.module.Store(self.directory)
        self.assertEqual(restarted.history(), [{"sequence": 1}])
        self.assertEqual(restarted.activity()[0]["message"], "Original entry")
        self.assertEqual(restarted.load_profile(profile["id"]), profile)


if __name__ == "__main__":
    unittest.main()
