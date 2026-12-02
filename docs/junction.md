# A junction from a DC sweep and a multimeter

`fnlink.py junction` gives a part's current against its voltage, and the junction that
fits it, from a log of `fnlink.py sweep dc`. It is the same circuit as
[`curve`](curve.md), the generator, a resistor and the part, read with a multimeter
instead of the oscilloscope: a count of the oscilloscope at 1 V a division is 40 mV, and a
Brymen BM869s on the part reads it to 0.1 mV.

    python fnlink.py sweep dc --second-meter --points 100 --dwell 3.5 --out part.txt
    python fnlink.py junction part.txt --ohms 995.9 --csv part.csv

## How it works

The generator's clips go to a resistor and the part in series; the second meter, in DC
volts, across the part. The 2C53T's own multimeter has to be in DC voltage for `sweep dc`
to run, and what it reads is not used: its leads can be left in the air. `sweep dc` steps
the generator through flat tables, and at each:

- the part's voltage is what the second meter shows, the mean of its last three readings
  of the step;
- the generator's open output is 0.8010 mV for a count of the table (61 levels by the same
  meter, [2026-12-02](hardware_results_2026-11-25.md)) plus what the sweep's own first step
  shows at the lowest table, where no junction conducts and the meter reads the open
  output itself. That took -0.22 to -0.82 mV in the runs below, within an hour of
  switching the instrument on;
- the current is the difference of the two over the resistor plus the generator's own
  52 Ω, less what the meter's 10 MΩ takes.

Through the points from 20 µA up it then fits V = a ln I + b + r I, which is a junction of
ideality n = a / (kT/q) with a resistance r in series, by least squares, and prints a as
millivolts for a tenfold of current, n taking 25 °C, the saturation current, r, and what
the fit leaves. A fit that leaves more than 3 mV rms is refused: the meter was not across
a junction. For a sweep taken with `--back` it does this for the way up, then for the way
down, and says how far apart the part's voltage is at the same table both ways.

## Five parts, 2026-12-02

[`sessions/2026-12-02_junctions/`](../sessions/2026-12-02_junctions/README.md): 100 levels
from 0.016 to 2.99 V, 3.5 s each, through 995.9 Ω.

| Part | at 100 µA | at 1 mA | at 2 mA | for a tenfold | n at 25 °C | in series | left by the fit |
|---|---|---|---|---|---|---|---|
| BD139, base joined to collector | 0.5563 V | 0.6156 V | 0.6332 V | 59.4 mV | 1.00 | -0.2 Ω | 0.06 mV rms |
| BC547B, base joined to collector | 0.5822 V | 0.6440 V | 0.6623 V | 61.7 mV | 1.04 | -0.1 Ω | 0.13 mV rms |
| 1N4148 | 0.5006 V | 0.6122 V | 0.6478 V | 108.4 mV | 1.83 | 3.1 Ω | 0.22 mV rms |
| a red LED | 1.7337 V | 1.8290 V | (the sweep ends at 1.11 mA) | 90.1 mV | 1.52 | 6.4 Ω | 0.43 mV rms |

A transistor wired as a diode is the textbook junction: 59.2 mV for a tenfold of current at
25 °C, and the BD139 gives 59.4 with nothing in series and 0.06 mV left over 82 points
from 30 µA to 2.25 mA. The small-signal diode and the LED are not that junction, each in
its own way, and the fit says by how much.

Against the points taken on 2026-12-01 with the generator on its own "Direct current"
entry and the Brymen on both ends of the resistor ([`curve.md`](curve.md)): the 1N4148
read 0.6399 V at 1.7746 mA then and reads 0.6411 V at that current here, the LED 1.8097 V
at 658.2 µA then and 1.8099 V here.

**The generator's 52 Ω.** One more sweep was taken with the 1N4148 in place and the meter
across the resistor instead, which gives the current directly. With the diode's voltage
from the other sweep, table by table, what the generator loses for each milliampere comes
out at 51.7 to 53.0 Ω from 0.34 mA up, median 52.4.

## What it does not do, and what moved

- **The part's temperature.** Below 0.3 mA that second sweep has 0.7 to 3.8 µA more than
  the first one's voltages allow, most near its start and less than 1 µA by 0.22 mA, a
  minute later. The jumper next to the diode had just been moved by hand; a junction loses
  about 2 mV for each degree, and 2 to 4 mV is what that current comes to. Every part here had just been
  put in by hand when its sweep began. The BC547B's 61.7 mV against the BD139's 59.4 may
  be that and not the part: nothing here tells them apart. A sweep that also comes back
  down (`--back`) would.
  That was then done for the BC547B, left alone for three minutes first
  (`bc547b_up_and_back.txt`): 60.5 mV for a tenfold going up and 60.7 coming down, n = 1.02
  and 1.03, 0.06 and 0.07 mV rms left. So about 1 mV of the 61.7 was the hand, and the rest
  of its distance from the BD139's 59.4 is not: the BD139 has not been swept this way. At
  the same table the transistor shows 0.47 mV less coming down than going up (the middle of
  81 tables; -0.97 to +0.10 mV), nothing at the top where the sweep turns and most at the
  low end: it is warmer on the way down, after minutes at up to 1.5 mW.
- **Held between two fingers** (`bc547b_held.txt`, the same transistor at 2.2 mA, 120 s of
  the Brymen): 0.6648 to 0.6650 V untouched; 0.6614 to 0.6619 V once the hand was on it,
  3.3 mV less; 0.6616 V on being let go, and back to 0.6632 to 0.6635 V forty seconds
  later, half of the way. While it was being held the meter read 2.5 to 2.6 V instead: a
  leg had left its hole, and the log cannot say more about those twenty seconds.
- **The meter on small steps.** On steps of a few millivolts the Brymen does not jump to
  its reading: it moves towards it about half a millivolt a second, and at 3.5 s a step it
  is sometimes still moving at the end (0.6042 to 0.6052 V through the kept part of one
  step of the 1N4148). That is why the last three readings are taken and not all the kept
  ones, and it leaves the voltage up to about 1 mV behind on some steps.
- **Low currents.** Under 20 µA the current is the difference of two voltages 20 mV apart
  or less, each known to a few tenths of a millivolt; the fit starts at 20 µA.
- **n is at 25 °C.** The room's temperature was not measured; 5 °C less makes every n
  1.7 % larger.
- It does not set the generator; it takes the resistor's value as given, and the
  generator's reach, 0.016 to 2.99 V at 3.0 V of amplitude, is all the voltage there is.

## The oscilloscope's curve beside it

The same 1N4148 and the same BC547B were also captured with both channels for `curve` that
day, with these parts and three more
([`sessions/2026-12-02_junctions/`](../sessions/2026-12-02_junctions/README.md)):

| | at 100 µA | at 500 µA | at 1 mA | at 2 mA |
|---|---|---|---|---|
| 1N4148, `junction` | 0.5006 V | 0.5777 V | 0.6122 V | 0.6478 V |
| 1N4148, `curve`, two captures 46 min apart | 0.469 and 0.462 V | 0.575 and 0.571 V | 0.623 and 0.627 V | 0.637 and 0.637 V |
| BC547B, `junction` | 0.5822 V | 0.6254 V | 0.6440 V | 0.6623 V |
| BC547B, `curve` | 0.609 V | 0.631 V | 0.635 V | 0.650 V |

From 500 µA up `curve` is within 15 mV of the multimeter; at 100 µA it is 27 to 39 mV
away, the diode low and the transistor high. Its tenfold of current comes out at 129 and
134 mV for the diode and 32 mV for the transistor: a count of 40 mV on each channel orders
parts and does not measure a slope.
