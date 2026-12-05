# 2026-12-05: the second list of key orders and the window of 5 s, on the unit

The unit with the image built with `--key-panels` and `--calibration-window 5`
(`659a8978...eab1`, the unit's twenty-fourth update), flashed from the owner's Mac. Nothing
was connected to the instrument.

- [`unit.txt`](unit.txt): the log. Paths are shortened and the progress lines of `verify`
  and `dump-cal` taken off. An order is one run of `fnlink.py press NAME`; of what it prints
  the lines `result`, `mode`, `panel`, `scope` and `generator` are kept, the scope's and
  the generator's cut before their bytes. The orders were given in blocks that stop at the
  first one whose lines are not the expected ones.
- [`watch_window.txt`](watch_window.txt): `fnlink.py watch 0x20002D56:18` during the two
  holds of AUTO; its first run saw no key.

The dumps of the settings page are not here. The table is in
[`docs/hardware_results_2026-12-05.md`](../../docs/hardware_results_2026-12-05.md).
