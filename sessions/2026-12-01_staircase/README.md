# A staircase of DC voltages on the two meters, 2026-12-01

Logs of `fnlink.py meter --second-meter --seconds 300` on the owner's Mac while the sketch
of [`bench/staircase/`](../../bench/README.md) ran on an Arduino Mega 2560: the 2C53T's
multimeter in DC voltage and a Brymen BM869s in DC volts, their leads joined two by two on
the same pair of points. Written up in
[`docs/hardware_results_2026-11-25.md`](../../docs/hardware_results_2026-11-25.md), "DC volts
along a staircase".

| File | What the meters were on | Frames | Packets |
|---|---|---|---|
| `staircase.txt` | the sketch's output: pin 5 through a 1 kΩ resistor (0.9959 kΩ), with 100 µF (104.9 to 105.0 µF) to ground | 1814 | 1526 |
| `on_the_supply.txt` | the run before it, by mistake on the board's 5 V supply instead of the output | 1819 | 1372 |

`fnlink.py steps staircase.txt` gives the 33 levels of the write-up.

`on_the_supply.txt` has no staircase. The Brymen reads 4.9721 to 4.9741 V in it, moving
between about 4.9724 and about 4.9738 V every 8 s, with one stretch of 35 s without a
change: the sketch's 8 s a level and its 36 s at zero, seen on the supply as the board's LED
goes on and off. The 2C53T reads 4.972 V against the Brymen's 4.9732 V over the 269.7 s
they share. The Brymen's packets stop 269.6 s into the log and the 2C53T's reading dips to
4.586 V half a second later; what happened there was not noted.

`test/test_steps.py` holds the figures of the write-up against these files.
