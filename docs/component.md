# What kind of part it is, from one capture

`fnlink.py component` says what the part in `curve`'s circuit is: a resistor and its value,
a capacitor and its value, something that conducts with a knee and which family of those,
nothing, or a short. It needs no device: it reads records `scope` saved.

    fnlink.py scope part/ --count 12
    fnlink.py component part/ --ohms 995.9 --base same/

The circuit and the capture are [`curve`'s](curve.md): the generator's sine of 3.0 V at
100 Hz into a resistor, CH1 on the generator's end of the resistor, CH2 on the other end,
where the part goes to the generator's ground; 2 ms and 1 V per division. `--base` is a
capture taken with both probes on one point, as for `curve`, and can be left out.

It was written against kept captures and built records, and run at a bench the same day,
2026-12-11. What each of its answers rests on is under "What stands behind each answer".

With `--reverse FOLDER`, a second capture of the same part turned round, the two are told
as one part: one that conducts one way only is a diode, and it says which way; a silicon
junction one way and a higher knee the other is a zener; nothing both ways is no longer
"or a diode the wrong way round".

## How it decides

1. **Does the part remember?** For each level CH1 takes, CH2's mean with the sweep going up
   is taken from its mean with the sweep coming down. A part whose voltage depends only on
   the current through it gives the same both ways; one that stores charge does not. Over
   25 mV rms across the levels, or a part that keeps its mean voltage while the generator
   sweeps, and it is taken to remember.
2. **A part that remembers** is measured as a capacitor. With one tone on CH1, the
   generator's sinusoid over the part's is `1 + R/Rp + j 2 pi f R C` for a capacitor `C`
   with `Rp` across it, so the capacitor comes from the imaginary part and anything that
   lets a steady current through from the real one. With a signal that is not one tone,
   the current into the part is added up sample by sample and a time constant fitted to
   the part's voltage; that is refused under five samples of time constant, where it gave
   wrong values.
3. **A part that does not** is read off `curve`'s points. Under 0.15 V across the resistor
   over the top quarter of the sweep (0.06 V with `--base`): nothing flows that it can
   tell, unless `curve` reads the part at two of its currents from 100 uA up, which is a
   knee that begins in the last levels of the sweep (a white LED behind 330 ohm). Where
   nothing flows and the part gets 2.3 V or more, the line adds that an LED of a higher
   knee reads so too. Under 0.12 V across the part there: a short. A straight line through the points
   that leaves under 50 mV rms and crosses zero within 0.12 V: a resistor, its value from
   the line's slope. Otherwise, if the current at half the top voltage is under a fifth of
   the top current, a knee, and the family goes by its voltage at 1 mA:

| At 1 mA | It says |
|---|---|
| 0.12 to 0.42 V | a Schottky or a germanium diode |
| 0.42 to 0.85 V | a silicon junction: a diode, or two legs of a transistor |
| 0.85 to 1.45 V | two silicon junctions in series, or an infrared LED |
| 1.45 to 2.30 V | an LED: red, orange, yellow or an older green |
| over 2.30 V | an LED: blue, white or a newer green; or a zener of under 3 V the wrong way round |

   Where the sweep does not reach 1 mA the voltage is read at 500, 200 or 100 uA and 0.1 V
   is added for each tenfold up to 1 mA, to choose the row; the line printed has the
   voltage as read and says so.

Three things are added to an answer:

- **A resistor's value** has the megohm of CH2's own input taken off it, and the values of
  the E24 series between the two ends of its range are listed, the nearest first.
- **A silicon junction's size**, with `--base` and 1 mA reached: 0.593 V or more at 1 mA
  reads as the small diodes and transistors kept do, 0.532 to 0.593 V as a rectifier of a
  few amperes, less as a large one. The limits are half way between the kept parts, and
  one part stands behind each of the two lower bands.
- **A capacitor's best frequency**, when `2 pi f R C` is under 0.3 or over 3: the frequency
  at which it would be 1, and the time base that goes with it, as `freq` and `timebase`
  take them. A capture at another frequency than 100 Hz has not been tried.

## What it can and cannot tell, with 1 kohm, 3 V and 100 Hz

- A resistor from about 50 ohm to about 20 kohm (40 kohm with `--base`). Under that it is
  a short to it, over that an open circuit; it says which bound.
- A capacitor from about 20 nF to about 20 uF. A smaller one is an open circuit to it. A
  larger one holds its voltage, and it says "more than" a value; a lower frequency or a
  larger resistor brings it into reach.
- A diode or an LED the wrong way round is an open circuit to it: the generator does not
  go below zero. It says to turn the part round.
- It names families, not parts. A 1N4148 and a 1N4007 are 6 mV apart at 1 mA in the kept
  captures, and `curve` is not good to that.
- An inductor: it would say that the part's voltage runs ahead of the generator's and give
  no value. Not tried on one.
- An electrolytic capacitor has to have its negative lead on the generator's ground.

## What stands behind each answer

**Kept captures of real parts** (one unit, 2026-12-01 and 2026-12-02, a sine of 100 Hz
through 995.9 ohm; each with and without `--base`):

| Capture | It says |
|---|---|
| `2026-12-01_curve/led` | an LED of the fourth row, by its 1.821 V at 1 mA (1.777 V with no `--base`) |
| `2026-12-01_curve/1n4148`, `1n4007`; `2026-12-02_junctions/scope/1n4148_first`, `1n4148_last`, `1n5408`, `6a6`, `bc547b` | a silicon junction, 0.461 to 0.635 V at 1 mA |
| `2026-12-02_junctions/scope/bc517` | two silicon junctions in series, 1.130 V (1.090 V with no `--base`) |
| `2026-12-01_curve/same_signal`, `2026-12-02_junctions/scope/same_signal`, both probes on one point | nothing flows |

Those eleven leave 3.9 to 8.9 mV between the sweep going up and coming down.

**A kept capacitor, with no tone.** The electrolytic of 2026-12-01, 104.9 and 105.0 uF on
a Brymen BM869s, behind the same resistor under tables of seven tones at 1 Hz, 0.8 ms a
sample: 106.0 uF from `odd_tones_rc` (104.8 to 107.0 over its six pairs) and 104.6 uF
against `odd_tones_same` as its `--base`; 109.0 uF from `sum_tones_rc` and 107.6 uF against
`sum_tones_same`. The other kept capacitor, 63.6 nF on the Brymen,
was captured under seven tones at 80 us a sample, less than one sample of time constant:
it says that the part remembers and gives no value (the fit it refuses gave 88 to 105 nF).

**Built records only**, with a count of 40 mV on each channel, levels of equal width and
the two channels made to differ as a capture of 2026-12-01 had them: resistors of 47 ohm
to 22 kohm (within 4 % from 1 to 2.2 kohm with `--base`, 12 % at 100 ohm, 25 % at the
ends); a wire, 10 ohm, nothing, 1 Mohm; junctions of each row of the table; capacitors of
22 nF to 22 uF under the sine (within 5 % from 470 nF to 4.7 uF, 15 % at 63.6 nF, 35 % at
22 nF, 20 % at 22 uF), 100 uF and 1000 uF, which it bounds, 4.7 nF, which is open to it,
and 1 uF with 2.2 kohm across it; and, for `--reverse`, a zener, two junctions back to
back, and a capacitor that leaks one way. Real resistors and real capacitors under the
sine came with the bench below, and a Schottky, a zener and LEDs of four more colours
with the one of 2026-12-14. No capture of a germanium diode or of an infrared LED is
kept, nor of a zener of over 3.6 V. The unit's
levels are not of equal width ([`curve.md`](curve.md)); what that does to a capacitor read
from a sine is not known.

## At the bench, 2026-12-11

One unit, the sine of 100 Hz and 3.0 V through a resistor marked 2 kohm whose value was
not measured, and for `--base` a capture with no part: CH2 behind the resistor with only
its own probe after it. The records are in
[`sessions/2026-12-11_component`](../sessions/2026-12-11_component/README.md).

| Part | It says | Up and down |
|---|---|---|
| none, twice | nothing flows (more than 88.9 kohm against the reference) | 7.6, 8.1 mV |
| a resistor marked 1 Mohm | nothing flows | 7.6 mV |
| a 1N4148 | a silicon junction, 0.629 V at 1 mA, small | 4.7 mV |
| the same turned round | nothing flows; with `--reverse`, the two are a diode that conducts as placed | 6.6 mV |
| a resistor marked 330 ohm | 326 ohm; E24: 330 the nearest of 300, 330, 360 | 4.2 mV |
| a resistor marked 5K1 | 4.82 kohm; E24: 4.7 the nearest of 4.7 and 5.1 kohm | 6.7 mV |
| a resistor marked 10 kohm | 9.32 kohm; E24: 9.1 the nearest of 8.2, 9.1 and 10 kohm | 5.9 mV |
| a ceramic capacitor marked 104 | 101 nF (99.5 to 105 over the pairs); best read near 800 Hz | 261 mV |
| an electrolytic marked 2.2 uF 50 V | 2.09 uF (2.03 to 2.15) in a first capture, 2.24 uF (2.23 to 2.24) in a second | 389, 611 mV |
| a red LED | an LED of the red to green row, 1.796 V at 500 uA (the sweep stops at 0.6 mA) | 4.5 mV |

What that does and does not show:

- Every kind was the right one. The three resistors are 1 %, 6 % and 7 % under their
  markings; the series resistor's own value is in each of those, and neither it nor they
  were measured with anything else, so the E24 line names the marking's neighbour for two
  of them.
- In the electrolytic's first capture the generator's end of the resistor swings from 0 to
  1.68 V, a clean sine; the owner changed nothing for it and stock's generator read 3.0 V
  before and after. Why is not known. In the second, with 2.96 V peak to peak there, the
  value is 7 % higher.
- Nothing else measured the two capacitors that day. A ceramic disc marked 104 read 63.6 nF
  on a Brymen BM869s on 2026-12-01; whether this is that capacitor was not checked.
- A part with a knee was read with 2 kohm at up to 1.2 mA, where the kept captures had
  1 kohm and 2.2 mA.
- The first three captures of the day had a CH1 that did not move, and `component` refused
  them: the clips and hooks were on the parts' own leads, and it was a contact.

## Diodes and LEDs at the bench, 2026-12-14

The same circuit and the same sine, with a resistor marked 330 ohm (not measured) and the
captures in [`sessions/2026-12-14_diodes`](../sessions/2026-12-14_diodes). What `curve`
reads of each, in volts, with those of the red LED of 2026-12-11 behind its 2 kohm:

| The part | 100 uA | 200 uA | 500 uA | 1 mA | For each tenfold | `component` says |
|---|---|---|---|---|---|---|
| a 1N5819 | 0.129 | 0.150 | 0.183 | 0.215 | 137 mV | a Schottky or a germanium diode; turned round, nothing |
| the zener, as a diode | 0.630 | 0.646 | 0.659 | 0.692 | 91 mV | a silicon junction |
| the zener turned round | 2.072 | 2.221 | 2.526 | | 650 mV | with the other way, a zener diode |
| a red LED (2026-12-11) | 1.734 | 1.763 | 1.796 | | 88 mV | an LED: red, orange, yellow or an older green |
| a yellow LED | 1.793 | 1.837 | 1.865 | 1.873 | 104 mV | the same |
| a green LED | 2.166 | 2.208 | 2.416 | 2.481 | 314 mV | an LED: blue, white or a newer green |
| a white LED | 2.628 | 2.817 | | | | the same, by its 2.817 V at 200 uA |
| a blue LED | | | | | | nothing flows: 7.6 mV across the resistor with 2.73 V on the part |

- Every part that conducted is in the row of the table above that its kind belongs to.
  The yellow LED and the red one are 0.06 V apart at 100 uA: the row they share is not
  split by colour.
- The green LED, the white one and the zener turned round gain 0.3 to 0.65 V for each
  tenfold of current, where the 0.1 V of the rule is what the others gain. The rule only
  chooses the row, and each of the three is in its row by a margin.
- The white LED was first said to be an open circuit: its current begins in the last
  levels of the sweep and left 47 mV across the resistor over the top quarter, under the
  60 mV that count as a current. `curve` read it at 100 and at 200 uA all the while. That
  is what the exception in step 3 is for; with it the nine captures read as the table has
  them.
- The blue LED, its long lead on the resistor's side as the others, does not conduct at
  what the generator reaches: `curve` reads no current of it. It is told from an open
  circuit by nothing here. A larger resistor makes the same current a larger voltage;
  that was not tried.
- The zener was named by the owner as 1N4279A, from a kit that has 1N4727A (3 V) to
  1N4756A (47 V); which of them it was is not established. Its knee at 500 uA is at
  2.526 V.

## A part of three legs

`fnlink.py transistor PREFIX --ohms R [--base FOLDER]` takes six captures of one part,
each pair of its legs both ways round, in folders `PREFIX_12`, `_21`, `_13`, `_31`, `_23`
and `_32`: the first digit is the leg on the resistor's side, the second the leg on the
generator's ground; the third leg is left in the air. Each is read as `component` reads
it, and the six together:

- **A bipolar transistor** is two junctions with one leg in common and nothing between
  the other two either way. The common leg is the base. It is the positive leg of both
  junctions in an NPN and the negative one in a PNP.
- **A Darlington** has two junctions in series on one side (the third row of the table
  above) and one on the other: the first is the emitter's.
- **The collector of a plain transistor**: its junction is the larger of the two and reads
  a little lower at one current. The leg is named only when the two are 15 mV or more
  apart, read at the same current; two captures of one junction have differed by up to
  11 mV ([`curve.md`](curve.md)). Under that it says that it is not told.
- One junction alone and a leg that conducts to neither is said to be that, with the leg
  that may make no contact. Anything else (a resistor between two legs, two junctions
  with no leg in common, nothing anywhere) is not told as a transistor.

It does not give a gain, and with 3 V it does not reach a junction's reverse breakdown.

### Four transistors, 2026-12-11

One of each, through the resistor marked 2 kohm, against a capture with no part
([`sessions/2026-12-11_transistors`](../sessions/2026-12-11_transistors/README.md)):

| Part | It says | The two junctions |
|---|---|---|
| BC547B | an NPN, base on leg 2; the collector not told | 0.702 V to leg 1 and 0.713 V to leg 3, at 1 mA: 11 mV apart |
| BC557B | a PNP, base on leg 2; the collector not told | 0.715 V from leg 1 and 0.717 V from leg 3, at 1 mA: 2 mV apart |
| BC517 | an NPN Darlington, base on leg 2, collector on leg 1, emitter on leg 3 | 0.715 V at 1 mA to leg 1, 1.273 V at 500 uA to leg 3 |
| BC516 | a PNP Darlington, base on leg 2, collector on leg 1, emitter on leg 3 | 0.703 V at 1 mA from leg 1, 1.257 V at 500 uA from leg 3 |

- The kind, NPN or PNP and Darlington or not, and the base are each part's own. In all
  four the other four ways read nothing.
- Collector on leg 1 and emitter on leg 3 is the order these four cases have seen from
  their flat face, if leg 1 was the left one seen from there. That was the placing asked
  for; it was not checked otherwise.
- The two plain transistors show why the collector is named only from 15 mV: their
  junctions are 11 and 2 mV apart. In the BC547B the lower one is on the leg the
  Darlingtons have their collector on; in the BC557B the two are the same to within what
  a capture repeats.
- A first try of the BC547B read one junction only, and nothing in the four ways with leg
  3 in them. Put in again, it read as above. The tool now names the leg that may make no
  contact.
- BC337, BC327, BD139 and BD140, which the owner also has, were not captured.

## The curve on the instrument's own screen

`fnlink.py display xy` puts the oscilloscope's screen in X-Y, CH2 against CH1, with the
instrument's own keys (MENU, the blue key twice, MENU twice), and `display yt` back; alone
it shows which it is. It needs an image built with `--key-menu`. On the unit, 2026-12-10,
with those keys ordered one at a time by `press`: stock's byte `ms[0x34]` read 1 with the
screen drawing one curve from the lower left, a rise and then flat at about 0.6 V for a
1N4148 behind 2 kohm, and 0 back in Y-T. On 2026-12-11 the command itself did both on the
unit, five keys each, with a red LED in place. With the screen in X-Y `scope` gets no
record: stock hands none over there, so a capture for `component` or `curve` is taken in
Y-T.
