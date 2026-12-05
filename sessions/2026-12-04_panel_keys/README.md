# 2026-12-04: the keys of the oscilloscope's panels and the generator's output, by hand

Read-only. The unit with patch 9 (`0954d4fa...c341`), `fnlink.py keys --guide KEY,... --step 6`
saying which key to press and logging the bytes that changed; the link stays while a panel
is up because the tool asks it to. Nothing was connected to the instrument. Both channels
were on at the start (`ms[0x14]` 3, `ms[0x15]` 2), which the plan had not assumed: where a
sequence was written to switch CH2 on it switched it off, and the other way round.

- [`ch1_rows.txt`](ch1_rows.txt): CH1's panel, the blue key twice on rows 1, 2 and 3.
- [`ch1_off_on.txt`](ch1_off_on.txt): the blue key twice on row 0 of CH1's panel.
- [`ch2.txt`](ch2.txt): CH2's panel. CH2 goes off at the first blue key, and the downs and
  ups after it change nothing; every blue key after it is the channel on or off.
- [`trigger.txt`](trigger.txt): the trigger's panel with both channels on: its mode three
  times, its edge twice, and a second down to row 2.
- [`trigger_ch2_off.txt`](trigger_ch2_off.txt): CH2 switched off first; in the trigger's
  panel the second down changes nothing and the blue key is the edge; CH2 on again.
- [`generator_output.txt`](generator_output.txt): in the generator, the blue key held twice.

Before the first and after the fifth, `fnlink.py read 0x200000F8 56` gave the same 56 bytes:

    01 01 08 00 2e d4 00 00 00 00 00 00 00 00 00 00
    00 00 00 00 03 02 00 01 00 00 00 00 2e 00 00 00
    00 00 00 00 00 00 00 00 00 00 00 00 00 13 01 00
    00 00 ff 00 00 00 00 00

The table is in [`docs/hardware_results_2026-12-04.md`](../../docs/hardware_results_2026-12-04.md).
