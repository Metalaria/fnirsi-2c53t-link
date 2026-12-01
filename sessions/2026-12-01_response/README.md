# The response of a circuit from one multitone, 2026-11-30 and 2026-12-01

Records saved by `fnlink.py scope` with both channels on, for `fnlink.py response`, each
kept as hexadecimal text under the name `scope` gave it (`response` reads both forms). The
generator played seven tones at once, written with

    fnlink.py wave harmonics --harmonics 1:1:0,2:1:-51,3:1:-154,5:1:-309,8:1:-154,13:1:-51,21:1:0

at 100 Hz and 3.0 V, as the "USB Wave" entry of its list; the oscilloscope was at 2 ms and
1 V per division, both channels in DC and X1. Written up in
[`docs/response.md`](../../docs/response.md).

| Folder or file | What it is |
|---|---|
| `same_signal/` | 2026-11-30: both probes on one point, six pairs of records |
| `same_signal_table.txt`, `same_signal_status.txt` | the generator's table as read back and `status`, just before |
| `rc_1k_104/` | 2026-12-01: CH1 on the generator's side of a 1 kΩ resistor, CH2 on its other end, where a ceramic disc capacitor marked 104 goes to ground; six pairs |
| `rc_1k_104_table.txt`, `rc_1k_104_status.txt` | the same two readings, just before |
| `capacitor_brymen.txt` | that capacitor, out of the circuit, on a Brymen BM869s through its cable (`bu86x.py read`, pasted by the owner as text): 63.5 to 63.7 nF |

The resistor is the one of `../2026-11-30_two_meters/resistor_alone.txt`, 0.9959 kΩ. In the
`status` files the generator's line has `?` for the waveform's name: `status` did not know
the entries an image adds to the list then, and gives their names now.

`test/test_response.py` holds the figures of the write-up against these files.
