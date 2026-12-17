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
   knee that begins in the last levels of the sweep (a white LED behind 330 ohm). Under 0.12 V across the part there: a short. A straight line through the points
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

   Where the sweep does not reach 1 mA the voltage is read at 500, 200 or 100 uA, and
   behind a large resistor at 50, 20 or 10 uA too, where that current is 0.1 V across the
   resistor (50 uA from 2 kohm, 20 uA from 5 kohm). The rows' bounds come down with the
   current: 0.1 V for each tenfold under 1 mA, and the last one, 2.30 V, 0.28 V for each,
   which is what the green LED kept gains. The line printed has the voltage as read and
   says so.

Three things are added to an answer:

- **A resistor's value** has the megohm of CH2's own input taken off it, and the values of
  the E24 series between the two ends of its range are listed, the nearest first.
- **A silicon junction's size**, with `--base` and 1 mA reached: 0.593 V or more at 1 mA
  reads as the small diodes and transistors kept do, 0.532 to 0.593 V as a rectifier of a
  few amperes, less as a large one. The limits are half way between the kept parts, and
  one part stood behind each of the two lower bands when they were set. The middle band is
  not a rating: a UF4007, a fast rectifier of 1 A, read 0.564 V there on 2026-12-14, and
  the line says so.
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
sine came with the bench below, and three Schottkys, two zeners, a fast rectifier and
LEDs of four more colours with the one of 2026-12-14. No capture of a germanium diode or of an infrared LED is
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

The same circuit and the same sine, in three rounds the same morning: with a resistor that
a Brymen BM869s read as 330.62 ohm, and with one it read as 9900 ohm for three LEDs. The
captures are in [`sessions/2026-12-14_diodes`](../sessions/2026-12-14_diodes). What
`curve` reads of each, in volts:

| The part | 50 uA | 100 uA | 200 uA | 500 uA | 1 mA | `component` says |
|---|---|---|---|---|---|---|
| a 1N5819 | 0.110 | 0.129 | 0.150 | 0.183 | 0.215 | a Schottky or a germanium diode; turned round, nothing |
| a 1N5817 | 0.118 | 0.144 | 0.168 | 0.203 | 0.232 | a Schottky or a germanium diode |
| a BAT85 | 0.180 | 0.204 | 0.232 | 0.259 | 0.281 | the same |
| a UF4007 | 0.406 | 0.432 | 0.469 | 0.527 | 0.564 | a silicon junction, in the middle band of sizes |
| a 1N4729A (3.6 V), as a diode | 0.596 | 0.630 | 0.646 | 0.659 | 0.692 | a silicon junction |
| a 1N4727A (3 V), as a diode | 0.455 | 0.613 | 0.656 | 0.695 | 0.721 | a silicon junction |
| the 1N4729A turned round | 1.970 | 2.072 | 2.221 | 2.527 | | with the other way, a zener diode |
| the 1N4727A turned round | 1.105 | 1.477 | 1.905 | 2.146 | 2.463 | with the other way, a zener diode |
| a red LED | 1.620 | 1.703 | 1.753 | 1.823 | 1.858 | an LED: red, orange, yellow or an older green |
| a yellow LED | 1.757 | 1.793 | 1.837 | 1.865 | 1.873 | the same |
| a green LED | 2.126 | 2.166 | 2.208 | 2.417 | 2.481 | an LED: blue, white or a newer green |
| a white LED | 2.572 | 2.628 | 2.817 | | | the same, by its 2.817 V at 200 uA |
| the green LED behind 9.9 kohm | 2.152 | | | | | the same, by its voltage at 50 uA |
| a white LED behind 9.9 kohm | 2.504 | | | | | the same |
| a blue LED behind 9.9 kohm | 2.430 | | | | | the same |
| a blue LED behind 330.62 ohm | 2.443 | 2.466 | 2.489 | 2.562 | | the same, by its 2.562 V at 500 uA |

- Every part is in the row of its kind. The red LED and the yellow one are 0.015 V apart
  at 1 mA: the row they share is not split by colour.
- The white LED was first said to be an open circuit: its current begins in the last
  levels of the sweep and left 47 mV across the resistor over the top quarter, under the
  60 mV that count as a current, while `curve` read it at 100 and at 200 uA. That is what
  the exception in step 3 is for.
- The green LED gains 0.36 V from 50 uA to 1 mA, and the two zeners turned round more
  than that, where the junctions and the red and yellow LEDs gain 0.10 to 0.27 V. With one
  0.1 V for every row the green LED read at 50 or 200 uA fell in the row under its own;
  hence the last bound's own rate. Behind 9.9 kohm the three LEDs reach 50 to 85 uA, under
  what was read before; hence the smaller currents behind a large resistor.
- A zener turned round and read alone is an LED to this tool: the 1N4727A's 2.463 V at
  1 mA is within 0.02 V of the green LED's. Read both ways it is a zener. Its knee is
  soft: 1.1 V at 50 uA and 2.46 V at 1 mA, for a part of 3 V.
- The first capture named for a blue LED, behind 330 ohm, has no current in it (7.6 mV
  across the resistor with 2.73 V on the part), and a blue LED behind 9.9 kohm later
  that morning conducts 50 uA at 2.430 V. So the first was not of a blue LED that conducts as
  placed; whether it was the wrong way round or not in contact is not established. Taken
  again behind 330 ohm in the third round, a blue LED conducts up to 828 uA, with 2.562 V
  on it at 500 uA.
- The three Schottkys are 0.215, 0.232 and 0.281 V at 1 mA, the 1N5819 the lowest and
  the BAT85 the highest, all in the first row, whose upper bound is 0.42 V. At 5 mA the
  1N5817 is at 0.324 V and the BAT85 at 0.370 V.
- The UF4007, a fast rectifier of 1 A, reads 0.564 V at 1 mA, under the 0.616 to 0.635 V
  of the small diodes kept (a 1N4007 among them) and within 5 mV of the 1N5408 of 3 A.
  The size line named only a rectifier of a few amperes for that band; it names this
  one too now.

Not kept, from the second round: a BAT85 as placed, whose points are scattered over the
plot and read as a part with memory (101 mV rms between the sweep going up and coming
down; the same BAT85 turned round passed nothing); a 1N5817 through which nothing flowed
as placed; and a UF4007 that the owner said was badly connected. The three were put
back and taken again in the third round, and those are the captures in the table: 4.2
to 4.4 mV rms between the sweep going up and coming down in each. None of the three was
taken turned round in that round.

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

It does not give a gain ([`gain`](#a-transistors-gain) does, from two other captures), and
with 3 V it does not reach a junction's reverse breakdown.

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

## A transistor's gain

`transistor` does not give a gain. `fnlink.py gain ON_BASE ON_COLLECTOR --rb R --rc R
[--pnp] [--base FOLDER]` does, from two captures of one circuit:

- **An NPN**: the generator through one resistor to the base and through another to the
  collector, the emitter on the generator's ground. CH1 on the generator's end of the two
  resistors. CH2 on the base for the first capture and on the collector for the second,
  nothing else changed.
- **A PNP** (`--pnp`): the emitter on the generator, and each resistor from a leg to
  ground. CH1 on the emitter, CH2 on the base and then on the collector.

At each level of CH1 the first capture gives the base current, from the drop across its
resistor, and the second the collector's. The megohm of CH2 is counted: on the collector
it carries a part of that resistor's current, and on an NPN's base it drops a little
across the base's resistor with no transistor there at all, which is not taken for a base
current. The gain is given at the round collector currents the sweep reaches, 100 uA to
10 mA, with the base current and the collector's voltage at each.

**What the two resistors allow.** Both legs hang from the one generator. So the collector
is over the base's voltage exactly while the collector's current times its resistor is
under the base's current times its own: while the gain is under the resistor to the base
over the one to the collector. With 100 kohm and 330 ohm a gain is read up to 302. Over
that the transistor is saturated from the first current read, and the tool says so, gives
what the gain is more than (the collector's current over the base's at the sweep's top)
and asks for another resistor. A gain that passes the ratio part of the way is read up to
there.

**What it does not read.** A base current under 0.25 V across its resistor, or a collector
current under 0.1 V across its own. The collector's voltage is not held: it is the
generator's less the resistor's drop, a different one at each current, and it is printed.
A Darlington's gain is over any ratio these resistors make with currents the generator
gives. Without `--base` the two channels' difference is in the result: 16 % at 1 mA and
7 % at 2 mA on a built transistor of gain 100.

**What else it says.** A saturated transistor's bound is given at each round current too,
with how far the collector is under the base there. An NPN's two folders exchanged are
refused: with the transistor off, CH2 reads all of the generator behind the collector's
resistor and, behind 100 kohm, the 0.91 of it that its own megohm leaves; exchanged, they
would read as a gain near the resistors' ratio. A PNP's are not told. And a line
`emitter` when the voltage from base to emitter grows with the current as through a
resistance in the emitter's own path, of 10 ohm or more and 0.06 V or more at the sweep's
top: the gain does not go by it, both currents being read across their own resistors, but
the voltages printed do. That line is an NPN's only. A PNP's voltage from emitter to base
is the generator's reading less CH2's, a difference of the two channels, and it moves with
the level by what they differ (the bench of 2026-12-16 below).

**Built records.** Transistors of gain 5, 100, 250 (a PNP), 290 and 450, one whose gain
grows with the current, a Darlington, no transistor, a collector that takes nothing, each
kind read as the other, and 0, 5 and 47 ohm in the emitter's path (`test/test_gain.py`):
the gain within 4 to 6 % where one is given.

### One BC547B, 2026-12-14

The first real transistor, on one unit: the sine of 100 Hz and 3.0 V, a resistor read as
99.77 kohm by a Brymen BM869s to the base and one read as 330.62 ohm to the collector, a
ratio of 302, against a capture with no transistor
([`sessions/2026-12-14_gain`](../sessions/2026-12-14_gain/README.md)).

| The transistor | It says |
|---|---|
| as placed | saturated wherever its two currents are read; its gain is over 312 (5.6 mA through the collector for 17.9 uA into the base at the sweep's top); over 314 at 2 mA and over 313 at 5 mA, the collector 0.03 and 0.06 V under the base |
| turned half a turn, its outer legs exchanged | 24 uA into the base, 0.605 V on it, and no collector current that is read: a gain under 13 |

- From 1.4 to 5.4 mA through the collector, its current over the base's is between 308
  and 321 at each of 38 levels, 313.5 on average, while the collector goes from 0.02 to
  0.07 V under the base. That ratio is what the gain is at least. The gain itself is not
  read: it is over the 302 these resistors allow.
- The outer leg that was on the collector's resistor as first placed is the collector:
  the other way round the gain is under 13. `transistor` did not tell this BC547B's
  collector on 2026-12-11, its two junctions being 11 mV apart.
- As placed, the voltage from base to emitter is 0.886 V at the sweep's top, and it grows
  with the current as with 43 ohm in the emitter's own path. A BAT85 captured that
  morning on the same breadboard rose 0.089 V from 1 to 5 mA, less than 43 ohm alone
  would add, so the resistance was not in that circuit. Where it was in this one, a
  contact or a lead, is not established.
- The generator's end of the resistors reached 2.72 V with 5.7 mA taken from it, and
  3.01 V with the transistor turned.
- Two things were added after these captures: the bound at each round current, and the
  refusal of exchanged folders, which these two read as a gain.

Resistors of a larger ratio and a PNP came two days later, below.

### A BC547B and a BC557B behind 1 Mohm and 2 kohm, 2026-12-16

The same unit and the same sine, with resistors a Brymen BM869s read as 1.0001 Mohm and
1993 ohm, a ratio of 502, against a capture with no transistor
([`sessions/2026-12-16_gain`](../sessions/2026-12-16_gain/README.md)). The BC547B is the
one of 2026-12-14, wired the same way; the BC557B has its emitter on the generator and
each resistor from a leg to ground, and is read with `--pnp`.

| The transistor | It says |
|---|---|
| the BC547B | 307 at 500 uA through the collector (1.63 uA into the base, 1.25 V on the collector); read from 272 to 749 uA, the top of the sweep, not saturated |
| the BC557B as first placed | 2.22 uA into the base and no collector current that is read: a gain under 23 |
| the BC557B turned half a turn | 2.46 uA into the base and no collector current that is read: a gain under 20 |
| the BC557B put back as first placed and pressed in | 330 at 100 uA, 318 at 200 uA and 320 at 500 uA; read from 95 to 708 uA, not saturated |

- **The BC547B's gain is read.** The collector's current over the base's is between 300
  and 327 at each of 36 levels from 273 to 766 uA, 314.5 on average. Two days before,
  saturated behind a ratio of 302, the same transistor gave 313.5 on average from 1.4 to
  5.4 mA as what its gain was at least.
- **The BC557B's is read too**: between 305 and 350 at each of 49 levels from 86 to
  711 uA, 322.6 on average.
- **Why it read nothing at first.** As first placed, CH2 on the collector's row read
  25.6 mV with the generator under 0.4 V and 24.3 mV with it over 1.5 V: no current at
  all. Taken out, put back the same way round and pressed in, it conducts. What had no
  contact was not looked for. Turned, the collector's row rose from 32.6 to 51.5 mV,
  about 9.5 uA for some 2 uA into the base, and the voltage from the generator to the
  base was 0.40 to 0.54 V where it is 0.55 to 0.73 V the right way round (with the
  generator over 1 V).
- **A line the tool should not have printed.** For the BC557B it said that the voltage
  from base to emitter grows with the current as with 143 ohm in the emitter's path.
  With 0.7 mA that would be 0.10 V at the sweep's top. But the voltage is the same in
  the capture with 0.7 mA through the emitter and in the first one, with 2 uA: over the
  70 levels they share the two differ by 5 mV on average and 36 mV at most, and not
  at all at the top. It follows the level, not the current. A PNP's is a difference
  of the two channels' readings, and the line is now
  given for an NPN only, whose base CH2 reads from ground. The 43 ohm of 2026-12-14
  were on an NPN: that transistor's base was at 0.886 V with 5.7 mA through the emitter
  and at 0.605 V turned round, with under 0.2 mA.
- With CH2's megohm on a base behind 1 Mohm, half of that resistor's current goes
  through the megohm in the capture of the base. The base current is taken from that
  resistor's drop all the same, as what goes into the base with CH2 on the collector.

Not done: a Darlington with resistors that read it; power transistors; a second
transistor of either kind; currents over 1 mA with the gain read and not bounded.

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
