# The two meters logged together, 2026-11-30

The logs of `fnlink.py meter --second-meter` on the owner's Mac, with the 2C53T on its link and
a Brymen BM869s on its BU-86X cable: each line beginning `second` is one packet of the Brymen,
with its reading as `second_meter/bu86x.py` decodes it and its 24 bytes, written before the
frame of the 2C53T that arrived after it. Written up in
[`docs/hardware_results_2026-11-25.md`](../../docs/hardware_results_2026-11-25.md) and, for
what the Brymen's packets add, in
[`docs/brymen_bm869s_packets.md`](../../docs/brymen_bm869s_packets.md).

| File | What was connected | Frames | Packets |
|---|---|---|---|
| `first_run.txt` | nothing: the first run of the option, the 2C53T just switched on and showing "Auto", the Brymen on DC volts with its leads apart | 40 | 6 |
| `pair_dcv_5v.txt` | the 5 V pin of an Arduino, both meters across it | 60 | 10 |
| `pair_dcma_5v_1k.txt` | the same pin through a resistor of 1 kΩ, then the Brymen (mA input), then the 2C53T (mA input), to ground | 120 | 21 |
| `pair_acma_gen_1k.txt` | the 2C53T's own generator through the same resistor, then the Brymen (mA input), then the 2C53T (mA input), to the generator's ground | 120 | 104 |
| `pair_aca_gen_1k.txt` | the same, with the 2C53T on its 10 A input | 120 | 103 |

`generator_status.txt` is `fnlink.py status` before the two generator captures: a sine of 3.0 V
at 50 Hz.

The other files are `bu86x.py read` with the Brymen alone in the circuit, before the 2C53T was
put in series:

| File | The Brymen alone | Packets |
|---|---|---|
| `resistor_alone.txt` | the resistor, with its supply disconnected: 0.9959 kΩ | 40 |
| `open_circuit_alone.txt` | resistance between the resistor's free end and ground, with nothing joining them | 40 |
| `arduino_5v_alone.txt` | the Arduino's 5 V pin: 5.0650 to 5.0660 V | 20 |
| `dc_ma_alone.txt` | the 5 V pin through the resistor: 5.043 and 5.042 mA | 15 |
| `ac_ma_alone.txt` | the generator through the resistor: 0.987 to 0.989 mA | 15 |

Two of them were pasted by the owner as text and not as files, and the lines here are that text:
`dc_ma_alone.txt` and `ac_ma_alone.txt` (each line's reading was checked against its bytes),
and `open_circuit_alone.txt`, whose last column is what the tool printed that day, `. MOhm`;
it prints `no digits MOhm` for such a packet now.

`test/test_bu86x.py` holds the figures of the write-up against these files.
