"""FirmwareGuest against a tiny hand-assembled 68k program (no vehicle firmware)."""

import unittest

from cm551_lab import sweep

try:
    from cm551_lab.guest import FirmwareGuest, GuestFault, InstructionLimit, Region
    import unicorn  # noqa: F401

    HAVE_UNICORN = True
except ImportError:
    HAVE_UNICORN = False

RAM, IO, STACK, STOP = 0x800000, 0xFFD000, 0x800800, 0x300000


def program():
    image = bytearray(0x100)

    def put(offset, hexbytes):
        raw = bytes.fromhex(hexbytes)
        image[offset : offset + len(raw)] = raw

    put(
        0x00,
        '3039 00800000'  # move.w (0x800000).l,d0
        '0640 0005'  # addi.w #5,d0
        '33c0 00800002'  # move.w d0,(0x800002).l
        '4e75',
    )  # rts
    put(0x20, '4eb9 00000000 4e75')  # jsr 0x0 ; rts        (nested call)
    put(0x30, '60fe')  # bra.s *               (never returns)
    put(0x40, '33c0 00000100 4e75')  # move.w d0,(0x100).l  (write to read-only image)
    put(0x50, '33c0 00ffd000 4e75')  # move.w d0,(0xFFD000).l (peripheral write)
    return bytes(image)


def make(**kwargs):
    return FirmwareGuest(
        program(),
        ram=[Region(RAM, 0x1000, 'ram')],
        io=[Region(IO, 0x1000, 'io')],
        stack_top=STACK,
        stop_address=STOP,
        **kwargs,
    )


@unittest.skipUnless(HAVE_UNICORN, 'unicorn not installed')
class GuestTests(unittest.TestCase):
    def test_runs_a_routine_to_its_return(self):
        guest = make()
        guest.w16(RAM, 7)
        result = guest.run(0x00)
        self.assertEqual(guest.r16(RAM + 2), 12)
        self.assertEqual(result.reason, 'returned')
        self.assertEqual(result.instructions, 4)
        self.assertEqual(result.trace, [0x00, 0x06, 0x0A, 0x10])

    def test_nested_calls_appear_in_the_trace(self):
        guest = make()
        guest.w16(RAM, 1)
        result = guest.run(0x20)
        self.assertEqual(result.trace[0], 0x20)
        self.assertIn(0x10, result.trace)
        self.assertEqual(guest.r16(RAM + 2), 6)

    def test_registers_are_inputs(self):
        guest = make()
        guest.run(0x10, registers={'d0': 0x1234})  # a bare rts: registers survive
        self.assertEqual(guest.reg('d0'), 0x1234)
        with self.assertRaises(ValueError):
            guest.run(0x10, registers={'sp': 1})

    def test_a_routine_that_never_returns_hits_the_limit(self):
        with self.assertRaises(InstructionLimit):
            make().run(0x30, max_instructions=50)

    def test_the_image_is_read_only_to_the_guest(self):
        with self.assertRaises(GuestFault):
            make().run(0x40)

    def test_peripheral_writes_are_logged(self):
        guest = make()
        guest.run(0x50, registers={'d0': 0xBEEF})
        self.assertEqual(
            [(a.pc, a.address, a.size, a.value) for a in guest.io_writes], [(0x50, IO, 2, 0xBEEF)]
        )

    def test_watching_writes_records_the_writer(self):
        guest = make()
        log = guest.watch_writes(RAM, RAM + 0x10)
        guest.w16(RAM, 7)  # host write: not a guest access, not logged
        guest.run(0x00)
        self.assertEqual([(a.pc, a.address, a.value) for a in log], [(0x0A, RAM + 2, 12)])

    def test_allowed_spans_pin_which_code_ran(self):
        guest = make(allowed_spans={'adder': (0x00, 0x12)})
        guest.run(0x00)
        with self.assertRaises(GuestFault):
            guest.run(0x20)

    def test_sealed_ranges_refuse_host_writes(self):
        guest = make()
        guest.seal(RAM, RAM + 0x100)
        with self.assertRaises(GuestFault):
            guest.w16(RAM, 1)
        guest.w16(RAM + 0x200, 1)

    def test_snapshot_restore_resets_state_between_cases(self):
        guest = make()
        state = guest.snapshot()
        guest.w16(RAM, 3)
        guest.run(0x00)
        self.assertEqual(guest.r16(RAM + 2), 8)
        guest.restore(state)
        self.assertEqual((guest.r16(RAM), guest.r16(RAM + 2)), (0, 0))

    def test_layout_errors_are_caught_at_construction(self):
        with self.assertRaises(ValueError):
            Region(0x800001, 0x1000)
        with self.assertRaises(ValueError):
            FirmwareGuest(
                program(),
                ram=[Region(RAM, 0x1000), Region(RAM + 0x800, 0x1000)],
                stack_top=RAM + 0x10,
                stop_address=STOP,
            )
        with self.assertRaises(ValueError):
            FirmwareGuest(program(), ram=[Region(RAM, 0x1000)], stack_top=0x1234, stop_address=STOP)

    def test_sweep_checks_the_code_against_an_independent_model(self):
        guest = make()
        state = guest.snapshot()

        def run(case):
            guest.restore(state)
            guest.w16(RAM, case['x'])
            guest.run(0x00)
            return guest.r16(RAM + 2)

        result = sweep.sweep({'x': (0, 1, 0x7FFF, 0xFFFA, 0xFFFF)}, run, lambda c: (c['x'] + 5) & 0xFFFF)
        self.assertEqual((result.cases, result.ok), (5, True), result.failures)


if __name__ == '__main__':
    unittest.main()
