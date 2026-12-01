# What the two meters read of five waveforms, 2026-12-01

The generator's first five waveforms at 50 Hz and 3.0 V (Sine Wave, Square Wave and Sawtooth
wave at 50 % duty, Half-wave, Full Wave), the table each one plays, and what a Brymen BM869s
and the 2C53T's own multimeter read of them in AC volts. Written up in
[`docs/hardware_results_2026-11-25.md`](../../docs/hardware_results_2026-11-25.md), "AC voltage
by waveform".

| Folder or file | What it is |
|---|---|
| `table_*.txt` | the 100 samples the generator was playing, saved by `fnlink.py wave --show --out` with that waveform selected (`fnlink.py shapes` reads them) |
| `on_the_clips/brymen_*.txt` | the Brymen with its leads on the generator's two clips and nothing else connected (`bu86x.py read --count 6`) |
| `on_the_board/brymen_*.txt`, `on_the_board/2c53t_*.txt` | earlier the same afternoon, on a breadboard: the Brymen, and then the 2C53T's own meter (`fnlink.py meter --seconds 3`), one after the other on the same two rows |

On the board something else was connected across the generator: its sine read 1.0090 V
there and 1.0527 V on the clips. What it was was not noted. With the 1 kΩ resistor and the
1N4148 of that afternoon's curve ([`../2026-12-01_curve/`](../2026-12-01_curve/README.md))
across an output of 52 Ω, the five tables give the Brymen's five readings on the board within
0.18 %. Both meters measured that same loaded signal, so the comparison between them stands;
the comparison with the tables is made with the readings on the clips.

The square wave's table was saved later than the other four, in a second run on the board
whose readings are not kept (they were loaded too, and differently). The 2C53T's meter
was not read on the clips.

`test/test_shapes.py` holds the figures of the write-up against these files.
