# Patch 7 on the unit, 2026-12-02

Same unit. Patch 7 was written that afternoon from reading stock's code
([`stock_v120_notes.md`](stock_v120_notes.md): "System mode", "USB", "Signal generator") and
flashed the same evening, the unit's eighteenth update. This is what the unit did with it:
three things worked as built, and one did not, which is what patch 8 is for. The logs are in
[`sessions/2026-12-02_patch7_unit/`](../sessions/2026-12-02_patch7_unit/README.md).

The image is the example of the README with every option and `--generator-1hz`
(`4c51348c…466e`, 756944 bytes, as in
`reference/APP_2C53T_V1.2.0_link_patch7_menu_langmenu_es_english_rows_generator_1hz.json`).

| | |
|---|---|
| `fnlink.py info` | `stock-link   protocol 1, patch 7`, `frequency    the generator's frequency can be set (freq)` |
| `fnlink.py verify` | MATCH |
| Settings and calibration page | against a dump taken just before flashing: the calibration table is identical (`9cbf9bf5…ff00d`); 206 bytes of the scratch area differ |

Host: the owner's Mac, as in the sessions before. Second meter: a Brymen BM869s through its
BU-86X cable. One unit.

## The link through a change of mode: held on the screen of the modes, lost under a panel

`fnlink.py watch 0x20001060:1`, which asks the link to hold (bit 3 of `STREAM`'s mask),
while the owner went from the multimeter to the screen where the mode is chosen, from there
into the oscilloscope, and pressed CH1:

| What was done | What `watch` said |
|---|---|
| start, in the multimeter | `01 = 1` |
| to the screen where the mode is chosen | `00 = 0`, and it went on reading |
| into the oscilloscope | `02 = 2`, and it went on reading |
| CH1, which puts a panel up | `error: read error`: the link was gone |

- Mode 0 is the screen of the modes: until now that was the code's word alone, because the
  link had always left the bus there. `watch` reads through one open device, so the three
  values came over one session: the link held the bus through 1, 0 and 2.
- The panel is not mode 5. Patch 7 held the bus in 0 and 5 and lost it at CH1. The code has
  the reason, in stores the first reading of it had missed (it had looked for stores of a
  byte): four key handlers, entries 2, 5, 6 and 7
  of the key table at `0x08046548`, store one *word* over the mode and the three bytes after
  it, `0x000N0109` with N 3, 5, 2 and 4 (`0x0800D03C`, `0x0800D456`, `0x0800D580`,
  `0x0800D728`: `movw #0x109; movt #N; str.w [ms, #0xf68]`), each followed by a 1 in
  `ms[0x355]`. So a panel is mode 9, with 1 in the byte after the mode and N in the next.
  Mode 9 has not been read on the unit: patch 7 was off the bus by then.
- Patch 8 holds the bus in 9 too. Mode 5, the one store of which is in entry 20 of that
  table (`0x0800E638`), was not gone through in this session.

## The generator's frequency by USB

The generator's clips on the leads of both meters, as in the sweeps of the morning; the
2C53T's multimeter and the Brymen in AC volts.

`fnlink.py freq 400`, with the generator at the 1 Hz of the test before:

```
generator    400 Hz (it had 1): divider 2999, period 1, which a clock of 240 MHz makes 400 Hz
```

and `fnlink.py meter --second-meter --count 12` after it: twelve frames of `1.0536 V 400Hz`
and ten packets of `1.0529 V AC | 400.0 Hz`.

`fnlink.py sweep frequency --second-meter` (`frequency.txt`): one full-scale sine at 15
frequencies from 20 Hz to 10 kHz and at 20 Hz again, 8 s each, each set with `FREQ`. The
divider is the integer part of 240 MHz over 200 times the hertz, less one, so the timer
gives the frequency asked for or the nearest above it that a whole divider makes; the third
column is that arithmetic, and the fourth what the Brymen's second display showed in the
last packets of each step.

| Asked | Divider | The timer's arithmetic | Brymen | The 2C53T's own display |
|---|---|---|---|---|
| 20 Hz | 59999 | 20.0000 Hz | 20.00 Hz | 20 Hz |
| 31 Hz | 38708 | 31.0005 Hz | 31.00 Hz | 31 Hz |
| 49 Hz | 24488 | 49.0016 Hz | 49.00 Hz | 49 Hz |
| 76 Hz | 15788 | 76.0023 Hz | 75.99 and 76.00 Hz | 76 Hz |
| 118 Hz | 10168 | 118.006 Hz | 118.0 Hz | 118 Hz (117 in some frames) |
| 184 Hz | 6520 | 184.021 Hz | 184.0 Hz | 184 Hz (183 in some) |
| 287 Hz | 4180 | 287.013 Hz | 287.0 Hz | 287 Hz (286 in some) |
| 447 Hz | 2683 | 447.094 Hz | 447.1 Hz | 447 Hz |
| 697 Hz | 1720 | 697.269 Hz | 697.3 Hz | 697 Hz |
| 1087 Hz | 1102 | 1087.94 Hz | 1.088 kHz | 1088 Hz (1087 in some) |
| 1694 Hz | 707 | 1694.92 Hz | 1.695 kHz | 1696 Hz |
| 2640 Hz | 453 | 2643.17 Hz | 2.643 kHz | 0 Hz |
| 4116 Hz | 290 | 4123.71 Hz | 4.123 kHz | 0 Hz |
| 6415 Hz | 186 | 6417.11 Hz | 6.417 kHz | 0 Hz |
| 10000 Hz | 119 | 10000.0 Hz | 10.00 kHz | 0 Hz |
| 20 Hz | 59999 | 20.0000 Hz | 20.00 Hz | 20 Hz |

- At every step the Brymen shows the arithmetic's frequency to its four digits, or one
  count under it (75.99 for 76.0023, 4.123 for 4.1237). That is `FREQ` on the unit, and it
  is also the 240 MHz of the notes at fifteen more dividers: until now that clock rested
  on the settings of 1, 2, 3 and 5 Hz as the oscilloscope read them (2026-12-01).
- The tool put the 400 Hz back at the end (`frequency    back at the 400 Hz the generator
  had`).
- The instrument's screen was not looked at during the sweep.

The same log is the 2C53T's AC voltmeter against the Brymen's on one signal of 1.05 V, by
frequency (`fnlink.py sweep-read`):

```
response     the 2C53T over the second meter, against that at 20 Hz: 31 Hz +0.72 %, 49 Hz +1.03 %, 76 Hz +1.14 %, 118 Hz +1.19 %, 184 Hz +1.19 %, 287 Hz +1.17 %, 447 Hz +1.10 %, 697 Hz +0.93 %, 1087 Hz +0.45 %, 1694 Hz -1.14 %, 2640 Hz -7.59 %, 4116 Hz -31.88 %, 6415 Hz -72.33 %, 10000 Hz -95.04 %, 20 Hz +0.00 %
half power   70.7 % of that is crossed between 2640 and 4116 Hz: 3898 Hz on a straight line in logarithmic axes
```

Against the Brymen itself the 2C53T is 1.06 % low at 20 Hz, within 0.14 % from 49 to
697 Hz, 2.19 % low at 1694 Hz and 8.57 % low at 2640 Hz. The Brymen's own reading moves
0.44 % over the sweep (1.04840 to 1.05300 V). One sweep, one amplitude.

The frequency the 2C53T shows is 0 from 2640 Hz up. Its readings there are under 1 V
(0.9972 V in the first frames of that step, 0.9609 V once settled), and in the sweeps of
the morning the frames had no frequency at 0.9505 V and under and had one at 1.0108 V and
over ([`stock_v120_notes.md`](stock_v120_notes.md), "Multimeter"), so this sweep does not
say whether the meter chip stops counting at a frequency or at a voltage.

## The generator set to 1 Hz with the keys plays 1 Hz

The generator's clips on the Brymen's leads alone, the Brymen in DC volts. The frequency
taken down to 1 Hz with the instrument's keys, the output on; `fnlink.py freq`, which only
reads, said `generator    1 Hz, output on`. Then the Brymen read twice with its own tool
(`second_meter/bu86x.py read --count 120`), at 5.09 and at 2.54 readings a second, each
reading with the host's clock (`one_hertz_a.txt`, `one_hertz_b.txt`). A constant and one
sine fitted by least squares at each frequency from 0.95 to 1.05 Hz in steps of 0.00001:

| Log | Readings | Span | Best frequency | Variation it accounts for | The same at 2.2033 Hz |
|---|---|---|---|---|---|
| `one_hertz_a.txt` | 120 | 23.4 s | 1.00005 Hz | 99.86 % | 0 % |
| `one_hertz_b.txt` | 120 | 46.8 s | 1.00002 Hz | 99.87 % | 0 % |

- With stock's routine as FNIRSI built it the same setting played 2.2035 Hz (2026-12-01).
  `--generator-1hz` is 6 bytes of that routine and a stub of 14 instructions.
- Two rates of reading because a meter that samples a slow sine a few times a second can
  show a frequency that is not there: an alias moves with the rate, and this one did not.
- The Brymen's readings go from 0.329 to 2.681 V and the fitted sine has 1.176 V of
  amplitude about 1.50 to 1.52 V. Which waveform was selected during the two logs was not
  noted.

## Oscilloscope records: the link drops none

Point 3 of the afternoon's list was more captures a second. The generator at 1 kHz on CH1
(its red clip alone, on the probe's hook: the generator's ground and the oscilloscope's are
one inside the instrument, and CH1 read `1kHz ... Vpp 2.96V` so), both channels on, 1 V and
2 ms per division, trigger Auto, RUN. `fnlink.py info` before and after
`fnlink.py scope DIR --count 100`:

| | |
|---|---|
| Before | `0 scope records (0 skipped)` |
| After | `101 scope records (0 skipped)` |
| The 100 saved, by the tick in their names | 4.868 s from the first to the last: 20.3 a second |
| CH1 | 49 records, every 96 to 196 ms, 97 ms the median |
| CH2 | 51 records, every 95 to 99 ms, 97 ms the median |
| The command with Python's start, by the shell's clock | 5.06 s |

- `skipped` counts the records the link did not copy because the one before, of the same
  channel, was still going out. It is 0: at these settings every record stock's task
  produced was copied, at stock's own pace, a pair every 97 ms. The link does not set that
  pace and cannot raise it.
- One record of CH1 is missing among the 100 saved (a gap of 196 ms, and 49 against 51).
  The link counted 101 copied. A record that is copied and has not started to go out when
  the next of its channel arrives is replaced by it, and the command's output, which has
  each record's sequence number, was not kept: whether that is what happened is not known.
  (2026-12-09: seen again with the numbers kept, and it is not that: the record was copied
  and the next of its channel came a whole period later.
  [`hardware_results_2026-12-09.md`](hardware_results_2026-12-09.md).)
- One time base and one pair of ranges.

## What this leaves

- Patch 8: the hold bit also covers mode 9. Built and passing in emulation
  (`test/test_link_emu.py`); not on the unit when this was written.
- Modes 5 and 9 read on the unit, with `watch` and patch 8.
- The frequency shown by the 2C53T's multimeter above 1.7 kHz at a voltage over 1 V, which
  the generator alone does not give it.
