# Junctions by the oscilloscope and by a multimeter, 2026-12-02

Two ways of taking the current of a part against its voltage, on the owner's bench the
same afternoon, through the same 1 kΩ resistor (0.9959 kΩ). Written up in
[`docs/junction.md`](../../docs/junction.md).

## `scope/`: both channels, for `fnlink.py curve`

Records saved by `fnlink.py scope --count 12`, kept as hexadecimal text under the names
`scope` gave them. The generator played its own sine at 100 Hz and 3.0 V; the oscilloscope
was at 2 ms and 1 V per division, both channels in DC and X1. CH1 on the generator's end of
the resistor.

| Folder | The part | CH2 |
|---|---|---|
| `same_signal/` | a 1N4148 | on the same point as CH1 |
| `1n4148_first/`, `1n4148_last/` | the 1N4148, 46 min apart | across it |
| `1n5408/` | a 1N5408, held by two crocodile leads | across it |
| `6a6/` | a 6A6, held the same way | across it |
| `bc547b/` | a BC547B, base joined to collector | from them to the emitter |
| `bc517/` | a BC517 (a Darlington), base joined to collector | from them to the emitter |

    python fnlink.py curve scope/6a6 --ohms 995.9 --base scope/same_signal

| | at 100 µA | at 500 µA | at 1 mA | at 2 mA |
|---|---|---|---|---|
| 1N4148 | 0.469 and 0.462 V | 0.575 and 0.571 V | 0.623 and 0.627 V | 0.637 and 0.637 V |
| 1N5408 | 0.444 V | 0.514 V | 0.569 V | 0.628 V |
| 6A6 | 0.400 V | 0.464 V | 0.495 V | 0.547 V |
| BC547B | 0.609 V | 0.631 V | 0.635 V | 0.650 V |
| BC517 | 1.024 V | 1.099 V | 1.130 V | (the sweep ends at 1.69 mA) |

What is not here, and why: a first capture of `same_signal` taken with CH2 already on the
diode; a first capture of the 1N5408 and one of the 6A6 in which CH1 does not move, the
generator not reaching the board; and two captures of a BD139 in which CH2 follows CH1, the
transistor not conducting as it had been put in. Turned round it conducted (below).

## `sweep/`: a Brymen BM869s across the part, for `fnlink.py junction`

Logs of `fnlink.py sweep dc --second-meter --points 100 --dwell 3.5`, the generator on "USB
Wave" at 3.0 V, the Brymen in DC volts across the part and the 2C53T's own leads in the
air.

| File | The part |
|---|---|
| `1n4148.txt` | the 1N4148 |
| `resistor.txt` | the 1N4148 still in place, the Brymen across the resistor instead (its red lead on the part's end: the readings are negative) |
| `bc547b.txt` | the BC547B, base joined to collector |
| `bd139.txt` | a BD139, base joined to collector, turned round from how it was for the oscilloscope |
| `led.txt` | a red LED |
| `bc547b_up_and_back.txt` | the BC547B again two hours later, untouched for three minutes before the sweep, taken with `--back`: 199 steps |

`bc547b_held.txt`, beside the two folders, is not a sweep: `fnlink.py meter --second-meter
--seconds 120` with the generator left at 2.99 V and that BC547B in place, nothing touched
for the first 20 s, the transistor taken between two fingers for the next 30 s, and let go.
From 32 to 52 s the Brymen reads 2.5 to 2.6 V: a leg had left its hole.

    python fnlink.py junction sweep/bd139.txt --ohms 995.9

`test/test_junction.py` holds the figures of the write-up against these files.
