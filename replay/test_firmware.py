"""Portable loader tests. No original controller data or emulation engine is needed."""
from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import firmware
from cm551 import Controller, RECEIVE_TICKS, address_bytes
from rom_profile import (MAGIC, NV_SIZE, PROFILES, ROM_SIZE, START, ModelError, digest,
                         inspect_rom, read_local)


def synthetic_header():
    """A file-shaped test fixture with no instructions. Never pass it to an emulator."""
    data = bytearray(ROM_SIZE)
    struct.pack_into(">IHII", data, START, MAGIC, 3, 0x8100, 0x81fe)
    struct.pack_into(">I", data, 0x804a, 0x8100)
    struct.pack_into(">I", data, 0x805a, 0x8200)
    struct.pack_into(">HH", data, 0x8100, 2, 1)
    return data


class TestLoader(unittest.TestCase):
    def test_file_size(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "example.bin"
            with self.assertRaisesRegex(ModelError, "local"):
                read_local(p, NV_SIZE, "configuration")
            p.write_bytes(bytes(NV_SIZE))
            self.assertEqual(read_local(p, NV_SIZE, "configuration"), bytes(NV_SIZE))
            with self.assertRaisesRegex(ModelError, "262,144"):
                read_local(p, ROM_SIZE, "ROM")

    def test_unknown_rom_cannot_construct_machine(self):
        with self.assertRaisesRegex(ModelError, "262,144"):
            Controller(b"", None)
        with self.assertRaisesRegex(ModelError, "header"):
            Controller(bytes(ROM_SIZE), None)
        self.assertIsNone(inspect_rom(bytes(ROM_SIZE)).report()["header_checksum_matches"])

    def test_unknown_startup(self):
        result = inspect_rom(synthetic_header())
        self.assertIn("startup", result.reason)
        self.assertTrue(result.fields["header_checksum_matches"])
        self.assertIsNone(result.profile)

    def test_malformed_bounds(self):
        for addr, value in ((0x804a,0x8101), (0x804a,0x810000), (0x805a,0x8202), (START+10, ROM_SIZE)):
            data = synthetic_header()
            struct.pack_into(">I", data, addr, value)
            with self.subTest(addr=addr, value=value):
                self.assertFalse(inspect_rom(data).fields["application_range_valid"])

    def test_checksum_and_matching_regions(self):
        data = synthetic_header()
        example = replace(PROFILES[0], entry=0x8100, cal_start=0x8200,
                          app_sha=digest(data[START:0x8200]))
        with patch("rom_profile.BOOT_SHA", digest(data[:0x4000])), patch("rom_profile.PROFILES", (example,)):
            self.assertEqual(inspect_rom(data).profile, example)
            data[0x8200] ^= 1
            self.assertEqual(inspect_rom(data).profile, example)
            data[0x8101] = 1
            self.assertIn("checksum", inspect_rom(data).reason)
            data[0x8103] = 2
            verdict = inspect_rom(data)
            self.assertTrue(verdict.fields["header_checksum_matches"])
            self.assertIsNone(verdict.profile)
            self.assertIn("Unknown application", verdict.reason)

    def test_unknown_inspection_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "example.bin"
            p.write_bytes(synthetic_header())
            out = io.StringIO()
            with redirect_stdout(out):
                code = firmware.main(["--inspect", "--rom", str(p), "--json"])
            self.assertEqual(code, 2)
            self.assertFalse(json.loads(out.getvalue())["supported"])
            self.assertNotIn(str(p), out.getvalue())

    def test_schedule_positions(self):
        self.assertEqual((len(RECEIVE_TICKS), min(RECEIVE_TICKS), max(RECEIVE_TICKS)), (83,321,447))
        self.assertEqual(sorted(set(RECEIVE_TICKS)), list(RECEIVE_TICKS))
        self.assertEqual(address_bytes([0x12345678]), bytes([18,52,86,120]))

    def test_input_bounds_before_emulation(self):
        for pedal, pressure in ((True, 10), (200, 1024), (-1, 460), (1.1, 400)):
            with self.assertRaisesRegex(ModelError, "between 0 and 1023"):
                firmware.execute(b"", None, pedal, pressure)

    def test_interrupt_order_and_port_schedule(self):
        class Events:
            tick = 320
            def __init__(self):
                self.widths = []
                self.inputs = []
                self.events = []

            def _dispatch(self):
                self.tick += 1
            def _idle(self):
                pass
            def _capture(self, width):
                self.widths.append(width)
            def _inputs(self, pedal, pressure):
                self.inputs.append((pedal, pressure))
            def _message(self, pair):
                self.events.append((self.tick, len(self.widths), pair))
            def statistics(self):
                return self.events

        model = Events()
        events = Controller.scenario(model)
        self.assertEqual(model.widths[:4], [959,958,958,958])
        self.assertEqual(events[0], (321,2,None))
        self.assertEqual(events[-1], (447,330,None))
        self.assertEqual([n for n, _, _ in events], list(RECEIVE_TICKS))
        self.assertEqual(model.inputs[:41], [(397,460)]*41)
        self.assertEqual(model.inputs[41], (400,460))
        self.assertEqual(model.inputs[-1], (655,460))
        with self.assertRaisesRegex(ModelError, "fresh controller"):
            Controller.scenario(model)

    def test_suppressed_mailbox_is_missing(self):
        """A stale mailbox must never be counted or displayed as a fresh command."""
        class Memory:
            @staticmethod
            def poke_bytes(a, data):
                pass
            @staticmethod
            def peek_bytes(a, n):
                if a != 0xFFD847:
                    raise AssertionError("Read an unsubmitted mailbox")
                return bytes(n)

        class Guest:
            p, m, tick = PROFILES[0], Memory(), 12
            def __init__(self):
                self.rows, self.mail, self.mail_writes = [], [], set()
            def read(self, a):
                return 0
            def _interrupt(self, role):
                self.pending = []
                self.trace = [self.p.assemble, self.p.parse]
                self.mail_writes.update(range(0xFFD840, 0xFFD84f))

        g = Guest()
        Controller._message(g)
        self.assertFalse(g.rows[0]["submitted"])
        for k in ("fuel", "timing", "speed_word"):
            self.assertIsNone(g.rows[0][k])
        self.assertIsNone(g.mail[0][1])


if __name__ == "__main__":
    unittest.main()
