# What a Brymen BM869s sends through its BU-86X cable

The second multimeter of this repository's comparisons, read through its USB cable with
[`second_meter/bu86x.py`](../second_meter/README.md) on 2026-11-30. The log is
[`sessions/2026-11-30_brymen/bm869s_functions.txt`](../sessions/2026-11-30_brymen/README.md):
75 steps, six packets each, 450 packets in the complete run and 42 in two runs that were
interrupted before it. One meter, one cable, one computer (a Mac).

Each statement here is marked with where it comes from: **(log)** what the packets of that file
say; **(published)** libsigrok's `src/serial_hid_bu86x.c` and `src/dmm/bm86x.c` and Brymen's
protocol sheet for the BM860 series, as the tool's header lists them; **(app)** the decoder of
[electronica-app](https://github.com/Metalaria/electronica-app) at its version 2.3.0 (`f99d003`),
run over the log. Nobody typed a note at any step, so what the meter's own display showed is
known only through the packets.

## The exchange

- The cable is HID `0820:0001` and names itself "Superior DMM". (log: `bu86x.py info`)
- The request `00 86 66`, written as an output report with report id 0, was answered every time:
  no step of the three runs has a missing packet. The fallback to a feature report was not
  needed on macOS. (log)
- All 492 packets are 24 bytes with `0x86` in bytes 16 to 19, as published. Bytes 0, 21, 22 and
  23 are zero in all of them. (log)
- Every display cell of every packet is one of the characters in the tool's table: no unknown
  segment pattern in 492 packets. (log)
- The meter answers at its own pace, and the pace depends on the function. With the tool asking
  again as soon as a packet arrives, the packets came every 0.20 s in most functions; every
  0.95 to 1.01 s with a DC or AC+DC reading on the main display and an AC one on the secondary,
  in DC volts, millivolts, milliamperes and microamperes, and in temperature with the secondary
  display on; every 1.22 s in the two functions of the mV DC position that show Hz and %; every
  0.26 s in capacitance; and every 0.07 to 0.08 s after CREST. (log)

## The selector and SELECT

At each position the guide asked for the position and then for one press of SELECT more than
the functions expected there, to see the cycle come round. It came round after the number of
presses in electronica-app's table of the meter at every position but temperature, where that
table has one function and SELECT alternated `C` and `F`. The functions are named by the units
and marks of the published layout, as the app's decoder gave them.

| Position | First packets | After each press of SELECT |
|---|---|---|
| VFD V~ | Hz, AC V on the secondary | AC V with Hz; Hz with AC V again |
| V~ | Hz, AC V on the secondary | AC V with Hz; dBm with Hz; Hz with AC V again |
| V= | DC V, AC V on the secondary | AC+DC V with AC V; DC V alone; DC V with AC V again |
| mV= | % | DC mV alone; DC mV with AC mV; AC+DC mV with AC mV; Hz; % again |
| mV~ | dBm, Hz on the secondary | Hz with AC mV; AC mV with Hz; dBm with Hz again |
| temperature | `-----` and `C` | `F`; `C` again (RANGE: below) |
| ohms | `.0L`, MΩ | `0.L`, Ω, with the continuity bit; nS; `.0L` MΩ again |
| capacitance, diode | nF | `0L` in V with `diod` on the secondary; nF again |
| A mA | AC+DC mA, AC mA on the secondary | AC mA with Hz; DC mA with % on the secondary (-24.98 to -25.00); DC mA with AC mA; AC+DC mA with AC mA again |
| µA | AC+DC µA, AC µA on the secondary | AC µA with Hz; DC µA alone; DC µA with AC µA; AC+DC µA with AC µA again |

(log, app)

The function a position starts in is not always the same one. At seven of the ten positions the
first packets were not the first function of the app's table; A mA began in AC+DC with AC, which
is what a photograph of this meter in that position three days earlier shows; and when the
selector went back to DC volts and to ohms later in the run (steps B01 and C01), each began in
the function it had been in when the selector left it. (log)

## The bits

Byte and bit as in the published layout. "Published" in the last column means the log agrees
with a bit that layout names; the others are from the log alone.

| Byte, bit | Where it is set in the log | |
|---|---|---|
| 1, `0x01` | every packet of 48 of the 75 steps; cleared by RANGE (steps B02 to B06) and set again by RANGE held (B07) | AUTO, published |
| 1, `0x02` | every packet after REC (B14 to B17), and no other | not in the app's decoder |
| 1, `0x04` | every packet after CREST (B19 to B21), and no other | not in the app's decoder |
| 1, `0x08` | after HOLD (B12), cleared by the next HOLD | HOLD, published |
| 1, `0x10` | the DC and AC+DC functions of volts, millivolts, milliamperes and microamperes | DC, published |
| 1, `0x20`, `0x40`, `0x80` | all three after REC and after a second press of REC (B14, B15); `0x20` alone after the third (B16) and `0x40` alone after the fourth (B17); `0x20`, `0x40`, `0x20` after CREST and each further press (B19 to B21) | MAX, MIN, AVG, published |
| 2, `0x01` | the AC and AC+DC functions | AC, published |
| 2, `0x02`, `0x04`, `0x08` | the temperature position only: `0x02` at first; `0x08` after one press of RANGE; `0x02` with the secondary display showing `----` after two; all three, with the secondary display, after three; a fourth press goes back to the first (the second log, below) | the app tests `0x0a` for "temperature" |
| 2, `0x10` | every packet of sixteen steps: AC V with Hz (VFD and V~), DC V alone, DC mV alone, AC mV with Hz, ohms and continuity, AC mA and AC µA with Hz, DC mA with %, DC µA alone | not established |
| 2, `0x20` | only together with `0x10`, in the four DC steps of that list: all six packets of DC mV alone and of DC µA alone (both reading -000.02), the first packet of DC V alone, and four of the six of DC mA with %, where it changes from packet to packet with the reading at zero or one count from it | not established |
| 2, `0x40` | every packet of the three steps at the VFD position, and no other | not in the app's decoder, whose notes say the frame has no such mark |
| 2, `0x80` | with a minus sign on the main display | published |
| 3, `0x01` | after the triangle button (B08), cleared by the next press | Δ, published |
| 9, `0x80` | never | battery low, published |
| 10, `0x01` | the continuity steps | published |
| 20 | `0xFF` in resistance and continuity with the leads apart (five steps), zero in every other packet, the diode's `0L` included | not established |

## The buttons, with the selector on DC volts

(log)

- **RANGE**, five presses: the AUTO bit goes and the main display reads `0.000x`, `00.000`,
  `000.xx`, `0000.0` and `0.000x` again, four ranges and round. Held, AUTO comes back.
- **The triangle (Δ)**: its bit, and a reading near zero; again, the bit goes. Held for a second,
  twice (the guide's "500000"): no bit changed and the main display kept five digits. The other
  display had AC volts on it; with that display blank the same button gives six digits (the
  second log, below).
- **HOLD**: its bit, and the six packets of the step are the same, the secondary display too.
- **REC**: bit `0x02` of byte 1 with MAX, MIN and AVG all set; after a second press the same;
  then MAX alone, then MIN alone, the six packets of each of those two steps being the same;
  held, all of them go.
- **CREST**: bit `0x04` of byte 1 with MAX, then MIN, then MAX; the main display has four digits,
  the secondary is blank, and the packets come about thirteen a second. Held, it ends.
- **SELECT held** (the light), twice: nothing in the packets changes.

## With the leads

(log)

Leads touching: `000.08` and `000.07` Ω in resistance and in continuity, `0.0000` V in diode.
Leads apart: `.0L`, `0.L` and, in diode, `0L`. On the 5 V pin of an Arduino: `5.0466` V in all
six packets, with 0.026 to 0.217 V AC on the secondary display. The owner had read 5.0488 V
for the same pin on this meter's display on 2026-11-27.

## What electronica-app's decoder made of it

(app)

Its `decodificar` took all 450 packets of the complete run and gave, for each, the reading,
unit, prefix and AC/DC marks of the table above. Its inference of the selector's position
(`inferirPosicion`) named the position the guide had asked for in 39 of the 44 steps of block A.
The five others are the three at VFD V~, which it draws as V~, and the two in dBm at mV~, which
it draws as V~ as well; it marks all five as doubtful itself. Bit `0x40` of byte 2 tells the
first three apart in this log. For the dBm of the two positions the log has one difference, the
AUTO bit (set at V~, clear at mV~), and nothing that says it would hold with a range fixed by
hand.

It has no flag for the two bits of byte 1 that REC and CREST set, so a reading under CREST and
one under REC come out the same (`max` or `min`), and the live reading while REC is on comes
out with no mark at all.

## The readings as this repository decodes them

`bu86x.decode_packet` gives the two displays of a packet as text, value, unit, prefix and AC and
DC marks, with the marks of the table above, by the published layout; `fnlink.py meter
--second-meter` prints them. Held against the app's decoder over all 492 packets of the file,
the two give the same text, value, unit, prefix and AC mark for both displays and the same
AUTO, HOLD, Δ, MAX, MIN, AVG and continuity, with two exceptions. In the diode steps this one
gives the main display alone with a diode mark, where the app gives `diod` as a secondary
display and marks the main one DC: two ways of saying one thing. And in the first packet at
A mA the secondary display reads `0.L`: this one calls it an overload and the app does not, its
test for the secondary display being `0L` without the point. (log, app)

Of what the decoder uses, the log does not have the k prefix of the main display, the k and M
of the secondary one, or the low-battery mark: those are published and not seen.

## Later the same day, with a circuit

The packets of [`sessions/2026-11-30_two_meters/`](../sessions/2026-11-30_two_meters/README.md),
374 in all, were taken with the meter measuring something. All have the published layout, and
`bu86x.decode_packet` and the app's decoder give the same displays, units, prefixes and AC and
DC marks for one packet of each of the six kinds among them. What they add to the log above:

- **A resistor, a voltage and two currents.** 0.9959 kΩ (the k prefix of the main display, which
  the log above does not have); 5.0650 to 5.0660 V in DC volts alone and 5.0552 to 5.0554 V with
  AC on the other display; 5.042 to 5.051 mA DC with AC on the other display; 0.974 to 0.992 mA
  AC with `0.000` Hz on the other display.
- **Byte 20** is `0xEF` in all twenty packets of DC volts alone on 5 V. In the log above it is
  zero in the six packets of that function, taken with the leads apart, and `0xFF` only in
  resistance and continuity with the leads apart. What it is stays not established.
- **A main display with a point and no digit.** In resistance, between the free end of a resistor
  and a wire to an Arduino's ground, with nothing joining the two: all forty packets have the
  main display's cells at `00 01 00 00 00`, a point before the second digit and nothing else,
  with M and Ω and byte 20 at `0xFF`. Asked every 0.3 s, they came 0.79 s apart, where the
  resistor's came 0.39 s apart. With the leads apart in the air the log above has `.0L`. The first packet of step A35 above, just after SELECT, has such a display
  too. What the meter's screen showed was not noted. The tool prints `no digits` for it; the
  app's decoder gives the text `.` and no value, and does not call it an overload.
- **The frequency display read zero.** In AC mA the other display is a frequency and it read
  `0.000` Hz in all 222 packets, with about 1 mA at 50 Hz through the meter.
- **The pace.** Through `fnlink.py`, which asks again as soon as a packet has come: one every
  0.19 s in AC mA with Hz, and one every 0.94 s (mA) and 0.98 s (volts) in the two functions with
  DC and AC together, as in the log above.

## A second log for what was left open

[`sessions/2026-11-30_brymen/bm869s_doubts.txt`](../sessions/2026-11-30_brymen/README.md):
sixteen steps the same afternoon, six packets at each, 96 in all, every one with the
published layout.

- **Six digits.** In DC volts alone on 5 V, the triangle button held for more than a second
  (step D04): the main display has six digits, `5.06921`, where it had `5.0673`. The sixth
  is the cell of byte 8, whose bit 0 goes on being the V of the unit. No other byte changed:
  no bit marks the mode, and a reading in it is told from one out of it by the sixth cell
  not being blank. The packets came 0.19 s apart, as before, three in a row with the same
  reading. Held again (D05): five digits. In the first log the same button held changed
  nothing; the other display had AC volts on it there (steps B10 and B11), and here it was
  blank.
- **RANGE in temperature goes round four states.** As the log began (F01): bits `0x02`,
  `0x04` and `0x08` of byte 2, with the secondary display showing `----`. One press: `0x02`
  alone, the secondary display blank. Two: `0x08` alone, blank. Three: `0x02` with the
  secondary display. Four: as it began. The first log has the same four in the same order,
  beginning at the second.
- **Byte 20** in DC volts alone: zero with the leads touching (D01) and on 3.3259 V (D02);
  `0xEF` in all 24 packets on 5.054 to 5.0694 V (D03, D04, D05, D07), in five digits and in
  six. With AC on the other display on the same 5 V (D06): zero. In continuity: `0xFF` with
  the leads apart (E01 to E03), zero with them touching. Still not established.
- **Bit `0x20` of byte 2** in DC volts alone with the leads touching (D01): set in three of
  six packets, the readings being `0.0001` to `0.0003` V of either sign. It is in no packet
  of the other steps of DC volts alone, at 3.3 and 5 V. Still not established.
- **Continuity with the leads apart** reads `0.L` in all eighteen packets, on Ω with no
  prefix. The display with a point and no digit of the section above did not come again:
  the steps meant for it (E01 to E03) were taken in continuity, not in resistance.

## Two capacitors, 2026-12-01

The capacitance function with something to measure, each capacitor out of its circuit
(`bu86x.py read`): a ceramic disc marked 104 read `063.5` to `063.7` nF in eight packets
([`sessions/2026-12-01_response/capacitor_brymen.txt`](../sessions/2026-12-01_response/capacitor_brymen.txt)),
and an aluminium electrolytic marked 100 µF read `104.9` µF in six packets and `105.0` in two
([`sessions/2026-12-01_low_frequency/capacitor_brymen.txt`](../sessions/2026-12-01_low_frequency/capacitor_brymen.txt)).
The F of the unit is bit `0x20` of byte 14; the n is bit `0x40` of byte 14 and the µ bit
`0x08` of byte 15, as in the published layout. With the 100 µF the packets came 0.79 s
apart.

## Not in these logs

A thermocouple in the temperature position; the A input; any reading large enough to move a
range; a low battery; the six digits in any function but DC volts; the fourth press of REC;
what the display itself showed at each step.
