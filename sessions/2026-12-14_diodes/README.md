# 2026-12-14: LEDs, a Schottky and two zeners for `component`

Records saved by `fnlink.py scope --count 12` on the owner's unit, kept as hexadecimal
text under the names `scope` gave them. The generator played its sine at 100 Hz and 3.0 V;
the oscilloscope was at 2 ms and 1 V per division, both channels in DC and X1. Written up
in [`docs/component.md`](../../docs/component.md).

The circuit is the one of [2026-12-11](../2026-12-11_component), on a breadboard: the
generator's output to one end of a resistor, from its other end the part to the
generator's ground, CH1 on the generator's end of the resistor and CH2 on the part's,
every clip and hook on a jumper wire of its own. The resistor was one marked 330 ohm,
read as 330.62 ohm by a Brymen BM869s, and for the three folders ending in `_10k` one
read as 9900 ohm.

The first round, 09:12 to 09:27:

| Folder | The part |
|---|---|
| `same_signal/` | none: the `--base` of the others |
| `led_green/`, `led_yellow/`, `led_white/` | LEDs of those colours from a kit, each with its long lead on the resistor's side |
| `led_blue/` | named for a blue LED of the kit; no current in it, and what was in place is not established (`docs/component.md`) |
| `1n5819/`, `1n5819_reversed/` | a 1N5819 with its band on the ground's side, and turned round |
| `1n4729a/`, `1n4729a_reversed/` | a 1N4729A, a zener of 3.6 V, with its band on the ground's side, and turned round |

The second round, later the same morning, in `second/`:

| Folder | The part |
|---|---|
| `same_signal/` | none, behind the 330.62 ohm again: the `--base` of the next three |
| `led_red/` | a red LED, its long lead on the resistor's side |
| `1n4727a/`, `1n4727a_reversed/` | a 1N4727A, a zener of 3 V, with its band on the ground's side, and turned round |
| `same_signal_10k/` | none, behind the 9900 ohm: the `--base` of the next three |
| `led_blue_10k/`, `led_white_10k/`, `led_green_10k/` | a blue, a white and a green LED behind the 9900 ohm, each with its long lead on the resistor's side |

Not kept: a BAT85 as placed and turned round, a 1N5817 and a UF4007 of the second round
(`docs/component.md` says why).

The third round, 10:42 to 10:49, in `third/`, behind the 330.62 ohm:

| Folder | The part |
|---|---|
| `same_signal/` | none: the `--base` of the next four |
| `led_blue/` | a blue LED, its long lead on the resistor's side |
| `bat85/` | a BAT85 with its band on the ground's side |
| `1n5817/` | a 1N5817 with its band on the ground's side |
| `uf4007/` | a UF4007 with its band on the ground's side |

`test/test_component.py` holds the figures of the write-up against these files.
