# On the unit, 2026-12-11: the keys counted, a host's lock, the generator off at power-on

Same unit. It was flashed with the image built with every option of the tree at
`27cacb07`, `8d89bf63...6b73`, 759468 bytes: the one of 2026-12-10 with `--key-watch` and
`--generator-off-at-start`. `fnlink.py verify` read the 759468 bytes back and they were
the image's. The calibration table of the settings page was the same before and after.
The logs are in [`sessions/2026-12-11_key_watch`](../sessions/2026-12-11_key_watch), and
`test/test_sweep.py` checks the figures below against them. Nothing was on the
instrument but the USB cable.

The image is 368 bytes longer than the one it replaced and ends in the same 2048-byte
page of the flash, `0x080C0000`.

## The flash size register

`info` gave `1024 KB by the MCU's own register`: the half-word at `0x1FFFF7E0` is
`0x0400`. It had not been read on the unit: `READ` serves the flash and the RAM only. With
the bootloader's code as read on [2026-12-10](hardware_results_2026-12-10.md), which takes
the size less `0x7000` as the application's room, that is 1019904 bytes.

## The generator's output at power-on

The unit was started three times with the image. Twice the saved page was read after
the start, and it had the output saved as on:

| Start | The output in RAM afterwards (`0x20000F50`) | The output in the saved page (`0x08006024`) |
|---|---|---|
| the first after flashing | 0 | 1 |
| after a power-off in the oscilloscope, where the byte in RAM was 0 | 0 | not read |
| after a power-off in the generator with the output on (RAM read 1 before it) | 0 | 1 |

The other bytes came back as saved every time: waveform 1, 5000 Hz, duty 50, amplitude 30.
Before flashing, with the image of the day before, the same reads gave 1 and 1.
Whether the clips have a signal at power-on was not measured: nothing was on them.

## The keys counted

`keyboard` prints the counts the image keeps of the keys stock's scan found on the
keyboard. What it printed, in order:

| Log | Found | power | MOVE | left | right | blue | MENU held | blue held | Dropped under a lock |
|---|---|---|---|---|---|---|---|---|---|
| `keyboard_1`, 108 s after the first start | 3 | | | | 1 | 1 | 1 | | 0 |
| `keyboard_2`, `keyboard_3` | 3 | | | | 1 | 1 | 1 | | 0 |
| `keyboard_4` | 10 | | 5 | | 3 | 1 | 1 | | 6 |
| `keyboard_5`, after a power-off and on | 17 | 1 | 6 | 1 | 5 | 2 | 2 | | 7 |
| `lapse_before`, after another | 25 | 2 | 6 | 1 | 7 | 4 | 4 | 1 | 7 |
| `lapse_after` | 27 | 2 | 7 | 2 | 7 | 4 | 4 | 1 | 8 |

- **A key a host orders is not counted.** `press right` and `press left` between
  `keyboard_2` and `keyboard_3` changed nothing.
- **The counts outlive a power-off.** They went on from 10 and from 17 across the two.
- **The power key is counted once for a power-off and the power-on after it**, both times.
  Which of the two presses it is was not looked at.
- **MENU held, the right arrow and the blue key come together, once for each time the
  unit was taken to a mode.** `keyboard_1` has one of each, with the unit in the
  oscilloscope 108 s after its first start. `keyboard_5`, in the oscilloscope after the
  next start, has one more of MENU held and of the blue key and two more of the right
  arrow, one of them the step's. `lapse_before` has two more of MENU held and of the blue
  key and two of the right arrow: the unit had been taken to the generator and, after
  the third start, to the oscilloscope. MENU held is the screen of the modes.
- **The blue key held is code 23.** It was found once, between `keyboard_5` and
  `lapse_before`, where the owner turned the generator's output on and the output's byte
  in RAM read 1 afterwards. In the code it is entry 23 of the key table that turns the
  output off and on.
- With those, every count of the last row is the sum of what the steps asked to press
  and the three keys found between `lock_1` and `keyboard_4` (below).

The six keys that were to be pressed by hand between `keyboard_1` and `keyboard_2` were
not pressed: the two logs are equal.

## The lock

- **Under it the keys are dropped and counted.** `lock --seconds 30` with MOVE pressed
  three times and the right arrow once ended with `4 keys were dropped under it`, MOVE 3
  and right 1.
- **The power key is not dropped.** With `lock --seconds 60` standing, MOVE was pressed
  once and then the power key: the unit went off (the tool's next request failed with
  `device offline`), and the count of keys dropped went up by one, not two.
- **It ends by itself when the host stops asking.** With `lock --seconds 60` running,
  MOVE was pressed once; the tool was killed, so that nothing took the lock off; six
  seconds or more later the left arrow was pressed once. Between the two `lapse` logs
  MOVE and left went up by one each and the keys dropped by one, where a lock still
  standing would have dropped both.

A first try of that last step is not evidence of anything: between `lock_1` and
`keyboard_4` the counts say MOVE twice and the right arrow once, two of the three dropped,
which is not what the step asked to press, and what was pressed was not written down.

## Not done

- The lock with a key ordered by the host while it stands, the lock when the link
  leaves the bus, and its end at a restart apart from its end by time (the keys pressed
  after the power-off under it were pressed more than 3 s after the tool's last
  request): in emulation only.
- A count that reaches 255.
- The signal on the generator's clips at power-on.
