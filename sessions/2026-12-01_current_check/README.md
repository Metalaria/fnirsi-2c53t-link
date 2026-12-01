# `current-check` with a meter for the first time, 2026-12-01

`first_run.txt` is what `fnlink.py current-check` printed on the owner's Mac, pasted from the
terminal: the first time the command read a real meter, a Brymen BM869s through its BU-86X
cable. The circuit was the one of the DC current pair of 2026-11-30: an Arduino's 5 V pin, a
1 kΩ resistor (0.9959 kΩ) from the source's row to the row where the meter joins, and the
Arduino's ground on a third row. The owner held the two leads and pressed nothing: the
command went from step to step on the meter's readings alone.

It passed: 996 Ω, 5.054 V before the resistor and after it, and 5.05 mA, 0.4 % under what
those give. The packets themselves were not logged, only this text.
