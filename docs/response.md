# The response of a circuit from one capture

`fnlink.py response` gives the gain and the phase of a circuit at several frequencies from
records of both channels: CH1 on what goes into the circuit, CH2 on what comes out. Nothing
is swept. The generator plays several tones at once from its table of 100 samples, `scope`
saves the records, and each tone is fitted in both.

    fnlink.py wave harmonics --harmonics 1:1:0,2:1:-51,3:1:-154,5:1:-309,8:1:-154,13:1:-51,21:1:0
    fnlink.py scope records/ --count 12
    fnlink.py response records/ --f0 100 --base same/ --lowpass 995.9

The first line needs the link and writes the generator's table (the one thing the link
writes); the last needs no device, and reads the files `scope` wrote or the same bytes as
hexadecimal text (`.hex`), which is how this repository keeps them. What follows is what two captures on the owner's unit
showed, kept in [`sessions/2026-12-01_response/`](../sessions/2026-12-01_response/README.md).

## How it works

- **The tones.** `--orders` are multiples of the generator's frequency `--f0`. The default
  seven, 1, 2, 3, 5, 8, 13 and 21, each come out of `wave harmonics` at 0.105 of the
  table's span; the phases in the line above keep the sum from peaking.
- **The fit.** For each pair of records, a mean and a sinusoid at every tone are fitted by
  least squares to the 1023 samples of CH1 (the first sample of a record is a filler), the
  fundamental being let move by up to half a percent to where least is left over; the same
  frequencies are then fitted to CH2. The answer at a tone is CH2's amplitude over CH1's,
  as a complex number. A record need not hold a whole number of periods.
- **`--base`.** A folder of records taken with both probes on one point. Its mean ratio at
  each tone is divided out, which takes away what the two channels themselves differ by.
- **`--lowpass OHMS`.** Fits the capacitor of a series resistor and a capacitor to ground,
  twice: as an ideal capacitor, and with a loss tangent.
- **The table's steps.** A table of 100 steps a period puts an image of tone k at 100 - k
  and 100 + k times the fundamental, and around every multiple of 100. Sampled, they fold
  down, and `response` warns when one lands on a tone that is being measured. At 2 ms per
  division and 100 Hz there are 125 samples to a period, so the images of 21, 13 and 8
  land on tones 4, 12 and 17; none of the seven is hit.

## The same signal on both channels, 2026-11-30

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

## What it does not do

It does not sweep, set the generator's frequency or the oscilloscope's scales: those are
keys on the instrument. It does not check that the generator plays what `wave` stored: read
`wave --show` or `status` (with a "USB" entry in the list the stored table plays only
while that entry is selected). Tones above 21 times the fundamental, time bases other than
2 ms per division and amplitudes other than 3.0 V have not been tried.
