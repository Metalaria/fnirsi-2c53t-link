# Key orders on the unit: logs of 2026-12-04

Taken on the owner's Mac, before and after the image of patch 9 with `--key-orders` was
flashed. Written up in
[`docs/hardware_results_2026-12-04.md`](../../docs/hardware_results_2026-12-04.md).

| File | What it is |
|---|---|
| `before_flash.txt` | with the image of the day before (patch 8): stock's tasks and their stacks, the key queue at rest, the three held keys that change mode pressed by hand, and PRM in the multimeter with 1.5 V on the leads |
| `multimeter.txt` | key orders in the multimeter: leads on nothing, HOLD, the menu gone round, a key of the keyboard held down, 1.5 V DC and 1.05 V AC from the generator on the leads, DC without AC (10 kHz), the reference of PRM, AC without DC (through a capacitor) |
| `modes.txt` | key orders in the generator and the oscilloscope, and from each mode to the next |
| `after.txt` | the image read back, the calibration table against the dump from before, and stock's tasks at the end |

Each file is what `fnlink.py` printed, command by command, with the terminal's prompt
taken off and the paths shortened; the dumps of the settings page (`dump-cal`) and their
hashes are left out. Lines that start with `#` are the owner's notes and what was done by hand. The
order numbers are the image's own: a number missing between two commands is the MOVE the
tool sent to make the second look, except 25 to 28, which were not kept.

The only source on the leads was the instrument's own generator, a full-scale sine of
3.0 V.
