# The response at a few hertz, and the generator set to 1 Hz, 2026-12-01

Records saved by `fnlink.py scope --count 12` on the owner's unit, kept as hexadecimal text
under the names `scope` gave them, for `fnlink.py response`. The generator played a table
written with `fnlink.py wave harmonics` (its "USB Wave" entry) at 3.0 V; the oscilloscope
was at 20 ms and 1 V per division, both channels in DC and X1. Written up in
[`docs/response.md`](../../docs/response.md).

The circuit: the generator's output to one end of a 1 kΩ resistor (0.9959 kΩ by a Brymen
BM869s on 2026-11-30); from its other end an aluminium electrolytic capacitor marked 100 µF
to the generator's ground, its negative lead on the ground. CH1 on the generator's end of the
resistor.

| Folder or file | The table's tones | The generator set to | CH2 |
|---|---|---|---|
| `sum_tones_same/` | 1, 2, 3, 5, 8, 13, 21 | 1 Hz | on the same point as CH1 |
| `sum_tones_rc/` | the same | 1 Hz | across the capacitor |
| `generator_2hz/`, `generator_3hz/`, `generator_5hz/` | the same | 2, 3 and 5 Hz | across the capacitor; one pair each |
| `odd_tones_same/` | 1, 3, 5, 7, 11, 15, 21 | 1 Hz | on the same point as CH1 |
| `odd_tones_rc/` | the same | 1 Hz | across the capacitor |
| `status.txt` | | | the `generator` and `scope` lines of `fnlink.py status` before each, pasted from the terminal |
| `capacitor_brymen.txt` | | | the capacitor out of the circuit on the Brymen (`bu86x.py read`, pasted as text): 104.9 and 105.0 µF |

The two lines that wrote the tables:

    fnlink.py wave harmonics --harmonics 1:1:0,2:1:-51,3:1:-154,5:1:-309,8:1:-154,13:1:-51,21:1:0
    fnlink.py wave harmonics --harmonics 1:1:0,3:1:-165,5:1:-100,7:1:-175,11:1:-55,15:1:60,21:1:10

Not kept: a first capture taken at 2 ms per division, whose records are shorter than a
period, and one taken with the generator at 1 kHz after the instrument had been switched off
and on; `response` now refuses both kinds. A pair saved into the 2 Hz folder with no signal
on the probes is left out too.

`test/test_response.py` holds the figures of the write-up against these files.
