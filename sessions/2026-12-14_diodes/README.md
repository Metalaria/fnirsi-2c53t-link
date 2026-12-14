# 2026-12-14: LEDs, a Schottky and a zener for `component`

Records saved by `fnlink.py scope --count 12` on the owner's unit, kept as hexadecimal
text under the names `scope` gave them. The generator played its sine at 100 Hz and 3.0 V;
the oscilloscope was at 2 ms and 1 V per division, both channels in DC and X1. Written up
in [`docs/component.md`](../../docs/component.md).

The circuit is the one of [2026-12-11](../2026-12-11_component), on a breadboard, with a
resistor marked 330 ohm whose value was not measured: the generator's output to one end of
it, from its other end the part to the generator's ground, CH1 on the generator's end of
the resistor and CH2 on the part's, every clip and hook on a jumper wire of its own.

| Folder | The part |
|---|---|
| `same_signal/` | none: the `--base` of the others |
| `led_green/`, `led_yellow/`, `led_blue/`, `led_white/` | LEDs of those colours from a kit, each with its long lead on the resistor's side |
| `1n5819/`, `1n5819_reversed/` | a 1N5819 with its band on the ground's side, and turned round |
| `zener/`, `zener_reversed/` | a zener diode with its band on the ground's side, and turned round. The owner named it as 1N4279A; the kit it is from has 1N4727A (3 V) to 1N4756A (47 V), and which of them it was is not established |

Before the captures stock measured 2.99 V peak to peak at 99 Hz on CH1 and 2.93 V on CH2,
with no part. `test/test_component.py` holds the figures of the write-up against these
files.
