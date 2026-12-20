"""Atomic local plans and bounded observation/activity history; no device I/O."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import uuid


SCHEMA_VERSION = 1
MAX_HISTORY = 2000
MAX_ACTIVITY = 2000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_STATE_BYTES = 8 * 1024 * 1024
MAX_ENTRY_BYTES = 256 * 1024
_ID_RE = re.compile(r"[0-9a-f]{32}\Z")
_PROFILE_KEYS = {"id", "name", "updated_at", "schema_version", "data"}
_SECTIONS = {"mappings", "macros", "lighting", "power", "fn_mode"}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def _json_bytes(value):
    try:
        return (json.dumps(value, ensure_ascii=False, allow_nan=False,
                           indent=2) + "\n").encode("utf-8")
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise ValueError("Data must contain finite, JSON-serializable values") from exc


def _clone(value):
    # A JSON roundtrip rejects executable/custom objects and isolates callers.
    return json.loads(_json_bytes(value), object_pairs_hook=_object_pairs)


def _read_json(path, max_bytes):
    if path.is_symlink():
        raise ValueError("Symbolic-link data files are not supported")
    with path.open("rb") as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError("JSON file exceeds the supported size")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object_pairs,
                          parse_constant=lambda value: (_ for _ in ()).throw(
                              ValueError(f"Non-finite JSON number: {value}")))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Invalid JSON file") from exc


def _timestamp(value):
    if not isinstance(value, str):
        raise ValueError("updated_at must be an ISO timestamp with a timezone")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("updated_at must be an ISO timestamp with a timezone") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("updated_at must include a timezone")
    return value


def _name(value):
    if not isinstance(value, str):
        raise ValueError("Profile name must be text")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("Profile name contains a control character")
    value = value.strip()
    if not 1 <= len(value) <= 80 or value in {".", ".."}:
        raise ValueError("Profile name must contain 1 to 80 characters")
    if any(ord(char) < 32 or ord(char) == 127 or char in '/\\:*?"<>|'
           for char in value):
        raise ValueError("Profile name contains a control or path character")
    return value


def _profile_id(value):
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise ValueError("Invalid local profile ID")
    return value


def _validate_data(data):
    if not isinstance(data, dict) or set(data) - _SECTIONS:
        raise ValueError("Profile contains unknown sections or is not an object")
    # Resolve only on use. Importing this storage module cannot contact hardware.
    import protocol

    clean = _clone(data)
    for section, action, item_limit, key_fields in (
            ("mappings", "remap", 512, ("bank", "source")),
            ("macros", "macro", 128, ("bank", "trigger"))):
        if section not in clean:
            continue
        entries = clean[section]
        if not isinstance(entries, list) or len(entries) > item_limit:
            raise ValueError(f"{section} must be a bounded list")
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError(f"Each {section} entry must be an object")
            protocol.compile_action(action, entry)
            identity = tuple(entry[key] for key in key_fields)
            if identity in seen:
                raise ValueError(f"Duplicate {section} key in a bank")
            seen.add(identity)
    for section in ("lighting", "power", "fn_mode"):
        if section in clean:
            if not isinstance(clean[section], dict):
                raise ValueError(f"{section} must be an object")
            protocol.compile_action(section, clean[section])
    return clean


def _validate_profile(value):
    if not isinstance(value, dict) or set(value) != _PROFILE_KEYS:
        raise ValueError("Profile document must contain exactly the version 1 fields")
    if type(value["schema_version"]) is not int or value["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unsupported profile schema version")
    return {"id": _profile_id(value["id"]), "name": _name(value["name"]),
            "updated_at": _timestamp(value["updated_at"]),
            "schema_version": SCHEMA_VERSION, "data": _validate_data(value["data"])}


class Store:
    """Local JSON persistence. Profiles describe intended settings, never readback."""

    def __init__(self, directory):
        self.directory = Path(directory).expanduser().resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.profiles_dir = self.directory / "profiles"
        if self.profiles_dir.is_symlink():
            raise ValueError("Profile directory cannot be a symbolic link")
        self.profiles_dir.mkdir(exist_ok=True)
        self._lock = threading.RLock()

    @staticmethod
    def _atomic_write(path, value, max_bytes=MAX_FILE_BYTES):
        raw = _json_bytes(value)
        if len(raw) > max_bytes:
            raise ValueError("JSON data exceeds the supported size")
        if path.is_symlink():
            raise ValueError("Cannot replace a symbolic-link data file")
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent,
                                             prefix=".companion-", suffix=".tmp",
                                             delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _profile_path(self, profile_id):
        path = self.profiles_dir / (_profile_id(profile_id) + ".json")
        if path.resolve().parent != self.profiles_dir.resolve() or path.is_symlink():
            raise ValueError("Profile path must remain within local profiles")
        return path

    @staticmethod
    def _limit(value, maximum):
        if type(value) is not int or value < 0:
            raise ValueError("Limit must be a non-negative integer")
        return min(value, maximum)

    def _read_entries(self, filename, maximum):
        path = self.directory / filename
        if not path.exists():
            return []
        data = _read_json(path, MAX_STATE_BYTES)
        if not isinstance(data, dict) or set(data) != {"schema_version", "entries"} or \
                type(data["schema_version"]) is not int or data["schema_version"] != 1 or \
                not isinstance(data["entries"], list) or \
                not all(isinstance(item, dict) for item in data["entries"]):
            raise ValueError("Invalid local history/activity schema")
        return data["entries"][-maximum:]

    def _append(self, filename, record, maximum):
        if not isinstance(record, dict):
            raise ValueError("History and activity entries must be objects")
        clean = _clone(record)
        if len(_json_bytes(clean)) > MAX_ENTRY_BYTES:
            raise ValueError("Entry exceeds the supported size")
        with self._lock:
            entries = (self._read_entries(filename, maximum) + [clean])[-maximum:]
            document = {"schema_version": SCHEMA_VERSION, "entries": entries}
            while len(_json_bytes(document)) > MAX_STATE_BYTES:
                del entries[0]
            self._atomic_write(self.directory / filename, document, MAX_STATE_BYTES)
        return deepcopy(clean)

    def append_history(self, record):
        return self._append("history.json", record, MAX_HISTORY)

    def history(self, limit=120):
        limit = self._limit(limit, MAX_HISTORY)
        with self._lock:
            items = self._read_entries("history.json", MAX_HISTORY)
        return deepcopy(items[-limit:]) if limit else []

    def log(self, level, message, **details):
        if not isinstance(level, str) or level.upper() not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ValueError("Unknown activity level")
        if not isinstance(message, str) or not message or len(message) > 8192:
            raise ValueError("Activity message must contain 1 to 8192 characters")
        return self._append("activity.json", {"timestamp": _now(), "level": level.upper(),
                            "message": message, "details": details}, MAX_ACTIVITY)

    def activity(self, limit=200):
        limit = self._limit(limit, MAX_ACTIVITY)
        with self._lock:
            items = self._read_entries("activity.json", MAX_ACTIVITY)
        return deepcopy(items[-limit:]) if limit else []

    def save_profile(self, name, data):
        profile = {"id": uuid.uuid4().hex, "name": _name(name), "updated_at": _now(),
                   "schema_version": SCHEMA_VERSION, "data": _validate_data(data)}
        with self._lock:
            self._atomic_write(self._profile_path(profile["id"]), profile)
        return deepcopy(profile)

    def list_profiles(self):
        with self._lock:
            profiles = [self.load_profile(path.stem)
                        for path in sorted(self.profiles_dir.glob("*.json"))]
        return sorted(profiles, key=lambda item: (item["name"].casefold(), item["id"]))

    def load_profile(self, id):
        with self._lock:
            profile = _validate_profile(_read_json(self._profile_path(id), MAX_FILE_BYTES))
        if profile["id"] != id:
            raise ValueError("Profile ID does not match its local filename")
        return profile

    def export_profile(self, id, path):
        profile = self.load_profile(id)
        destination = Path(path).expanduser()
        if destination.suffix.lower() != ".json" or not destination.name:
            raise ValueError("Export destination must be an explicit JSON file")
        if not destination.parent.is_dir():
            raise ValueError("Export destination directory does not exist")
        if destination.is_symlink():
            raise ValueError("Export destination cannot be a symbolic link")
        with self._lock:
            self._atomic_write(destination, profile)
        return deepcopy(profile)

    def import_profile(self, path):
        # Validate the entire document before writing anything. A fresh local ID
        # avoids overwriting another profile or treating a supplied ID as a path.
        imported = _validate_profile(_read_json(Path(path).expanduser(), MAX_FILE_BYTES))
        return self.save_profile(imported["name"], imported["data"])
