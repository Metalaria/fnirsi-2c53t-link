# 2026-12-04: a held key, timed, and the frequency the oscilloscope shows

The unit with patch 9 and `--meter-stack`. Both are readings of stock alone.

- [`menu_held.txt`](menu_held.txt): `fnlink.py watch 0x20002D56:18 --seconds 8`, twice, with
  MENU held down by hand during each. The 18 bytes are the key scan's: the word with a bit
  for each key that is down (MENU's is bit 9, the `02` of the second byte), a count for each
  key from `0x20002D58` (MENU's is the twelfth byte of the line) and, last, the click's
  counter `0x20002D67`. In both, the click's counter is first non-zero in the line where
  the count is `47`, 71, which is 700 and 701 ms after the line where it is 1. In the
  second the word reads `0000` for about 2 ms before most scans; the count goes on.
- [`scope_frequency.txt`](scope_frequency.txt): the generator's red clip on CH1's probe, the
  oscilloscope at 20 ms per division, and the frequency stock shows for six frequencies of
  the generator, set with `fnlink.py freq`. The log starts with the range of CH1 being
  raised by hand until the wave fits: under 2 V per division it is cut off at the top and
  what stock shows is of no use.

The tables are in [`docs/hardware_results_2026-12-04.md`](../../docs/hardware_results_2026-12-04.md).
