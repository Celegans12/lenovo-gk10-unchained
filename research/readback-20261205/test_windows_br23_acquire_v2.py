"""Offline-only policy/ABI tests: no WindowsTransport instance is created."""
import ctypes
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

import windows_br23_acquire_v2 as m


class OfflineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loader_path = Path(__file__).resolve().parent.parent / "br23-helper-side-effect-review/candidate.qe-bypass.encrypted.bin"
        cls.loader = m.validate_loader(cls.loader_path, m.LOADER_SHA256)

    def ready_policy(self):
        policy = m.Policy(self.loader)
        inquiry = bytearray(36)
        inquiry[8:16] = b"BR23    "
        inquiry[16:32] = b"UBOOT1.00       "
        inquiry[32:36] = b"1.00"
        policy.validate(m.INQUIRY, m.DATA_IN, 36, b"")
        policy.accept(m.INQUIRY, bytes(inquiry), 36)
        return policy

    def loaded_policy(self):
        policy = self.ready_policy()
        for _ in range(m.LOADER_SIZE // m.UPLOAD_BLOCK):
            command, data = policy.upload_command()
            policy.validate(command, m.DATA_OUT, 512, data)
            policy.accept(command, b"", 512)
            command = policy.verify_command()
            policy.validate(command, m.DATA_IN, 512, b"")
            policy.accept(command, data, 512)
        policy.validate(policy.jump_command(), m.DATA_IN, 16, b"")
        policy.accept(policy.jump_command(), b"\xFB\x08" + bytes(14), 16)
        for command, result in zip(m.ID_COMMANDS, [b"\xFC\x0A\x03\0\x14\x40\xC8\0" + bytes(8), b"\xFC\x0B\0\xC8\x40" + bytes(11)]):
            policy.validate(command, m.DATA_IN, 16, b"")
            policy.accept(command, result, 16)
        return policy

    def test_abi_crc_and_ff_padding(self):
        self.assertEqual(ctypes.sizeof(m.SPTD), 56)
        self.assertEqual(m.Packet.sense.offset, 56)
        self.assertEqual(ctypes.sizeof(m.StorageDeviceNumber), 12)
        self.assertEqual(m.crc16(b"123456789"), 0x31C3)
        self.assertEqual(m.cdb16(b"\xFC\x0A"), b"\xFC\x0A" + b"\xFF" * 14)
        self.assertEqual(m.GENERIC_READ | m.GENERIC_WRITE, 0xC0000000)

    def test_wrong_input_hash_and_loader_rejected(self):
        with self.assertRaises(m.Refused):
            m.validate_loader(self.loader_path, "0" * 64)
        corrupt = bytearray(self.loader)
        corrupt[0] ^= 1
        with self.assertRaises(m.Refused):
            m.Policy(bytes(corrupt))

    def test_identity_is_pinned(self):
        identity = {"device": m.PHYSICAL_DEVICE, "index": 2, "pnp": m.DISK_INSTANCE,
                    "ancestors": [m.USB_INSTANCE], "size": 0}
        m.validate_identity(identity)
        for key, value in [("index", 0), ("pnp", "USBSTOR\\OTHER"), ("ancestors", []), ("size", 512)]:
            with self.subTest(key=key), self.assertRaises(m.Refused):
                m.validate_identity({**identity, key: value})

    def test_inquiry_shape_and_identity(self):
        p = self.ready_policy()
        self.assertTrue(p.inquired)
        with self.assertRaises(m.Refused):
            p.validate(m.INQUIRY, m.DATA_OUT, 36, bytes(36))
        with self.assertRaises(m.Refused):
            m.Policy().accept(m.INQUIRY, bytes(36), 36)

    def test_upload_cannot_skip_readback_or_change_bytes_address(self):
        p = self.ready_policy()
        command, data = p.upload_command()
        with self.assertRaises(m.Refused):
            p.validate(command, m.DATA_OUT, 512, bytes(512))
        wrong_address = command[:2] + struct.pack(">I", 0) + command[6:]
        with self.assertRaises(m.Refused):
            p.validate(wrong_address, m.DATA_OUT, 512, data)
        p.accept(command, b"", 512)
        next_command, next_data = p.upload_command()
        with self.assertRaises(m.Refused):
            p.validate(next_command, m.DATA_OUT, 512, next_data)
        with self.assertRaises(m.Refused):
            p.accept(p.verify_command(), bytes(512), 512)
        self.assertEqual(p.verified, 0)
        p.accept(p.verify_command(), data, 512)
        self.assertEqual(p.verified, 512)

    def test_jump_requires_complete_verified_upload(self):
        p = self.ready_policy()
        with self.assertRaises(m.Refused):
            p.validate(p.jump_command(), m.DATA_IN, 16, b"")

    def test_final_flash_read_range_and_opcode_allowlist(self):
        p = self.loaded_policy()
        self.assertEqual(p.flash_capacity, 1 << 20)
        p.validate(m.flash_command(0, 256), m.DATA_IN, 256, b"")
        for address, count in [(0, 257), (0, 0), ((1 << 20) - 255, 256)]:
            with self.subTest(address=address, count=count), self.assertRaises(m.Refused):
                p.validate(m.flash_command(address, count), m.DATA_IN, count, b"")
        # Exhaust all two-byte opcodes. Only FD05 can match this precise read shape.
        for opcode in range(65536):
            if opcode == 0xFD05:
                continue
            command = opcode.to_bytes(2, "big") + m.flash_command(0, 256)[2:]
            with self.assertRaises(m.Refused):
                p.validate(command, m.DATA_IN, 256, b"")

    def test_wrong_id_or_opcode_reply_stops(self):
        p = self.ready_policy()
        with self.assertRaises(m.Refused):
            p.accept(m.ID_COMMANDS[0], b"\xFC\x0A\x02" + bytes(13), 16)
        with self.assertRaises(m.Refused):
            p.accept(m.ID_COMMANDS[1], b"\xFC\x15" + bytes(14), 16)

    def test_completion_rejects_error_short_or_bad_sense(self):
        m.check_completion(0, 36, 36, bytes(32))
        for status, actual, sense in [(2, 36, bytes(32)), (0, 35, bytes(32)),
                                      (0, 37, bytes(32)), (0, 36, bytes.fromhex("72052000")),
                                      (0, 36, b"\x7f")]:
            with self.subTest(status=status, actual=actual), self.assertRaises(m.Refused):
                m.check_completion(status, actual, 36, sense)

    def test_source_disable_blocks_non_inquiry(self):
        p = self.ready_policy()
        command, data = p.upload_command()
        with patch.object(m, "LOADER_AUDIT_APPROVED", False), self.assertRaises(m.Refused):
            p.validate(command, m.DATA_OUT, 512, data)

    def test_actual_live_id_responses(self):
        p = self.ready_policy()
        p.accept(m.ID_COMMANDS[0], bytes.fromhex("fc0a032f1370cd00254a949f3ecb21f5"), 16)
        p.accept(m.ID_COMMANDS[1], bytes.fromhex("fc0b00cd706d6ddab4becb969b36dbb6"), 16)
        self.assertEqual(p.online_id, 0xCD7013)
        self.assertEqual(p.jedec.hex(), "cd7013")
        self.assertEqual(p.flash_capacity, 512 * 1024)

    def test_id_crosscheck_mismatch_rejected(self):
        p = self.ready_policy()
        p.accept(m.ID_COMMANDS[0], bytes.fromhex("fc0a032f1370cd00254a949f3ecb21f5"), 16)
        with self.assertRaises(m.Refused):
            p.accept(m.ID_COMMANDS[1], bytes.fromhex("fc0b00cd716d6ddab4becb969b36dbb6"), 16)


if __name__ == "__main__":
    unittest.main()
