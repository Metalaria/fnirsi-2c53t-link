# 2026-12-11: the keys counted, the lock and the generator off at power-on, on the unit

The unit was flashed that morning with the image built with every option of the tree at
`27cacb07` (`8d89bf63...6b73`, 759468 bytes; the manifest is
`reference/*_panels_menu_watch_generator_off.json`), from the image of 2026-12-10
(`5904cb71...9f74`). Only the USB cable was on the instrument. What the logs say is in
[`docs/hardware_results_2026-12-11.md`](../../docs/hardware_results_2026-12-11.md).

The files are what `fnlink.py` printed, in the order they were made:

- [`info_before.txt`](info_before.txt): `info` with the image of the day before.
- [`generator_before.txt`](generator_before.txt): `read 0x20000F50 12`, the generator's
  bytes in RAM (the output first, then the waveform), and `read 0x08006020 12`, the
  settings page from its offset `0x20`, whose fifth byte is the output as saved. The same
  two reads are in the other `generator_*` files; `generator_on.txt` and
  `generator_after_restart.txt` have the first alone.
- [`verify.txt`](verify.txt): `verify` with the new image, after flashing it.
- [`info_after.txt`](info_after.txt): `info` with the new image, 108 s after its first
  start.
- [`generator_after_flash.txt`](generator_after_flash.txt): after that first start.
- [`keyboard_1.txt`](keyboard_1.txt): `keyboard`, the first time.
- [`keyboard_2.txt`](keyboard_2.txt): `keyboard` again. Six keys were to be pressed by
  hand before it; the two files are equal, so none was.
- [`keyboard_3.txt`](keyboard_3.txt): `keyboard` after `press right` and `press left`.
- [`lock_1.txt`](lock_1.txt): `lock --seconds 30`. While it ran the owner pressed MOVE
  three times and the right arrow once.
- [`keyboard_4.txt`](keyboard_4.txt): `keyboard` after a first try of the host that dies
  with the lock standing. The keys pressed in it were not the ones of the step, and which
  they were was not written down: between `lock_1.txt` and this file the counts say MOVE
  twice and the right arrow once, two of the three dropped.
- [`lock_power.txt`](lock_power.txt): `lock --seconds 60`, standard error with it. While
  it ran the owner pressed MOVE once and then switched the unit off with its power key.
  The first line is the tool's when the unit went.
- [`keyboard_5.txt`](keyboard_5.txt) and
  [`generator_after_restart.txt`](generator_after_restart.txt): with the unit on again
  and in the oscilloscope, the left and the right arrow pressed once each. `info` on the
  terminal said 23.7 s since the start.
- [`generator_on.txt`](generator_on.txt): in the generator, after the owner turned the
  output on with the blue key (held, by the counts).
- [`generator_off.txt`](generator_off.txt): after switching the unit off and on from
  there.
- [`lapse_before.txt`](lapse_before.txt) and [`lapse_after.txt`](lapse_after.txt):
  `keyboard` before and after this, in the oscilloscope: `lock --seconds 60` started in
  the background; MOVE pressed once in the next ten seconds; the tool killed with
  `kill -9`, so that it sent nothing more; six seconds later the left arrow pressed once.

The tool of that tree had no name for two codes: the `code 23` of `lapse_before.txt` and
`lapse_after.txt` is the blue key held. The tool names it since (`blue key held`).

Not in the files: the flashing tool's own lines, the dump of the settings page made
before and after flashing and the output of `cal-info` on the two dumps, which has that
page's hashes. `cal-info` ended with `SAME     the calibration table is identical in
both; what differs is outside it`, and what differed was the 208 bytes after the table,
which stock fills at each save with what its buffer has.
