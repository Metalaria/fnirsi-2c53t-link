# The response of a circuit from one capture

`fnlink.py response` gives the gain and the phase of a circuit at several frequencies from
records of both channels: CH1 on what goes into the circuit, CH2 on what comes out. Nothing
is swept. The generator plays several tones at once from its table of 100 samples, `scope`
saves the records, and each tone is fitted in both.

    fnlink.py wave harmonics --harmonics 1:1:0,3:1:-165,5:1:-100,7:1:-175,11:1:-55,15:1:60,21:1:10
    fnlink.py scope records/ --count 12
    fnlink.py response records/ --f0 100 --base same/ --lowpass 995.9

The first line needs the link and writes the generator's table (the one thing the link
writes); the last needs no device, and reads the files `scope` wrote or the same bytes as
hexadecimal text (`.hex`), which is how this repository keeps them. What follows is what two captures on the owner's unit
showed, kept in [`sessions/2026-12-01_response/`](../sessions/2026-12-01_response/README.md), and
then what three more at a few hertz did, kept in
[`sessions/2026-12-01_low_frequency/`](../sessions/2026-12-01_low_frequency/README.md). The
first two were taken with other tones, 1, 2, 3, 5, 8, 13 and 21; "Which tones" below says why
they are no longer the ones the tool takes.

## How it works

- **The tones.** `--orders` are multiples of the generator's frequency `--f0`. The default
  seven, 1, 3, 5, 7, 11, 15 and 21, each come out of `wave harmonics` at 0.172 of the
  table's span; the phases in the line above keep the sum from peaking.
- **The fit.** For each pair of records, a mean and a sinusoid at every tone are fitted by
  least squares to the 1023 samples of CH1 (the first sample of a record is a filler), the
  fundamental being let move by up to half a percent to where least is left over; the same
  frequencies are then fitted to CH2. The answer at a tone is CH2's amplitude over CH1's,
  as a complex number. A record need not hold a whole number of periods, but it must hold
  one.
- **What it refuses.** Records shorter than one period of `--f0` (it says which time base
  it takes); a fundamental that is at the edge of that half a percent (it says whether the
  real one is higher or lower); tones that leave more than half of CH1 unexplained (17 to
  19 % is left with the right ones: the table's steps); a clipped record; a `--base` taken
  at another time base. The first three came of captures that were wrong and that it had
  taken without a word.
- **`--base`.** A folder of records taken with both probes on one point. Its mean ratio at
  each tone is divided out, which takes away what the two channels themselves differ by.
- **`--lowpass OHMS`.** Fits the capacitor of a series resistor and a capacitor to ground,
  twice: as an ideal capacitor, and with a loss tangent.
- **The table's steps.** A table of 100 steps a period puts an image of tone k at 100 - k
  and 100 + k times the fundamental, and around every multiple of 100. Sampled, they fold
  down, and `response` warns when one lands on a tone that is being measured. At 2 ms per
  division and 100 Hz there are 125 samples to a period, so an image of tone k lands on
  25 - k and 25 + k: those of 21, 13 and 8 on tones 4, 12 and 17. With odd tones they land
  on even ones, never on a tone that is measured.

## The same signal on both channels, 2026-11-30

(This capture and the next have the first line of tones: `response` takes them with
`--orders 1,2,3,5,8,13,21`.)

Generator at 100 Hz and 3.0 V, both probes on one point, 2 ms and 1 V per division: six
pairs of records, 80 µs a sample, the fundamental found between 99.999 and 100.033 Hz.

| Tone | CH2 over CH1, mean | lowest to highest | phase, mean |
|---|---|---|---|
| 100 Hz | 0.990 | 0.981 to 0.999 | +0.2° |
| 200 Hz | 0.998 | 0.994 to 1.004 | +0.4° |
| 300 Hz | 0.975 | 0.970 to 0.979 | +0.4° |
| 500 Hz | 1.011 | 1.002 to 1.025 | -0.3° |
| 800 Hz | 0.997 | 0.993 to 1.002 | +0.8° |
| 1300 Hz | 1.018 | 1.014 to 1.022 | +1.2° |
| 2100 Hz | 0.999 | 0.993 to 1.009 | -0.7° |

So with nothing between the channels they differ by up to 3 % and 1.6° in a single pair at
these settings, and by a steady amount at some tones (300 Hz, 1300 Hz), which is what
`--base` removes. Why those tones is not established.

In the first CH1 record the tones up to 800 Hz are within 1.5 % of what was sent, taking
the record's span for the table's; 1300 Hz is 4 % lower and 2100 Hz 8 % lower. Both
channels see that alike. Tones 4, 12 and 17, which were not sent, are in that record at 57,
37 and 24 mV: the images the section above expects there.

## A resistor and a capacitor, 2026-12-01

CH1 on the generator's side of a 1 kΩ resistor (0.9959 kΩ by a Brymen BM869s the day
before), CH2 on its other end, from where a ceramic disc capacitor marked 104 goes to
ground. Out of the circuit the capacitor read 63.5 to 63.7 nF on the Brymen. Six pairs,
divided by the capture above:

| Tone | Gain | lowest to highest | Phase | An ideal 63.6 nF with 995.9 Ω |
|---|---|---|---|---|
| 100 Hz | 0.992 | 0.987 to 1.000 | -2.7° | 0.999, -2.3° |
| 200 Hz | 0.986 | 0.978 to 0.995 | -4.2° | 0.997, -4.6° |
| 300 Hz | 0.978 | 0.976 to 0.985 | -6.8° | 0.993, -6.8° |
| 500 Hz | 0.960 | 0.954 to 0.965 | -10.4° | 0.981, -11.3° |
| 800 Hz | 0.939 | 0.936 to 0.942 | -15.9° | 0.953, -17.7° |
| 1300 Hz | 0.876 | 0.870 to 0.885 | -24.9° | 0.888, -27.4° |
| 2100 Hz | 0.764 | 0.762 to 0.771 | -34.7° | 0.767, -39.9° |

- Against the capacitance the Brymen read, the gain is within 0.022 at every tone. The
  phase is within 0.4° up to 300 Hz; from 500 Hz up it lags less than an ideal capacitor's
  would, by 0.9° there and by 5.2° at 2100 Hz.
- `--lowpass 995.9` gives 58.3 nF as an ideal capacitor, with an rms difference of 0.026
  over the seven complex ratios, and 58.2 nF with a loss tangent of 0.095, with 0.009.
- That is one capacitor and one capture. The loss tangent is what makes a one-pole model
  fit; nothing else here measured it, and the load of the probe and of the channel's input
  on the junction is not taken out.

## The generator set to 1 Hz plays 2.2 Hz

Looking for a capacitor of 100 µF's corner, the generator was set to 1 Hz: `status` says
`1Hz`. The 24 CH1 records taken so have their fundamental at 2.2020 to 2.2045 Hz, 2.2035 on
average, by the oscilloscope's own clock at 20 ms per division. Set to 2, 3 and 5 Hz, one
record each, it plays 1.9999, 2.9998 and 5.0001 Hz. So of the four settings tried only 1 Hz
is not what it says. A table of 100 steps at 1 Hz takes a step every 10 ms; a count of
12 MHz kept in 16 bits would turn 120000 into 54464 and give 2.2033 Hz. That is arithmetic
that fits, not something read in stock's code.

(2026-12-02: it has been read there since. Stock's routine stores a divider of 119999 in a
register of 16 bits, with the timer's clock at 240 MHz and its period at 20:
[`stock_v120_notes.md`](stock_v120_notes.md), "Signal generator". Patch 7's `FREQ` and
`--generator-1hz` are for it, and with that option on the unit the same setting plays
1.0000 Hz: [`hardware_results_2026-12-02.md`](hardware_results_2026-12-02.md).)

## Which tones

The first line of tones was 1, 2, 3, 5, 8, 13 and 21, each the sum of the two before it.
Whatever is not quite linear between the generator and the samples (a channel, the circuit)
makes, of two tones, others at their sum and at their difference, and with those tones they
fall on the tones being measured. Three things in the captures say so:

- With the same signal on both channels, CH2 over CH1 is lowest at the third tone of the
  seven and highest at the sixth, at 100 Hz (0.975 and 1.018) and at 2.2 Hz (0.974 and
  1.015) alike. Frequencies 45 times apart, the same places in the line.
- Across the 100 µF capacitor the fourth harmonic, which the table does not have, is 7.5 to
  10.1 mV in the six records, with 1.6 to 4.4 mV of it at the input; 4 is 1 + 3, 2 + 2 and
  5 - 1.
- The fifth tone (2 + 3, 8 - 3, 13 - 8) comes out 91.7° behind the input there, which no
  resistor and capacitor can do.

Odd tones only, 1, 3, 5, 7, 11, 15 and 21: the sum and the difference of two odd numbers
are even, so such products fall between the tones. The sum of odd harmonics also peaks
less, so each tone is 0.172 of the table's span where it was 0.105. With them, the same
signal on both channels at 2.2 Hz gives 0.990 to 1.001 and within 0.33° at every tone,
where the first line gave 0.974 to 1.015 and up to 1.3°.

## A resistor and 100 µF, at 2.2 to 46 Hz

The 1 kΩ resistor of before and an aluminium electrolytic capacitor marked 100 µF, 104.9
and 105.0 µF on the Brymen out of the circuit. Generator set to 1 Hz, 20 ms and 1 V per
division, odd tones, six pairs, divided by the capture of the same signal:

| Tone | Gain | lowest to highest | Phase | An ideal 104.95 µF with 995.9 Ω |
|---|---|---|---|---|
| 2.20 Hz | 0.564 | 0.560 to 0.566 | -54.6° | 0.568, -55.4° |
| 6.61 Hz | 0.220 | 0.219 to 0.221 | -70.0° | 0.224, -77.0° |
| 11.02 Hz | 0.128 | 0.124 to 0.131 | -81.9° | 0.137, -82.1° |
| 15.43 Hz | 0.105 | 0.100 to 0.108 | -76.7° | 0.098, -84.4° |
| 24.24 Hz | 0.077 | 0.073 to 0.081 | -85.9° | 0.063, -86.4° |
| 33.05 Hz | 0.045 | 0.043 to 0.047 | -89.6° | 0.046, -87.4° |
| 46.28 Hz | 0.033 | 0.030 to 0.035 | -78.9° | 0.033, -88.1° |

- `--lowpass 995.9` gives 104.8 µF as an ideal capacitor (rms difference 0.014), and
  104.7 µF with a loss tangent of 0.040 (0.011).
- The gain is within 0.014 of the ideal at every tone. That is 1 % of it at 2.2 Hz and
  23 % at 24 Hz; the phase is within 1° at three tones, 2.3° off at one and 7 to 9° off
  at the other three, with no order to it.
- Far above the corner the tones across the capacitor are small: 15 to 106 mV for all but
  the first, on a channel at 1 V per division, where a count is 40 mV. The departures are
  a few millivolts each. CH2 at a finer scale was not tried.
- The same circuit with the first line of tones: 0.527 at 2.2 Hz (0.041 low), the tone at
  11 Hz at -91.7°, and 106.7 µF from the fit.

## What it does not do

It does not sweep, set the generator's frequency or the oscilloscope's scales: those are
keys on the instrument. It does not check that the generator plays what `wave` stored: read
`wave --show` or `status` (with a "USB" entry in the list the stored table plays only
while that entry is selected). It does not know what the generator really plays: at the
1 Hz setting of an image built without `--generator-1hz`, `--f0` has to be 2.2035. Tones
above 21 times the fundamental, time bases other than 2 and 20 ms per division and
amplitudes other than 3.0 V have not been tried.
