# 2026-12-09: 1 Hz asked for over USB, and oscilloscope records with their numbers kept

The unit with the image of 2026-12-05 (`659a8978...eab1`), not flashed for this; the tool at
`d1f72bf`. Two runs the same morning. Written up in
[`docs/hardware_results_2026-12-09.md`](../../docs/hardware_results_2026-12-09.md).

The circuit asked for, on a breadboard: the generator's red clip to one end of a resistor of
330 Ω; from its other end an aluminium electrolytic capacitor marked 100 µF to the
generator's black clip, its negative lead on that side. Neither part was measured that day.

| File | What it is |
|---|---|
| `unit.txt` | what the owner pasted from the terminal in both runs: `freq 1`, the settings as `status` gave them, the link's count of records |
| `records_100.txt` | first run: the output of `fnlink.py scope DIR --count 100`. The generator's sine at 1 kHz, both probes asked for on the generator's end of the resistor; 2 ms per division, CH1 at 5 V and CH2 at 10 mV per division, which is how the instrument happened to be (CH2 is clipped in every record) |
| `one_hertz_usb_a.txt`, `one_hertz_usb_b.txt` | second run, after `fnlink.py freq 1`: a Brymen BM869s in DC volts across the capacitor, through two crocodile leads, read with `second_meter/bu86x.py read --count 120` at two paces; the generator on its third waveform, "Sawtooth wave" at 50 %, a triangle, at 3.0 V |
| `records_160.txt` | second run, right after: the output of `fnlink.py scope DIR --count 160` with both probes asked for across the capacitor; 20 ms and 1 V per division on both channels |

The records of the second run are in [`../2026-12-09_levels`](../2026-12-09_levels/README.md),
as text. Not kept: the records of the first run (they are stock's buffers, `*.bin`, which
this repository does not take); the two logs of the Brymen from the first run, in which its leads were not
on the output (they read -8 to +9 mV); and the records of a capture of the triangle in the
first run, taken at the scales of `records_100.txt`.

Seven of CH1's records in `records_160.txt` are marked `CLIPPED`: they reach 244, CH1's
trace being high on the screen.

`test/test_sweep.py` holds the figures of the write-up against these files.
