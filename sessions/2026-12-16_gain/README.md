# 2026-12-16: a BC547B and a BC557B for `gain`, behind 1 Mohm and 2 kohm

Records saved by `fnlink.py scope --count 12` on the owner's unit, kept as hexadecimal
text under the names `scope` gave them. The generator played its sine at 100 Hz and 3.0 V;
the oscilloscope was at 2 ms and 1 V per division, both channels in DC and X1. Written up
in [`docs/component.md`](../../docs/component.md#a-bc547b-and-a-bc557b-behind-1-mohm-and-2-kohm-2026-12-16).

The two resistors on the breadboard of 2026-12-14, read by a Brymen BM869s as 1.0001 Mohm
(to the base) and 1993 ohm (to the collector). Every clip and hook on a jumper wire of
its own.

The BC547B of 2026-12-14, an NPN: the generator's output to one end of both resistors,
the emitter on the generator's ground, CH1 on the generator's end of the resistors.
11:51 to 11:54.

| Folder | CH2 on | The transistor |
|---|---|---|
| `same_signal/` | the 1993 ohm resistor's far end | none: the `--base` of all the others |
| `bc547b_b/` | the base | the BC547B |
| `bc547b_c/` | the collector | the same, nothing else changed |

A BC557B, a PNP: the generator's output to the emitter, the two resistors from the other
two legs to the generator's ground, CH1 on the emitter. 11:58 to 12:51.

| Folder | CH2 on | The transistor |
|---|---|---|
| `bc557b_first_b/` | the base | the BC557B as first placed |
| `bc557b_first_c/` | the collector's row | the same: no current through the collector |
| `bc557b_turned_b/` | the base | turned half a turn, its outer legs exchanged |
| `bc557b_turned_c/` | the leg wired as the collector | the same |
| `bc557b_c/` | the collector | put back as first placed and pressed in; this one was captured before its base |
| `bc557b_b/` | the base | the same, nothing else changed |

Not kept: a first capture of the BC557B's base in which CH1 does not sweep.

`test/test_gain.py` holds the figures of the write-up against these files.
