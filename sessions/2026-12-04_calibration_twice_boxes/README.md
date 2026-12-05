# 2026-12-04: `--calibration-twice` and `--boxes-reset` on the unit

The unit with the image built with those two options (`0954d4fa...c341`, the unit's
twenty-third update), flashed from the owner's Mac. [`unit.txt`](unit.txt) is the log: the
commands with their paths shortened, the progress lines of `verify` and `dump-cal` taken
off, and of `cal-info` only its last lines (one before them is a hash of the table). The
dumps of the settings page are not here.

AUTO was held by hand in the multimeter and in the generator only. The only source on the
multimeter's leads was the instrument's own generator, a sine of 120 Hz at 3.0 V.

- The first part is the plan as it was run. Three of the five counts of AUTO held are not
  the ones the plan expected, and nothing recorded the keyboard then.
- The second part is the three gestures again with `fnlink.py watch 0x20002D56:18` running
  for 14 s during each. The files it wrote, sent later, are
  [`watch_1_multimeter.txt`](watch_1_multimeter.txt) (it starts with a run in which no
  key was pressed), [`watch_2_generator.txt`](watch_2_generator.txt) and
  [`watch_3_generator_twice.txt`](watch_3_generator_twice.txt).

The tables are in [`docs/hardware_results_2026-12-04.md`](../../docs/hardware_results_2026-12-04.md).
