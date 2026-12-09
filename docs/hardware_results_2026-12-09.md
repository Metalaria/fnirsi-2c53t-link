# The generator's amplitude set from the host, on the unit, 2026-12-09

Same unit, with the image it had (`659a8978...eab1`; nothing was flashed) and
`fnlink.py amplitude` of this repository at `2d75318`. The generator was playing a sine of
120 Hz. Its red clip was on the red lead of a Brymen BM869s and its black clip on the
black one, the Brymen in DC volts and read through its cable with
`second_meter/bu86x.py read`. In DC volts the meter gives the mean of the output, which for
this waveform is about half the amplitude. The log is in
[`sessions/2026-12-09_amplitude`](../sessions/2026-12-09_amplitude).

"From stock's table" below is the 1.5066 V first read at 3.0 V, scaled by the mean of the
hundred samples stock's own builder makes for a sine at each amplitude (run in emulation:
1880.45 at 3.0 V, 1260.09 at 2.0 V, 950.00 at 1.5 V, 81.54 at 0.1 V).

| Asked | Keys the tool ordered | Stock's amplitude after | The Brymen, 2 s after the command | From stock's table |
|---|---|---|---|---|
| nothing (`amplitude` alone) | none | 3.0 V | 1.5066 V, three readings, read at once | |
| 2.0 V | 16: `ok down ok`, ten `down`, `ok up menu` | 2.0 V | 1.0093, 1.0092, 1.0092 V | 1.0096 V |
| 0.1 V | 25, nineteen of them `down` | 0.1 V | 0.0643 V, three | 0.0653 V |
| 1.5 V | 20, fourteen of them `up` | 1.5 V | 0.7605 V, three | 0.7611 V |
| 3.0 V | 21, fifteen of them `up` | 3.0 V | 1.1126, 1.2915, 1.2527 V | 1.5066 V |
| 3.0 V again | none: "it is that already" | 3.0 V | not read | |
| 3.1 V; 0.25 V | refused, nothing sent | | | |
| 2.0 V, in the multimeter | refused, nothing sent | | | |

The cursor was on the list of waveforms, so each run went in with the blue key and came
back out with MENU, and every run ended with the screen where it had started. The image's
count of orders was 83: the 82 keys of the four runs above and the `press meter` before
the last refusal.

The fifth row is not what was expected: three readings, different from one another and
below the 1.5066 V of the first row, where the other rows have three equal ones. Later the
same morning, with the same wiring:

| | The Brymen |
|---|---|
| The output as it had been left, 3.0 V, the unit in the multimeter | 1.5053 V, eight readings in 2.8 s |
| `press generator`; `amplitude 1.5` (21 keys); 3 s | 0.7601 V, three |
| `amplitude 3.0` (21 keys), and the meter read from the moment the command ended | 1.5053 V, twenty-five readings from 0.2 s to 9.65 s after it, all the same |

So the same step, from 1.5 to 3.0 V, left the output at its value at once the second time,
and the three readings of the first time did not repeat. What they were is not known: the
output, a clip or the meter.

Not tried: any waveform but the sine, a start from a row or from a value being changed (in
emulation only), and the amplitude with a load on the output.
