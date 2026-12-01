# The curve of an LED from both channels, 2026-12-01

Records saved by `fnlink.py scope --count 12` on the owner's unit, kept as hexadecimal text
under the names `scope` gave them, for `fnlink.py curve`. The generator played its own sine
(the first entry of its list) at 100 Hz and 3.0 V; the oscilloscope was at 2 ms and 1 V per
division, both channels in DC and X1. Written up in [`docs/curve.md`](../../docs/curve.md).

The circuit: the generator's output to one end of a 1 kΩ resistor (0.9959 kΩ by a Brymen
BM869s on 2026-11-30); from its other end an LED to the generator's ground, its long lead on
the resistor. CH1 on the generator's end of the resistor. The LED's colour was not noted, and
no other instrument measured it.

| Folder or file | CH2 |
|---|---|
| `same_signal/` | on the same point as CH1, with the circuit in place |
| `led/` | across the LED |
| `status.txt` | the `generator` and `scope` lines of `fnlink.py status` before the two, pasted from the terminal |

`test/test_curve.py` holds the figures of the write-up against these files.
