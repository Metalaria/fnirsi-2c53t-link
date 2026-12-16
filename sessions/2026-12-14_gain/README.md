# 2026-12-14: one BC547B for `gain`, as placed and turned round

Records saved by `fnlink.py scope --count 12` on the owner's unit, kept as hexadecimal
text under the names `scope` gave them. The generator played its sine at 100 Hz and 3.0 V;
the oscilloscope was at 2 ms and 1 V per division, both channels in DC and X1. Written up
in [`docs/component.md`](../../docs/component.md#a-transistors-gain).

On a breadboard: the generator's output to one end of two resistors, one read as
99.77 kohm by a Brymen BM869s and one read as 330.62 ohm; the first resistor's other end
to the transistor's middle leg, the second's to an outer leg, the other outer leg to the
generator's ground. CH1 on the generator's end of the resistors. Every clip and hook on a
jumper wire of its own. 12:05 to 12:09.

| Folder | CH2 on | The transistor |
|---|---|---|
| `same_signal/` | the 330.62 ohm resistor's far end | none: the `--base` of the others |
| `bc547b_b/` | the middle leg | a BC547B, its flat face as the owner was asked to put it |
| `bc547b_c/` | the outer leg on the 330.62 ohm resistor | the same, nothing else changed |
| `bc547b_turned_b/` | the middle leg | the same transistor taken out and put back turned half a turn: its outer legs exchanged |
| `bc547b_turned_c/` | the outer leg on the 330.62 ohm resistor | the same, nothing else changed |

`test/test_gain.py` holds the figures of the write-up against these files.
