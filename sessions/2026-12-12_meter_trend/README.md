# The multimeter's graph on the unit, 2026-12-12

The image built with every option, `--reset-twice` and `--meter-trend` among them
(sha256 `e37b39398c1774cec2da3e1f6eb4dc9b57af7cf158ca2ec9fc41d23cb3bd4d48`, 760716 bytes),
flashed from the Mac over the factory bootloader's drive. In that image the joins of the
graph's line are two columns wide; they are one since.

| File | What |
|---|---|
| `after_flash.txt` | `verify`, `cal-info` on the dumps of before and after (the lines that say what is the same), and four lines of `info` |
| `function_dcv.txt` | the last line of `fnlink.py function dcv`, the leads in the air |
| `trend_0.txt` | `fnlink.py trend --seconds 10` three seconds later: the boxes on the screen |
| `trend_1.txt` | `fnlink.py trend` after up, by hand: the graph on the screen |
| `meter_1.txt` | `fnlink.py meter --seconds 20` |
| `trend_2.txt` | `fnlink.py trend` right after it |
| `trend_3.txt` | `fnlink.py trend` after up, up, up and down by hand |
| `generator_on_and_off.txt` | the orders that turned the generator's output on, its clips on the multimeter's leads, and off again |
| `second_image.txt` | the second image of the day, with the joins one column wide: `verify` before, the flashing tool, `verify`, `cal-info` and `info` after, `function dcv` and `trend` |
| `paces_hold_prm.txt` | the afternoon: the paces of five and fifteen minutes timed, HOLD and PRM with the graph on |
| `prm_decimals.txt` | PRM on: `trend` six times, the number in mV with 4 decimals and with 3 |
| `third_image.txt` | the third image of the day, in the evening: `ms[0xF5D]`, `verify` before, the flashing tool, `verify`, `cal-info` and `info` after, the orders of down, up and PRM |
| `keys_up_down.txt` | before it, up and down pressed by hand in the multimeter under `fnlink.py keys` |
| `trend_prm_1.txt`, `trend_prm_2.txt` | with the third image and PRM on: `trend` 20 s after the key and 10 s later |

What they say is in `docs/hardware_results_2026-12-12.md`. The owner's photographs of the screen
(three of the morning, one of the second image) and his two videos of it with PRM on are not
here; that document says what is on them.
