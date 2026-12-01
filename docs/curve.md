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
flow. What follows is what one capture on the owner's unit showed, kept in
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
  that takes fewer than ten levels (no sweep).

## The levels are not equally wide

With the same sine on both channels, 6138 samples of CH1 fell on 75 levels. A sine spends
longest at its ends, and the two most taken levels are there (466 and 335 samples). But in
between, where it moves evenly, neighbours differ many times over: eleven levels have fewer
than 20 samples (4, 5, 6, 11, 11 the fewest) and the median level has 74. So the levels the
records come in are not equally wide. The mean of CH2 at a level of CH1 is up to 54 mV from
the one line through all the samples, more than a count, and more than 20 mV at 30 levels
of the 71 seen eight times or more; the line leaves 33 mV rms. Whether that is the
converter or what stock does to its samples before the record is not established.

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

No other instrument measured this LED, so these figures are not checked against anything
but themselves. On built records of a part of known curve, with a count of 40 mV on each
channel, the command gives the voltages at 100 µA, 500 µA and 1 mA within 5 mV
(`test/test_curve.py`).

## What it does not do

It does not set the generator or the oscilloscope. It does not tell a part's going up from
its coming down: the points of both halves of the sweep are averaged together, so a part
whose curve depends on which way the voltage moves (a capacitor, anything slow) gives a
mean of the two. Negative voltages are out of the generator's reach, which is 0 to 3 V;
scales other than 1 V per division and other time bases have not been tried.
