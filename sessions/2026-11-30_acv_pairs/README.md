# AC voltage on the two meters at once, 2026-11-30

Logs of `fnlink.py meter --second-meter --count 120` on the owner's Mac: the 2C53T's frames
with, between them, what a Brymen BM869s sent through its BU-86X cable. The instrument's own
generator, a sine of 3.0 V, went through a 1 kΩ resistor (0.9959 kΩ by the Brymen that
morning); both meters measured between the resistor's other end and the generator's ground,
the Brymen in AC volts with the frequency on its other display. Written up in
[`docs/hardware_results_2026-11-25.md`](../../docs/hardware_results_2026-11-25.md), "AC voltage
with the two meters logged together".

| File | What it is |
|---|---|
| `pair_acv_20hz.txt`, `pair_acv_50hz.txt`, `pair_acv_400hz.txt`, `pair_acv_1khz.txt` | the 2C53T in AC voltage, 120 frames each, at four settings of the generator |
| `status_20hz.txt`, `status_1khz.txt` | `fnlink.py status` at those two settings. The one at 20 Hz was read before an earlier capture at 20 Hz that is not kept (the Brymen's leads lost contact during it). None was kept at 50 and 400 Hz |
| `automatic_400hz.txt`, `automatic_400hz_status.txt` | an earlier capture at 400 Hz with the 2C53T's function menu on Automatic, and `status` read with it: stock measured DC there, and the function word of the events says AC V |

`fnlink.py meter` wrote `1.5051 V 3243Hz  AC V` in `automatic_400hz.txt`; from the same bytes
it now writes `1.5051 V  Auto`. The file is kept as it was written.

`test/test_bu86x.py` holds the figures of the write-up against these files.
