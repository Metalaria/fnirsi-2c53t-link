# 2026-12-09: a slow, smooth ramp on both channels, for the width of the records' levels

The 160 records of `fnlink.py scope DIR --count 160` on the owner's unit, kept as hexadecimal
text under the names `scope` gave them, for `fnlink.py levels`. It is the second capture of
[`../2026-12-09_one_hertz_usb_records`](../2026-12-09_one_hertz_usb_records/README.md), whose
`records_160.txt` is the command's output: 80 records of each channel, CH1's number 142
missing among them. Written up in
[`docs/hardware_results_2026-12-09.md`](../../docs/hardware_results_2026-12-09.md).

The generator played its third waveform, "Sawtooth wave" at 50 %, a triangle, at 1 Hz and
3.0 V (`status`, in that session's `unit.txt`). The circuit asked for: the generator's red
clip to one end of a resistor of 330 Ω; from its other end an aluminium electrolytic
capacitor marked 100 µF to the generator's black clip; both probes, at X1, on the
capacitor's end of the resistor. Neither part was measured that day. The oscilloscope was
at 20 ms and 1 V per division on both channels, DC, trigger Auto on CH1.

| Folder | What it is |
|---|---|
| `triangle/` | the 160 records: 0.8 ms a sample, 1023 samples each, 0.82 s of a period of 1 s |

Seven of CH1's records reach 244, the top of what a record holds: CH1's trace was high on
the screen. The levels measured are well below that (190 to 230).

`test/test_records.py` holds the figures of the write-up against these files.
