# On the unit, 2026-12-09: amplitude and 1 Hz over USB, records that did not arrive, levels, a charge pump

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
  (`ScopeAssembler`), and `scope` did not say that it did. Which of the two it was, or
  whether it was something else, is not known from these logs.
- It is the picture of 2026-12-02: there 49 records of CH1 against 51 of CH2, a gap of two
  periods, and the link's count one above the files.
- Once in 80 pairs here and once in 50 then; none in the 50 pairs of the first run. Both
  times it is CH1's record, the first of its pair to be copied.

Since then `scope` ends with what it knows of this: how many records it saved of each
channel, how many the link copied and skipped meanwhile (`info`, before and after), and a
line for each number missing between the first and the last of its channel, with what
arrived of that record: nothing, its header and so many bytes with the report that did not
come, or bytes without their header. In emulation and with the instrument stood in for
(`test/test_records.py`); it has not yet seen a record go missing on the unit.

## The records' levels are not equally wide, with a smooth ramp too

[`docs/curve.md`](curve.md) had found on 2026-12-01 that a sine falls on the 75 levels it
crosses very unequally, and left open why. That sine came from the generator's table of 100
steps, and a signal that waits on fifty voltages fills the levels unequally by itself. So the
second capture above was taken for this: the generator's triangle at 1 Hz after a resistor
and a capacitor, which is a ramp without steps, on both channels at once, 160 records
([`sessions/2026-12-09_levels`](../sessions/2026-12-09_levels/README.md)). In it a sample is
more than three levels from the one before in 0.03 % of CH1's samples and 0.07 % of CH2's.

A ramp spends in a level a time in proportion to the level's width. `fnlink.py levels`
takes each level's count over the mean of the 23 around it:

| | CH1 | CH2 |
|---|---|---|
| Samples, at 1 V per division | 81840 | 81840 |
| Levels measured (14 left out at each end of what the ramp covers) | 190 to 230 | 99 to 141 |
| Width of a level, against the ones around it | 0.33 to 2.53 | 0.28 to 2.03 |
| Under 0.70 | 12 of the 41: 191, 194, 198, 203, 206, 210, 214, 217, 221, 224, 225, 229 | 5 of the 43: 101, 117, 118, 131, 141 |
| Over 1.50 | 195 and 216 | 99, 114 and 129 |
| A level's centre, from where an even scale would have it | up to 0.72 levels (28.9 mV), 0.32 rms (12.9 mV) | up to 0.87 levels (34.8 mV), 0.32 rms (12.7 mV) |
| The same from every other record, against the rest | 0.12 levels rms apart, 0.20 at most | 0.08 rms, 0.18 at most |

- So the levels are unequal with nothing in the signal to make them so, and each channel has
  its own pattern, which repeats: in CH1 a narrow level every 3 to 5 (once two together)
  and its two wide ones 21 apart; in CH2 a wide one every 15.
- Stock applies its calibration to the samples in place before the link copies them
  ([`stock_v120_notes.md`](stock_v120_notes.md), "Oscilloscope"). Whether that is what makes
  the levels unequal has not been shown: the arithmetic of that routine has not been set
  beside these widths.
- What it costs. With both probes on one point, CH2 against one straight line through CH1,
  sample by sample in every other pair of records, leaves 0.874 levels rms (34.9 mV). With
  each level moved to its centre by tables made from the other pairs, 0.771 (30.8 mV). Two
  even scales with no noise would leave 0.408. So most of what the two channels differ by
  from sample to sample is the size of a level and noise: taking the unevenness out lowers
  it by 12 %.
- For that reason the tools do not correct for it. `curve --base` already takes each level
  of CH1 by itself, which is what its 43.8 µA against 1.0 µA of 2026-12-01 shows; `response`
  fits tones over a thousand samples. `levels --csv` writes the table for anyone who wants
  it.
- One range, one position of each trace, one day. Whether the pattern stays on the same
  levels when the trace is moved or the range changed has not been looked at.

## 5 V from the generator's 3.0 V: a charge pump on a breadboard

The generator is the only source at hand that the link can set, and it stops at 3.0 V. A
rectifier and a charge pump after it give a steady voltage above that, with three diodes
and three capacitors: [`sessions/2026-12-09_charge_pump`](../sessions/2026-12-09_charge_pump/README.md)
has the circuit, which limits the current to 8 mA with 330 Ω ahead of everything else. The
generator on its square wave, 5 kHz, 3.0 V; a Brymen BM869s in DC volts moved from point to
point.

| Point | Brymen, no probe connected | With both probes on, at X1 |
|---|---|---|
| The generator's clip, and after the 330 Ω | 1.5035 V both (the mean of the square) | |
| The rectifier's rail | 2.7094 to 2.7564 V, six packets, taken while the pump was not yet working | 2.5591 V, six packets alike |
| The pump's node | 3.8652 to 3.8670 V (its mean) | by CH1: from 2.12 to 5.08 V, a square of 5 kHz |
| The output | 5.0268 to 5.0308 V, half a minute after the board was put right | 4.6791 to 4.6803 V; by CH2, 4.54 V |

- Twice 3.0 V less three diodes would be 6.0 V less three drops: 5.03 V is 0.32 V a diode.
- With the probes on, the node's low level is 0.44 V under the rail and its swing is 2.96 V.
- CH2 reads the output 2.9 % under the Brymen (4.545 V the mean of its five records
  against 4.680 V), at 1 V per division with the trace moved to the bottom of the screen.
  One reading at one level; the oscilloscope's scale has not been measured otherwise.
- Before the board was right the readings were 3.14 V at the output and 2.51 to 2.57 V at
  the node: the owner found one of the electrolytic capacitors out of its row.

## 600 records at 50 µs per division: the link skips, and none is lost

Taken to see the new closing lines of `scope` with a record missing, on that circuit
(`records_600.txt`):

```
saved        600 records: 382 of CH1, 218 of CH2
link         602 copied and 218 skipped while this ran (1037 and 223 since power-on); it can copy one or two after the last saved
lost         none between the first and the last record of each channel
```

- At this time base stock acquires faster than the link can send: CH1's records are 28 to
  60 ms apart, 30 the median, and a record takes the link 20 ms. So the link skips, as it is
  meant to (a record that arrives while the one before of its channel is going out is not
  copied, and is counted): 218 times in 12.2 s, and CH2 comes out the poorer, a record
  every 60 ms the median.
- Every number of each channel is there, through the turn at 255: of what the link copied
  nothing was lost. The two records lost so far were at 2 ms and 20 ms per division, where
  pairs come 105 ms and 827 ms apart and the host waits between them; that has not been run
  again with the new lines yet.
- "Since power-on" is not what those two figures are. The instrument had been switched off
  and on since the morning (the records' ticks start again), and the link's counts and its
  numbering of records went on from the morning's: 211 was CH1's last record then and 212
  its first here, and the count stood at 435 after the first thirteen records. The link clears its state only when it does not find its own mark in it
  (`state_check` in `link.c`), and the mark was still there. `scope` now says "in the link's
  count". What else of the link's state outlives a restart like that one is gone through
  [at the end](#the-links-state-after-a-restart-gone-through).

## Where the lost records go: the host's queue of 30 reports

At 2 ms per division, where a record had been lost before, 1000 records
([`sessions/2026-12-09_lost_records`](../sessions/2026-12-09_lost_records/README.md)) ended:

```
saved        1000 records: 497 of CH1, 503 of CH2
link         1012 copied and 0 skipped while this ran (2049 and 223 in the link's count); it can copy one or two after the last saved
```

and twelve lines of records lost, at nine moments of the 43.5 s:

| At | What arrived of the record |
|---|---|
| 9.7 s | CH1 203: its header and 968 of its 1024 bytes; the report at byte 336 did not |
| 11.6 and 11.7 s | CH2 60: its header and 280 bytes. CH1 226, the next record sent: 632 bytes, from byte 392 on, without its header |
| 15.7 s | CH1 16: 632 bytes, from byte 392 on, without its header |
| 16.3 s | CH1 23: nothing. CH2 114, sent right after it: 72 bytes, from byte 952 on, without its header |
| 20.2 s | CH1 68: nothing. CH2 159, sent right after it: 16 bytes, from byte 1008 on, without its header |
| 20.8, 20.9 and 21.2 s | CH1 75, 77 and 80: from bytes 392, 560 and 336 on, without their headers |
| 33.7 s | CH1 225: 632 bytes, from byte 392 on, without its header |

- The link copied every one of them and skipped none: they left the instrument's side
  numbered. What is missing is, in eleven of the twelve, a run of reports that ends where
  the reading picks up again: the start of a record (its header and the 6 to 10 reports
  after it), a whole record and the first 18 or 19 reports of the next, the end of one and
  the start of the next. Once it is a single report.
- That is what a queue of fixed length that drops its oldest entry does when nobody reads
  it for a while. hidapi's backend for macOS has one: its `hid_report_callback` drops the
  oldest report waiting when more than 30 are (`mac/hid.c`; a copy of hidapi's source was
  read for this, not the build on the owner's Mac). A pair of records is 40 reports in
  40 ms, so a reader that is away for 30 ms as one arrives loses the start of CH1's, which
  is the record that was missing on 2026-12-02 and again this morning.
- What kept the reader away, nine times in 43 s and for 37 ms or more each, is not known.
  `scope` saved a file and printed a line for each record in the loop that read the
  reports.
- So `scope` now reads the reports in a thread of its own into a queue without a limit
  (`Drain`), and the loop that saves and prints takes them from there. Its closing lines
  gain one: the longest a record took to save and print, and the most reports that waited
  for that loop. With a stand-in for hidapi's queue that keeps 30, a reader that takes
  40 ms over each record loses 6 records of 16 without the thread and none with it
  (`test/test_records.py`).
- On the unit, a quarter of an hour later, the same 1000 records with the thread
  (`records_1000_thread.txt`): 500 of each channel, the link having copied 1000 and
  skipped none, and none lost. Its new line says that the slowest record took 4 ms to save
  and print and that 29 reports waited at most for the loop. So the loop was once away
  for some 29 ms with nothing of its own that takes that long: it is not the saving that
  keeps it, and what does is still not known. One run.
- At 50 µs per division nothing had been lost in 600: there the reports come one after
  another without a pause and the reader is never idle when a burst starts. That fits,
  and is not more than that.

## The link's state after a restart, gone through

Nothing in this section was run on the unit. It is `link.c` read with that power-off in
mind, and the image on the unit run in emulation for the one case that mattered.

- What is kept. The whole of the link's state, while its mark is in it (`state_check`):
  the counts, the numbers of the records, the last key order and how it ended, the wave
  `WAVE` stored for the menu's last entry, and with `--calibration-twice` the mode and
  the tick of a first long press of AUTO.
- What ends by the code that owns it. A session's streams, its report in flight and its
  pending answer are reset when a host configures the link (`link_init`). An order still
  waiting is dropped by the scan that finds the bus is not the link's, or the order older
  than a second. The multimeter's two looks are cleared by the scan that comes more than
  100 ticks after the one before. Both are looked at in every scan that comes to the
  link's hook and compare ticks modulo 2^32, so the first of a new boot ends them, unless
  it comes at a tick count from the one the session before ended at to 100 more (the
  looks), or to 1000 more with the link already up again (the order): a boot that takes
  longer to reach its first scan than the whole session before lasted. Nothing read here
  says how long a boot can take to get there, so by the ticks alone that is not shown to
  be impossible. The looks have a second thing against it: the scan clears them outside
  the voltage entry, and stock's start-up leaves the multimeter's entry at 0, Automatic
  (its scatter-load, run in `test/usbemu.py`). Whether stock's settings put another
  entry there before the first scan was not looked up.
- What did not end: the first long press of AUTO. The gate compares the tick of a second
  with the tick stored for the first and lets it through within the window, 5 s on the
  unit; and it looks only when a long press comes, not in every scan, so nothing ends the
  first before that. After a restart the tick count starts again, the stored tick is a
  time of the boot before, and one long press alone whose 70th scan comes at that time
  after power-on or up to 5 s later is taken for a second. In emulation the image on the
  unit does it: a first press, the tick count put back to 0, and one press alone 800
  ticks after the stored tick is sent. It needs a first press in the oscilloscope left
  without its second, a restart with the RAM kept, and a single long press of AUTO in
  the oscilloscope at that time of the new boot or in the 5 s after it. It was not tried
  on the unit.
- In the code now, not on the unit: while the tick count is under 3000, `link_tick()`
  forgets a first press at every tick, in every mode. The SysTick handler has run long
  before a key can have been held for its 70 scans, so nothing stored before a restart is
  there when a long press comes; a long press in those first three seconds is kept back
  and is no first either. The next image built with `--calibration-twice` has it
  (`test/test_link_emu.py`, the checks of the gate with the ticks run; five mutants in
  `test/test_key_mutants.py`).
- In the code from 2026-12-10, not on the unit: the order and the looks too. In those same
  3000 ticks `link_tick()` sets one byte of the link's state, which nothing else sets,
  and the key scan, which is the only one that clears it, reads it at every scan: the
  first scan to find it set drops an order still waiting as expired and forgets both
  looks with the run they came from, whatever the two tick counts are. The scan does it
  and not the tick because the looks are the scan's: it counts them down, and a store
  from an interrupt in the middle of that could be lost. No order of the new boot can be
  dropped by it, since the link does not take the bus in those ticks. In emulation: the
  state as the scan left it, the tick count put back to 0, one tick or 500 run, and the
  first scan 10 ticks past the stored tick ends both; with no tick run the scan sends
  the key and keeps the looks, which is what the comparison of ticks alone could not
  tell (`test/test_link_emu.py`, "a restart"; eight mutants in
  `test/test_key_mutants.py`).
- The tool said "since power-on" of the counts of orders, of long presses and of emptied
  boxes, as it had of the records. It says "so far" now, and the README says from when.
