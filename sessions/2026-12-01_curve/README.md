# The curves of an LED and of two diodes from both channels, 2026-12-01

Records saved by `fnlink.py scope --count 12` on the owner's unit, kept as hexadecimal text
under the names `scope` gave them, for `fnlink.py curve`. The generator played its own sine
(the first entry of its list) at 100 Hz and 3.0 V; the oscilloscope was at 2 ms and 1 V per
division, both channels in DC and X1. Written up in [`docs/curve.md`](../../docs/curve.md).

The circuit: the generator's output to one end of a 1 kΩ resistor (0.9959 kΩ by a Brymen
BM869s on 2026-11-30); from its other end the part to the generator's ground, its anode on
the resistor. CH1 on the generator's end of the resistor. The parts: an LED (the owner's
photograph of the board that day shows a red one; which one was measured was not said), a
1N4148 and a 1N4007 from a set of diodes.

| Folder or file | The part | CH2 |
|---|---|---|
| `same_signal/` | the LED | on the same point as CH1 |
| `led/` | the LED | across it |
| `diodes_same_signal/` | the 1N4148 | on the same point as CH1, about an hour and a half later |
| `1n4148/` | the 1N4148 | across it |
| `1n4007/` | the 1N4007 | across it |
| `status.txt` | | the `generator` and `scope` lines of `fnlink.py status` before the LED's two captures; they read the same before the diodes' |
| `brymen_dc.txt` | each of the three | not the oscilloscope: the Brymen in DC volts on both ends of the resistor, with the generator on its "Direct current" entry at 2.5 V and the oscilloscope's probes off the board |

The folder the 1N4007 was saved in had six more pairs from a minute earlier in which CH1
does not move; they are not kept. `curve` leaves such pairs out and says so.

`test/test_curve.py` holds the figures of the write-up against these files.
