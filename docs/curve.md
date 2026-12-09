# The curve of a part from one capture

`fnlink.py curve` gives the current through a part against the voltage across it from
records of both channels. The generator sweeps, a resistor limits the current, CH1 looks at
the generator's side of the resistor and CH2 at the part; the current is the drop across
the resistor over its value. Nothing is written to the instrument: any waveform of the
generator that covers the voltages will do.

    fnlink.py scope same/ --count 12        # both probes on the generator's side of the resistor
    fnlink.py scope part/ --count 12        # CH2 moved to the part
    fnlink.py curve part/ --ohms 995.9 --base same/ --csv part.csv

The last line needs no device. With the generator's 3.0 V and 1 kΩ no more than 3 mA can
flow. What follows is what the captures on the owner's unit showed, kept in
[`sessions/2026-12-01_curve/`](../sessions/2026-12-01_curve/README.md).

## How it works

- **A point per level of CH1.** A sample of CH1 is one of some seventy levels (a count is
  40 mV at 1 V per division). All the samples of CH2 taken while CH1 was at one level are
  averaged, which gives the voltage across the part finer than a count of CH2. A level seen
  fewer than eight times is left out.
- **`--base`**, a folder taken with both probes on one point, says what CH2 reads when CH1
  is at each level and nothing is between them. The drop across the resistor is then CH2's
  mean in that folder less CH2's mean across the part, at the same level of CH1: two
  readings of one channel. Without it the two channels are taken to agree, and what they
  differ by comes out as current.
- **The read-out.** The voltage at 50, 100, 200 and 500 µA and at 1 mA and above, where the
  sweep reaches them, read between points averaged with their two neighbours; the
  millivolts for each tenfold of current from 100 µA up; and the curve drawn with
  characters. `--csv` writes every point.
- **What it refuses.** A clipped record, a folder without pairs of both channels, a CH1
  that takes fewer than ten levels (no sweep). A pair in which CH1 does not sweep, among
  others in which it does, is left out and counted: that is a folder written to twice.

## The levels are not equally wide

With the same sine on both channels, 6138 samples of CH1 fell on 75 levels. A sine spends
longest at its ends, and the two most taken levels are there (466 and 335 samples). But in
between, where it moves evenly, neighbours differ many times over: eleven levels have fewer
than 20 samples (4, 5, 6, 11, 11 the fewest) and the median level has 74. So the levels the
records come in are not equally wide. The mean of CH2 at a level of CH1 is up to 54 mV from
the one line through all the samples, more than a count, and more than 20 mV at 30 levels
of the 71 seen eight times or more; the line leaves 33 mV rms. Whether that is the
converter or what stock does to its samples before the record is not established.

(2026-12-09: that sine has the hundred steps of the generator's table, which fill the
levels unequally by themselves. With a ramp that has none, `fnlink.py levels` finds the
levels unequal all the same, from 0.28 to 2.53 of the width of the ones around, in a
pattern of each channel's own:
[`hardware_results_2026-12-09.md`](hardware_results_2026-12-09.md).)

That is why `--base` is taken level by level and not as a line. With the LED below, in the
twelve points under 0.46 V, where it does not conduct:

| Reference | Current found there, on average | the largest |
|---|---|---|
| none | 43.8 µA | 68.6 µA |
| the line alone | 13.9 µA | 37.7 µA |
| level by level | 1.0 µA | 5.2 µA |

## An LED, 2026-12-01

The 1 kΩ resistor of the other captures (0.9959 kΩ) and an LED, the generator's sine of
3.0 V at 100 Hz, 2 ms and 1 V per division, six pairs of records, 69 points:

| Current | Voltage across the LED |
|---|---|
| 50 µA | 1.696 V |
| 100 µA | 1.716 V |
| 200 µA | 1.742 V |
| 500 µA | 1.789 V |
| 1 mA | 1.821 V |

The sweep ends at 1.826 V and 1.07 mA; from 100 µA to 1 mA the voltage rises 105 mV for a
tenfold of current. The first three pairs alone and the last three alone give the same
within 2 mV at four of those currents and 5 mV apart at 200 µA.

## Two diodes, and a point from another instrument for each

A 1N4148 and a 1N4007 in the LED's place the same afternoon, with a capture of the same
signal of their own, six pairs and 72 points each:

| Current | 1N4148 | 1N4007 |
|---|---|---|
| 50 µA | 0.429 V | 0.447 V |
| 100 µA | 0.461 V | 0.466 V |
| 200 µA | 0.498 V | 0.492 V |
| 500 µA | 0.578 V | 0.562 V |
| 1 mA | 0.622 V | 0.616 V |
| 2 mA | 0.637 V | 0.630 V |

The sweeps end at 0.643 V and 2.22 mA, and at 0.633 V and 2.23 mA. The two halves of each
capture are within 3 mV of each other except at 500 µA for the 1N4148 (7 mV) and at 200 and
500 µA for the 1N4007 (8 and 11 mV).

Then one point of each part by another instrument and another way. The generator was put
on its "Direct current" entry at 2.5 V, the oscilloscope's probes taken off, and a Brymen
BM869s in DC volts read both ends of the resistor (six packets each, all the same but one
of the thirty-six, by one count). The current is the difference over 995.9 Ω.

| Part | Brymen: before the resistor | across the part | so, through it | The curve at that current | The curve less the Brymen |
|---|---|---|---|---|---|
| LED | 2.4652 V | 1.8097 V | 658.2 µA | 1.802 V | -7.7 mV |
| 1N4148 | 2.4072 V | 0.6399 V | 1.7746 mA | 0.635 V | -5.1 mV |
| 1N4007 | 2.4072 V | 0.6324 V | 1.7821 mA | 0.632 V | 0.0 mV |

So at the three points checked the curve is within 8 mV of the Brymen, with channels whose
count is 40 mV. The curve was taken at 100 Hz and the Brymen's point with a steady
current.

On built records of a part of known curve, with a count of 40 mV on each channel and
levels of equal width, the command gives the voltages at 100 µA, 500 µA and 1 mA within
5 mV (`test/test_curve.py`). The unit's levels are not of equal width, and `--base` only
corrects what CH2 reads against CH1 with the same voltage on both: CH2's own unevenness
at the part's voltage stays in the result. The differences between halves above, up to
11 mV, are of that size.

## A day later, against a multimeter along the whole curve

On 2026-12-02 the same kind of circuit was stepped in DC with a Brymen BM869s across the
part ([`junction.md`](junction.md)), which reads the part's voltage to 0.1 mV at a hundred
currents, and a 1N4148 and a BC547B wired as a diode were captured for `curve` the same
day. From 500 µA up `curve` is within 15 mV of the multimeter; at 100 µA it is 27 to 39 mV
away. The three points above, 0.66 to 1.78 mA, are in the part of the curve where it does
well. For the slope of a junction, use `junction`.

`curve` now refuses a `--base` that is not one signal on both channels (more than 0.1 V rms
left of CH2 after its line on CH1, where a true one leaves about 35 mV): that morning a
folder with two captures in it, one of them with CH2 already on the diode, was taken as
the reference and gave 0.873 V at 1 mA for a 1N4148 without a word.

## What it does not do

It does not set the generator or the oscilloscope. It does not tell a part's going up from
its coming down: the points of both halves of the sweep are averaged together, so a part
whose curve depends on which way the voltage moves (a capacitor, anything slow) gives a
mean of the two. Negative voltages are out of the generator's reach, which is 0 to 3 V;
scales other than 1 V per division and other time bases have not been tried.
