# Megaohms on the two meters: logs of 2026-12-03

Five 1 MOhm resistors in series on a breadboard, measured across one, three and five of
them: first with a Brymen BM869s, then with the 2C53T's multimeter (stock V1.2.0, link
patch 8) in its Resistance function and in Automatic. One meter at a time on the chain,
through two crocodile leads, hands off while each log ran. Taken on the owner's Mac.

| File | Across | Readings | Median | Lowest to highest |
|---|---|---|---|---|
| `brymen_1M.txt` | one resistor | 20 in 11.2 s | 1.0059 MOhm | 1.0020 to 1.0080 |
| `brymen_3M.txt` | three | 20 in 11.2 s | 3.0064 MOhm | 3.0046 to 3.0064 |
| `brymen_5M.txt` | five | 20 in 11.2 s | 5.0290 MOhm | 5.0290 to 5.0290 |
| `2c53t_resistance_1M.txt` | one | 49 frames in 8.1 s | 1.0049 MOhm | 1.0045 to 1.0063 |
| `2c53t_resistance_3M.txt` | three | 49 in 8.0 s | 3.006 MOhm | 2.993 to 3.066 |
| `2c53t_resistance_5M.txt` | five | 49 in 8.0 s | 5.004 MOhm | 5.002 to 5.005 |
| `2c53t_automatic_1M.txt` | one | 48 in 8.0 s | 1.0049 MOhm | 1.0015 to 1.0136 |
| `2c53t_automatic_3M.txt` | three | 49 in 8.1 s | 3.012 MOhm | 3.006 to 3.014 |
| `2c53t_automatic_5M.txt` | five | 49 in 8.1 s | 5.012 MOhm | 5.007 to 5.014 |

The Brymen's logs are `second_meter/bu86x.py read --count 20 --pause 0.5`; the 2C53T's are
`fnlink.py meter --seconds 8`, each line a frame from the meter chip and stock's own meter
state beside it.

What the frames show:

- Across one resistor every frame has `frame[7]` = 0x24 and `frame[8]` bit 7 set, and stock
  has the reading with four decimals (1.0049 MOhm).
- Across three and five, `frame[7]` is 0x24 again and `frame[8]` bit 7 is clear, and stock has
  three decimals (3.006, 5.004 MOhm): the same four digits are then thousandths of a megaohm,
  not ten-thousandths. Before this the logs had one number on that range, 4.481 MOhm with
  fingers across the probes (`test/data/meter_auto_megaohm.txt`).
- Resistance and Automatic send the same bits for the same resistance.

`test/test_decode.py` holds the table and those three points against the files.
