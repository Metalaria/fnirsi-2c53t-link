# Patch 7 on the unit: logs of 2026-12-02

Taken on the owner's Mac the evening patch 7 was flashed. Written up in
[`docs/hardware_results_2026-12-02.md`](../../docs/hardware_results_2026-12-02.md).

| File | What it is | Taken with |
|---|---|---|
| `frequency.txt` | one full-scale sine at 15 frequencies from 20 Hz to 10 kHz and at 20 Hz again, each set with `FREQ`; the generator's clips on the leads of the 2C53T's multimeter and of a Brymen BM869s, both in AC volts | `fnlink.py sweep frequency --second-meter --out` |
| `one_hertz_a.txt` | the generator set to 1 Hz with the instrument's keys, its clips on the Brymen's leads alone, the Brymen in DC volts: 120 readings in 23.4 s | `second_meter/bu86x.py read --count 120 --pause 0.05` |
| `one_hertz_b.txt` | the same a moment later, 120 readings in 46.8 s | `second_meter/bu86x.py read --count 120 --pause 0.17` |

`fnlink.py sweep-read frequency.txt` gives the sweep's summary again. The two logs of the
Brymen have one line a reading: the host's clock, the packet and its text.

Not here: the oscilloscope records of the count of records a second (they are stock's
buffers, `*.bin`, which this repository does not take), and the output of `watch`, which
was read off the terminal.
