# Patch 9 on the unit: key orders, 2026-12-04

Same unit. Patch 9 with `--key-orders` and every option the image before it had
(`e80e9b9a…809e`, 758520 bytes, as in
`reference/APP_2C53T_V1.2.0_link_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys.json`),
the unit's twenty-first update. The logs are in
[`sessions/2026-12-04_key_orders`](../sessions/2026-12-04_key_orders).

| | |
|---|---|
| `fnlink.py info` before, with patch 8 | `stock-link   protocol 1, patch 8` |
| `fnlink.py info` after | `stock-link   protocol 1, patch 9` and `keys         a host can order one of a short list of keys, by mode (press)` |
| `fnlink.py verify`, after flashing and again at the end | `MATCH    the application area of the MCU flash is exactly this image` |
| Settings and calibration page | against a dump taken just before flashing, after flashing and again at the end: the calibration table is identical; what differs is outside it |

Host: the owner's Mac. One unit. The only source put on the multimeter's leads was the
instrument's own generator, a full-scale sine of 3.0 V.

## Before flashing: what the key orders take from stock

Read with the image of the day before, so that none of it is the new code's doing.

| | Expected | On the unit |
|---|---|---|
| The timer task that scans the keys, `Tmr Svc` | 512 bytes of stack, priority 4 | 512 and 4; 252 bytes in use while waiting, 328 the deepest, 184 never reached |
| The key queue at rest: `0x20002D70`, and `+0x24`, `+0x38`, `+0x3C`, `+0x40` of what it points to | the handle; one task waiting to receive; no message; length 15; items of 1 byte, as in RAM of 2026-11-24 | `0x200063B0`; 1; 0; 15; 1 |
| MOVE, SELECT and TRIGGER held for a second, by hand | codes 17, 18 and 19: to the multimeter, the oscilloscope and the generator (code and emulation; never pressed on the unit before) | the mode read 1, 2 and 3; the multimeter came up in Automatic |
| PRM in the multimeter, DC volts, 1.5064 V on the leads | `ms[0xF3D]` to 1 and the number shown the reading less the one at the key (code and emulation) | `ms[0xF3D]` 1; the screen changed to mV and read between -0.1000 and -0.3000 mV; the unit code of the state went from 1 to 0. PRM again: `ms[0xF3D]` 0 and 1.5064 V |

## Key orders in the multimeter

The first key ever ordered on the unit was the blue one, in Automatic: the state read
`HOLD on` after it and `HOLD off` after the second. In all, 73 orders and 51 keys sent.

| | Expected | On the unit |
|---|---|---|
| `press --code 22` (MENU held, not on the list) | refused by the image, nothing happens | `refused: not a key the image's list has for the mode the instrument is in` |
| `press right` in Automatic | goes, to the voltage entry | sent; `menu 1 (voltage), measuring 1 (DC Voltage)` |
| `press --code 14` there, a moment later | refused for want of the looks: the one in AC has not been made | `refused: this key would put the instrument's own source on the leads ...`; `DC counts for 4.0 s more, AC not made` |
| `press right` there, leads on nothing | the tool waits for the look in DC, sends MOVE, waits for the look in AC, orders the key again and it goes | so, twice; `menu 2 (continuity and diode)` |
| `press left` in continuity, and in resistance | goes: the source is on the leads already | sent, to the voltage entry and to continuity |
| HOLD on (`press ok`), then `press right` | no look can be made | `no look can be made (HOLD is on: the screen is not a reading): nothing was sent` |
| `press right` seven times from continuity | round the menu: resistance, capacitance, temperature, the two currents, Automatic, voltage | so |
| CH2 held down by hand, `press ok` | the order waits for the keyboard and is dropped after a second | `dropped: the keyboard was in use, or the key task busy, for a second`; no HOLD on the screen |
| The generator on the leads, 1.5065 V in DC volts: `press right` | refused: no look in DC | `in DC volts the multimeter does not stay under 1 V for 1.5 s: nothing was sent` |
| The same: `press --code 14`, `--code 13`, `--code 2` | each refused by the image | each `refused: this key would put the instrument's own source on the leads ...` |
| The generator at 10 kHz, where AC volts read 0.0514 V and DC volts 1.5 V: `press right` from AC | the look in AC is made, MOVE goes, DC is not under 1 V, nothing more goes | `AC volts: under 1 V`, then `in DC volts the multimeter does not stay under 1 V for 1.5 s: nothing more was sent, and it is left in DC volts` |
| PRM pressed by hand with 1.5 V on the leads: `press right`, `press --code 14` | no look; refused | `no look can be made (the reference of PRM is on ...): nothing was sent`; refused |
| The generator through 1 µF, with 100 kΩ across the leads: 0.0006 V in DC volts, 1.0533 V at 400 Hz in AC volts. `press right`, three times | the voltage one of the two functions does not show: the look in DC is made, MOVE goes, AC is not under 1 V, nothing more goes | the first time, from AC volts, nothing was sent; the other two, from DC volts, `DC volts: under 1 V` and then `in AC volts the multimeter does not stay under 1 V for 1.5 s: nothing more was sent, and it is left in AC volts` |
| `press auto` in the voltage entry, leads on nothing | the looks, then to Automatic | sent, after two rounds of looks: the first look in AC had run out while the one in DC was being made |
| `press left` three times from Automatic, then once more | large current, small current, temperature; then refused, always | so; `refused: this key would put the instrument's own source on the leads ...` with `looks        none: the multimeter is not in its voltage entry` |

With a voltage of 1 V or more on the leads in either function, a held reading or a
relative one, no key that leaves the voltage entry was sent, in eleven orders of them.

## The generator and the oscilloscope

| | Expected | On the unit |
|---|---|---|
| `press generator` in the multimeter | TRIGGER held: the bus goes away and comes back in mode 3 | `mode         3 (signal generator), from 1` |
| `press down`, `press up` at the list of waveforms | the next waveform and back | `Square Wave (index 1)`, then `Sine Wave (index 0)` |
| `press ok` twice, `press menu` twice | the level of the screen 1, 2, 1, 0 | so |
| `press scope` | SELECT held: mode 2 | `mode         2 (oscilloscope), from 3` |
| `press ok` twice | stop and run | sent twice |
| `press --code 3` (CH1, which opens a panel) | refused by the image | `refused: not a key the image's list has for the mode the instrument is in` |
| `press auto`, and `press up` right after it | AUTO goes; a key ordered while its sequence runs is refused as busy | sent; `refused: the instrument is in the middle of something ...` |
| `press meter` | MOVE held: mode 1, in Automatic | `mode         1 (multimeter), from 2`; `menu 0 (Automatic)` |

## Stock's stacks at the end

| Task | Before flashing (patch 8, a few minutes of use) | At the end (patch 9, the session above) |
|---|---|---|
| `Tmr Svc`, where the key orders' code runs | 328 deepest, 184 never reached | 336 deepest, 176 never reached |
| `key`, where stock's handlers run | 140 deepest, 372 never reached | 408 deepest, 104 never reached (76 on 2026-11-24, with patch 3) |
| `dvom_RX`, the multimeter's frames | 492 deepest, 20 never reached | 511 deepest, 1 never reached |

The last line is stock's own, and it is tight. None of the link's code runs on that
stack: its hooks are in the tick interrupt, the `fpga` task, the `display` task, the
generator's frequency routine and, for the key orders, the timer task. Run in emulation on
RAM of the unit, the task's handling of one frame goes 280 bytes deep, and 304 with the
reference of PRM on, when it does one more calculation in double precision. On the unit
the deepest had been 491 on 2026-11-24 and was 492 this morning, read before PRM was
pressed: 212 more than the 280. An interrupt and a change of task leave their registers on
the stack of the task they interrupt; that difference has not been taken apart, but if it
is the same with the reference on, 304 and 212 make 516, four more than the stack has.
After flashing, the reference was on once in this session. The last byte of the stack was
still zero at the end and the instrument went on working; what lies under that stack was
not looked at. Until it is, PRM is better not left on.

Looked at later the same day, with what it found on the unit:
[`stock_v120_notes.md`](stock_v120_notes.md), the multimeter's task, and
[`sessions/2026-12-04_meter_stack`](../sessions/2026-12-04_meter_stack). The difference is
8 bytes and 204; with the reference stock does go under the stack, by 4 bytes in volts,
where the size in the heap block's header was found overwritten; and
`build_link_image.py --meter-stack` gives the task 768 bytes.

## `--meter-stack` on the unit

The image of the morning with that option, one byte of difference (`0a331c8a...b3e7`, 758520
bytes, as in
`reference/APP_2C53T_V1.2.0_link_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys_meter_stack.json`),
the unit's twenty-second update. The logs are in
[`sessions/2026-12-04_meter_stack`](../sessions/2026-12-04_meter_stack).

| | Expected | On the unit |
|---|---|---|
| Before flashing, from a fresh start: the header of the stack's heap block and the task's line | `08 02 00 80`; no more than 492 deep | `08 02 00 80`; 332 |
| PRM in DC volts, leads on nothing; the state | the reference on | `REF on` |
| The header and the line every 20 s for three minutes | the size overwritten, 511 or 512 deep | `00 00 f0 3f` and 511 at the first reading, and at the eight after it |
| `fnlink.py verify` after flashing, and at the end | `MATCH` | `MATCH`, both times |
| Settings and calibration page against a dump taken just before flashing | the same | `SAME     the two dumps are identical`, after flashing and at the end |
| `fnlink.py tasks` | eight tasks; `dvom_RX` at `0x20007838` with 768 bytes; IDLE at `0x20007BA0` and `Tmr Svc` at `0x20007E08` with 512 | so |
| The header | `08 03 00 80` | so |
| PRM in DC volts for three minutes | the header as it is; no more than 516 deep | the header the same in nine readings; 460, 476 and at the last reading 514 deep, 254 never reached |
| PRM in resistance, 10 kOhm on the leads, for three minutes | the header as it is; no more than 532 deep | the header the same in nine readings; 514 in all of them |
| `press generator`, `press scope`, `press meter` | sent; modes 3, 2 and 1 | so, twice |

514 is the 516 of the notes: `tasks` counts the bytes still zero at the bottom of the stack,
and the lowest word written has zeros in its two low bytes. The 532 that the emulation gives
for resistance was not seen: neither before the option, in the bytes under the stack, nor
with it, in the depth.

The owner switched the unit off and on by mistake after the readings in resistance, so the
last `tasks` of the log is of a fresh start. To see that the key orders had not restarted
it, the three orders were sent again between two readings of `tasks`: no figure went down.

## A held key, timed, and the oscilloscope's frequency at 20 ms per division

Two readings more that day, of stock alone; the logs are in
[`sessions/2026-12-04_held_key_scope_frequency`](../sessions/2026-12-04_held_key_scope_frequency).

| | Expected | On the unit |
|---|---|---|
| MENU held, the key scan's bytes read every 2 ms | a count of scans of 10 ms; the held key at 70 (code) | one count every 10.0 ms; the click's counter non-zero from the reading with the count at 71, 700 and 701 ms after the first count, in two holds |
| The same, after it | not known | the count goes on while the key is down (to 108 and 164) and the click does not start again |
| The generator on CH1 at 20 ms per division, six frequencies from 96 to 120 Hz: the frequency stock shows | one of 1250 / n Hz, a period in whole samples of 0.8 ms: 96, 104, 113 or 125 | 96 at 96 Hz, 104 at 100 and 104, 113 at 109, 114 and 120; and 125 at 120 a moment before. Never 100, 109 or 120 |

The 104 Hz for 100 Hz of 2026-11-25 is this: twelve samples for a period of twelve and a
half. It is how fine the figure can be at that time base and not a miscount.

`fnlink.py frequency FOLDER` (from 2026-12-10) gives a finer one from the records that
`scope` saved: it places each rising crossing of the record's middle level between its two
samples and counts the periods from the first crossing to the last. A record with fewer
than two periods gives none, and neither does one whose periods differ by more than
20 %. No records were kept of the six frequencies of the table above. On records that
were: 5000.3 Hz on CH1 of the charge pump of 2026-12-09 (the generator at 5 kHz, 2 µs a
sample, where one sample in a period is 50 Hz), and 100.04 Hz and 100.01 Hz on the two
channels of the LED's curve of 2026-12-01 (the generator at 100 Hz, 80 µs a sample, where
one sample is 0.8 Hz). The generator's own frequency was not measured with another
instrument in those two sessions. `test/test_frequency.py` has those figures, and sines
built at 96 to 120 Hz and 0.8 ms a sample, each read within 0.05 Hz.

## `--calibration-twice` and `--boxes-reset` on the unit

The image before with those two options (`0954d4fa...c341`, 758816 bytes, as in
`reference/APP_2C53T_V1.2.0_link_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys_meter_stack_calibration_twice_boxes_reset.json`),
the unit's twenty-third update. The log is in
[`sessions/2026-12-04_calibration_twice_boxes`](../sessions/2026-12-04_calibration_twice_boxes).
AUTO was held only in the multimeter and in the generator, where stock's handler does
nothing with it. It was not held in the oscilloscope, and no calibration was started.

| | Expected | On the unit |
|---|---|---|
| `fnlink.py info` after flashing | patch 9 and a `keys` line for each of the two | so |
| `fnlink.py verify` after flashing, and at the end | `MATCH` | `MATCH`, both times |
| Settings and calibration page | the same as before flashing | no dump was taken just before flashing: the step was skipped. Against the dump of the end of the session of `--meter-stack`: the calibration table identical, 4 bytes of the settings not. After flashing and at the end: `SAME     the two dumps are identical` |
| The counts of `fnlink.py press` after flashing | none kept back, none let through, the boxes never emptied | so |
| AUTO held in the multimeter, by hand: once; once more; twice in a row | one more kept back; one more; one more and one let through | two more; one more; one more and one let through |
| The click | not known | none at the first two steps; it sounded at the third |
| The multimeter's line of `fnlink.py status` | the same after the one let through | the same after each |
| AUTO held in the generator, by hand: once; twice in a row | one more kept back; one more and one let through | two more; one more and none let through. The generator's line the same after each |
| DC volts, the generator on the leads (a sine of 120 Hz, 3.0 V): the reading and the boxes | 1.5 V; the boxes with what the connection left | 1.5052 V; MAX 1.9520 V, MEAN 307.40 mV, MIN -1.3372 V |
| The red clip off the lead, five seconds | the boxes as they were | the same three |
| SAVE, pressed once | the boxes start again; emptied once | three seconds later MAX 72.600 mV, MEAN 9.3500 mV, MIN -53.900 mV; `boxes        emptied 1 since power-on` |
| The clip on again, five seconds | MAX up again | MAX 1.6333 V, MEAN 722.55 mV, MIN -188.20 mV |
| The clip off; `fnlink.py boxes` | emptied a second time; the reading in the three | `boxes        MAX, MEAN and MIN emptied (2 since power-on)`; MAX, MEAN and MIN -0.0171 V |
| `fnlink.py boxes` in the generator | refused; the count as it was | `mode         3 (signal generator): the boxes are the multimeter's, nothing was done`; 2 |
| `press generator`, `press scope`, `press meter` | sent; modes 3, 2 and 1 | so; `sent         3 since power-on` |
| `fnlink.py tasks` and the header under the multimeter's stack | eight tasks; `dvom_RX` with 768 bytes; `08 03 00 80`; the timer task no deeper than with the image before | so; `Tmr Svc` 320 deep and 192 never reached, the figures of the image before; `dvom_RX` 492 deep |

Three of the five counts of AUTO held are not the expected ones: two more kept back where
one hold was asked for, in the multimeter and in the generator, and no key let through
where two in a row were asked for in the generator. Nothing recorded the keyboard during
those steps, so which presses the scan saw is not known. In emulation, with stock's scan
and the same image, in modes 1 and 3: a hold of 2 s and one of 6 s are kept back once
each; of two holds whose 70th scans are no more than 3 s apart the second is let through;
two further apart are both kept back; and a press shorter than 0.7 s beside a hold gives
one kept back and AUTO's short code.

The three gestures were then done again with `fnlink.py watch` reading the scan's eighteen
bytes about every 2 ms, and the link's own bytes read after each (`0x20037A74`: the tick
of the last one kept back, the mode it waits in, the two counts and the boxes' count):

| | Expected | On the unit |
|---|---|---|
| Before | | `kept back 7, let through 1`; `18 c7 0c 00 03 07 01 02` |
| AUTO held once in the multimeter | one more kept back | `kept back 8, let through 1`; `fc fb 16 00 01 08 01 02`. 256 changes of the scan's bytes, 255 of them in 3.071 s |
| `press generator`, and AUTO held once, the first key in that mode | one more kept back | `kept back 9, let through 1`; `14 de 17 00 03 09 01 02`. 326 changes, 325 of them in 3.478 s |
| AUTO held twice in a row in the generator | one more kept back and one let through; the generator's line the same | `kept back 10, let through 2`; `ec 8c 18 00 00 0a 02 02`, the mode it waits in back to 0; the generator's line the same. 256 changes, 255 of them in 3.670 s, the longest gap between two 1.128 s |
| `press meter`; the counts | sent | `mode         1 (multimeter), from 3`; `sent         5 since power-on`; the boxes' count 2 |

So recorded, the three gave the expected counts, and the counts of the first run stay
unexplained. In the whole session two keys were let through, each at a step where two in
a row were asked for.

## The files of the three recorded holds, and a window for the second

The owner sent the three files `watch` wrote (they are now in the session's directory). In
them, AUTO's count goes up one every 10 ms from the key going down:

| | On the unit |
|---|---|
| One hold in the multimeter (kept back) | down for 3.07 s; the count at 255 from 2.54 s on; the click's counter 0 throughout |
| One hold in the generator (kept back) | down for 3.48 s; the same; the word of the keys read 0 for about 2 ms before many of the scans |
| Two holds in the generator | the first down for 1.48 s, to a count of 148, no click; 1.13 s with no key; the second for 1.06 s, to 106, with the click's counter 1 to 10 from the count of 71 to that of 80 |

In the third, the count of 70, at which stock has the held key, is at 2903 ms for the first
hold and at 5513 ms for the second: 2.61 s apart, with 3 s allowed. And after a hold of
3.07 s a second one cannot be within 3 s of the first at all. `--calibration-window` is
for that: it makes the 3 s a number from 3 to 9.

## The keys of a second list, pressed by hand before any image had them

Read-only, with the image above: `fnlink.py keys --guide` said which key to press and
logged the bytes that changed, the link staying under the panels. Nothing was connected.
The logs are in [`sessions/2026-12-04_panel_keys`](../sessions/2026-12-04_panel_keys).
Both channels were on throughout (`ms[0x14]` 3), which is not what the plan had assumed;
the sequences ran all the same and left the 56 bytes of the oscilloscope's state as they
were before the first.

| Keys | Expected, from stock's handlers run in emulation | On the unit |
|---|---|---|
| CH1 | mode 9, `ms[0xF69]` 1, `ms[0xF6A]` 3 | so |
| down, three times, and a fourth | `ms[0xF6B]` 1, 2, 3; then nothing | so |
| the blue key twice on rows 1, 2 and 3 | `ms[6]`, `ms[0]` and `ms[0xA]`, each changed and put back | so: `00>01>00`, `01>00>01`, `00>01>00` |
| MENU | the four bytes from the mode back to `02 00 00 00` | so |
| CH1's panel, the blue key on row 0, twice | CH1 off: `ms[0x14]` 3 to 2, `ms[0x15]` `02` to `12`, the trigger's channel `ms[0x16]` to 1, bit 7 of the arrows' byte set. On: `ms[0x14]` 3, `ms[0x15]` `02`, the other two left | so |
| CH2's panel, the blue key on row 0 | CH2 off: `ms[0x14]` 3 to 1, `ms[0x15]` 2 to 1, and back | so, four times each way, in two logs |
| CH2's panel with CH2 off: down, up | nothing: the panel has one row | nothing |
| TRIGGER; the blue key three times | `ms[0xF6A]` 5; `ms[0x17]` 1 to 2, to 0, to 1 | so |
| down; the blue key twice | row 1; `ms[0x18]` 0 to 1 and back | so |
| a second down, with both channels on | row 2 | so |
| a second down, with CH2 off | nothing | nothing |
| In the generator, the blue key held, twice | `ms[0xE58]` 1 to 0, and 0 to 1 | so: `01>00` and `00>01`, the rest of the generator's block the same |

Not pressed here: the blue key on row 2 of the trigger's panel (its channel; in the log of
2026-11-30 it changed it), and anything on rows 1 and 2 of CH2's panel. After CH1 was
switched off and on, the trigger's channel and the arrows' bit were on CH2; at the start
of the next log, 58 s after that one ended, both read 0 again, and nothing was logging in
between.
