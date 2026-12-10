# 2026-12-09: 5 V out of the generator's 3.0 V, and 600 records at 50 µs per division

The same unit and image as that morning, the tool at `b0c75a5`. Written up in
[`docs/hardware_results_2026-12-09.md`](../../docs/hardware_results_2026-12-09.md).

The circuit asked for, on a breadboard, by the parts' markings (none measured that day):

- the generator's red clip to row 1; a resistor of 330 Ω from row 1 to row 6;
- three diodes 1N4148 in a chain, each with its band towards the higher row: row 6 to row 9,
  row 9 to row 12, row 12 to row 15;
- a ceramic capacitor marked 104 from row 6 to row 12;
- an aluminium electrolytic capacitor marked 100 µF from row 9 (its positive lead) to ground;
- a second electrolytic capacitor from row 15 (its positive lead) to ground; its value was
  not noted that day. A photograph of the board that the owner sent on 2026-12-10, which
  is not kept here, shows two electrolytic capacitors: the one nearer the board's mark of
  row 20 is marked 100 µF, 25 V, 85 °C; of the other, by the mark of row 10, only part of
  the voltage can be read;
- the generator's black clip on ground.

So row 6 is the generator's square after the resistor, row 9 a rectifier's rail, row 12 the
pump's node and row 15 the output. The generator played "Square Wave" at 50 %, 5 kHz and
3.0 V (`status.txt`). A Brymen BM869s in DC volts, through two crocodile leads, was moved
from row to row.

| File | What it is |
|---|---|
| `nodes.txt` | the Brymen on rows 1, 6, 9 (twice), 12 and 15, three packets each, with the pump not yet working; then on rows 12 and 15 again after the owner had found one of the electrolytic capacitors out of the board and put it back |
| `out_no_probes.txt` | the Brymen on the output, six packets, half a minute later; no probe connected |
| `status.txt`, `records_12.txt`, `pump/` | with the probes on, CH1 on row 12 and CH2 on row 15, both at X1: the settings, the output of `fnlink.py scope DIR --count 12`, and its twelve records as hexadecimal text |
| `out_probes.txt` | the Brymen on the output right after, six packets |
| `records_600.txt` | the output of `fnlink.py scope DIR --count 600` right after; its records are not kept |
| `rail_probes.txt` | the Brymen on row 9 after that, six packets, the probes still on |

Not kept: a reading of row 9 of 0.171 V and one of row 6 of -0.32 V, taken before the first
of two corrections to the board; what was wrong then was not noted beyond the capacitor above.

The instrument had been switched off and on between the morning's captures and these.
The ticks of the records say so (9490 s in the morning's `records_160.txt`, 8688 s here,
hours later), and the link's numbers do not: CH1's first record here is 212, after the 211
that ended the morning's capture, and its count of records copied stood at 435 after the
first thirteen since the restart (`records_12.txt`).

`test/test_records.py` holds the figures of the write-up against these files.
