# The second list of key orders and a window of 5 s on the unit, 2026-12-05

Same unit. The image of the day before with `--calibration-window 5` and `--key-panels`
(`659a8978...eab1`, 758860 bytes, as in
`reference/APP_2C53T_V1.2.0_link_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys_meter_stack_calibration_twice_window5_boxes_reset_panels.json`),
the unit's twenty-fourth update. The log is in
[`sessions/2026-12-05_key_panels`](../sessions/2026-12-05_key_panels). Nothing was
connected to the instrument. Every key but the two holds of AUTO at the end was an order
by USB, `fnlink.py press NAME`, each a run of the tool of its own. AUTO was held in the
multimeter only.

| | Expected | On the unit |
|---|---|---|
| `fnlink.py verify` before flashing, after, and after the orders | `MATCH` | `MATCH`, the three times |
| The settings page before flashing and after | the calibration table the same | the same; 30 bytes differ in the scratch after the table. After the orders: the table the same |
| `fnlink.py info` | patch 9; the window said as 5 s; a line for the second list | so |
| `press scope`; the channels' bytes and the arrows' | mode 2; `03 02 00`, `00` | so |
| `press ch1` | mode 9; CH1's panel, the cursor on row 0 | so |
| `press down`, a run of the tool later | the link still there; row 1, where the blue key is not taken | so |
| `press ok` there; `press --code 15`; `press ch2` | refused by the tool with nothing sent; refused by the image; refused by the tool. The probe's byte still 0 | so, the three; `200000FE  00` |
| `press up`, `ok`, `ok`, `menu` | CH1 off: channels CH2, the trigger on CH2. On: both channels, the trigger still on CH2. Mode 2 | so |
| `press trigger`, `down`, `down`, `ok` | the trigger's panel, rows 1 and 2; its channel from CH2 to CH1 | so |
| `up`, `ok`, `ok` | row 1; the edge falling, and rising again | so |
| `up`, `ok`, `ok`, `ok`, `menu` | row 0; the mode Single, Normal, Auto; mode 2 | so |
| The same block of twelve orders run a second time | from the fourth order on, not what the block was written for: the trigger was on CH1 now, so the blue key on row 2 takes it to CH2 | so: `trigger Auto rising CH2`, and the block stopped there with the panel up, as it is made to |
| `press generator` with that panel up | refused by the tool: mode 9 has menu, up, down and ok there | so |
| `press menu`; then `ch1`, `ok`, `ok`, `menu`, and the bytes read 0, 5, 15, 35 and 65 s later | whether the trigger's channel and the arrows go back to CH1 by themselves | they do not: `03 02 01` and `80`, the five times |
| `press trigger`, `down`, `down`, `ok`, `menu` | the trigger's channel back to CH1 | so; the arrows' byte still `80` |
| `press move`; the arrows' byte and the 56 bytes of the oscilloscope's state | `00`; the bytes of the day before | so, byte for byte |
| `press generator`, `output`, `output` | mode 3; the output's byte 0, then 1 | `byte0 0`, then `byte0 1`; the rest of the line the same |
| `press meter`; `fnlink.py boxes` | mode 1; emptied once | so |
| The header under the multimeter's stack; `dvom_RX`; the timer task | `08 03 00 80`; 768 bytes; no fuller than its 512 | so; 392 deep; 332 deep, 180 never reached (320 and 192 the day before) |
| The count of orders | every one sent, none besides | `sent         38 since power-on`, which is the orders above counted |
| AUTO held twice in the multimeter, about a second and a half each with a pause, recorded by `watch` | one kept back, one let through if the second comes within 5 s | `kept back 1, let through 1`. The first down for 2.05 s, 2.41 s with no key, the second for 1.56 s; their counts of 70 at 790 and 5251 ms, 4.46 s apart; the click's counter 0 in the first and 1 to 10 in the second |

The first try at that last row recorded no key in its 14 s: the key was not pressed in
time, and the counts stayed at 0. It is in the file as it came out.

Not tried here: CH2's panel by USB (it is CH1's code with the other channel; its keys were
pressed by hand the day before), and anything in the oscilloscope with a signal connected.
