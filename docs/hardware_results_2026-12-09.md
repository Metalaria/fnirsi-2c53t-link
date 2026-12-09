# On the unit, 2026-12-09: the amplitude set from the host, 1 Hz over USB, and a record that did not arrive

## The generator's amplitude set from the host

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

## 1 Hz asked for over USB plays 1 Hz

`FREQ` at 1 Hz had been run in emulation only; on the unit it had been used from 20 Hz up,
and the 1 Hz of 2026-12-02 was set with the instrument's keys. Files:
[`sessions/2026-12-09_one_hertz_usb_records`](../sessions/2026-12-09_one_hertz_usb_records).

`fnlink.py freq 1`, twice that morning, from 120 Hz and from 1000 Hz:

```
generator    1 Hz (it had 120): divider 59999, period 39, which a clock of 240 MHz makes 1 Hz
```

which is the divider halved and the period doubled, where stock's 119999 and 19 do not fit.

The second time the generator was playing its triangle ("Sawtooth wave" at 50 %) at 3.0 V
into a resistor of 330 Ω and a capacitor marked 100 µF, and a Brymen BM869s in DC volts
across the capacitor was read through its cable at two paces, each reading with the host's
clock. A constant and one sine fitted by least squares at each frequency from 0.95 to
1.05 Hz in steps of 0.00001, as on 2026-12-02:

| Log | Readings | Span | Best frequency | Variation it accounts for | The same at 2.2033 Hz |
|---|---|---|---|---|---|
| `one_hertz_usb_a.txt` | 120, 5.09 a second | 23.4 s | 0.99992 Hz | 99.81 % | 0.00 % |
| `one_hertz_usb_b.txt` | 120, 2.55 a second | 46.6 s | 1.00004 Hz | 99.77 % | 0.04 % |

The readings go from 0.6156 to 2.3866 V. The resistor and the capacitor were not measured
that day, and what is fitted is the triangle after them, not a sine: the frequency is what
this gives, not the output's level.

A first pair of logs, in the first run, had the Brymen's leads off the output (they read
-8 to +9 mV) and is not kept.

## Oscilloscope records: one was copied and did not arrive

On 2026-12-02 one record of CH1 was missing among 100 saved, and the command's output,
which has each record's number, had not been kept. It was kept this time, twice
(`records_100.txt`, `records_160.txt` of the same session).

| | 100 records, 2 ms per division | 160 records, 20 ms per division |
|---|---|---|
| The signal | the generator's sine at 1 kHz | its triangle at 1 Hz, after the resistor and the capacitor |
| Scales | CH1 5 V, CH2 10 mV per division (CH2 clipped) | 1 V per division on both |
| CH1 | 50 records, numbers 1 to 50, every 104 to 105 ms | 80 records, numbers 131 to 211 **without 142**; every 820 to 842 ms, and 1677 ms from 141 to 143 |
| CH2 | 50 records, numbers 1 to 50, every 104 to 106 ms | 80 records, numbers 131 to 210, every 820 to 842 ms |
| The link's own count, `info` before and after | 0 and 100 records, 0 skipped | not read |

- The link numbers a channel's records as it copies them from stock's buffer (`link.c`,
  `link_fpga_tail`): a number advances only there. So CH1's record 142 was copied, and it is
  not among the files. CH2's record 142, copied 2 ms after it by the times of the pairs
  around, is.
- Between the copy and the file there are two places where a record can go without a word.
  The link sends a copied record unless the next of its channel is copied first, and here
  the next came a whole period later (838 ms from CH2's 142 to its 143). The host tool
  puts a record together from 20 reports and drops it if one does not arrive
  (`ScopeAssembler`), and `scope` does not say that it did. Which of the two it was, or
  whether it was something else, is not known from these logs.
- It is the picture of 2026-12-02: there 49 records of CH1 against 51 of CH2, a gap of two
  periods, and the link's count one above the files.
- Once in 80 pairs here and once in 50 then; none in the 50 pairs of the first run. Both
  times it is CH1's record, the first of its pair to be copied.
