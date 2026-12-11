# 2026-12-11: `component` at the bench, and the screen in X-Y

Records saved by `fnlink.py scope --count 12` on the owner's unit, kept as hexadecimal
text under the names `scope` gave them, for `fnlink.py component`. The generator played
its sine at 100 Hz and 3.0 V; the oscilloscope was at 2 ms and 1 V per division, both
channels in DC and X1. Written up in [`docs/component.md`](../../docs/component.md) and
[`docs/hardware_results_2026-12-11.md`](../../docs/hardware_results_2026-12-11.md).

The circuit, on a breadboard: the generator's output to one end of a resistor marked
2 kohm, whose value was not measured; from its other end the part to the generator's
ground. CH1 on the generator's end of the resistor, CH2 on the part's. The probes have no
ground clip: their reference is the generator's black clip, inside the instrument. Every
clip and hook was on a jumper wire of its own.

| Folder or file | The part |
|---|---|
| `same_signal/` | none. It is the `--base` of the others: CH2 is not on CH1's point but behind the resistor, with nothing after it but its own probe |
| `nothing/` | none, a second capture |
| `1n4148/`, `1n4148_reversed/` | a 1N4148 with its band on the ground's side, and turned round |
| `r330/`, `r5k1/`, `r10k/`, `r1m/` | resistors marked 330 ohm, 5K1, 10 kohm and 1 Mohm, none measured otherwise. The third was to be one of 10 ohm; the owner put the 10 kohm by mistake and said so afterwards |
| `c104/` | a ceramic capacitor marked 104 |
| `c2u2_first/` | an aluminium electrolytic marked 2.2 uF 50 V (HITANO, 85 C), its negative lead on the ground's side. In this capture the generator's end of the resistor swings from 0 to 1.68 V, a clean sine, where every other capture has 0 to 3 V; the owner changed nothing for it |
| `c2u2_second/`, `c2u2_second_status.txt` | the same capacitor put back and captured again 34 minutes later, with stock's own measurements of both channels just before (2.96 V peak to peak on CH1) and after it was taken out |
| `led_red/` | a red LED, its short lead on the ground's side |
| `status.txt` | the `generator` and `scope` lines of `status` and stock's own measurements of both channels, with no part, before the first capture |
| `generator_direct.txt` | before all of it, the generator's red clip on CH1's hook and nothing else: stock's measurements of CH1 as it was, after the output was switched off and on again with `press output`, and after `freq 100`; then the first sixteen bytes of the generator's table. The headings are in Spanish, as they were written for the owner |
| `display_xy.txt`, `display_yt.txt` | `fnlink.py display xy` and `display yt`, with the LED in place |
| `scope_in_xy.txt` | the last three lines of `scope --count 4 --timeout 10` with the screen in X-Y |

Not kept: three captures taken before these on the same breadboard, in which CH1 does not
move in any pair. The clips and hooks were then on the parts' own leads in neighbouring
rows; `generator_direct.txt` was taken to tell a bad contact from a generator that did
not play, and it played. Nor the owner's photographs: the screen in X-Y with the LED in
place shows one curve from the lower left, a straight rise and then flat.

`test/test_component.py` holds the figures of the write-ups against these files.
