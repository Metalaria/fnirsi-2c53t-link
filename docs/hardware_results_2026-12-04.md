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
