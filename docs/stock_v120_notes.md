# Stock V1.2.0 notes

The facts about FNIRSI's stock firmware that `link.c` and the builder rely on, and how
each one was established. Addresses are absolute (the application is linked at
`0x08007000`).

Evidence labels:

- **code**: read from the disassembly of the image.
- **emu**: exercised by running the image's own code in the Unicorn harness (`test/`).
- **unit**: seen on one retail unit, from the host side, without writing to it.
- **ram**: read out of the unit's RAM over the link (`fnlink.py read`) and compared with a
  photograph of its screen at that moment, or with a setting changed between two readings.

Since 2026-11-23 the patch has run on one unit; what that showed is in
[`hardware_results_2026-11-23.md`](hardware_results_2026-11-23.md) and
[`hardware_results_2026-11-24.md`](hardware_results_2026-11-24.md), and the decoded meter and
scope formats are in [`formats.md`](formats.md). The labels below are as they were when
each fact was established.

## Image

| | |
|---|---|
| File | `APP_2C53T_V1.2.0_251015.bin` |
| sha256 | `a17c5c35c97bb898f15672a1747bc1041d8ed507c16999ddba0d1e4e2ec0c760` |
| Size | 751,232 B (`0xB7680`), ends at `0x080BE680` |
| Initial SP | `0x20036F90` |
| `.data` | compressed; unpacked by the scatter-load code at `0x0800718C` (done at `0x080072F0`) |
| MCU | Artery AT32F403A, FPGA Gowin GW1N-UV2 |

The initial RAM contents used by the tests are obtained by running that scatter-load code
in the emulator, not by decompressing by hand. (emu)

## System mode

One byte at `0x20001060` (state base `0x200000F8` + `0xF68`). (code)

| Value | Meaning |
|---|---|
| 0 | The screen where the mode is chosen. Its OK key stores the row plus one as the mode (`0x0800BD90`: `ldrb r0, [ms, #0xf69]; adds r1, r0, #1; strb r1, [ms, #0xf68]`), and the unit's four rows are Multimeter, Oscilloscope, Signal generator, Settings. Read on the unit with patch 7, whose link stays there for a host that asks: `watch` showed 1, then 0 on that screen, then 2 (2026-12-02). (code; the rows and the 0, unit) |
| 1 | Multimeter (enables USART2). Seen on the unit: meter frames flow in mode 1. |
| 2 | Oscilloscope. Seen on the unit: scope records flow in mode 2. |
| 3 | Signal generator: the third row of the screen of the modes, by the row plus one above. The routine that draws the generator's list of waveforms returns unless the mode is 3 (`0x080107D2`). (code) |
| 4 | Settings. Stock disconnects USB on storing it (`0x0800BF08`). |
| 5 | Stored over mode 2 by a routine that does nothing in any other mode (`0x0800E638`: `cmp #2; bxne lr; movs r1, #5; strb`), which is entry 20 of the key table at `0x08046548`, and from where the routines that enter modes 1, 2 and 3 come back by clearing `ms[0xE12]` to `ms[0xE1C]`. Not seen on the unit: with a link that stays there (patch 7 on), CH1, CH2, TRIGGER, PRM and MENU in the oscilloscope all gave 9 (2026-12-03). Which key entry 20 is, is not known. (code) |
| 6 | Stored at `0x0800C38C`, in the OK key's routine, when `ms[0xE1B]` is not 0. Not characterised. |
| 7 | USB Sharing: full-screen image `3:/System file/87.jpg`, mass storage, no measuring. Stored in one place: the fifth row of the settings screen's OK key (`0x0800C56C`, case 4 of the `tbh` at `0x0800BEB8`). |
| 8 | Set at power-on when the settings page does not start with `0x55` (code, `0x0802CD9A`): a first start. Its up and down keys step the language byte. Not seen on the unit. |
| 9 | The oscilloscope with a panel or its menu up. Four key handlers, entries 2, 5, 6 and 7 of the key table at `0x08046548`, store one word over the mode and the three bytes after it, `0x000N0109` with N 3, 5, 2 and 4 (`0x0800D03C`, `0x0800D456`, `0x0800D580`, `0x0800D728`: `movw #0x109; movt #N; str.w [ms, #0xf68]`), each followed by a 1 in `ms[0x355]`: the mode 9, `ms[0xF69]` 1 and `ms[0xF6A]` N. A fifth place stores the byte alone (`0x0800A01E`, in entry 9's handler, which switches on the mode with a `tbb` at `0x08009FFC`). Read on the unit with patch 8, whose link stays there for a host that asks (2026-12-03, [`hardware_results_2026-12-03.md`](hardware_results_2026-12-03.md)): the four bytes from the mode were `09 01 03 00` after CH1, `09 01 04 00` after CH2, `09 01 05 00` after TRIGGER, `09 01 02 00` after PRM, and `09 00 00 00` after MENU with nothing up, which is the byte store; MENU brought `02 00 00 00` back each time. So entries 2, 7, 5 and 6 are CH1, CH2, TRIGGER and PRM. Before that the link was lost in this mode: after CH1, CH2, TRIGGER or PRM and once at MENU up to patch 6 (2026-11-26, 2026-11-30), and at CH1 with patch 7, which held the bus in 0 and 5 (2026-12-02). (code; the bytes and the keys, unit) |
| 10 | Stored at `0x0801C848`, after `0xFF` in `ms[0xE10]`. Not characterised. |
| 11, 12 | Stored at `0x0800C340` and `0x0800C1DC`, each after a call to `0x08012908` made with the mode at 5 for its duration. Not characterised. |
| bit 7 | Set over whatever the mode is at `0x08009EA6` and taken off at `0x08009DA2`. Not characterised. |

At start-up the mode is the byte `ms[0xF64]` when that is not 0 (`0x0802DF50`: `ldrb r0,
[ms, #0xf64]; cbz; strb r0, [ms, #0xf68]`). (code)

A search for where the mode is stored has to take words as well as bytes, and any register
as the base: the first one made here (2026-12-02) looked for byte stores and missed the
four of mode 9, which is how patch 7 came to hold the link in 5 and not under a panel.

The OK key's routine dispatches on this byte with a table of ten entries (`tbh` at
`0x0800BD78`; its case 4 is the settings screen, where `--languages` hooks the Language
row), and two more routines do the same (`0x0800B20E`, `0x0800B7E2`). (code)

USB Sharing is modal. On the unit, the drive exists only while that image is shown, and
with USB Sharing off the host sees no device. (unit)

## USB

Stock uses Artery's usbd core. (code, emu)

- `usbd_core_type` at `0x20002B24`: USB registers `+0`, class handler `+4`, descriptor
  handler `+8`, IN endpoints from `+0x0C`, OUT endpoints from `+0x10C` (0x20 bytes each),
  setup packet `+0x20C`, EP0 state `+0x220`, connection state `+0x224`.
- Stock's mass-storage class table at `0x20000030`, descriptor table at `0x20000058`.
- USB interrupt: vector 36 at `0x08007090`, handler `0x0802E8E5`, core address hard-coded.
- `usbd_ept_open(udev, addr, type)` `0x08040B24` (max packet fixed at 64),
  `usbd_ept_close` `0x08040874`, `usbd_ept_send(udev, addr, buf, len)` `0x08040EB4`.
- The peripheral is initialised at boot (`0x0802CB86` onwards) and then left
  disconnected. Stock connects only at `0x080106B6`, when the mode is 7. (The
  initialisation itself clears the two bits a connect clears, `0x0802CBD8` to `0x0802CBE6`,
  and sets them again in the seven instructions that follow, to `0x0802CBF8`.)
- Stock disconnects in five places and connects in the one above: seven places load the
  address of the USB control register, the seventh being the initialisation. The five:
  on storing mode 4 (`0x0800BF0E`), always; in the routines that enter modes 1, 2 and 3
  (`0x0800E336`, `0x0800E49C`, `0x0800E5BA`), each of which switches on the mode it comes
  from with a `tbb` and reaches its disconnect from mode 7 only (the tables at
  `0x0800E30C`, `0x0800E3FC` and `0x0800E50C`); and at the start of `0x080293BC`.
- `0x080293BC` is the routine that writes the settings page (the flash keys at
  `0x08029A4E`). It does not return: it ends by writing bit 9 to GPIOC's clear register
  (`0x08029D2E`; PC9 is the power hold in OpenScope-2C53T's pinout) and calling
  `0x0803B070`. Four places call it: with `0x55` from `0x08009F8C` and `0x08009FE2`, and from
  `0x0804072E` after a count passes 900, 1800 or 3600; and with 0 from `0x0800CB4A`, where
  the seventh row of the settings screen leads when `ms[0xF6B]` is 0.
- A change of mode among 1, 2 and 3 goes through mode 0 and none of those places. The link
  re-enumerated at every such change up to patch 6 because it left the bus itself in mode 0,
  and still does for a host that does not set bit 3 of `STREAM`'s mask.

The unpatched image enumerates in the harness as `2e3c:5720` "AT32 Mass Storage", which is
what Windows reports for the real unit (`VID_2E3C&PID_5720`, `REV_0200`). (emu, unit)

That is why the link is a second class behind the same core: the cave swaps the two
pointers at `0x20002B28` and `0x20002B2C` while a measurement mode is active and gives
them back otherwise.

## Settings and calibration page

- `0x08006000`-`0x080067FF`, below the application. (code)
- The settings-save function `0x080293BC` erases and reprograms it from RAM tables at
  `0x20000358`-`0x2000044A`. (code)
- The factory bootloader's update path does not touch it (see below). (code)

The patch never writes flash. `fnlink.py dump-cal` reads this page out over the link, with
the bootloader's flag page after it (4 KB in all).

What is where in those 4 KB. The structure is OpenScope-2C53T's reading of stock's code
(`reverse_engineering/analysis_v120/factory_cal_truth_2026-08-14.md`): 304 bytes, a signature
and the user settings first, the calibration table from `0x38`. What this unit adds (unit),
from two dumps a day apart with stock saving settings in between:

| Offset | Content | Between the two dumps |
|---|---|---|
| `0x000`-`0x037` | signature and user settings | 18 bytes changed, within `0x003`-`0x016` and `0x025`-`0x02E` (scope and generator settings had been changed) |
| `0x038`-`0x12F` | calibration table | identical |
| `0x130`-`0x1FF` | not part of the structure | all 168 bytes of `0x140`-`0x1E7` went from `0xFF` to zeros and a few RGB565 pixel values |
| `0x200`-`0x7FF` | never programmed | `0xFF` |
| `0x800`-`0xFFF` | bootloader flag page | identical |

Stock programs 512 bytes on every save although its structure is 304: the rest is whatever
its staging buffer holds. That buffer is a block of 512 bytes the saver takes from the heap
(`0x080293F4`: `mov.w r0, #512; bl 0x803acfc`), the same allocator the display task takes
its band buffers from (`0x08010EA4`), so what it holds past the structure is what an
earlier block there left. On this unit (ram) the 168 bytes were found, all of them, at
`0x2002AD40`, which is `0x2002AC00` plus `0x140`; in emulation the block came at another
address and the 304 bytes of the structure were the only ones written to it. The structure ends before them, so
they carry nothing, but they make the sha256 of the page useless as a
fingerprint of a unit's calibration. `fnlink.py dump-cal` therefore also prints the sha256 of
the table alone, and `fnlink.py cal-info A B` says in which of these regions two dumps differ.

How those 512 bytes get to the flash (emulation of `0x080293BC` on the unmodified image,
with the page and the RAM marked; 2026-12-11). The routine reads the whole page first,
1024 half-words from `0x08006000` to `0x080067FE`, into a buffer of 2048 bytes at
`0x200022C8`; it erases the page (`0x40022014` = `0x08006000`, one erase); and it programs
1024 half-words, through `0x08035AFC`: the first 512 bytes are the new ones and the other
1536 are the page's own as read. That is why `0x200`-`0x7FF` stays `0xFF` on the unit
while the routine programs the whole page every time.

### The multimeter's three boxes (code and emulation)

One routine draws them, `0x0801CAB0`, and the display task calls it in one place,
`0x08010F0A`, in a function of its own (`0x08010E70`) that does nothing unless the mode is
1: it sets the band to (10, 184, 300, 52), takes a buffer of that many pixels from the heap
(`0x0803ACFC`; with none it leaves), clears it, calls the routine and does not use what it
returns (`0x08010F0E` follows). So the place is painted whole, as one band, at each call. The routine first calls `0x0801FFCC` with (10, 184, 300, 52), a
pointer into the image (`0x0804DE88`) and `0xFFFF`: the frame of the three boxes. Then, for
each box: its label from the table at `0x0804C3D8` (Chinese or MAX, MEAN, MIN) by the text
routine in a box of 100 x 20, the 20 px font (`0x20001144`) and colour `0x6BB0`; and, if
the box's float is finite and its decimals are 0 to 4, its value: `0x08045D70` makes the
float a double, `0x080073B4` formats it into `0x20008360` with one of `%.0f%s` to `%.4f%s`
(table at `0x0804C3F0`, by the decimals) and the unit's text (table at `0x0804C404`, by
the box's unit code), and the text routine draws that under the label in white. Painted in
emulation over a whole-screen band with RAM of the unit, the frame, the three labels and the
three values come out in those places. With that RAM the routine goes 492 bytes under its
caller's stack pointer.

On the unit: the place is painted 5.99 times a second, the meter chip's frames coming at
6.04 (2026-12-12, counted by the image of `--meter-trend` and by `fnlink.py meter`). In
Automatic the three boxes have their labels and no values, with a reading on the screen:
with 1.5050 V on 2026-11-30 (`sessions/2026-11-30_acv_pairs/automatic_400hz_status.txt`,
the three floats NaN) and with 1.50 V on 2026-12-12 (the owner's photograph). With HOLD on
the place is not painted: one paint after the key and none in the 10 s after it, and
painted again at once with HOLD off (2026-12-12, `sessions/2026-12-12_meter_trend/paces_hold_prm.txt`).

`--meter-trend` puts the image's own routine at that one call (README).

### Up and down in the multimeter, and PRM's number (code, emulation and the unit)

Stock's handlers of up (`0x0800A148`) and of down (`0x0800A900`) go by the mode through a
table, and in the multimeter (`0x0800A17A`, `0x0800A932`) they look at two bytes, the
menu's entry `ms[0xF2D]` and `ms[0xF5D]`:

```
0800a17a: ldrb.w r0, [r5, #0xf2d]; ldrb.w r1, [r5, #0xf5d]
0800a182: cmp r0, #5; and.w r0, r1, #0xf0; it eq; cmpeq r0, #0xb0
0800a18c: beq.w 0x800a3ca                 entry 5 and the high four bits at 0xB
0800a190: cmp r0, #0xb0; itt ne; movne r0, #0; strbne.w r0, [r5, #0xf5d]
0800a19a: b.n 0x800a8ca                   out
0800a3ca: ... movw r3, #0x508; strh r3, [0x20002D54] ...   to the queue at [0x20002D74]
```

Down is the same with `0x509` (`0x0800ABA4`). So with the high four bits of `ms[0xF5D]`
not `0xB` the two keys store 0 in it and do nothing else; with `0xB` there and the menu
not on its entry 5 they do nothing; with `0xB` there and the menu on entry 5 they send a
command. Run in emulation over those cases, the handlers change that one byte or none,
and get to `0x0800A3CA` and `0x0800ABA4` in the last. Twenty-one instructions of the
image store that byte, these two among them; what puts `0xB` in it, and what the command
does, were not read. With 0 in it, as it is in the RAM of the unit that the tests run on
and as it read on the unit on 2026-12-12 before the two keys were first ordered,
up and down change nothing of stock's: that is what `--meter-trend` goes by to take the
two as orders.

PRM's number on the unit (2026-12-12, DC voltage, the leads in the air): the screen has
`REF` at its top left and the difference in mV, with 4 decimals under 10 mV (`-1.8000`)
and with 3 from there (`-10.700`); the unit's code is 0 and the decimals' byte 4 or 3 to
match (`sessions/2026-12-12_meter_trend/prm_decimals.txt` and the owner's video).

### Factory Reset (code and emulation; not done on the unit)

In Settings (mode 4) the seventh setting is Factory Reset. Stock's handler of the blue
key (`0x0800BD60`; mode 4 at `0x0800BE86`) does nothing past level 1, takes the low four
bits of `ms[0xF6A]` as the setting and puts the level one up. Then:

```
0800bea4: it eq; cmpeq r1, #1; beq.w 0x800c346   the seventh setting, from the list:
0800c346: movs r0, #1; strb.w r0, [r5, #0xf6b]    its options open with the cursor on the second
0800beac: cmp r1, #2; bne.w 0x800c58a             from among the options only:
0800beb8: tbh [pc, r0, lsl #1]                    by the setting; the seventh to 0x800c57a
0800c57a: ldrb.w r0, [r5, #0xf6b]; cmp r0, #0
0800c580: beq.w 0x800cb48                         the first option
0800c584: movs r0, #0 ... strb.w r0, [r5, #0xf69] the second: back to the list
0800cb48: movs r0, #0; bl 0x80293bc               the settings saver, with 0
```

Run in emulation from each of the 56 places the cursor can be given (two levels, seven
settings, four options), the handler reaches the saver from that one alone, with
`r0 = 0`. Up and down among the two options (handlers `0x0800A148` and `0x0800A900`) stop
at the first and at the second. So by the keys: the blue key on Factory Reset, up, and
the blue key.

What the saver does with 0 that it does not with `0x55` (emulation, RAM writes logged).
Before it stages the page it writes stock's defaults into the state, 23 stores, at
`ms[0x00..0x0B]`, `0x14`, `0x16..0x18`, `0x1A..0x1D`, `0x2D`, `0x34..0x35`, `0x3C`, `0x48`,
`0x4C..0x4F`, `0x232..0x23A`, `0x354`, `0xE58..0xE61` but its two spare bytes (the
generator: output on, waveform 0, 1000 Hz, duty 50, amplitude 30) and `0xF60..0xF65`.
None of them is in the tables the saver takes the calibration from
(`0x20000358`-`0x2000044A`, which is `ms[0x260..0x352]`).
The page then gets `0xAA` in its first byte where a save puts `0x55`; with RAM that
already held the defaults, bytes `0x2C` and `0x31` were the only others to differ between
the two. And it switches the instrument off, as every save does.

At the next power-on (`0x0802CD9A`): with `0x55` the page is loaded; with `0xAA` mode 8,
the first-start screen, is stored and the page is loaded the same way, by the same
instructions; with anything else it branches to `0x0802D198`, a path that was not read.

`--reset-twice` asks twice for the blue key on that first option (README).

OpenScope-2C53T's work on this table (its PR #70 and the comments on it) reads it as 60
words from `0x038`, CH1 in the low half of each and CH2 in the high half, baselines in words
0 to 29 and uppers in 30 to 59, three banks of ten ranges each, and has found on one unit an
upper that does not fit in 12 bits. `fnlink.py cal-check FILE` reports, for a saved dump
and in those terms, the signature byte, how many values are 0, `0xFFFF` or above 4095 and
which ones by bank and range, and how many uppers are above their baseline; `fnlink.py
cal-ram FILE` reads stock's copy from `0x20000358` and says how many of its values are the
page's. Neither prints a value of the table. The layout is theirs and is not checked here
against stock's code.

## Multimeter

Meter chip on USART2, 9600 8N1. (code, emu)

- Interrupt handler `0x0802E7B4`, receive index `0x20004E10`, receive buffer `0x20004E11`.
- Data frame: 12 bytes starting `5A A5`. Echo of a command: 10 bytes starting `AA 55`.
- Transmit buffer `0x20000005` (function word at `0x20000008`), meter mode `0x20001025`,
  value `0x20001028`, semaphore `0x20002D7C`, task entry `0x0803DAC0`.

The AC frequency stock shows is the meter chip's: the task copies bytes 10 and 11 of the
frame, big-endian, into `ms[0xF3A]` when `ms[0xF36]` is 2 (`0x0803E37C`: `ldrh r0, [r6, #0xa];
rev r0, r0; lsrs r0, r0, #0x10; strh.w r0, [r7, #0xf3a]`). In the 4294 AC frames of five
sweeps of 2026-12-02 those two bytes are zero in 3606, every one a reading of 0.9505 V or
less, and not zero in 688, every one 1.0108 V or more (`test/test_sweep.py`). So the 0 Hz
that stock shows under about 1 V is what the chip sends, and nothing in this firmware
decides it. (code, unit) In a sweep of frequency at 1.05 V the same evening the two bytes
are within two hertz of the frequency set up to 1694 Hz, and zero from 2640 Hz up, where
the 2C53T's reading is itself under 1 V (0.9972 to 0.0514 V): that sweep does not say
whether the chip also stops at a frequency.

The end of the screen's routine (code, and run in emulation). `0x08015C70`, called from
`0x08010C1A`, draws the frequency only when `ms[0xF36]` is 2 and either `ms[0xF2D]` is 1 or
`ms[0xF2F]` is 1 with `ms[0xF2D]` at 0: `sprintf(buffer, "%d Hz", ms[0xF3A])` at
`0x080162D0` (format at `0x080163B8`) and the text routine at `0x080162F2`, in
(130, 68, 60, 16) with the 16 px font (`0x200010E4`), white, centred. The reading follows
at `0x0801635A`, in (40, 80, 240, 63) with the font at `0x200011D4` and colour `0x055F`:
when `ms[0xF35]` is 0 it is `ms[0xF30]`, a float, through one of `"%.0f"` to `"%.4f"` by
`ms[0xF34]` (nothing is formatted if that is over 4); otherwise one of the texts of the
table at `0x080163C0`, by `ms[0xF35]` less one: `AUTO`, `.OL`, a blank, `CAL`, `PAS`,
`Er1`, `Er2`, `Er3`. `--meter-ac-note` replaces the call at `0x080162F2`.

The `%f` of stock's `sprintf` reads the decimal point through the C library's locale block
at `0x20001260` (`0x08008300` returns its address), which is not part of the scatter-loaded
data: the start-up fills it later. On the unit, read over the link, `+4` is `0x080BE35D`
and `+12` is `0x080BE340`, a table in the image whose first word, 12, is the offset of the
`.`. An emulation that starts from the scatter-load alone has zeros there, and that
`sprintf` then reads address 0. (code, unit)

Meter state, from `0x20001020` (unit; details in `formats.md`): menu entry `+5`, function
`+6`, variant inside the entry `+14`, screen status `+13`, unit code `+16`, AC frequency `+18`,
HOLD flag `+20` (`0x20001034`), MAX / MEAN / MIN floats `+32`, `+36`, `+40`, their decimals
`+44..46` and unit codes `+50..52` (0 mV, 1 V, 5 nF, 9 °C, 10 µA).

How a frame becomes the number on the screen, and when that number is not the reading.
The USART handler resets its index at the twelfth byte and gives the semaphore
(`0x0802E89A`) if the byte at `0x2000000F` is `0x0A` and HOLD (`ms[0xF3C]`) is off: with
HOLD on the frame is dropped there. The task (`0x0803DAC0`) wakes on the semaphore. For a number it first stores the count of the four digits, as a
float, in `ms[0xF30]` (`0x0803DC24`), then the decimals in `ms[0xF34]`, then calls the C
library's `pow` (`0x080438E0`) and three conversions, and only then stores the count
divided into the reading (`0x0803E16A`): run in emulation on RAM of the unit, 4989
instructions lie between the two stores. So for a while in every frame `ms[0xF30]` is not
what the screen shows: 15.1 mV is 151.0. (code, emulation) On the unit the link copies the
state into each meter event at the first start-of-frame after the frame's last byte, so
within a millisecond of it. In the 32 413 events of the sessions of this repository (to
2026-12-03) that show a number of one count or more with decimals and no HOLD, the float
was the count in 18 444; in the 9 128 of them whose reading differs from the frame before,
it was the count in 5 187, the reading of the frame before in 1 502, the new reading in
2 434 and neither in 5 (`test/test_shown_value.py`). (unit) Anything that reads
`ms[0xF30]` from outside that task has to allow for it.

A new reading does not come with every frame: in six sweeps of 2026-12-02, where the
voltage kept changing, a frame came every 166 ms and a reading stayed for two frames most
often, in DC and in AC, and next most often for four in DC and three in AC (the same
test). (unit)

The handlers of left, right, AUTO and MOVE do not write `ms[0xF30]`: run on RAM of the
unit showing 9.199 V, each left it at 9.199. After one of them the float is still the
reading of the function before, until a frame of the new one has been worked out.
(emulation on the unit's RAM)

PRM in the multimeter is a reference (the screen's `REF`): its handler sets `ms[0xF3D]` to
1, copies the reading to `ms[0xF40]` and zeroes `ms[0xF30]`; pressed again, `ms[0xF3D]`
goes back to 0. With it on, the task's frame handling leaves in `ms[0xF30]` the reading
less the reference (`0x080098F2` reads the flag and the reference): on RAM of the unit
showing 9.199 V DC, PRM and then the same frame again left 0.0. (code, emulation on the
unit's RAM) On the unit, with 1.5064 V on the leads in DC volts, PRM put `ms[0xF3D]` to 1,
the unit code `ms[0xF38]` from 1 to 0 and the screen to mV, reading between -0.1000 and
-0.3000; PRM again put `ms[0xF3D]` back to 0 and the screen to 1.5064 V. (unit,
2026-12-04) A screen at zero with `ms[0xF3D]` set says nothing of the voltage on the
leads. The handler does all that only while the screen has a number, `ms[0xF35]` at 0:
with 1 or 2 there it leaves `ms[0xF3D]` as it was (emulation, `test/test_link_emu.py`).
On the unit, PRM ordered right after the function was set to DC volts, the line before
it reading `ms[0xF35]` at 1, left `ms[0xF3D]` at 0; ordered 3 s after, it set it, and
again cleared it. (unit, 2026-12-10)

The task's stack is the tightest of stock's, and with the reference on stock goes under
it. What the task has on its stack at its deepest is three things. It starts 8 bytes under
the end: the 17 words of a new task's saved context end there (stock's own creation, in
emulation). One frame takes it 280 bytes under that in every function logged, and with the
reference on, when `0x080098F2` adds a calculation in double precision, 304 in DC and AC
volts and the small currents and 320 in resistance and the large AC current (stock's code
on frames of `sessions/`, from the task's entry to the lowest the stack pointer goes:
`test/test_meter_stack.py`; 304 in capacitance too, on frames of the unit that are not in
`sessions/`. No frame of continuity, temperature or the large DC current was run with the
reference). And an interrupt that finds it there and ends in a change of task leaves 204
more: the 26 words the processor stacks with the floating-point state, and the 25 the port
saves, `r4` to `r11`, the return code and `s16` to `s31`. In RAM of the unit the context
the task has saved while it waits is those 51 words: nine that end in `0xFFFFFFED`,
sixteen, and a frame whose first is `0xE000ED04`. 8, 280 and 204 are 492: `fnlink.py tasks`
read 491 as the deepest ever on 2026-11-24 (the lowest word written has a zero in its low
byte, which counts as never reached) and 492 on 2026-12-04 before PRM was pressed. With
the reference they are 516 and 532, and the stack is 512. (code, emulation, unit)

Under the stack are the 8 bytes of the header of its own heap block (`0x20007830`: a
pointer, and the size with its top bit set). Stock's allocator reads a header only when
the block is freed, and stock has nothing that deletes a task: the count of deleted tasks
at `0x200062CC` is touched by the idle task's clean-up alone, the only caller of the
routine that frees a task's stack (`0x0803BD90`). Under the header is the end of the
control block of the task created before it, `dvom_TX`: its notification value at
`0x20007824`, its notification state at `0x20007828` and four bytes of padding. Stock
writes both where a task is created and touches the state in one place more,
`vTaskSuspend` (`0x0804182A`: if it reads 1 it stores 0); the value, nowhere else. So the
4 bytes of 516 fall on a word nothing reads. Of the 20 of 532, a register of `dvom_RX`
saved at `0x20007828` would come back changed if its low byte were 1 and `vTaskSuspend`
were called for `dvom_TX` while `dvom_RX` is held at that depth. (code)

On the unit, 2026-12-04 (`sessions/2026-12-04_meter_stack`). At the end of a session in
which the reference had been on once, in DC volts, the task's line read 511 deepest, 1
never reached. Later, with that line the same, the size in the header read `0x3FF00000`
and the 12 bytes under it were zero. The owner then followed a plan with the reference on
for three minutes in DC volts and three in resistance across 10 kOhm, reading the 24 bytes
every 20 s (the reference's flag was not read): none changed. After the unit was switched
off and on the size read `0x80000208` again, 520 bytes allocated. Then from a fresh start:
the size `0x80000208` and 332 deepest; PRM in DC volts, the state reading the reference
on; and at the first reading after it the size was `0x3FF00000` and the deepest 511, as in
the eight readings that followed over three minutes. So the 4 bytes of 516 have been seen
there, and what puts them there is the reference; the 20 of 532 have not been seen. None
of the link's code runs on that stack. (unit)

Stock allocates at start-up and never again: the allocator (`0x0803CC64`) is called from
the routines that create a queue, a timer and a task, and those from the one routine that
creates stock's seven queues, two timers and six tasks (`0x0802CBFC` to `0x0802CD72`),
from the timer module for its queue and from the scheduler for its two tasks. Its heap,
`0x20006340` to `0x20008338`, ends in one free block of 968 bytes, all zeros in eleven
dumps of the unit's RAM. `dvom_RX` is the last task that routine creates.
`build_link_image.py --meter-stack` changes the 128 words it is created with to 192
(`0x0802CD6C`, `movs r2, #0x80`): 768 bytes, 236 more than the 532. Nothing created before
it moves; its control block, the scheduler's two tasks and theirs are 256 bytes higher, and
712 bytes stay free. (code, emulation) On the unit, the same day: `tasks` listed the eight
where the emulation has them, `dvom_RX` with 768 bytes, IDLE at `0x20007BA0` and `Tmr Svc`
at `0x20007E08`, and the header read `0x80000308`. With the reference on in DC volts the
deepest went to 514 in three minutes, which is the 516: the lowest word written has zeros
in its two low bytes. The header did not change. In resistance across 10 kOhm, with the
reference on for three minutes more, it stayed at 514: with room to show it, the 532 was
not seen. (unit)

One kind of frame makes the task set the screen's status to 4, the text `CAL` of the
table above, and with it the menu entry `ms[0xF2D]` to 8, one past the eight of the menu
(`0x0803DD1C`). (code)

Buzzer. PC3 (EXTI line 3) carries the meter chip's own buzzer tone. Stock's handler at
`0x08009C10` turns the buzzer on at each edge (duty 10 to TMR11 C1DT, `0x40015434`) only in
the multimeter and with menu entry 0, or entry 2 with variant 2: Automatic and Continuity on
the unit. Every edge zeroes the tick counter `0x20002D67`, which the 10 ms tick advances while
the buzzer is on and which turns it off at 11, so the beep ends 100 to 110 ms after the last
edge; a key click uses the same counter. (code, emu, unit: see
[`hardware_results_2026-11-25.md`](hardware_results_2026-11-25.md))

Display digits: bytes 2 to 6 carry four 7-segment digits, each split across two bytes.
Digit `i` (0 to 3) is the high nibble of byte `2+i` together with the low nibble of byte
`3+i`. Within that 8-bit mask:

| Bit | `0x80` | `0x40` | `0x20` | `0x10` | `0x08` | `0x04` | `0x02` | `0x01` |
|---|---|---|---|---|---|---|---|---|
| Segment | a | f | e | decimal point | b | g | c | d |

The decimal point bit of digits 2 to 4 means "point in front of this digit". Byte 2 bit 4
is the minus sign and byte 2 bit 3 a leading "1" (they are the low-nibble side of byte 2,
which belongs to no digit). With no explicit point and byte 8 bit 7 set, the reading is in
the lowest range (`x.xxxx`). `decode_meter_frame` in `fnlink.py` is the reference.

Frames with known readings (from OpenScope's tests), used as decoder vectors:

| Frame | Reading |
|---|---|
| `5AA5C6F7EBEB0F000200014E` | 5.008 |
| `5AA546DECF4F0E0002000182` | 4.994 |
| `5AA54ECE8FEA0F008200017F` | 1.4978 |
| `5AA5A5ADED9F0F0002000031` | 228.3 |
| `5AA5E42E6325070000000000` | "Auto" |

Unit and prefix: decoded on hardware, see [`formats.md`](formats.md).

## Oscilloscope

- `fpga` FreeRTOS task, entry `0x0803E454`, one function with the SPI3 command byte at
  `[sp+0x36]`. (code, emu)
- Commands 4 and 5 read 1026 bytes (2 discarded) into CH1 `0x200006A8` and CH2
  `0x20000AA8`, 1024 samples each, and apply the calibration in place. (code, emu)
- Every command handler returns to `0x0803E498` or `0x0803E49A`. Nothing branches into
  `0x0803E49C`-`0x0803E4A2`, which is what makes the 4-byte hook at `0x0803E49A` safe.
  (code; the patched task is compared with stock's in the tests)
- The 301-point display traces are at state `+0x356` and `+0x483`. The file
  `Screenshot simple file/1.bin` (607 B) is 301 CH1 points, about 300 CH2 points and 6
  trailing bytes. (unit, code)

Scaling of the 1024-sample records to volts and seconds: established on hardware, see
[`formats.md`](formats.md).

Stock's own measurements (ram). Three blocks, each with twelve 32-bit words for CH1 followed
by twelve for CH2, in the units the screen's measurement boxes are computed from:

| Block | Address | Content |
|---|---|---|
| last acquisition | `0x20000148` | as measured on the newest record |
| averaged | `0x200001A8` | a running average of the block above |
| shown | `0x20000208` | what the screen shows: the averaged block while running, the last acquisition once stopped |

| Word | Content | Unit |
|---|---|---|
| 0 | frequency | Hz |
| 1 | period | ns |
| 2, 3 | positive and negative duty cycle | 0.01 % |
| 4, 5 | positive and negative pulse width | ns |
| 6, 7, 8 | Vmax, Vmin, Vpp | µV, signed (Vmin goes below zero) |
| 9 | a second amplitude, equal to Vpp or a few mV under it; stock labels it "Amp:" | µV |
| 6–11, probe at X10 | the six voltages carry the factor themselves: with the setting at X10 and the same wave, 3030400, -20800, 3051200, 3040000, 2108800 and 1490400 (2026-11-26; words 6 to 8 also on 2026-11-25) | µV |
| 10, 11 | what stock labels "Vrms:" and "Avg:". With a square from about 0 to 304 mV at about 50 %, 208000 to 209500 and 147833 to 148000 in four readings, and 208.0 to 212.0 mV and 144.0 to 148.0 mV under those labels on three screens, none of them of an acquisition that was also read (2026-11-26) | µV |

Compared with photographs of two stopped screens: 40232 with "40.23KHz", 6451 with "64.51%",
114000 with "114.0mV"; and, on another day's wave, 50176 with "50.18KHz", 5050 with
"50.50%", 220000 with "220.0mV". While stopped the shown block does not change. The running
flag is scope state `+46` (`0x20000126`). CH2's twelve words follow the same layout: with the
generator's 50 kHz square wave on CH2 alone they read 50 kHz, 20 µs, 49.39 % and 329 mV peak
to peak at 50 mV per division, and 345 mV at 100 mV per division, where the record itself
gives 344 mV (2026-11-25). With a channel off its words hold a frequency and its period (0 Hz,
tens of Hz, or about 1.7 MHz) and a few millivolts. Outside the oscilloscope mode the shown
block is all zeros.

The code that prints them (it loads the table of labels at `0x0801BB8A`; code) takes word
*i* of the shown block, CH1's from `ms+0x110` and CH2's from `ms+0x140`, and prints it after
label *i* of a table at `0x0804BF28` (twelve pointers for English, then twelve for Chinese,
which is the row used when the language byte `ms[0xF60]` is 1, `0x0801B9B0`: `Freq:`, `Peri:`,
`Duty+:`, `Duty-:`, `Wid+:`, `Wid-:`, `Vmax:`, `Vmin:`, `Vp-p:`, `Amp:`, `Vrms:`, `Avg:`)
with `"%s%.2f%s"` or `"%s%.1f%s"` (`0x0801CA64`, `0x0801CA70`). The unit comes from a
table of four per kind at `0x0801CA24`, the kind of each word from the bytes at
`0x0801CA18` (`00 01 02 02 01 01 03 03 03 03 03 03`): Hz, KHz, MHz for the frequency; nS,
uS, mS, S for the period and the widths; % for the duties; mV, V for the six voltages.
Label, value and unit are drawn as one text in a box of 100 x 15 in the 15 px font, one box
every 100 px.

**The settings in the scope state** (unit, 2026-11-26, each switched on the instrument and
back while the 56 bytes were read; the table is in [`formats.md`](formats.md)): the
couplings are `ms[0]` and `ms[1]` (1 DC, 0 AC), the menu's "FFT:" rows `ms[0x0A]` and
`ms[0x0B]`, the trigger's channel `ms[0x16]` (0 CH1, 1 CH2), its mode `ms[0x17]` (0 Normal,
1 Auto, 2 Single) and its edge `ms[0x18]` (0 rising, 1 falling). While a channel's FFT is
on, `ms[0x0C..0x0F]` (CH1) or `ms[0x10..0x13]` (CH2) hold `0x20033940` and are zero
otherwise. In Single the running flag `ms[0x2E]` read 0.

**The FFT block** (unit, 2026-11-26). That address, `0x20033940` in every reading, holds 128
bytes and then 32-bit floats while the FFT is on: the floats are a spectrum by index, and
byte *k* is float *k* scaled so that the largest is 50, which is the height of the bars
stock draws in the upper left of the grid. With the generator's 1 kHz square at 200 µs per
division the fundamental is at index 2 and the odd harmonics follow 4 to 4.2 indexes
apart; the bytes are nearly a mirror image about index 64. With the FFT off the block is
zero (three 16-bit values aside). No instruction or literal of the image holds the address.
At 100, 200 and 500 µs per division the same square has its fundamental at index 1, 2 and
5 and its odd harmonics at the matching multiples, and at 500 µs those above 12.5 kHz
appear folded (23, 21, 19, 17, 15 and 13 kHz at indexes 10, 20, 31, 41, 51 and 61): an
index is 25 / (256 × time per division) Hz, which is 128 points two of the record's sample
periods apart, with no filter before taking them that the folding would show. Not tried at
other time bases; how many floats follow the 128 bytes was not read past the 80th.

**The AUTO key** (unit: `ms[0x00..0x37]` watched every 10 ms through one press, both
channels on and in DC; code for the two addresses). At the key stock saves the couplings of
the channels that are on in `ms[0x31]`, CH1's in the low nibble (`0x0800CC46`) and CH2's in
the high one (`0x0800CD8C`), sets `ms[0x2F]` to 1 (`0x0800CC38`) and clears the couplings,
the ranges and CH1's position; the time base went from 13 to 4. From there `ms[0x2F]` is
the step and `ms[0x32]` a count of 10 ms ticks that starts again at most steps:

| After the key | `ms[0x2F]` | What else changed |
|---|---|---|
| 0 | `01` | couplings 1 to 0, ranges 2 to 0, CH1's position -76 to 0, time base 13 to 4, `ms[0x31]` = `0x11`, `ms[0x32]` = 0 |
| 0.41 s, 0.85 s | `01` | CH1's range 0 to 1, then to 2 |
| 1.28 s | `02` | |
| 1.85 s | `03` | time base 4 to 13 |
| 1.96 s | `11` | |
| 2.40 s | `21` | CH1's range 2 to 3 |
| 2.84 s | `22`, then `32` | CH2's coupling back to 1 |
| 3.27 s | `F3` | CH1's coupling back to 1, CH2's position 0 to -45 |
| 3.71 s | `FF` | CH1's position 0 to 9 |
| 5.76 s | `00` | trigger level -1 to 46 |

After that `ms[0x32]` counted on to `0xFF` and stayed, which is the value it had before the
key. The couplings are restored from `ms[0x31]` (`0x08008E3E`: the nibble of the channel,
then 1 in its coupling byte). `ms[0x31]` kept its value to the end of the watch, so it tells
how the couplings were at the last AUTO; it read 0 after the unit had been reflashed, which
restarts it. What was connected to the inputs during the watch was not
noted, so the ranges and positions it ended at say nothing by themselves.

With CH1 alone the steps were `01`, `02`, `03`, `11`, `12`, `13`, `FF` and 0 after 5.69 s
(the guided key log, `sessions/2026-11-26_keys/guided_oscilloscope.txt`): the range went
0, 1, 2 during step `01` as above, the time base went from 4 to 10 on entering `03`, the
coupling came back on entering `13`, the position was written during `13` and again on
entering `FF`, and the trigger level with the return to 0. `ms[0x31]` went from 0 to
`0x01`.

A second press with both channels on, logged on 2026-11-27, took 7.20 s: CH1's range went
up to 5 during step `01`, a step about every 0.45 s, and to 6 at `21`, where the first
watch has it stop at 2 and go to 3. The other steps and what they write were the same;
`22` was not read, at one reading every 64 ms.

What the arrow keys do is the low nibble of state `+0x354` (`0x2000044C`): 0 changes the time
base and the range, 1 moves the trace sideways and up and down, 2 moves it sideways and
the trigger level up and down, 3 is for the cursors (unit, 2026-11-26, one key at a time
with CH1 alone: in 1 left and right changed the horizontal position `ms[0x1A]` and up and
down the channel's position `ms[4]`, the trigger level `ms[0x1C]` moving by the same
count; in 2 left and right did the same and up and down changed `ms[0x1C]` alone. In 1
the screen's top bar showed two small arrows where it shows "V" and "H" in mode 0); SELECT
steps it (code: handler `0x0800D2F8`, entry 4 of the key table at `0x08046548`; unit: 0, 1,
2 and 0 again, a press each). While stopped, the display array at `+0x356` is a slice of the record at the
captured time base, the record through a 16-tap interpolator when zoomed in, and is left alone
when zoomed out; the rules, checked on 56 snapshots, are in
[`hardware_results_2026-11-25.md`](hardware_results_2026-11-25.md). (unit, code)

The cursors (unit, 2026-11-30, both kinds on; `hardware_results_2026-11-25.md`, "The keys
inside a panel, the trigger on CH2 and the cursors"): state `+0x23A` says which are on, 3
with both and 0 with none. `+0x232` and `+0x234` are the two time cursors and `+0x236`
and `+0x238` the two voltage ones, signed 16 bits at 25 counts a division, the voltage
ones read from CH1's position in that log. Seven floats follow from `+0x23C`: each time,
their difference, each voltage, their difference, and one over the time difference; the
screen shows them as `X1`, `X2`, `X1-X2`, `Y1`, `Y2`, `Y1-Y2` and `1/d|X|` (photograph). With
the cursors on, SELECT takes the arrows' nibble on from 2 to 3 and then to 0; at 3 left
and right move a time cursor and up and down a voltage cursor, the first of each pair
or, once MOVE has set bit 7 of the arrows' byte, the second.

In the code: SELECT takes the nibble to 3 only when `+0x23A` is not zero and state `+0x34`
is not 1 (`0x0800D39E`). The handler at `0x0800B4E2` branches on the values 1, 2 and 3 of
`+0x23A` and takes one from `+0x234`, `+0x238` or, at 3, `+0x232`, bit 7 of the arrows'
byte choosing another branch at 3; on the unit it was the left arrow that took one from
`+0x232`. `0x08025FC0`, which the arrow handlers end in, does nothing when `+0x34` is not
zero and with bit 0 of `+0x23A` set writes the floats at `+0x23C`, `+0x240` and `+0x244`.
The values 1 and 2 of `+0x23A`, one kind of cursor alone, have not been seen on the unit.
(code)

## Signal generator

Settings from `0x20000F50` (ram: five dumps, one setting changed between each, compared with
photographs of the generator screen):

| Offset | Content |
|---|---|
| 0 | 0 or 1; it changes while the generator screen is operated. The routine that programs the timer (`0x08029D40`) stops it when this byte or the frequency is 0, which makes it the output's on/off (code) |
| 1 | waveform as its position in the menu, 0 to 12: 1 Square Wave, 2 Sawtooth wave (a triangle at 50 % duty), 3 Half-wave, 4 Full Wave, 5 Step Wave, 6 Reverse Step Wave, 7 Index Up, 8 Index Decrease, 9 Direct Current, 10 Multi-audio, 11 Sink Pulse, 12 Lorentz waves. All twelve were read one by one on 2026-11-25, the label from the screen and the index from this byte; the shapes of 7 to 12 were not looked at. Index 0 is one step before Square Wave in the menu (unit) and is the sine: stock builds it from the 100-point table at `0x0804D848`, a sine to within half a count (code: the builder at `0x08029E14` switches on this byte, 0 to 12), and stock's table of waveform names, thirteen per language from `0x0804C61C`, starts with "Sine Wave". The table spells entry 9 "Direct current". The samples are played by a circular DMA of 100 transfers from the table in RAM to the DAC, clocked by TMR7 (code: `0x0802CAC2`, `0x08029D40`). The timer's period register gets 1, or `0x13` when `200 * frequency` is under 4000, and its divider is computed from a clock frequency so that the updates come at `100 * frequency`: one pass of the table per period |
| 4–7 | frequency in Hz, 32 bits (1000, 15000, 35000, 50000 seen) |
| 8 | duty cycle in % (50 seen) |
| 9 | amplitude in tenths of a volt (30 and 20 seen for 3.0 V and 2.0 V) |
| 10–209 | one period of the wave as 100 16-bit DAC values |

The sample table follows the waveform and the amplitude: 20 to 3742 for a 3.0 V square,
1880 to 3742 for a 3.0 V full wave, 1260 to 2501 at 2.0 V.

The timer (code, and the routine run in emulation: `test/test_link_emu.py`). `0x08029D40`
reads the frequency and the first byte; if either is 0 it stops TMR7 and DAC channel 2.
Otherwise it calls `0x08031430`, which works the clocks out from CRM's registers in
integers and returns the system clock first, and in single precision divides that clock by
`200 × hertz`, or by `2000 × hertz` when `200 × hertz` is under 4000, takes one off and
stores the result truncated in the divider, with 1, or 19 in the second case, in the
period: the timer's updates come at a hundred times the frequency. With a clock of
240 MHz:

| Set | Divider stored | Period | Updates a second | Frequency |
|---|---|---|---|---|
| 1 Hz | 119999, of which the register's 16 bits keep 54463 | 19 | 220.33 | 2.2033 Hz |
| 2 Hz | 59999 | 19 | 200 | 2 Hz |
| 19 Hz | 6314 | 19 | 1900.2 | 19.002 Hz |
| 20 Hz | 59999 | 1 | 2000 | 20 Hz |
| 1 kHz | 1199 | 1 | 100000 | 1 kHz |
| 35 kHz | 33 | 1 | 3529412 | 35.294 kHz |
| 50 kHz | 23 | 1 | 5000000 | 50 kHz |

The three rows of the screen (code, and the routine run in emulation). `0x08015988`, called
from `0x080109BE`, draws for each row its label in (122, 142 + 32 × row, 54, 22), its unit
in (270, …, 20, 22) and its value in (176, …, 94, 22), with the 18 px font
(`0x20001114`), from the buffer at `0x20008360`. The frequency's text is made at
`0x08015AF4`: `sprintf(0x20008360, "%02d %03d", hertz / 1000, hertz % 1000)` with the word
at `0x20000F54`, the format at `0x08015BFC`, and a result the routine does not use. That
is the number set, not the one played. While the digits of a row are being set
(`ms[0xF69]` is 2 and the low nibble of `ms[0xF6B]` is the row) the value is drawn digit by
digit by `0x0800E64C`, which marks one of them, and not by the text routine.
`--generator-real-frequency` replaces that one call.

The unit set to 1 Hz played 2.2035 Hz (2.2020 to 2.2045 in 24 records, 2026-12-01), and
1.9999, 2.9998 and 5.0001 Hz when set to 2, 3 and 5 Hz
([`response.md`](response.md)): 1 Hz is the one whole frequency whose divider does not fit.
The 240 MHz is what makes the first row's 2.2033 Hz; the registers of CRM have not been
read on the unit. The other rows are arithmetic, not measurements: the 35.294 kHz in
particular has not been measured. The up key stops at 50000 (`0x0800A45A`); the down key
subtracts and can reach 0, which stops the output.

Patch 7's `FREQ` request stores the frequency in the same word and gives the timer the same
two numbers, in integers, except at 1 Hz, where it halves the divider and doubles the
period (59999 and 39). `--generator-1hz` does the same at the end of stock's routine.

On the unit (2026-12-02, [`hardware_results_2026-12-02.md`](hardware_results_2026-12-02.md)):
with `FREQ` at fifteen frequencies from 20 Hz to 10 kHz, dividers from 59999 to 119 with a
period of 1, a Brymen BM869s showed the frequency this arithmetic gives to its four digits
or one count under it, which is the 240 MHz measured at each; and with `--generator-1hz`
the generator set to 1 Hz with the keys played 1.0000 Hz (1.00005 and 1.00002 Hz in two
logs of the same meter, by the host's clock). The 35.294 kHz is still arithmetic alone.

Who rewrites the table (code): the builder `0x08029E14` is called from five places and no
other: at start-up (`0x0802E284`), and from the two key handlers after a change of waveform
(`0x0800A27C`, `0x0800AA38`) and of duty or amplitude (`0x0800A5DA`, `0x0800AFF6`). A change
of frequency only reprograms the timer (`0x0800A468`, `0x0800AF52`) and jumps past the
builder. The amplitude is held at 30 (3.0 V) by the handler (`0x0800A592`), and the sine is
`table * amplitude / 33 + 20` (`0x0802A1CE`). Patch 4's `WAVE` request stores into this table
with the same scaling; what it stores lasts until one of those five calls.

### The output's byte at power-on (code)

Stock's start-up restores the generator from the settings page. With `r4` at the page's
copy and `sl` at the main state (`0x200000F8`):

```
0802ce18: add.w  r3, r4, #0x1c
0802ce1c: ldm    r3, {r0, r1, r2, r3}       the page's words at 0x1C, 0x20, 0x24 and 0x28
0802ce26: lsrs   r0, r2, #8
0802ce28: lsrs   r1, r2, #16
0802ce2a: lsrs   r7, r2, #24
0802ce2c: strb.w r2, [sl, #0xe58]           the output, from the page's byte 0x24
0802ce30: strb.w r0, [sl, #0xe59]           the waveform, 0x25
0802ce34: strb.w r1, [sl, #0xe60]           the duty, 0x26
0802ce38: strb.w r7, [sl, #0xe61]           the amplitude in tenths of a volt, 0x27
0802ce3c: str.w  r3, [sl, #0xe5c]           the frequency, 0x28
```

Three instructions of the image write `ms[0xE58]`: that one, the blue key's handler in
the generator (`0x0800D9F8`) and the routine that sets the defaults (`0x0802954C`, with
the waveform's byte in the same half-word). The power key's handler (`0x08009FE0`) calls
the settings-save function with `0x55`, and that function stores the byte as it is in
RAM. So a unit switched off with the output on starts with the output on.
`--generator-off-at-start` replaces the instruction at `0x0802CE2C` with a branch to a
stub that stores 0 there and returns to `0x0802CE30`; the builder checks the bytes of
`0x0802CE1C`, `0x0802CE26`, `0x0802CE2C` and `0x0802CE30` before it does.
On the unit ([2026-12-11](hardware_results_2026-12-11.md)) three starts with that image
left the output's byte at 0 and the other four as saved, twice with the page read
afterwards and its byte `0x24` at 1.
Without that option, on [2026-12-10](hardware_results_2026-12-10.md#the-generators-output-across-a-power-off):
a power-off with the output off and the waveform just changed left `00 00` in the page's
bytes `0x24` and `0x25` and the unit started with the output off; one before it, with the
output turned off and nothing else changed, was followed by a start with the output on,
and the page was not read around it.

### The generator's screen and its keys (stock's handlers run in emulation on RAM of the unit)

`ms[0xF69]` is the level: 0 with the list of waveforms open, where up and down change the
waveform `ms[0xE59]` at once and rebuild the table; 1 with the cursor on one of the rows
under it; 2 while that row's value is being changed. The blue key goes from 0 to 1, from 1
to 2 and from 2 back to 1; MENU from 2 to 1 and from 1 to 0. The low nibble of `ms[0xF6B]`
is the row: 0 the frequency, 1 the duty, 2 the amplitude. Down and up move it at level 1,
and skip row 1 for the waveforms that have no duty: of the thirteen, only the square (1)
and the sawtooth (2) stop on it. Left and right do nothing at level 1. At level 2 they
move the digit that up and down change, kept in the high nibble of the same byte: on the
amplitude's row, left makes it `0x12` and up then adds a whole volt, right puts it back to
`0x02`. Up and down on the amplitude's row change `ms[0xE61]` by one tenth of a volt and
call the table builder each time; it stops at 30 going up (23 with a volt added is 30)
and at 1 going down, and further keys change nothing. None of these keys reaches the
save or the flash routine. On the unit, 2026-12-09, the same keys ordered by USB from the
list of waveforms with a sine did what is said here: the blue key in, one down to the
amplitude's row (a sine has no duty row), a tenth of a volt per up or down, and MENU back
to the list. The RAM dumps of the unit these ran on have the level 1 with
the row 0 and with the row 2, and the level 2. (emulation; `fnlink.py amplitude` is
written on this, and reads the bytes after every key because it is)

### The list of waveforms (code, and stock's own routines run in emulation)

What in stock depends on there being thirteen waveforms, found by going through every access
to the waveform byte `ms[0xE59]` (18 of them):

- The "next waveform" key steps only from an index of at most 11 (`cmp r0, #0xb` at
  `0x0800A9C2`); the "previous" one stops at 0. Both keep the first row shown, `ms[0xF6A]`,
  so that the cursor is among the six rows of the list, for any length of list.
- Four places set that first row when the list is opened or at start-up, as `min(index, 7)`:
  `0x0800C2A6`, `0x0800D90E`, `0x0800E5F8`, `0x0802DFFC`.
- The list itself (`0x0801579C`, called from `0x08010862`) draws six rows, each loading its
  name with `ldr r0, [r0, #-0x34]` from `names + 52 * language + 4 * row`: a row past the
  thirteenth would read the next language's names.
- The builder `0x08029E14` returns without touching the table for an index above 12.
- Three places turn the index into a picture on the drive, `3:/System file/N.jpg`:
  `0x080108EA` (N = 90 + index with the output on, 103 + index off) and `0x080127BC`,
  `0x0801F8EE` (N = 10 + index on, 23 + index off). An index above 12 would name a file that
  is another picture.
- Nothing else: the two places that ask whether the waveform has a duty test "index - 1 < 2",
  the loader and the saver move the byte as it is.

Patch 5's `--menu-wave` changes exactly these and is tested against them.

## User interface

### Keys

The key scan does not act on a key: it sends a one-byte code to a FreeRTOS queue, and a task of
its own takes it from there. (code)

- Queue handle at `0x20002D70`. The scan sends at `0x080404F4` (`xQueueGenericSend`,
  `0x08041CF0`, no waiting).
- Key task at `0x08040008`: it waits on the queue for ever, then ignores the key while any of
  `ms[0x2F]`, `ms[0x30]`, `ms[0x33]`, `ms[0xF2C]` is not 0 or `ms[0xE10]` is 1 or `0xFF` (2 and
  3 are cleared and the key handled). Otherwise it calls entry `code - 1` of the table of
  handlers at `0x08046548`.
- After every key taken from the queue, handled or not: the buzzer's duty is set to the volume
  `ms[0xF62]` when that is not 0 (the click, see the buzzer above) and the idle counter
  `ms[0xF6C]` is zeroed.
- The scan is the callback of a FreeRTOS timer, `Timer1`, of 10 ticks, created at
  `0x0802CC92` with `0x080400B8`; `Timer2`, of 1000 ticks, calls `0x080406C8`. Both run in
  the timer service task, `Tmr Svc`: 512 bytes of stack and priority 4, the key task's. In
  RAM read from the unit on 2026-11-24 it had 252 bytes in use while waiting, and 168 to
  180 never reached. (code, unit)
- The scan builds a word with a bit for each key that is down (`0x20002D56`), keeps three
  bytes for each from `0x20002D58`, and counts the events of the scan. Codes are in a
  table at `0x08046528`: fifteen for a key pressed, 1 to 15 in the order of the bits, and
  fifteen for a key held for 70 scans, `0 16 0 17 18 19 20 0 21 22 0 0 0 0 23`. With one
  event it sends the code from `[sp, #10]` at `0x08040504`, by `0x08041CF0(queue, item,
  ticks)` with no wait; with two or more in one scan it sends nothing. Run in emulation,
  a key down for five scans sends its code once, at its release. (code, emulation)
  On the unit (2026-12-04, `sessions/2026-12-04_held_key_scope_frequency`), MENU held twice with those bytes read about
  every 2 ms: `0x20002D57` has bit 1, MENU's bit 9 of the word, while the key is down;
  `0x20002D61`, the tenth byte from `0x20002D58`, counts its scans, 10.0 ms each; and the
  click's counter `0x20002D67` is first read non-zero together with the count at 71, 700
  and 701 ms after the count's first reading, and reads 1 to 10 over the next 100 ms and
  then 0. The count went on to 108 and to 164, until the key was let go, and the click's
  counter did not start again. No other of the eighteen bytes changed. So on the unit a
  key is held at the 70 scans of the code, 0.7 s, and is held once. (unit)
  In emulation AUTO, SAVE and MENU, each down for 1500 scans, sent their held code once,
  at the 70th, and nothing after it; MENU's count stopped at 255. (emulation) On the
  unit, with an image that counts the AUTO held it is given (`--calibration-twice`), two
  holds whose changes in those bytes spanned 3.07 and 3.48 s were counted once each.
  (unit, `sessions/2026-12-04_calibration_twice_boxes`)
  The files of those holds: AUTO's bit of the word is `0x20002D56` bit 1 and its count
  the byte `0x20002D59`; the count went up one every 10 ms to 255 at 2.54 s and stayed
  there until the key was let go. In the three holds the image kept from the queue the
  click's counter stayed 0 past the count of 71; in the one it let through it read 1 to
  10 from the count of 71 to that of 80, as with MENU. In one of the three files the word
  reads 0 for about 2 ms before many of the scans, the count going on. (unit)
- The queue, at the handle (`0x200063B0` on the unit): the number of tasks waiting to
  receive at `+0x24`, the items waiting at `+0x38`, its length, 15, at `+0x3C`, and the
  size of an item, 1, at `+0x40`. With no key in course: one task waiting, no item. (unit,
  2026-11-24)
- The handlers of the table at `0x08046548`, by code. Pressed: 1 power, 2 AUTO, 3 CH1,
  4 MOVE, 5 SELECT, 6 TRIGGER, 7 PRM, 8 CH2, 9 SAVE, 10 MENU, 11 up, 12 down, 13 left,
  14 right, 15 the blue key. Held: 16 AUTO, 17 MOVE, 18 SELECT, 19 TRIGGER, 20 PRM,
  21 SAVE, 22 MENU, 23 the blue key. The arrows are told apart by running each handler on
  RAM read from the unit: 13 took the multimeter's entry from 1 to 0 and 14 from 1 to 2,
  12 the generator's row from 0 to 1, and 11 and 12 the oscilloscope's trigger level one
  up and one down. (code, emulation on the unit's RAM)
- What the held keys do, from the same runs. On the unit MENU had been held before; MOVE,
  SELECT and TRIGGER were held by hand on 2026-12-04 and the mode read 1, 2 and 3 after
  them, the multimeter in Automatic; the same three ordered by USB did the same. The rest
  have not been held on the unit.
  MOVE: to the multimeter (mode 1) from the oscilloscope and the generator. SELECT: to the
  oscilloscope (2) from the other two. TRIGGER: to the generator (3) from the other two.
  MENU: the screen of the modes (0). AUTO, in the oscilloscope: `ms[0x30]` to 1, the
  calibration the `fpga` task then runs (`0x08020E98`). SAVE, in the oscilloscope: mode 5.
  AUTO held does nothing in the multimeter and in the generator, and neither does SAVE
  pressed there (the handlers run on RAM of the unit in each mode: no byte of the state
  written, nothing sent). On the unit, 2026-12-04, with AUTO held reaching the handler
  once in the multimeter and once in the generator: the line `fnlink.py status` has for
  each read the same before and after. In the multimeter the click sounded at the step
  where one reached the handler and not at the two where the image kept the key from
  the queue.
- What AUTO held sets going. Its handler, run on RAM of the unit in the oscilloscope,
  changes a range, the positions, the trigger level and the time base and sets `ms[0x30]`,
  one of the bytes the key task looks at before it takes a key (above): while it is not 0
  no key is handled. The rest is from the code and has not been run, in emulation or on
  the unit. The routine at `0x08020E98`, called from
  `0x080400B2`, reads `ms[0x30]` in 24 places and stores it in 11, from `0x08022AF0` to
  `0x08024098`, and in that stretch are six of its stores at offsets of stock's
  calibration tables (`ms[0x260]` to `ms[0x352]`: at `0x08022CF6`, `0x08022DC2`,
  `0x08023240`, `0x080238A4`, `0x080238E2` and `0x08023C1A`); the routine works out
  addresses in those tables in 97 places. The tables are what the settings saver
  `0x080293BC` reads, in 123 places, and it is the only caller of the routine that
  programs the flash (`0x08035AFC`); it is called from four places, `0x08009F8C`,
  `0x08009FE2`, `0x0800CB4A` and `0x0804072E`. So a calibration started by that key
  changes what the next save writes to the page at `0x08006000`. (code)
  `build_link_image.py --calibration-twice` keeps the first AUTO held back.
- The multimeter's MAX, MEAN and MIN (`ms[0xF48]`, `ms[0xF4C]`, `ms[0xF50]`) are emptied
  by stock with three stores of `0x7FC00000`, a NaN, and nothing else: in the code of
  the key handlers (`0x0800B36C`, `0x0800B944`, `0x0800BDFA` and `0x0800CBE2`) and at
  start-up (`0x0802DFD2`). Run on RAM built by the image, with the three so
  emptied, the task's next frame left the reading in all three. (code, emulation)
  On the unit, 2026-12-04, in DC volts: the three stored by a host's request with
  1.6333 V in MAX, and read after it, -0.0171 V in each. MEAN was half of MAX plus MIN
  in the three readings taken with the boxes apart: 1.9520 V and -1.3372 V with
  307.40 mV, 72.600 and -53.900 mV with 9.3500 mV, 1.6333 V and -188.20 mV with
  722.55 mV. (unit)
  `build_link_image.py --boxes-reset` has SAVE store the same three.
  The blue key: in the generator `ms[0xE58]` from 1 to 0 with TMR7 stopped, in the
  oscilloscope the positions to 0. PRM, in the oscilloscope: `ms[0x48]` from 0 to 1.
  The three that change the mode call two routines of the scheduler with the handles of
  the meter's tasks (`0x0804178C` and `0x08041610`, handles at `0x20002DA0` and
  `0x20002DA4`).
- Where left, right and AUTO take the multimeter, each handler run from each of the eight
  entries (emulation, from the scatter-loaded RAM and from RAM of the unit, the same):
  right goes to the next entry and left to the one before, round the eight; AUTO to entry
  0 from all; MOVE and the blue key stay. Entries 2, 3 and 4 (continuity and diode,
  resistance, capacitance) are the ones where the instrument puts its own source on the
  leads, so the keys that enter them from outside are right in entry 1 and left in entry
  5, and no other. On the unit (2026-11-26, the table below) left and right went round
  both ends and AUTO went back to entry 0.
- Flash. One routine erases and programs the settings page, `0x080293BC(r0)`: with `0x55`
  it saves the settings in use, with anything else the defaults, and then it switches the
  instrument off. It is called from four places: the power function (`0x08009F8C`), the
  handler of the power key (`0x08009FE2`), the factory reset of Settings (`0x0800CB4A`)
  and the callback of `Timer2` (`0x0804072E`, the automatic power-off). The routine that
  programs a half-word, `0x08035AFC`, is called from nowhere else. (code)

What each key did on the unit (2026-11-26; not looked up in the code beyond the handler of
SELECT). The rows with a change are from the guided logs of `fnlink.py keys`
(`sessions/2026-11-26_keys/guided_*.txt`, written up in `hardware_results_2026-11-25.md`,
"The keys, one at a time"); "nothing" is no change in the bytes that tool watches and the
link not lost. Short presses, except where said.

| Key | Multimeter | Generator | Oscilloscope |
|---|---|---|---|
| right, left | the next and the previous entry of the list of functions, going round at both ends (0 to 7 and 7 to 0) | at levels 0 and 1 nothing; at 2 the digit that up and down change, kept in the high nibble of `ms[0xF6B]`: left one up, right one down | arrows' mode 0: the time base, right one index down. Modes 1 and 2: the horizontal position `ms[0x1A]`, right one up |
| up, down | nothing | by level, `ms[0xF69]`: at 0 the previous and the next waveform; at 1 `ms[0xF6B]`, 0 to 2 with down; at 2 the frequency, one unit of the chosen digit more and less (1, 10 and 100 Hz seen) | mode 0: the range, up one index up. Mode 1: the channel's position `ms[4]`, the trigger level `ms[0x1C]` moving with it. Mode 2: the trigger level alone |
| blue | HOLD, byte 20 of the meter's state, to 1 | `ms[0xF69]` one up: 0 to 1, 1 to 2; at 2, back to 1 (2026-12-03) | `ms[0x2E]` 1 to 0 (stopped) and back to 1 |
| MENU | nothing | at 0 nothing; `ms[0xF69]` 2 to 1 and 1 to 0 | after CH1, CH2, TRIGGER or PRM, the link comes back. With no panel up the link is lost (once, 2026-11-30) and came back at the second MENU after it |
| SELECT | nothing | not asked for in the guided log; the owner: nothing | the arrows' mode: 0, 1, 2, 0; with the cursors on 0, 1, 2, 3, 0 |
| MOVE | the other variant of the entry, both ways: DC and AC in the voltage entry, continuity and diode in entry 2 | not asked for | with CH1 alone nothing; with both channels on, bit 7 of the arrows' byte: the channel that up and down act on, and in mode 3 the cursor of each pair that the arrows move |
| AUTO | back to entry 0, Automatic | not asked for; the owner: nothing | the sequence in `ms[0x2F]` ("The AUTO key", above) |
| CH1, CH2, TRIGGER, PRM | nothing | not asked for | the link is lost until MENU. Inside the trigger's panel and CH1's (2026-11-30): blue changes a setting, which one depending on how many times down was pressed before it, and right changes nothing |
| SAVE | nothing | not asked for; the owner: nothing | not asked for: it stores a capture |

Up and down in the oscilloscope act on CH1 unless bit 7 of the arrows' byte is set, and then
on CH2 (range in mode 0, position in mode 1); the trigger level follows the range and the
position of the trigger's channel only, and in mode 2 it moves whatever that bit says
(unit, both channels on: 2026-11-27 with the trigger on CH1, 2026-11-30 with it on CH2).

The ends of each scale and the cases nobody pressed, from stock's own handlers run in
emulation (2026-12-09, for `fnlink.py timebase`, `volts`, `waveform`, `duty` and
`function`). The unit was taken through the middle of it on 2026-12-10, by those
commands
([results](hardware_results_2026-12-10.md)): up and down on the list of waveforms, the
duty by its units and its tens, the time base from 50 us to 20 ms, the ranges from 100 mV
to 5 V, MOVE between the two channels, and left and right round the multimeter's menu
from the voltage entry to temperature and to resistance, with MOVE in the entry of
continuity and the diode. The ends, one channel on alone, and which function left and
right arrive on in the two currents were not pressed there:

- The oscilloscope. Right stops at index 0 of the time base, 10 ns, and left at 28, 20 s,
  running or stopped. Up stops at index 9 of the range and down at 0. Up and down act on
  CH2 when bit 7 of the arrows' byte is set and on CH1 when it is not, whichever channels
  are on; MOVE changes that bit with both channels on and does nothing with one; SELECT
  leaves it as it is.
- The generator. At level 0 down goes to the next waveform and stops at the last of the
  list (12, or the last entry an image added), up stops at 0, and left and right do
  nothing. MENU from level 1 puts the row back to 0. Every waveform has rows 0 and 2, and
  the square and the sawtooth row 1, the duty, between them. In the duty, up and down are
  one unit of the digit that left and right choose (1, 10 or 100 percent), and the value
  stays within 0 and 100.
- The multimeter. Left and right leave "what is being measured" (`+6`) on the first
  function of the entry they arrive in: DC in the voltage entry and in the two currents,
  continuity in entry 2. MOVE goes between the two functions of entries 1, 2, 6 and 7 and
  changes nothing in the others; from DC to AC volts it also wrote 0 to the unit's byte
  (`+16`) and the empty value to the three boxes.

Inside a panel (unit, 2026-11-30; the link is lost while it is up, so this is what had
changed when it came back). The trigger's: down and blue changed the edge, down twice and
blue the channel. CH1's: blue alone switched the channel off, and the trigger's channel
and bit 7 of the arrows' byte went to CH2 with it; with CH1 off, down and blue switched
it on again; down twice and blue changed its coupling. The right arrow changed nothing
after none, one or two downs.

The same with the link staying under the panel, each key logged (unit, 2026-12-04,
`sessions/2026-12-04_panel_keys`; both channels were on). A panel is the mode 9 with
`ms[0xF69]` 1 and `ms[0xF6A]` 3 (CH1's), 4 (CH2's) or 5 (the trigger's); down and up move
`ms[0xF6B]`, the row, and MENU puts the four bytes back to `02 00 00 00`. CH1's panel has
rows 0 to 3 and a fourth down changed nothing; the blue key changed `ms[6]` on row 1,
`ms[0]` on row 2 and `ms[0xA]` on row 3, each between 0 and 1. Row 2 is the coupling of
the log of 2026-11-30; by the order of the labels in the code rows 1 and 3 are the probe
and the FFT. On row 0 the blue key switched CH1 off: `ms[0x14]` 3 to 2, `ms[0x15]`
`02` to `12`, the trigger's channel `ms[0x16]` 0 to 1 and bit 7 of the arrows' byte set;
and on again: `ms[0x14]` back to 3 and `ms[0x15]` to `02`, the trigger's channel and the
arrows' bit left where they were. (At the start of the next log, 58 s after that one ended,
both read 0 again; nothing was logging in between.) CH2's row 0: `ms[0x14]` 3 to 1 and `ms[0x15]` 2 to
1, and back; with CH2 off, down and up changed nothing and the blue key switched it on.
The trigger's panel: the blue key took `ms[0x17]`, its mode, from 1 to 2, to 0 and to 1
on row 0, and `ms[0x18]`, its edge, between 0 and 1 on row 1; a second down went to row 2
with both channels on and changed nothing with CH2 off. Stock's handlers, run in emulation
on RAM of the unit with the same keys, change the same bytes in each of these, the
trigger's channel `ms[0x16]` on row 2, and with a panel up do nothing for AUTO, MOVE,
SELECT, left and right; CH1, CH2, TRIGGER and PRM there change `ms[0xF6A]` alone, the row
staying as it was. (unit, emulation)
In the generator the blue key held took `ms[0xE58]`, the output's byte, from 1 to 0, and
held again from 0 to 1. (unit, 2026-12-04; emulation on five RAM dumps of the generator)

The oscilloscope's own menu (unit, 2026-12-10, `sessions/2026-12-10_menu_keys`, each key
logged; emulation). MENU in the oscilloscope stores mode 9 with `ms[0xF69]`, the level,
at 0: a list of eight entries, in the code's order the display's mode, the cursors, the
measurements, CH1, CH2, the trigger, the persistence and the mathematics. The low four
bits of `ms[0xF6A]` are the entry the cursor is on and the high four the first entry
drawn: eight downs gave `01 02 03 04 05 16 27` and nothing, seven ups `26 25 24 23 22 11
00`. The blue key takes the level to 1: the panel of that entry, the same panels that
CH1, CH2, TRIGGER and PRM put up directly (PRM's is entry 2). Inside a panel stock's
handlers go by the low four bits alone (emulation: the same changes with the high four
at 0, 1 and 2; the unit went into the persistence with `16` and into the mathematics
with `27`). `ms[0x355]` is 1 when a key put the panel up and is left as it was by the
list: with it at 1 MENU closes everything, from the grid below too; with it at 0 MENU
goes back one level, the grid to the panel and the panel to the list, and from the list
closes (emulation; on the unit MENU closed PRM's panel from its grid and went back to the
list from four panels the list had led to). On the way into the menu, into a panel by
its key and back to the list, `ms[0xF6B]`, the row, is put to 0 (emulation); the blue
key on the list leaves it as it is, which is 0 by then.
Inside the panels the blue key changes one setting, logged on the unit as it is in
emulation. The display's mode: `ms[0x34]` between 0 and 1, on either of its two rows.
The cursors: `ms[0x23A]` to 1 on row 0 and to 2 on row 1, with bytes between `ms[0x23E]`
and `ms[0x25D]` written, and back to 0 from each. The persistence: `ms[0x3C]` to the
row's number on rows 1 to 3, and to 0 when it is that already; nothing on row 0
(emulation). The mathematics: `ms[0x35]` to the number in `ms[0xF6B]`, 1 to 8, and to 0
when it is that already; down goes 1 to 8, right adds four from 1 to 4, and nothing on 0
(the unit: 1, right to 5; the rest emulation). CH2's rows 1, 2 and 3: `ms[7]`, `ms[1]`
and `ms[0xB]`, as CH1's `ms[6]`, `ms[0]` and `ms[0xA]`. With the row's byte beyond the
rows of a panel the same handlers store that number: 4 and 5 as the persistence, 9 and
over as the mathematics, and on a channel's fifth row `ms[8]` or `ms[9]` (emulation with
the byte written; no key was found that leaves it there).
The measurements: the panel has a row for each channel, and the blue key takes the level
to 2, a grid of that channel's measurements. There the low four bits of `ms[0xF6B]` are
still the channel's row and the high four the cell: down is the next cell and stops at
3, 7 and 11, right is four on and stops from 8, and the blue key changes the bit of that
number in the channel's two bytes, `ms[0x4C]` and `ms[0x4D]` for CH1, `ms[0x4E]` and
`ms[0x4F]` for CH2 (the unit: cells 0, 4 and 5 of CH1 and 0 of CH2; the twelve in
emulation). Up and left were not pressed; in emulation they reach cells 12 to 15, where
the blue key puts all twelve bits on (12), all off (13) or changes bit 6 or 7 of the
second byte (14, 15).

The same keys ordered by USB (unit, 2026-12-05, `sessions/2026-12-05_key_panels`) did the
same. Three things more from that session. After CH1 was switched off and on with both
channels on, the trigger's channel and the arrows' bit stayed on CH2: read 0, 5, 15, 35
and 65 s after the panel was closed, `ms[0x14..0x16]` was `03 02 01` and the arrows' byte
`80` each time. So what put them back between two logs of 2026-12-04 was not time alone,
and is not known. The blue key on row 2 of the trigger's panel took the trigger's channel
from CH2 to CH1 and, another time, from CH1 to CH2; with it back on CH1 the arrows' byte
was still `80`, and MOVE made it `00`. And the timer task, in which the key scan runs, had
gone 332 bytes deep of its 512 after those orders, 12 more than the day before.

Not in a log, from the owner at the unit: holding MENU for a few seconds, in the multimeter
or in the generator, brings the screen where the mode is chosen; there left and right move
between modes and the blue key enters the one shown (the link is lost while that screen
is up). In Spanish the modes are, going right: "Multímetro", "Osciloscopio", "Generador
de señal" and "Configuración".

### Languages

V1.2.0 offers Chinese and English, but the tables of eight languages that V1.1.0 added are
still in the image and still indexed by the language byte. (code; on the unit, Spanish has
been in use since 2026-11-25 with `--languages`)

- `ms[0xF60]`: 1 Chinese, 2 English, 3 Russian, 4 Japanese, 5 Spanish, 6 Portuguese, 7 German,
  8 Korean, by the order of the rows of every table.
- **What limits Settings > Language to two.** The list is drawn with two fixed rows, `中文`
  and `English` (strings at `0x080BD09B` and `0x080BC6AE`), each with a mark that is on when
  the byte is 1 or 2 (pictures `75.jpg` / `78.jpg`, and `74.jpg` / `77.jpg` off the cursor;
  compares at `0x0801CFAA`, `0x0801DC8A`, `0x0801DDCE`). The OK handler `0x0800BD60` stores
  the row under the cursor plus one (`ldrb.w r0, [r5, #0xf6b]` at `0x0800BECA`, `adds`, store
  at `0x0800BEDC`).
- The two handlers that step the byte directly, `0x0800AB12` (up, only while it is at most 1:
  `cmp r0, #1` at `0x0800AB16`) and `0x0800A340` (down to 1), belong to system mode 8, not to
  the settings menu (emulation of the key handlers over the menu's state bytes). Mode 8 is
  set at power-on when the first byte of the settings page is `0xAA`, or is neither that nor
  `0x55` (`0x0802CD9A`): the screen of a first start. An earlier version of this note took
  that compare for what limits the menu; it is not.
- **Nothing checks the byte's range.** The settings loader stores the word of the page that
  holds it as it comes (`0x0802CE48`), the saver packs it back (`0x0802962A`), and a factory
  reset writes 1 (`0x08029506`).
- 74 places read the byte, all with `ldrb [base, #0xf60]`. 55 use it as an index, into 31
  tables, and every one of those tables has all eight rows of valid strings (checked row by
  row). 10 turn it into "is it 1?" and take the English row otherwise, so they show English
  in the six other languages: the twelve measurement labels (`Freq:`, `Peri:` …), the trigger
  menu and the channel menu among them. The other 9 compare it with 1 or 2: the two mode-8
  handlers, the three marks above, `0x0801F4A6` (it draws `152.jpg` in English and takes
  another path otherwise) and three that ask "is it 1?" and were not read one by one
  (`0x08013642`, `0x0801D876`, `0x0801F332`).
- In all eight languages, 70 strings each: the four mode names and the screen titles, the
  settings menu (7 labels) with its start-up choices, version and model, the meter's twelve
  function names, the generator's three labels and thirteen waveform names, the
  oscilloscope's menu (8 labels), and the messages: battery low, auto shutdown, saving, saved,
  save failed, the four "waiting" ones, exceeded limit, deleting, delete / confirm / cancel /
  return, and the factory-reset warning.
- **The fonts are in the image and still cover all of it.** Text is drawn by an LVGL-style
  routine (`0x0800F154`) with fonts whose descriptors are in RAM (0x30 bytes each) and whose
  glyphs are in the image. Five of them, of 16, 18, 20, 25 and 28 px, are at `ms+0xFEC`
  (`0x200010E4`) on, with their glyphs from `0x08077F9C` to `0x080BA1B8`. Each has one list of
  code points, searched for the character itself (`0x0802F868`): 567 of them, 569 in the
  25 px font. Every character of the 560 strings above is in all five fonts, except two that
  only the 25 px font has and only the "over limit" message in Chinese and Japanese uses. A
  character without a glyph ends the string there (`0x0800F19C`). There are three more
  descriptors, two before those five and one after (see "Texts that do not fit").
- Not looked at: whether the longer strings fit where V1.2.0 draws them, and what mode 8
  shows.

`build_link_image.py --languages` uses this: it replaces the load at `0x0800BECA` by a call
that returns the row for the first row and, on the second, the current language while that
is 2 to 7, so that stock's own `adds` steps to the next one. `tools/language_tables.py`
repeats the table and font checks on a stock image.

### Texts that do not fit (code, the routine run in emulation, and the unit)

- **The text routine**, `0x0800F154(x, y, w, h, string, font, colour, align)`. The string is
  UTF-8 and ends at NUL, LF, CR or the first character the font has no glyph for. A first
  pass (`0x0800F22A`) makes lines: characters are added while the sum of their advances is
  at most `w`; at the one that does not fit, the line ends after its last space (or at
  that character, if it is a space or the line has none). If the lines, each as high as
  the font, fit in `h`, they are drawn centred in the box, each centred in `w` (align 1).
  If they do not, a second pass (`0x0800F2E4`) breaks wherever the width runs out, and the
  lines are drawn from the top of the box down, past its bottom: nothing clips a text to
  its box, only the band being painted does. (code, and the routine run in emulation: its
  fonts are in the image's initialised data, so it paints without a dump of the unit)
- **Fonts.** Eight descriptors of 0x30 bytes in RAM, from `0x20001084`, with the line
  height at +8 and, at +0x18 and +0x1C, the addresses of the glyph descriptors and of the
  character map:

  | Descriptor | Height | Glyph descriptors | Character map | Characters |
  |---|---|---|---|---|
  | `0x20001084` | 12 px | `0x0806F9D8` | `0x0806FCD8` | 96: U+0020 to U+007F |
  | `0x200010B4` | 15 px | `0x08076938` | `0x08077B10` | 571 |
  | `0x200010E4` | 16 px | `0x080807F0` | `0x080819A8` | 567 |
  | `0x20001114` | 18 px | `0x0808B214` | `0x0808C3CC` | 567 |
  | `0x20001144` | 20 px | `0x08098FDC` | `0x0809A194` | 567 |
  | `0x20001174` | 25 px | `0x080A0468` | `0x080A1630` | 569 |
  | `0x200011A4` | 28 px | `0x080B9000` | `0x080BA1B8` | 567 |
  | `0x200011D4` | 63 px | `0x080BB2F0` | `0x080BB3A8` | 23: the digits, space, `-`, `.` and ten letters |

  The height is also that of a line. A character map has a pointer at +8 to a sorted list
  of 16-bit code points and their number at +16; the glyph descriptors, 8 bytes each, are
  in the same order: bitmap offset in the low 20 bits of the first word and the advance, in
  whole pixels, in the top 12; then box width, box height and the two offsets. The 15 px
  font is the one of the oscilloscope's measurements (`0x0801BBEC`); one place each loads
  the 12 px (`0x08016190`) and the 63 px (`0x0801633C`), not looked at. Of the accented
  Latin letters the six from 15 to 28 px have `Ä Í Ü ß à á â ã ä ç ê í ñ ó õ ö ü`: no `é`
  and no `ú`, which Spanish needs, and no inverted question or exclamation mark.
- **The multimeter's title.** Table of pointers at `0x0804C43C`: twelve functions
  (`ms[0xF2E]`: 0 auto, 1 DC V, 2 AC V, 3 continuity, 4 diode, 5 resistance, 6 capacitance,
  7 temperature, 8 and 9 small DC and AC current, 10 and 11 large) for each of eight
  languages, read at `0x08010AE8` and `0x08015C28` and drawn at (52, 0) in a box of 216 x 29
  in the 28 px font: one line, and the band is the box, so a second line is never seen.
  Chinese, English, Japanese and Korean fit. The Spanish names of functions 1, 2 and 8 to
  11 are 234 to 306 px wide, and the first 207 px of the two voltages are the same words,
  so both read alike on the screen; the currents are cut one to five letters into the word
  that tells DC from AC. (seen on the unit, 2026-11-26) By the same sums, the same six
  functions do not fit in Russian (248 to 330 px) or Portuguese (270 to 308), and four of
  them in German (221 to 244).
- **The generator's settings.** Table at `0x0804C5BC`: three labels (frequency, duty,
  amplitude) for each language, drawn by `0x08015988` at x = 122 in a box of 54 x 22 in the
  18 px font, one row every 32 px from y = 142. Only the Chinese labels all fit on one
  line; none of the English, Spanish, Portuguese or German ones do, and English shows
  "Frequen" over "cy". The second line lands in the gap before the next row,
  except for the third row, whose second line is at the bottom edge of the screen: the
  Spanish for amplitude is 55 px, and the unit shows it without its last letter. (seen on
  the unit, 2026-11-26)
- **The generator's waveforms.** Table at `0x0804C61C`: thirteen names for each language,
  six of them drawn at a time by `0x0801579C` in boxes of 100 x 36 in the 18 px font, so
  two lines fit and stock's longer names break at their space. The generator's title is
  one text per language at `0x0804C398` (box of 216 x 20, 20 px font); all eight fit.
- **The oscilloscope's menu.** Table at `0x0804C804`: eight entries for each language, six
  drawn at a time by `0x08012DE0` at x = 24, one every 36 px from y = 24, in a box of
  76 x 36 in the 18 px font, left-aligned; the high nibble of `ms[0xF6A]` is the first one
  shown. Two lines of 76 px, then. In Spanish five entries fit, two of them to the pixel,
  and three begin with a word of 88 px: the routine breaks it after its eleventh letter,
  and of "Configuración de disparo" the last two letters go to a third line, which in
  emulation lands on the next entry when there is one below. English has the same trouble ("Cursor Mea /
  surement", "Parameter / Measureme"). (seen on the unit in both languages, 2026-11-26,
  and the routine run in emulation paints the same)
- **Texts with two rows only.** Some tables have a Chinese row and an English one, and
  every language but Chinese is shown the English: the labels of a channel's settings
  (`0x08014198`, five a row: channel, probe, coupling, FFT and a 20M limit that the panel
  never draws; box of 100 x 32 at x = 128, 18 px font, left-aligned), the labels of the
  trigger's settings (`0x0804C7CC`, three a row: mode, edge, channel; the same box) and its
  three modes (`0x0804C7E4`; box of 66 x 20, and again in the bar at the bottom of the
  screen, `0x0801E784`, which measures the text), the multimeter's three boxes
  (`0x0804C3D8`: MAX, MEAN, MIN; boxes of 100 x 20, 20 px font, `0x0801CAB0`) and the
  oscilloscope's twelve measurement labels (`0x0804BF28`, English row first; see
  "Oscilloscope"). The grid of buttons where the measurements are chosen ("Freq",
  "Wid+", ..., "A-on", "A-off") is not text of the image: no such strings are in it.
  Both panels are painted by the oscilloscope menu's options routine,
  `0x08013338`, which switches on `ms[0xF6A]`: 3 and 4 are CH1's and CH2's settings, 5 the
  trigger's (`0x08013674`). So an instrument set to Spanish says "Coupling:", "Edge:"
  and "MEAN".

`build_link_image.py --texts` replaces a text by pointing its slot at a string in the cave,
after laying the string out as the first pass does and checking it against the box;
`texts/es.txt` does it for the six titles, the generator's three labels ("Frec." and "Ciclo"
for the two that the unit showed as "Frecuen / cia" and "Ciclo de / trabajo", on the unit
since 2026-11-27, and "Amplit."), six waveform names and the
three entries of the oscilloscope's menu that begin with that word (on the unit since
2026-11-26: "Ajustes de CH1", "Ajustes de CH2", "Ajustes de disparo", each in two lines).
`texts/es-english-rows.txt` does it for eighteen texts of the two-row tables, which changes
them for every language but Chinese; the two panels, the bar and the boxes were painted in
emulation by stock's own routines with that file, on a RAM dump of the unit (the
measurements were not). The image is on the unit since 2026-11-26: the flash reads back as
built and the calibration table is unchanged. Photographs show six of its ten measurement
labels with their values, whole (Frec:, Ciclo+:, Anc+:, Anc-:, Vef:, Med:, beside stock's
Amp: and Vp-p:), and the panels of a channel and of the trigger as they were painted in
emulation; the bar with "Simple" and the multimeter's boxes have not been reported.

The same tables in Portuguese, German and Russian, laid out as the first pass does and
painted by stock's routines in emulation (2026-11-27; none of it seen on a unit):

- **The generator's labels** (one line fits the box; a second lands between the rows,
  which are 32 px apart). Portuguese: the first is cut inside the word into two lines and
  the second into three, the third of them, one letter, on top of the label below. German:
  all three are cut inside the word, the first after its seventh letter. Russian: the second
  and the third are.
- **The oscilloscope's menu** (two lines fit). Portuguese: the three entries for the
  channels and the trigger begin with a word wider than the box, cut after its tenth letter;
  the trigger's takes three lines and the last two letters land on the row of the next
  entry.
  German: the first seven entries are single words wider than the box, each cut where it
  stops fitting. Russian: the first, third, seventh and eighth are cut inside a word, and
  the third takes three lines, the last on top of the next entry.
- **The waveforms' names** fit in the three, in two lines at most.

`texts/pt.txt`, `texts/de.txt` and `texts/ru.txt` replace those (the multimeter's titles
and the amplitude label were already there), and with them the names of five waveforms in
Portuguese and German and of one in Russian that are not what the waveform is called.
A word that has to take two lines is written with a hyphen and a space where the language
divides it ("Anzeige- modus"): the routine ends a line only at a space, so the hyphen is
left at the end of the first line. The fonts have no э, small or capital, so Russian
cannot be given the word for an exponential. With the three files and the Spanish ones the
example image has 87 texts replaced, and stock's routine in emulation draws each whole and
inside its box.

### The options of a setting (code, and stock's own routines run in emulation)

The settings screen (system mode 4) has the list of seven settings on the left and the
options of the selected one on the right. `ms[0xF6A]` is the setting, `ms[0xF69]` is 1 while
the cursor is among the options and `ms[0xF6B]` is the option under it.

- **Keys.** Handler 12 (`0x0800A900`, next) moves the option cursor at `0x0800ABC2`: it stops
  at the byte of a table indexed by the setting, `0x0800B1D8`: `01 01 03 03 00 00 01`. Handler
  11 (`0x0800A148`, previous) stops at 0. OK (`0x0800BD60`) with the cursor in the list opens
  the options with the cursor on the first; with the cursor on an option of Language it
  stores that option plus one as the language, whatever the option is. Keys 1 and 10 leave the
  options. So raising the first byte of that table is all it takes for the cursor to reach,
  and OK to choose, an eighth language.
- **Painting.** One routine, `0x0801CF50` (called at `0x080111DA` after the band is cleared,
  and listed in the table of routines at `0x0804C130`), switches on the setting: seven cases,
  Language at `0x0801CF7E`, Auto Shutdown at `0x0801D292`, one exit at `0x0801D28C`. A panel
  has four slots, 36 px apart from y = 61. Language uses the first and third for its two
  fixed rows; Start-up mode and Auto Shutdown use all four (loop at `0x0801D03C`).
- **A row.** Under the cursor: picture `72.jpg` at (121, y), then the mark, `75.jpg` at
  (166, y + 8) when it is the one in use or `78.jpg` at (165, y + 8), and the text in colour
  index 2 (`0x055F`) of the table at `0x0804C180`. Off the cursor: a fill with `0x18C3` of
  x 122..303, y + 1..y + 32, the mark `74.jpg` or `77.jpg` at (166, y + 10), and the text in
  colour index 1 (white). The text is `0x0800F154(x, y, w, h, string, font, colour, align)`
  with (182, y, 92, 34), the 18 px font's descriptor `0x20001114` and align 1 (centred);
  strings are UTF-8. Pictures are `0x08039F6C(path, x, y)`.
- **Bands.** The screen is painted a band at a time. The band is described at `0x20008350`:
  x, y, width and height as 16-bit values, then a pointer to width x height RGB565 pixels.
  The fill tests every pixel against it; the picture and text routines clip for themselves.
- **Stack.** All of this runs in the `display` task (1536 bytes of stack). With the text
  routine really running, a panel reaches 264 bytes below the routine's entry. On the unit,
  after sessions in the three instruments, 710 bytes of that stack had never been written
  (2026-11-24, patch 3); with the language panel of `--language-menu` in use, 719
  (2026-11-26). The other tasks are tighter: on the 24th `dvom_RX` had 21 bytes of 512 left
  (20: see the multimeter's task above, and `--meter-stack`)
  and `key` 76 of 512. `fnlink.py tasks` reads these figures from the heap, where each task's
  stack sits just before its control block and what was never reached is still zero.

`build_link_image.py --language-menu` uses this instead of the call above: the table's first
byte becomes 7 and the Language case branches to `link_language_panel()` (`langmenu.c`),
which paints the four slots of the cursor's page as Auto Shutdown's are painted and leaves
through the routine's exit. The image has no name for six of the languages; the builder
supplies them and checks them against the fonts (`日` of 日本語 is in none of the six from 15
to 28 px).
In emulation the result was compared with stock's own Auto Shutdown panel in the same state:
the same calls with the same arguments, the same pixels outside the text, in every
combination of cursor and language, and with the band whole, partial and elsewhere.

## FreeRTOS

SysTick handler `0x0802A994`, `xTaskIncrementTick` `0x0804278C`, `xTickCount`
`0x200062D4`, `uxSchedulerSuspended` `0x200061E4`, `xQueueReceive` `0x080421D8`,
`xQueueGiveFromISR` `0x0804209C`, `vTaskDelay` `0x08041390`. (code)

## Memory used by the patch

| | |
|---|---|
| Code cave | from `0x080BE700`, first 0x100-aligned address after the image |
| RAM | `0x20037000`-`0x20037A73`, above stock's stack top (`0x20036F90`) and below the factory bootloader's RAM magic at `0x20037FE0` |

With `--calibration-twice` or `--boxes-reset` the link's state is 8 bytes longer, and with
`--key-watch` 32 more: to `0x20037A9B` with all of them.

## Factory bootloader

Read from the dump archived by OpenScope-2C53T; written up in full for that project
(issue 98 and pull request 99 there). The points that matter here: (code, unit)

- MENU is sampled once at start-up. Power has to be held until `Firmware upgrade` is
  drawn, and USB only starts after Power is released.
- Data written to the drive's data area is programmed in arrival order, starting at
  `0x08007000`. Any other file written during the copy ends up in the image.
- An update erases the flag page `0x08006800`-`0x08006FFF` and the application area.
  The calibration page is a different flash page and is not touched.
- The application is started without any validity check.

What Windows shows on the unit:

| | Upgrade mode | USB Sharing |
|---|---|---|
| Disk | `AT32 Msc iap`, 8,386,560 B, 2048-byte sectors | `AT32 Disk0`, 14,680,064 B, 4096-byte sectors |
| Volume | FAT, label `IAP`, file `Ready.TXT` | FAT, no label |

## First run on hardware

Done on 2026-11-23, in this order: the unmodified stock image as a rehearsal, the
`--without-scope-hook` image (`fnlink.py info`, `dump-cal` before touching any setting,
`verify`), then the full image. See
[`hardware_results_2026-11-23.md`](hardware_results_2026-11-23.md).

Still to find out: the cost of the 1 KB copy in the acquisition loop, whether a connected
USB link adds noise, Windows with hidapi, Android, and anything on a second unit.
