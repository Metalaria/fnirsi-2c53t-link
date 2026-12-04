# The two screens on the unit: logs of 2026-12-03

Taken on the owner's Mac after the image with `--generator-real-frequency` and
`--meter-ac-note` was flashed. Written up in
[`docs/hardware_results_2026-12-03.md`](../../docs/hardware_results_2026-12-03.md).

| File | What it is | Taken with |
|---|---|---|
| `meter_2640hz.txt` | the generator's clips on the leads of the 2C53T's multimeter and of a Brymen BM869s, both in AC volts, a full-scale sine of 3.0 V: six frames from the moment the frequency went from 1694 to 2640 Hz | `fnlink.py freq 2640`, then `fnlink.py meter --second-meter --count 6` |
| `watch_generator_level.txt` | the four bytes from the system mode, in the generator, while keys were pressed: the second byte is the level of the generator's screen | `fnlink.py watch 0x20001060:4 --seconds 60` |

The first frame of `meter_2640hz.txt` is from before the change (1696 Hz, 1.0293 V), with
the Brymen's frequency on its way. In the rest the frame has no frequency and 0.9658 and
0.9642 V, and the Brymen 2.643 kHz and 1.0523 V.

What the instrument's screen showed is in the write-up, from the owner's notes and four
photographs, which are not here.
