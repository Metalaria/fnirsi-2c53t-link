# stock-link v1 — a USB HID link inside FNIRSI 2C53T stock firmware V1.2.0

The 2C53T's stock firmware only talks to a computer in "USB Sharing", where it is a
mass-storage drive and does not measure. `stock-link` patches the user's own stock V1.2.0
image so that, while the instrument is measuring, it also shows up as a vendor HID device
that can stream what it measures.

| | v1 |
|---|---|
| Identification, read-only access to MCU flash and SRAM | yes |
| Multimeter: every frame of the meter chip, as it arrives (~6 per second) | yes |
| Oscilloscope: each channel's 1024-sample record plus the scope state | yes |
| Status (patch 3): the generator's settings, the scope's own measurements with RUN/STOP, the rest of the meter's state | yes |
| Generator (patch 4): any waveform of 100 samples, played by stock's own generator | yes |
| Languages (`--languages`): the six that stock still carries but no longer offers, by pressing OK on the second row | yes |
| Languages (`--language-menu`): the same eight as entries of Settings > Language, one each | yes |
| Texts (`--texts`): Spanish texts that stock cuts or mistranslates | yes: the eighteen of `texts/es.txt` and the eighteen of `texts/es-english-rows.txt` |
| Names of the added menu entries in a language (`--menu-names`) | yes: four of the five Spanish names of the example below are in a photograph of the unit's list; the fifth, "Onda USB", is below what it shows |
| Menu (patch 5, `--menu-wave`): waveforms added to the generator's own list, chosen on the instrument | yes |
| The link kept on the screen where the mode is chosen, for a host that asks (patch 7) | yes |
| The same with one of the oscilloscope's panels or its menu up (mode 9, patch 8) | yes: CH1, CH2, TRIGGER, PRM and MENU |
| The same in mode 5 (patch 7), which one key handler stores over the oscilloscope's | in emulation; no key has shown that mode on the unit |
| Generator's frequency (patch 7): `FREQ`, 1 to 50000 Hz, with the timer programmed as stock's own keys do | yes: at 400 Hz and at fifteen frequencies from 20 Hz to 10 kHz, each as a second meter measured it, and at 1 Hz (0.99992 and 1.00004 Hz, [results](docs/hardware_results_2026-12-09.md)) |
| The generator at 1 Hz (`--generator-1hz`): stock plays 2.2 Hz there | yes: 1.0000 Hz on a second meter |
| The generator's screen shows the frequency played where it is not the one set (`--generator-real-frequency`) | yes: `4 124`, `697.3` and `35 294` for 4116, 697 and 35000 Hz, stock's `01 000` at 1000 Hz and `04 116` while the digits are being set |
| The AC V screen marks a frequency it does not have, or one from 1 kHz up (`--meter-ac-note`) | yes: `1696 Hz` in orange, `? Hz` at 0.9611 V with 2643 Hz on a second meter, `400 Hz` and `49 Hz` as stock's |
| Key orders (patch 9, `--key-orders`): a host has stock's own key scan send one of a short list of keys | yes: 51 keys sent in the multimeter, the generator and the oscilloscope. With 1.5 V DC or 1.05 V AC on the leads, a held reading or a relative one, the keys that leave the multimeter's voltage entry were refused in all eleven orders of them |
| Stock's `dvom_RX` task with 768 bytes of stack where it has 512 (`--meter-stack`): with the reference of PRM on, stock goes under its own stack | yes. Stock's overrun first: from a fresh start, with the reference on in DC volts, the size in the header of the stack's heap block read `0x3FF00000` at the first reading. With the option: eight tasks where the emulation has them, the task 516 bytes deep with the reference on and the header as it was |
| AUTO held asked for twice (`--calibration-twice`, with `--key-orders`): in stock one long press starts the oscilloscope's calibration, which rewrites the tables stock saves | yes, in the multimeter and the generator, where stock does nothing with the key; never held in the oscilloscope. With the key scan recorded: two holds, of 3.1 and 3.5 s between the first and the last change of the scan's bytes, kept back once each, and of two holds in a row the second let through. In the multimeter the key kept back gave no click. In a run before it, not recorded, three counts of five were not the expected ones, and that is not explained ([results](docs/hardware_results_2026-12-04.md)) |
| SAVE in the multimeter empties its MAX, MEAN and MIN boxes (`--boxes-reset`, with `--key-orders`), and so does `fnlink.py boxes` | yes: in DC volts, with 1.9520 V in MAX and the signal taken off, SAVE left the three at the readings that followed (MAX 72.600 mV three seconds later); `fnlink.py boxes` left -0.0171 V in the three; in the generator it is refused |
| A second list of key orders (`--key-panels`, with `--key-orders`): CH1, CH2 and TRIGGER in the oscilloscope, up, down and the blue key inside their panels, the blue key held in the generator | yes: 38 orders sent, through CH1's panel and the trigger's and to the generator's output, each doing what the key does by hand; the blue key on the probe's row and the keys that put a panel up while one is up refused; orders given by separate runs of the tool while a panel was up ([results](docs/hardware_results_2026-12-05.md)). Each key had been pressed by hand first, with the bytes it changes logged ([results](docs/hardware_results_2026-12-04.md)) |
| A third list of key orders (`--key-menu`, with `--key-panels` and `--meter-stack`): MENU and PRM in the oscilloscope, its menu's list and every panel of it, the blue key on every row of a channel's panel, PRM in the multimeter's DC volts and resistance; and `fnlink.py probe`, `coupling` and `fft`, which use it | by hand, yes: each key pressed on the unit with `fnlink.py keys` logging what it changes ([2026-12-04](docs/hardware_results_2026-12-04.md), [2026-12-10](docs/hardware_results_2026-12-10.md#the-oscilloscopes-menu-and-the-rest-of-its-panels-by-hand)). As orders, yes ([2026-12-10](docs/hardware_results_2026-12-10.md#the-third-list-as-orders-on-the-unit)): the menu's list and the panel of the persistence, the grid of the measurements, `probe`, `coupling` and `fft`, PRM in the multimeter's DC volts, and the refusals. The other panels and the other cells of the grid as orders, in emulation |
| The keyboard's keys counted by code, and dropped while a host asks for it (`--key-watch`, with `--key-orders`); the MCU's flash size register in `INFO` | on the unit ([2026-12-11](docs/hardware_results_2026-12-11.md)): the counts, through two power-offs; the lock, the power key under it and its end 3 s after a host that was killed; the register, 1024 KB. In emulation only: an ordered key under the lock, the lock with the link off the bus |
| The generator's output off at every power-on, whatever stock saved (`--generator-off-at-start`) | on the unit ([2026-12-11](docs/hardware_results_2026-12-11.md)): three starts, the byte in RAM at 0 with the page saved at 1; the clips were not measured |
| Factory Reset's first option asked for twice (`--reset-twice`, with `--calibration-twice`): in stock, in Settings, the blue key on that option writes stock's defaults over the settings in use, saves them and switches the instrument off | not flashed. In emulation, with stock's own handlers run behind the image's scan: the first press does nothing, the same key again within the window resets, any other key in between starts it over |
| The multimeter's last readings as a graph where its MAX, MEAN and MIN boxes are (`--meter-trend`, with `--key-orders`): up puts it there, up again makes it slower, down brings the boxes back; `fnlink.py trend` reads it | yes, 2026-12-12, with joins two columns wide: the graph and its numbers on the screen, the readings kept the ones of the meter's log, 536 ms apart, the keys by hand; the place is painted 5.99 times a second (`docs/hardware_results_2026-12-12.md`). The joins one column wide, as they are now: in emulation, and the image with them flashed that day too (read back the same, the calibration table as it was, `trend` with the graph on the screen and 112 kept); and on the owner's photograph of the screen. The paces of five and fifteen minutes timed, 2.69 s and 8.08 s a reading; with HOLD nothing kept; PRM empties it, and with PRM on that image kept only readings within 3.2767 mV of the reference. The image since keeps PRM's readings at fewer decimals and has up and down as orders: on the unit that evening, 58 readings kept with PRM on where there had been one, and the graph taken off and put back by two orders |
| The generator's amplitude set from the host (`fnlink.py amplitude VOLTS`; nothing new in the image, it needs `--key-orders`): the tool orders stock's own keys one by one and reads stock's bytes after each | yes: 3.0, 2.0, 0.1, 1.5 and 3.0 V asked for, 124 keys ordered in six runs, the amplitude stock shows right after each and a second meter on the output within 1.5 mV of what stock's table gives, but for one reading that did not repeat ([results](docs/hardware_results_2026-12-09.md#the-generators-amplitude-set-from-the-host)) |
| What kind of part a capture of `curve`'s circuit has in it (`fnlink.py component`; no device, nothing in the image): a resistor or a capacitor with its value, a diode or an LED by family, nothing, a short ([`docs/component.md`](docs/component.md)) | at the bench on one unit ([2026-12-11](docs/component.md#at-the-bench-2026-12-11)): three resistors, two capacitors, a 1N4148 both ways round, a red LED, nothing; and on kept captures (seven of silicon junctions, a Darlington, a 105 uF capacitor). No Schottky, zener or LED that is not red behind it yet |
| A part of three legs from six such captures (`fnlink.py transistor`; no device): its base, NPN or PNP, a Darlington, the collector where it can be told ([`docs/component.md`](docs/component.md#a-part-of-three-legs)) | at the bench on one unit ([2026-12-11](docs/component.md#four-transistors-2026-12-11)): a BC547B, a BC557B, a BC517 and a BC516, each told for what it is with its base; the collector of the two Darlingtons, and not of the two plain ones, whose junctions are 11 and 2 mV apart |
| A transistor's current gain from two captures, CH2 on its base and then on its collector (`fnlink.py gain`; no device) ([`docs/component.md`](docs/component.md#a-transistors-gain)) | at the bench on one unit: a BC547B behind resistors whose ratio is 302, its gain over 312 and not read, under 13 turned round, which names its collector ([2026-12-14](docs/component.md#one-bc547b-2026-12-14)); behind 1 Mohm and 2 kohm, that BC547B 307 and a BC557B 320 at 500 uA ([2026-12-16](docs/component.md#a-bc547b-and-a-bc557b-behind-1-mohm-and-2-kohm-2026-12-16)); and on built records (`test/test_gain.py`). One transistor of each kind; none over 1 mA with its gain read |
| The oscilloscope's screen in X-Y or Y-T by name (`fnlink.py display xy`; it needs `--key-menu`) | on the unit (2026-12-11): five keys each way. With the screen in X-Y stock hands no record over |
| A setting asked for by its value (`fnlink.py timebase`, `volts`, `waveform`, `duty` and `function`; nothing new in the image, they need `--key-orders`): the same way, for the oscilloscope's two scales, the generator's waveform and duty and the multimeter's function | yes (2026-12-10): the log has 21 orders with 77 keys, each key followed by stock's bytes saying what it does: the duty to 25 % and back, the sine and the square, the time base at 50 us, 20 ms and 2 ms, CH1 at 100 mV, 5 V and 1 V, CH2 at 500 mV and 1 V, and the multimeter to AC volts, temperature, resistance and the diode and back to DC volts. With the leads in the air the look in AC volts was not made and nothing was sent; with them joined it was. The ends of each scale, one channel alone, SELECT and an order given again only in emulation ([results](docs/hardware_results_2026-12-10.md)) |

**Status: runs on one unit.** On 2026-11-23 both images were flashed on a retail 2C53T
through the factory IAP drive. The flash read back identical to the image, the settings and
calibration page was read out, and the multimeter and both scope channels streamed live.
The record is in [`docs/hardware_results_2026-11-23.md`](docs/hardware_results_2026-11-23.md),
including what was not assessed (acquisition timing, noise, Windows, Android). A second
session the next day, with the same image, settled the rest of the multimeter (AC, µF, diode,
HOLD, the AC frequency) and located the generator's settings and the scope's own
measurements in RAM: [`docs/hardware_results_2026-11-24.md`](docs/hardware_results_2026-11-24.md).

**Patch 3 runs on the same unit** since the afternoon of 2026-11-24. It adds the status
stream and nothing else: same two hooks, same stock bytes changed, no new write to stock's
SRAM. Flashed over patch 2 through the factory IAP drive, the flash read back identical to
the image, the status blocks arrived in every mode with the values on the instrument's
screen, and what worked with patch 2 still does. The record is at the end of
[`docs/hardware_results_2026-11-24.md`](docs/hardware_results_2026-11-24.md).

**Patch 4 runs on the same unit** since 2026-11-25. It adds one request, `WAVE`, which stores
samples in the table that stock's signal generator plays, and with it the first write to
stock's own data: those 200 bytes and no others. Flashed over patch 3, the flash read back
identical to the image, the settings and calibration page was identical before and after, and
two waveforms were written, read back and seen on the instrument's own oscilloscope; a change
of frequency on the instrument kept them. The record is in
[`docs/hardware_results_2026-11-25.md`](docs/hardware_results_2026-11-25.md). The builder's
`--languages` is separate and optional; it reached the unit later, with patch 6 (below).

**Patch 5 runs on the same unit** since the evening of 2026-11-25, built with the five menu
entries of the example below. Without options it is patch 4 with a longer INFO; with
`--menu-wave` / `--menu-usb-wave` it adds entries to the generator's own list of waveforms,
which takes the largest change to stock so far: 49 more bytes in 15 places, all in the
generator's menu, its table builder and the three places that pick a waveform's picture.
On the unit the flash reads back as the image, the calibration table is unchanged, the five
entries are in the list with their names, and they play
([`docs/hardware_results_2026-11-25.md`](docs/hardware_results_2026-11-25.md)).

**Patch 6 runs on the same unit** since later that evening, verified the same way. It changes
one thing the first evening with patch 5 showed to be wrong: with a "USB" entry in the menu, `WAVE` used to overwrite whatever the
instrument was playing, so a waveform sent while Square Wave was selected left the instrument
saying "square" and playing something else. From patch 6 such an image stores what it
receives for the USB entry and writes the playing table only while that entry is selected.
On the unit, a sinc sent under Square Wave left the square playing, and a bell sent under
the USB entry played at once.

**The same image with `--languages`** has run on the unit since 2026-11-25 as well: the flash
reads back as the image, the calibration table is unchanged and the instrument is in Spanish.
Choosing a language by pressing OK again and again on a row that says "English" is not what
a menu should ask for, which is what `--language-menu` is for: it passes the emulated tests,
its panel has been painted with the unit's own fonts in the emulator, and it was flashed on
2026-11-26: the flash reads back as the image and the calibration table is unchanged.

Using the instrument in Spanish showed why FNIRSI may have dropped these languages: the
multimeter's title for the voltages and the currents is too long for its box and is cut
before the word that tells DC from AC. `--texts` replaces such texts: with the six titles
of `texts/es.txt` as it was then, the image was flashed the same morning, reads back as
built, and the titles are whole on the unit. The generator's label and names added to
that file since were flashed later that morning, with the same checks; the owner's one
remark was that the added entries were still in English, which is what `--menu-names` is
for. The image with those names (`3cc7e0c8…5308`) followed, and after it one with the
eighteen texts of `texts/es-english-rows.txt` (`537feee8…0b09`) and one that adds three
entries of the oscilloscope's menu to `texts/es.txt` (`98b5d1b7…f2d9`), which is the state the
tag `v1.6.0` describes. On 2026-11-27 two labels of the generator were shortened in that file
(`48446457…006f`), the unit's seventeenth update: the flash read back as built and the
calibration table was unchanged.

**Patch 7 ran on the same unit** from the evening of 2026-12-02, with every option of the
example and `--generator-1hz` (`4c51348c…466e`, its eighteenth update: the flash read back
as built and the calibration table was unchanged). It comes from reading stock's code for
three things the bench had shown that day. The link used to leave the bus whenever the mode
was not 1, 2 or 3, which is why it was lost on the screen of the modes and under a menu or
a panel: stock itself disconnects only on entering Settings, on entering a measurement mode
from USB Sharing, and at power-off, so from patch 7 the link stays in modes 0 and 5 as well
for a host that asks it to (one that does not sees what it saw: the app of 2026-11 learns
the mode when the device enumerates). A new request, `FREQ`, sets the generator's frequency
the way stock's keys do, which makes a sweep of frequency one command (`fnlink.py sweep
frequency`). And the generator set to 1 Hz plays 2.2 Hz because stock's divider for the
timer, 119999, does not fit the register's 16 bits: `FREQ` avoids it, and `--generator-1hz`
puts a stub of 14 instructions at the end of stock's own routine so that the keys do too.
[`docs/stock_v120_notes.md`](docs/stock_v120_notes.md) has the code read for it. On the
unit ([`docs/hardware_results_2026-12-02.md`](docs/hardware_results_2026-12-02.md)): the
link stayed on the screen of the modes, where it read mode 0; `FREQ` gave 400 Hz and a
sweep of fifteen frequencies, each as a Brymen BM869s measured it; and 1 Hz set with the
keys played 1.0000 Hz. One thing did not work: the link was lost when CH1 put a panel up.
A panel of the oscilloscope is mode 9, not 5, in four stores of the code that the first
reading of it had missed.

**Patch 9 is on the unit now** (2026-12-04, `e80e9b9a…809e`, its twenty-first update: the
flash reads back as built and the calibration table is unchanged), with `--key-orders` and
every option the image before it had. What the key orders did there, and what they
refused, is in [`docs/hardware_results_2026-12-04.md`](docs/hardware_results_2026-12-04.md)
and under "Key orders" below.

**Patch 8 went on the unit the day before** (2026-12-03, `bd325d14…fe31`, its nineteenth update: the
flash reads back as built and the calibration table is unchanged). It is patch 7 with mode
9 among those the link stays in for a host that asks, and nothing else: eight more bytes of
code in the cave, the same hooks, and stock changed in the same places (in an image with
`--texts` the pointers to the texts, which follow the code in the cave, move by those eight
bytes). On the unit the link stayed through CH1, CH2, TRIGGER, PRM and MENU, and the mode
read 9 under each ([`docs/hardware_results_2026-12-03.md`](docs/hardware_results_2026-12-03.md)).
That reading corrected the day before's: MENU with nothing up is mode 9 as well, by the one
byte store of it, and mode 5, which patch 7 was written to hold, has not been seen on the
unit under any key.

> **One unit is not a guarantee.** The board revision of that unit is unknown and nothing
> has been tried on another. If you flash this, read [Safety](#safety) first and keep the
> official `APP_2C53T_V1.2.0_251015.bin` at hand: the factory bootloader is untouched, so the
> official image can always be put back.

## What the patch changes

| | |
|---|---|
| Stock bytes changed | 10: 6 at `0x0802A994` (SysTick handler) and 4 at `0x0803E49A` (tail of the `fpga` task loop), each a `b.w` into the cave. With `--generator-1hz`, 6 more at `0x08029DB6` (a `b.w` and a `nop`, in the routine that programs the generator's timer). With `--languages`, 4 more at `0x0800BECA` (a `bl` into the cave). With `--language-menu` instead, 5: 4 at `0x0801CF7E` (a `b.w`) and one byte of data at `0x0800B1D8`. With `--texts`, the pointer of each text replaced (data; 2 bytes differ in each of the thirteen of `texts/es.txt`). With `--generator-real-frequency`, the `bl` at `0x08015AF4`, and with `--meter-ac-note`, the `bl` at `0x080162F2`: each goes to the cave instead of to the routine of stock it called. With `--key-orders`, 4 at `0x080404EE`, in the key scan: the load of the key the scan has found becomes a `b.w` into the cave, which comes back to the next instruction. With `--meter-stack`, one at `0x0802CD6C`: the immediate of `movs r2, #0x80`, the words of stack of a task, which becomes `0xC0`. With menu entries, 49 more: see below |
| Code added | ~3.2 KB at `0x080BE700`, after the stock image; ~4.4 KB with five menu entries, ~4.9 KB with the list of languages too, 5.6 KB with the Spanish texts and `--generator-1hz` as well, 6.1 KB with the two screens' options, 7.0 KB with the key orders |
| SRAM used | `0x20037000`–`0x20037A73`, above stock's stack top and below the factory IAP's RAM magic |
| Stock SRAM written | the USB core's class and descriptor pointers (`0x20002B28`, `0x20002B2C`) and the endpoint bookkeeping the stock class itself writes. With `--generator-real-frequency`: the text of the frequency, in the buffer where stock's own `sprintf` writes it (`0x20008360`). From patch 4, on a `WAVE` request only: the generator's table of samples, `0x20000F5A`–`0x20001021`. From patch 7, on a `FREQ` request only: the generator's frequency, `0x20000F54`–`0x20000F57`. With `--key-orders`, for an order that is sent: the byte of the key scan's own frame that carries the key it sends |
| Peripheral registers written | the USB device's. From patch 7, on a `FREQ` request with the generator's output on: TMR7's enable, period, divider and update (`0x40001400`, `+0x2C`, `+0x28`, `+0x14`), the five writes stock's own routine makes |
| Flash written at run time | none |

Stock keeps the USB peripheral initialised but disconnected, and its Artery usbd core
reaches the class through two pointers. In a measurement mode (system mode 1–3), once stock
has left the bus idle for one second, the cave points the core at its HID class and
connects. In any other mode it disconnects and restores stock's pointers within one tick,
so USB Sharing is unchanged.

Stock disconnects USB on entering Settings, on entering a measurement mode from USB Sharing
and before it rewrites its settings page at power-off; the link honours that and only
returns after the bus has been idle for a second.

Up to patch 6 the link also let go of the bus by itself whenever the mode was not 1, 2 or 3,
so the host saw the device re-enumerate at every change of mode (the screen where the mode
is chosen is mode 0) and lost it while a menu or a panel of the oscilloscope was up (mode
9 with one of its panels or its menu up; 5 by the code alone). From patch 7 a host can ask
it to hold the bus in modes 0 and 5 too, and from patch 8 in mode 9, with bit 3 of
`STREAM`'s mask: stock's only connect is in mode 7, and the only store of 7 is in the
settings screen, mode 4, where the link has already let go. It is asked for, and not what
the link does by itself, because a host written for patch 6 reads the mode once, when the
device enumerates, and every change of mode used to make it enumerate. `INFO` and the meter
event carry the mode, so a host that holds the link can follow it and tell a panel is up.
`fnlink.py watch` and `keys` ask for it.

**Generator's frequency (patch 7).** Stock keeps the frequency as 32 bits of hertz at
`0x20000F54` and, when a key changes it, programs TMR7 so that its updates, which clock the
DMA that plays the table, come a hundred to the period: the clock over `200 × hertz` less
one in the divider with a period of 1, or over `2000 × hertz` with a period of 19 under
20 Hz. `FREQ` stores a frequency in that word and, if the output is on, gives the timer
those two numbers, worked out in integers (they are stock's at every whole frequency from 2
to 50000 Hz: `test/test_link_emu.py` goes through them all). At 1 Hz stock's divider is
119999 and the register keeps 54463 of it, 2.2 Hz; `FREQ` halves the divider and doubles
the period instead (on the unit, 2026-12-09: 59999 and 39, and 0.99992 and 1.00004 Hz by a
second meter). The instrument's screen keeps the number it drew last, and the word is
the one stock saves with its settings at power-off, as after a key.

**The generator at 1 Hz (`--generator-1hz`, optional).** The same fix in stock's own
routine, for the keys: the two instructions that store the period and take one off the
divider are replaced by a branch to a stub that first halves the one and doubles the other
while the divider does not fit. For every frequency whose divider fits it does what stock
did; in emulation the routine writes the same registers with the same values at thirteen
other frequencies and differs at 1 Hz in those two alone.

**The multimeter task's stack (`--meter-stack`, optional).** A fix of stock's, with no code:
one byte. Stock gives the task that handles the meter chip's frames, `dvom_RX`, 512 bytes
of stack. A frame takes it 280 bytes deep, the task starts 8 under the end, and an
interrupt that ends in a change of task leaves 204 more: 492, the deepest the unit has
read without the reference. With the reference of PRM on a frame takes 304 or 320, which
makes 516 and 532. Under the stack are the header of its heap block, which nothing reads,
and then the end of the control block of the task next to it
([`docs/stock_v120_notes.md`](docs/stock_v120_notes.md)). The option changes the depth
stock creates the task with from 128 words to 192, the immediate of one instruction. The
task is the last stock creates before the scheduler's own two, stock allocates nothing
after start-up, and its heap ends in 968 bytes it never uses: the 256 come out of those,
and no queue or task created before it moves. `test/test_meter_stack.py` has stock's own
code lay the heap out, for stock where the unit has it and for the image as said here.

**Two things at the keyboard (`--calibration-twice`, `--boxes-reset`; optional, each needs
`--key-orders`).** Both stand where the key orders do, between stock's key scan and what
it sends, and add no byte of stock's to the four of that hook.
AUTO held for 0.7 s starts the oscilloscope's calibration: its handler sets a flag, the
key task takes no key while that flag is set, and the routine that works through the
calibration stores into stock's calibration tables in RAM, which stock's settings saver
copies to the flash ([`docs/stock_v120_notes.md`](docs/stock_v120_notes.md); read from
the code, never run on the unit). With `--calibration-twice` the first such key is kept
back and nothing is sent; a second within 3 s, in the same mode, goes as stock would
have sent the first. It is so in every mode, and in the multimeter and the generator
stock's handler does nothing with the key, which is where it can be tried. On the unit,
in the multimeter, there was no click at the steps where the key was kept back and
there was one at the step where a second went.
The first long press does not wait across a restart. The link clears its state when it
does not find its own mark in it, not at every boot, and on the unit the RAM kept that
state through a power-off while the tick count started again
([2026-12-09](docs/hardware_results_2026-12-09.md#the-links-state-after-a-restart-gone-through)).
A first press remembered from before would then be waiting at the same time after
power-on, and one press alone there, within the window, would go as a second. So
while the tick count is under 3000, the first three seconds of every boot,
`link_tick()` forgets it: a long press in those seconds is kept back and is no first
either, and after them it takes two as always. (The count is under 3000 for three
seconds more every 49.7 days, when it wraps.) The image on the unit was built before
this and does not have it: in emulation its scan sends that one press. That was not
tried on the unit, and no long press of AUTO has been made in its oscilloscope.
The same ticks end what the key scan keeps, in every image with `--key-orders`: an order
still waiting and the multimeter's two looks. The scan ends them by comparing tick
counts, which a restart puts back to 0, so they would stand if the new boot's first scan
came at a count at or just past the one they were stored at. While the count is under
3000 `link_tick()` says so to the scan, in one byte that only it sets and only the scan
clears, and the first scan to find it set drops the order as expired and forgets the
looks and the run they came from. The link does not take the bus in those ticks, so no
order of the new boot can be among them. (After the count wraps, every 49.7 days, an
order given in the first three seconds expires in the same way.) In emulation, with the
ticks run between the scans; the image on the unit does not have this either.
The multimeter's three boxes keep the highest and lowest reading since the function was
chosen, and stock has no key to start them again. With `--boxes-reset`, SAVE, which does
nothing in the multimeter, stores in the three the empty value stock's own keys store
when the function changes; the key is then sent as always. `fnlink.py boxes` does the
same by USB. SAVE in the oscilloscope is stock's, untouched, and is still not a key a
host can order.
`--calibration-window SECONDS` makes the 3 s of `--calibration-twice` 3 to 9: on the unit
two holds asked for one after the other had their 70th scans 2.61 s apart, and a hold
asked for as two seconds lasted 3.1 and 3.5 s, after which a second cannot come within 3.
On the unit with a window of 5 s, a second hold whose 70th scan came 4.46 s after the
first's was let through.

**A second list of keys (`--key-panels`; optional, needs `--key-orders`).** No code but
more of the list. In the oscilloscope, CH1, CH2 and TRIGGER, which put up the panel of a
channel or of the trigger. Inside one of those three panels, up and down, which move its
cursor, MENU, and the blue key where the cursor is on the row of the channel on or off or
on any row of the trigger's panel (its mode, its edge and, with both channels on, its
channel). In the generator, the blue key held, which stops the output and starts it again.
What stays off the list: the blue key on the other rows of a channel's panel (the probe's
factor, with which the screen and the link's volts would read ten times off what is on the
tip; the coupling; the FFT), the keys that put a panel up while one is up (they change the
panel and leave the cursor on the row it was on), PRM's panel and the oscilloscope's own
menu, where MENU is still the only key. The image tells the three panels by stock's own
bytes, read when the scan is about to send the key: the mode 9, `ms[0xF69]` 1, `ms[0xF6A]`
3, 4 or 5, and the row in `ms[0xF6B]`. Every key of the list was pressed by hand on the
unit with `fnlink.py keys` logging what it changed, and its handler run in emulation on
RAM of the unit: the two agree, and no handler reaches stock's save or its flash routine.
One thing a host has to know is stock's and happens by hand as well: with both channels
on, switching CH1 off takes the trigger and the arrows to CH2, and switching it on again
does not bring them back.

**A third list of keys (`--key-menu`; optional, needs `--key-panels` and `--meter-stack`).**
No code but more of the list again: what the second leaves out of the oscilloscope's menu.
In the oscilloscope, MENU, which puts up the list of the menu's eight entries (the
display's mode, the cursors, the measurements, CH1, CH2, the trigger, the persistence, the
mathematics), and PRM, which puts up the panel of the measurements. On that list, up, down
and the blue key, which goes into the entry the cursor is on. Inside a channel's panel,
the blue key on its four rows: the probe's factor, the coupling and the FFT too. Inside the
panels of the display's mode and of the cursors, down and the blue key on their two rows;
in the persistence's, down, and the blue key on rows 1 to 3; in the mathematics', down and
right, and the blue key on its eight places; in the measurements', down and the blue key
on its two rows, one for each channel, which goes to a grid of twelve cells, and on the
grid down, right and the blue key, which puts one measurement of that channel on or off.
In the multimeter, PRM in DC volts and in resistance.
Each of those keys was pressed by hand on the unit in the same panel, with
`fnlink.py keys` logging what it changed (`sessions/2026-12-04_panel_keys`,
`sessions/2026-12-10_menu_keys`; PRM in the multimeter on 2026-12-04), and its handler run
in emulation. Not in every place: of the mathematics' eight the unit's log has the first
and the fifth, and of the grid's twelve cells three of CH1's and one of CH2's. The others
are the same handler with another number, which the emulated test runs place by place.
What stays off the list: up and left where they were not pressed (on the grid they reach
four places more, where in emulation the blue key puts all twelve on, or off); every key in a place
stock's own keys do not leave the cursor in, since a handler would take a number that is
no setting from it (the image goes by the level `ms[0xF69]`, the low four bits of
`ms[0xF6A]`, which is what stock's handlers go by, and the row `ms[0xF6B]`; anywhere else
MENU is the only key); the keys that put a panel up while one is up, as before; and PRM
in the multimeter's other functions (in AC volts stock's handler also writes the byte of
the function, in emulation, which the unit has not been seen to do).

**The keyboard's keys counted, and a host's lock on them (`--key-watch`; optional, needs
`--key-orders`).** Two things in the place where the image already sees every key stock's
scan finds, before stock's handlers get it.
A count by key code, 1 to 23, of the keys the scan found on the keyboard: the power key
(1), the fifteen short presses, the long ones (16 to 22). A key a host orders is not
counted: it never was on the keyboard. An AUTO held that `--calibration-twice` keeps back
is: it was. Each count stops at 255, and they last as the link's state does, which can
be through a power-off (Known limits), so a host that reads them before and after knows
which keys the instrument took in between, and how many of each. It is there for what the
unit's logs of 2026-12-10 could not explain: the mode found changed twice, and two long
presses of AUTO counted within a minute of a restart
(`docs/hardware_results_2026-12-10.md`).
And a lock: while it stands the image drops every key of the keyboard but the power key,
so that a hand on the instrument does not change what a host is in the middle of setting
or measuring. Keys the host orders go on as before. The host asks for it with a `KEY`
request for no key with `0x4C` in byte 3, and has to ask again within 3000 ticks (3 s):
past that with no request the next key ends the lock and is sent. It also ends with
`0x55` in byte 3, at a restart, and as soon as the link is not on the bus. Keys dropped
are counted too, as found and as dropped. Nothing of it is saved, and nothing is shown on
the screen: a person who presses a key under the lock sees it do nothing.

**The generator's output off at power-on (`--generator-off-at-start`; optional).** Stock
saves the generator's output with its other settings when it is switched off, and puts
it back at the next power-on (`docs/stock_v120_notes.md`): a unit switched off with the
output on starts with its signal on the clips. With this option the image puts 0 in the
byte of the output where stock's start-up restores it, and nothing else: the waveform,
the duty, the amplitude and the frequency come back as saved, and the blue key and
`press output` turn the output on as they do. The saved page is not touched: it is the
copy in RAM that starts at 0. One instruction of stock's start-up is replaced by a jump
to six of the image's own, and the builder refuses a stock file that does not have that
instruction there. It is the restore of saved settings that changes: a unit whose page
has no saved settings does not go through that instruction, and takes stock's defaults
as stock sets them.

**Factory Reset asked for twice (`--reset-twice`; optional, needs `--calibration-twice`).**
In Settings, the seventh setting is Factory Reset. Stock's blue key on it opens two
options with the cursor on the second; on the second it goes back to the list; on the
first it writes stock's defaults over the settings in use, saves them with the mark of a
first start and switches the instrument off (`docs/stock_v120_notes.md`; the calibration
tables are not among what it writes over). So in stock the keys are the blue key, up and
the blue key. With this option the last of those is asked for twice, through the gate of
`--calibration-twice` and with its window: the first press on the first option is kept
back, and the same key again goes if it is the next key of the keyboard and comes within
the window. Any other key in between and the blue key is a first again; so is one after
the window, and one after a restart. Nothing is shown on the screen for the press kept
back: the instrument stays where it was. Where the cursor will be when stock's key task
gets to a key is known only if that task is waiting with nothing in its queue; with a key
still on its way, the blue key in Settings is taken to be the one on that option and kept
back. No byte of stock changes: the builder checks the eight places of stock's handler
that the gate goes by, and refuses a stock file that does not have them. The gate keeps
one pair of counts for the two keys it asks for twice, and `KEY`'s answer says which of
them waits (Protocol). Not flashed on a unit: emulated, with stock's own handlers run for
every key the image's scan sends.

**The multimeter's last readings as a graph (`--meter-trend`; optional, needs `--key-orders`).**
Stock's multimeter has three boxes under the reading, MAX, MEAN and MIN, drawn by one
routine that its display task calls in one place, and up and down do nothing there. With
this option up puts a graph of the last readings where the boxes are, up again makes it
slower, and down brings the boxes back.

- What is kept: the reading the screen has when that place is painted, as the counts it
  shows (the number without its point: 2.238 with three decimals is 2238), 112 of them, the
  oldest first, in the link's own RAM; whichever is on the screen, the graph or the boxes.
  Nothing is kept of a text on the screen (`.OL`, the blank), of a reading under HOLD, or
  of one over 32767 counts.
- The pace: one reading every 536, 2679 or 8036 ms, so that the 112 span 1, 5 or 15
  minutes. The times are counted on stock's tick count and go on by the period at each
  reading kept, not by when the paint came, so the readings are that far apart on average
  however often the screen paints, as long as it paints more often than that. After a time
  with nothing to keep (another mode, HOLD, no number) they start from the next paint: the
  graph has no gap for it, and its span is then longer than it says.
- The readings start over when the function, the unit, the decimals or PRM's reference
  change: counts of 2.238 V and of 22.38 V are not on one scale. So a change of range
  empties the graph. A change of pace does too.
- With PRM on the decimals alone do not empty it. Stock's number is then the difference,
  in mV with 4 decimals under 10 mV and with 3 from there (the unit, 2026-12-12), and it
  goes from one to the other as it moves. The readings kept go to the fewer decimals, each
  count a tenth of what it was, to the nearest, and a reading of more than 32767 counts at
  its decimals is kept at fewer. They do not go back to more: a difference that has once
  been over 10 mV leaves the graph at thousandths of a mV until it starts over.
- Up and down are in the multimeter's list of keys for an order (`fnlink.py press up`,
  `press down`) while `ms[0xF5D]` is 0. Stock's handlers of the two look at that byte
  there and at nothing else: with 0 in it they change nothing
  (`docs/stock_v120_notes.md`). INFO says so with bit 4 of byte 52; an image with the
  graph and without that bit takes the two from the keyboard only.
- What is drawn, in (10, 184) to (309, 235): a frame, the readings from the left, each its
  row in two columns and joined to the one before by a line one column wide (two, on the
  unit, made a solid band of a reading that jumps about), the highest at the top row and
  the lowest at the bottom one, with
  no less than 8 counts between the two, so that a steady reading is a line and not its
  last digit's noise; and at the right the highest and the lowest as numbers, with the
  pace between them (`1min`, `5min`, `15min`). The numbers have no unit: it is the one beside
  the reading.
- How: the display task's call of stock's routine (`0x08010F0A`) goes to the image, which
  keeps the reading and then calls stock's routine itself, unless the graph is on. The
  graph is painted into the band the task is painting, clipped to it, and its numbers by
  stock's own text routine. Everything is in integers; the float on the screen is taken
  apart by its bits. The keys are seen where the gate of `--calibration-twice` is, and go
  on to stock, whose handlers of the two do nothing in the multimeter (emulation: not a
  byte of its state changes). Nothing is saved: a restart leaves the graph as the RAM has
  it, which on the unit has been through a power-off.
- The cave: the graph's code is some 1.2 KB, and with every other option the cave no longer
  fits the 8192 bytes the builder held it to. The limit is 12288 now, and the image with
  every option is 760964 bytes and ends at `0x080C0C84`, in the flash page after the one
  the images without the graph end in. The factory bootloader takes an image up to the end of the
  flash by its code (`docs/hardware_results_2026-12-10.md`), and took three that end in
  that same page on 2026-12-12, of 760716 and of 760740 bytes and this one: each flashed,
  read back the same, the calibration table as it was.
- Measured in emulation with RAM of the unit: the paint with the graph on goes 312 bytes
  under the call, stock's own routine of the boxes 492.

On the unit (2026-12-12, `docs/hardware_results_2026-12-12.md`): the display task paints
that place 5.99 times a second, once a frame of the meter chip, so every pace has paints
to spare; the readings kept were the ones of the meter's log, 0.532 s apart on average at
the first pace; up and down by hand did what is said above. The paces of five and fifteen
minutes were not timed. In Automatic stock leaves the three boxes empty, with or without
this image.
What a host has to know. MENU closes a panel that a key put up, from its grid too, and
goes back one level in one that the list led to (`ms[0x355]`). With the probe's factor at
X10, stock's volts and the link's are the tip's times ten; `fnlink.py volts` goes by it.
With PRM's reference on in the multimeter the screen is the reading less another and no
longer says what is on the leads: the image makes no look on such a reading, so nothing
leaves the voltage entry until PRM takes the reference off, and with the reference on
stock's `dvom_RX` task goes under its own stack, which is why the option asks for
`--meter-stack`. In the panel of a channel that is off, down does not leave the first row
(on the unit with CH2, 2026-12-04, and in emulation): `fnlink.py probe`, `coupling` and
`fft` refuse such a channel with nothing sent. Stock takes PRM in the multimeter only
while the screen has a number, which for a moment after a change of function it has not
(on the unit, 2026-12-10, and in emulation): `fnlink.py press prm` reads the flag of the
reference before and after, and when it has not changed says so and returns 1. What the
display's mode, the persistence,
the mathematics and the FFT do to the records the link sends has not been looked at.

**The generator's amplitude from the host (`fnlink.py amplitude`; the tool alone, on an
image with `--key-orders`).** `FREQ` stores the frequency and programs the timer itself;
the amplitude is not a number that can be stored like that, because stock scales the
hundred samples by it in its table builder, for thirteen waveforms. So the tool has
stock do it, with the keys a person would press: the blue key or MENU to the rows under
the waveform, down to the amplitude's, the blue key into it, up or down a tenth of a volt
at a time, the blue key out, and the cursor back to the row and the level it was on.
After each key it reads stock's own bytes (the level `ms[0xF69]`, the row and the digit
in `ms[0xF6B]`, the amplitude in the generator's block) and gives the next only if they
are what that key does; otherwise it stops and says where the screen is. What changes
the amplitude is therefore stock's handler: it keeps it between 0.1 and 3.0 V, rebuilds
the table, draws the number, and the setting is saved with the others. From 3.0 V to
0.1 V is 29 downs and a few keys more, each handed over by the scan after 0.3 s without a
key. On the unit (2026-12-09,
[`docs/hardware_results_2026-12-09.md`](docs/hardware_results_2026-12-09.md)), with a sine
and a second meter in DC volts on the output: 1.5066 V of mean at 3.0 V, 1.0092 V at
2.0 V, 0.0643 V at 0.1 V and 0.7605 V at 1.5 V, each within 1.5 mV of the first scaled by
stock's table; one reading back at 3.0 V came out lower and unsteady, and did not when
the step was done again.

**A setting by its value (`fnlink.py timebase`, `volts`, `waveform`, `duty`, `function`;
the tool alone, on an image with `--key-orders`).** The way of the amplitude, for five
more settings: the tool reads stock's bytes, orders one key, reads them again, and orders
the next only if they say what that key does; otherwise it stops and says where the
instrument is. What changes the setting is stock's handler for the key. Each of them
alone, with no value, shows the setting and sends nothing. The unit's log has 21 orders
of the five with 77 keys, each key followed by what it does
([2026-12-10](docs/hardware_results_2026-12-10.md)). In emulation each was run with
stock's own handler for every key the scan sent (`test/test_link_emu.py`), and what is
said here of stock's ends, of one channel alone and of SELECT is from those handlers:
the unit was not taken there.

- `timebase 50us`. SELECT until the arrows change the scales (the low bits of the arrows'
  byte 0), right for a faster base or left for a slower one, a step at a time, and SELECT
  until the arrows are in the mode they were found in. Stock's keys stop at 10 ns and at
  20 s per division.
- `volts ch2 500mV`. The volts are the screen's, the probe's factor in them. SELECT to
  the scales, MOVE if up and down are acting on the other channel (bit 7 of the arrows'
  byte), up or down a step at a time, and MOVE and SELECT back. A channel that is off is
  refused. Stock's up and down go by that bit whichever channels are on, and its MOVE
  changes the bit only with both on; so a channel that is on alone with the bit on the
  other is refused too, with nothing sent and the way out said.
- `waveform sine`, `waveform 4`. By its number in the list or by its name, or the start
  or a part of the name when that is one waveform's alone; an image's added entries too.
  MENU to the list, up or down an entry at a time, and the cursor back to the level and
  the row it was on. If it was on the duty and the new waveform has none, it is left on
  the frequency's row and the tool says so.
- `duty 25`. The square's and the sawtooth's, 0 to 100, where stock's keys keep it. To
  the duty's row, the blue key, up or down one percent at a time, left to the tens and up
  or down ten at a time, the blue key, and the cursor back: twelve keys from 50 to 25
  with the cursor on the frequency's row.
- `function ohm`. The multimeter's function by one of twelve names: `auto`, `dcv`, `acv`,
  `continuity`, `diode`, `ohm`, `cap`, `temp`, `dcma`, `acma`, `dca`, `aca`. AUTO for
  Automatic; for the others left or right round the menu, and MOVE for the second
  function of an entry. They are `press`'s keys under the image's rules: in the voltage
  entry left, right and AUTO go only after the two looks, which the tool has the
  multimeter make as `press` does (its MOVE is not in the count of keys the tool prints),
  and with the screen not under 1 V nothing is sent. Of the two ways round the tool never
  takes the one that presses left in the temperature entry, which the image always
  refuses; between two entries outside continuity, resistance and capacitance it does not
  go through those three, where the instrument's source is on the leads; otherwise it
  takes the shorter. From temperature to capacitance that is seven keys, by the voltage
  entry and its looks. On the unit, with the two leads in the air, the look in DC volts
  was made and the one in AC volts was not, so no key went; with the leads joined both
  were made.

An order the image refuses as busy is given again for two seconds; any other refusal
ends the command where it is.

**Meter.** No stock code is hooked. The class's start-of-frame callback (1 kHz while a host
is attached) watches the receive index of stock's USART2 handler and copies the 12 bytes
when a frame completes.

**Scope.** Stock's `fpga` task reads each channel into a 1024-byte buffer and corrects it in
place. The second hook runs in that task, after each SPI3 command, and copies the buffer
only while a host is subscribed; otherwise it costs two loads. A record that is on its way
to the host is never overwritten: newer acquisitions are skipped until it has gone.

**Generator (patch 4).** Stock plays a table of 100 samples in SRAM through a circular DMA
into the DAC, and rewrites it at power-on and when the waveform, the duty or the amplitude is
changed, not when the frequency is. `WAVE` stores samples there. The host gives a position in
the table (0 to 99), never an address; both the position and the count are checked before
anything is stored, and each sample is scaled the way stock scales its own
(`sample * amplitude / 33 + 20`, with the amplitude set on the instrument, held at 3.0 V), so
the DAC stays inside the span stock itself drives it over. The waveform lasts until stock
rewrites the table; the instrument's screen keeps showing the waveform chosen in its menu.
(This is how an image without a "USB" menu entry behaves; with one, see the next paragraph.)

**Menu entries (`--menu-wave`, `--menu-usb-wave`, optional, patch 5).** Stock's list of
waveforms has thirteen entries and the code around it mostly does not care how many there
are. Five kinds of places do, and the builder changes each:

| Where | What changes | Bytes |
|---|---|---|
| `0x0800A9C2`, the "next waveform" key | the last index it steps from: 11 becomes 11 + N | 1 |
| `0x0800C2AA`, `0x0800D912`, `0x0800E5F8`, `0x0802E000` | the first row shown when the list opens: `min(index, 7)` becomes `min(index, 7 + N)` | 8 |
| `0x08029E14`, the table builder's first instruction | a `b.w` to a stub that fills the table for an added entry and otherwise replays the instruction and goes on in stock | 4 |
| six `ldr r0, [r0, #-0x34]` in the list (`0x080157E6` …) | a `bl` that returns the added entry's name for rows past the thirteenth and stock's pointer for the others | 24 |
| `0x080108EA`, `0x080127BC`, `0x0801F8EE` | a `bl` that returns, for an added entry, the index of the stock waveform whose picture it borrows (stock has thirteen pictures of each kind on its drive) | 12 |

An added entry's samples are constants in the cave, scaled like stock's own every time the
table is built, so amplitude and frequency work as for any other waveform and the entry
survives power-off. `--menu-usb-wave` adds a last entry that plays whatever `WAVE` received
last, whole and in order; that copy is in the link's SRAM and lasts until power-off at least (the link's state can outlive one: Known limits), and until
one arrives the entry plays stock's sine. From patch 6, in an image with that entry, `WAVE`
writes the table that is playing only while the entry is selected: sent under any other
waveform, the samples are kept for the entry and the output does not change. The names are ASCII and the same in every language.

The instrument stores the selected index in its settings page as it always did. An image
without these entries does not know an index above 12: before flashing one, select a stock
waveform, or the generator stays silent until you do.

**Languages (`--languages`, optional).** Stock V1.2.0 still has its texts in eight languages
and its fonts still have every character they need, but Settings > Language lists two and
stores the row number. With this option the instruction that loads the row is replaced by a
call to nine instructions in the cave: the first row still gives Chinese, and OK on the
second row steps English, Russian, Japanese, Spanish, Portuguese, German, Korean and back
to English. The list itself still shows two rows, and neither is marked while a third
language is in use. `tools/language_tables.py` checks the tables and the fonts of your own
stock image.

**The frequency played, on the generator's screen (`--generator-real-frequency`, optional).**
Stock's screen shows the frequency that was set. The output plays what the timer's whole
divider gives: the clock over the two registers and over a hundred, the frequency set or
the nearest above it that a whole divider makes (4123.7 Hz for 4116 Hz; table in
[`docs/hardware_results_2026-12-02.md`](docs/hardware_results_2026-12-02.md)). With this
option the row prints that frequency, read from the timer's registers each time stock
draws the row: to the tenth of a hertz under 1 kHz and to the hertz from there up, without
stock's leading zeros, which is how it is told from the one set (`697.3`, `4 124`,
`35 294`, against stock's `00 697`, `04 116`, `35 000`). Stock's own text stays while the
digits of the frequency are being set, with the output off, and wherever the played
frequency, so rounded, is the one set: that is every setting from 2 to 268 Hz, and 1 Hz
with `--generator-1hz` (without it the row says `2.2`); with it, 1029 of the 50000 settings
in all, and the other 48971 print the played one. The call to `sprintf` that formats the
row is the only thing replaced, by a call with the same arguments that writes the text in
the same buffer. In emulation: every frequency from 1 to 50000 Hz, programmed by stock's
own routine, against the arithmetic in exact fractions, and stock's routine for the rows
run whole.

**The AC note (`--meter-ac-note`, optional).** The AC V screen shows the frequency the
meter chip sends, and the chip sends 0 when it has none: on this unit, under about 1 V
([`docs/stock_v120_notes.md`](docs/stock_v120_notes.md), "Multimeter"). And the reading
itself falls off with frequency: against a second meter on a sine of 1.05 V it was within
0.14 % from 49 to 697 Hz, 0.62 % low at 1087 Hz, 2.19 % low at 1694 Hz and 8.57 % low at
2640 Hz. With this option the frequency is drawn in orange from 1000 Hz up, and the `0 Hz`
beside a number of twenty counts or more is drawn as `? Hz`. Nothing else on the screen
changes, and neither does the reading or what the link streams. The call that draws that
text is the only thing replaced, by one that passes the same eight arguments on with
another colour or another text. In emulation: 8316 states of the frequency, the reading
and its decimals, the pixels against stock's own routine, and the end of stock's routine
for the screen run whole.

**Key orders (patch 9, `--key-orders`, optional).** Everything above reads the instrument,
or writes the generator. This presses its keys, and an instrument's keys change what its
inputs are connected to. So it is off unless the image is built for it, and what it can do
is a short list written into the image, not something a host chooses.

How a key goes. Stock scans its fifteen keys every 10 ms, in the callback of a timer, and
sends the code of the one it finds, 1 to 23, to a queue; a task of its own takes it from
there and calls the handler of that code. `KEY` sends nothing itself: it stores an order,
and one instruction of that scan, the load of the key it has found, goes through the cave,
which hands the scan the order's code when the scan found no key. The scan then sends it
with its own call, to its own queue, and stock's own handler does the rest. Nothing of
stock's is called from the link, and no handler is entered that a key of the keyboard
would not have entered.

The list, by the mode the instrument is in:

| Mode | Keys an order may be |
|---|---|
| Multimeter | AUTO, MOVE, left, right, the blue key (HOLD), and the two that change mode: to the oscilloscope, to the generator |
| Oscilloscope | AUTO, MOVE, SELECT, the four arrows, the blue key (run and stop), to the multimeter, to the generator |
| Generator | MENU, the four arrows, the blue key, to the multimeter, to the oscilloscope |
| Oscilloscope with a panel or its menu up | MENU, which closes it |
| Any other | none |

The three that change mode are stock's own: MOVE, SELECT and TRIGGER, held, take it to the
multimeter, the oscilloscope and the generator without the screen of the modes. What is
not on the list in any mode: the power key (stock saves its settings to flash and switches
off), SAVE and SAVE held (a capture is written), AUTO held (the oscilloscope calibrates
itself against whatever is at its inputs), MENU held (the screen of the modes, where
Settings, with its factory reset and USB Sharing, is one key away), PRM held and the blue
key held, PRM in the multimeter (it makes the reading relative to the one it has at the
key, so that the screen stops saying what is on the leads), and the keys that open the
oscilloscope's panels, whose inside is not on the list either. (That is the list of
`--key-orders` alone. `--key-panels` and `--key-menu`, above, add some of these, each on
request.)

An order is sent only if all of this holds when the scan gets to it, and is refused or
dropped, with the reason, if not:

- it is on the list for the mode the instrument is in at that moment;
- stock would take a key: its key task throws keys away while AUTO's sequence, a
  calibration, a change into the multimeter or a save is under way;
- in the multimeter, for the keys that could put the instrument's own source on leads
  that are on a voltage: the multimeter has looked at them, in DC and in AC, and shows
  nothing (below);
- no key is down, and none has been, nor an order sent, for 300 ms;
- the queue is empty and the key task is waiting on it, so that the handler runs in the
  mode that was checked;
- the order is not a second old. One that is, is dropped: an order acts at once or never.

One order at a time; a second one while the first waits is refused. The request has to
carry a fixed word, and the order is stored with its complement.

The multimeter. Three of its functions put the instrument's own source on the leads:
continuity and diode, resistance, capacitance. Left and right go round its menu one entry
at a time (Automatic, voltage, continuity and diode, resistance, capacitance, temperature,
milliamperes, amperes) and AUTO goes to Automatic from any of them: that is what stock's
handlers do, each run from each entry in emulation, and what the keys did on the unit.
So there are two ways into the three from outside them, and each has its rule:

- right, in the voltage entry. It goes only if the image has *looked* at the leads in DC
  volts and in AC volts, and they are quiet now. A look is a second and a half in a row of
  the screen showing a number under 1 V, in volts, not held and not relative (PRM), with
  at least six frames of the meter chip arriving in that time, and it counts for four
  seconds. Two looks, because each function is blind to what the other measures: the mains
  on the leads read as nothing in DC volts, a battery as nothing in AC volts. And at the
  moment of the key the function the multimeter is on has to have been under 1 V for the
  last 200 ms. MOVE goes between DC and AC and is never refused there, so the second look
  is one MOVE and a second and a half away; `fnlink.py press` makes both by itself;
- left, in the temperature entry, which would go to capacitance. It is always refused:
  nothing can be known of a voltage there. The way to capacitance is round by the voltage
  entry.

Left and AUTO in the voltage entry go to Automatic, where it is the meter chip that
decides what to do with the leads; stock itself starts the multimeter in Automatic
whatever is on them. They are asked for the two looks all the same. Every other key of
the list leaves the leads as they are or takes the source off them, and goes: MOVE, the
blue key, the two that change mode, right and left between the other entries, anything in
Automatic. With an entry beyond the eight (the chip's calibration screen) nothing goes.

The looks are kept by the scan itself, 100 times a second, order or no order, and are
lost when the multimeter leaves the voltage entry, when the instrument leaves the
multimeter, after ten scans missed, and at a reset. A key refused for want of a look
answers 8; one that had the looks and found a voltage on the screen during its second
answers 5.

What it is not. The looks are what the screen says, twice. They do not protect the input,
which is as protected as stock's hardware makes it and no more. They say nothing of a
voltage the meter does not show: an alternating one above its band (1.05 V at 2640 Hz
read 0.96 V on the unit, and less above that), or one on leads that were moved in the
four seconds a look counts for. And nothing puts a look between a key and the leads in
the other entries. **Do not use key orders with the multimeter's leads on anything that
could hurt it or you in another function.** A key order also sounds the key click and
restarts stock's count towards its automatic power-off, as a key does.

In emulation (`test/test_link_emu.py`): every mode with every code (65536 pairs) through
the request's check and through the scan's; each condition above on its own; the scan run
for real with the fifteen keys pressed, held and combined, the same from stock's image
and from this one; stock's handler for every key of the list over settings of its mode.
For the multimeter: 120 000 scans of a screen whose function, number, unit, HOLD,
reference, frames and clock change at random, the image compared after each with the rule
written a second time, and every key that wanted the looks compared with what the record
of the scans themselves says; 113 400 states of the menu, the key and the looks; leads
"on" the mains, a battery, 12 V with ripple and -48 V, through DC, MOVE, AC and back, with
stock's scan run for real, orders by request and frames through stock's own USART
handler: the key was refused every time; 90 000 scans more with the leads going on and
off voltages at random under a host that follows the procedure three times in four and
orders keys blindly the fourth: right, left and AUTO left the voltage entry 14, 12 and 10
times, each with both looks and the quiet 200 ms in the record of the scans before it;
and `fnlink.py press` making the looks.
`test/test_key_mutants.py` then takes the conditions out one at a time: 87 copies of the
code of the key orders, each with one condition removed or one limit moved by one, and
the tests fail on every one of them.

Away from the repository, on RAM read from the unit, with stock's queue, its send and its
handlers run for real: an order arrives in the queue as a key does and wakes the key
task, the scan uses 156 bytes of stack with an order as with a key, and 1.15 million keys
of the list in random order never reached the routine that saves, the one that programs
flash, the calibration or a mode off the list. On the same RAM, stock's frame handler
with the reference of PRM on turns 9.199 V on the leads into 0.000 on the screen, which
is why a relative reading is no look.

On the unit (2026-12-04, [`docs/hardware_results_2026-12-04.md`](docs/hardware_results_2026-12-04.md)):
73 orders, 51 keys sent, in the three modes and from each to the next. In the multimeter
the blue key, MOVE and the arrows round the menu; `fnlink.py press right` with the leads on
nothing made the two looks and went to continuity. With the
generator's sine on the leads (1.5 V in DC volts, 1.05 V in AC volts) nothing left the
voltage entry, by name or by code. Nor with one of the two taken away: at 10 kHz, where AC
volts read 0.05 V, the look in AC was made and the one in DC was not; through a capacitor,
where DC volts read 0.0006 V and AC volts 1.0533 V, the look in DC was made and the one in
AC was not, three times of three. Nor with HOLD on, nor with the reference of PRM, which on
the unit turned 1.5064 V into a few tenths of a millivolt. Left in the temperature entry
was refused. A key held down on the keyboard made an order wait and drop; a key ordered
right after AUTO in the oscilloscope was refused as busy. The flash read back as built
afterwards and the calibration table was the one from before. The timer task, where this
code runs, had 176 bytes of its 512 never reached at the end, 184 before.

**The list of languages (`--language-menu`, optional, instead of `--languages`).** Settings >
Language shows the eight languages as eight entries, four to a page: 中文, English, Русский,
にほんご, Español, Português, Deutsch, 한국어. The cursor moves through them with the keys that
move it through any other setting, the one in use carries stock's mark, and OK chooses the
one under the cursor. Two things are changed in stock for it. The byte that says where the
cursor stops in this setting goes from 1 to 7 (`0x0800B1D8`, in a table with one byte per
setting); stock's OK handler already stores "the row under the cursor plus one" and is left
alone. And the first instruction of the Language case of the routine that paints a
setting's options (`0x0801CF7E`) becomes a branch to ~470 bytes in the cave that paint four
rows the way stock paints the four of Auto Shutdown, with stock's own picture and text
routines, pictures, font and colours, and then leave through that routine's own exit. The
names are each language's own, except that stock's fonts have no glyph for 日, so Japanese is
written in hiragana; the builder checks every character of every name against the five
fonts of your image. While the cursor is still in the list of settings the panel shows the
page of the language in use; opening it puts the cursor on the first entry, as stock does.
The panel runs in stock's display task and takes 56 bytes more of its stack than stock's
own; `fnlink.py tasks` reads how much of each task's stack has ever been used.

**Texts (`--texts FILE`, optional).** The translations stock still carries were not all made
to fit, or checked. Stock's text routine breaks a text that is too wide for its box into
lines at its spaces; if the lines do not fit the height of the box it breaks anywhere
instead and draws from the top, and what falls below the box is lost or lands on whatever
is there. So in Spanish the multimeter's title reads "Voltaje de Corriente" over DC and AC
volts alike, the word that differs having gone to a second line that the title does not
have, and the generator's third setting loses its last letter for one pixel. Other names
are just not what the thing is called.

Stock keeps its texts as pointers in tables with a row per language, so a text is replaced
by pointing its slot at a string of ours after the cave's code: data only, no code. A file
of `SLOT WAS FONT WIDTH HEIGHT TEXT` lines says which. The builder lays each text out as
the routine's first pass does, with the advances of stock's own font, and refuses a slot
that does not hold the pointer expected, a character without a glyph, a word wider than the
box, and more lines than the box is high. The emulator suite then runs stock's routine
itself on every text and checks that each line is drawn, and nothing outside the box.

`texts/es.txt` has eighteen: the multimeter's six titles (Tensión continua, Tensión alterna,
Corriente CC (mA), ...), the generator's three labels (Frec., Ciclo, Amplit.), six of its waveform names
(the sawtooth, the two staircases, the two exponentials and the sinc pulse), and three
entries of the oscilloscope's menu that stock breaks in the middle of a word (Ajustes de
CH1, Ajustes de CH2, Ajustes de disparo). The texts in
such a file are ours; FNIRSI's are not copied into this repository.

Some of stock's tables have no Spanish to replace: two rows, Chinese and English, and every
other language is shown the English one. The labels of the channel and trigger panels, the
trigger's modes, the multimeter's MAX / MEAN / MIN and the oscilloscope's measurement labels
are like that. `texts/es-english-rows.txt` puts Spanish in eighteen of those English slots
(Canal:, Sonda:, Acoplamiento:, Modo:, Flanco:, Simple, MEDIA, Frec:, Vmáx:, ...), with
the consequence its first lines spell out: **the instrument then shows those texts in
Spanish in every language but Chinese**. It is a file for a unit that stays in Spanish, and
it goes after `texts/es.txt`: `--texts` can be given more than once. Besides the suite's
check of each text, stock's own routines were run in emulation on a RAM dump of the unit
(not kept here) and painted both panels, the bar and the boxes whole with it. It is on
the unit since 2026-11-26: the flash reads back as built, the calibration table is
unchanged, and photographs show the oscilloscope's measurements under their Spanish labels
and the panels of a channel and of the trigger, all whole. The bar with "Simple" and the
multimeter's boxes on the unit have not been reported.
The grid of buttons where the measurements are chosen stays as stock has it: those words
are not strings of the image.

`texts/pt.txt`, `texts/de.txt` and `texts/ru.txt` give Portuguese, German and Russian the
multimeter's six titles and the generator's amplitude label, which stock cuts in those
languages as it does in Spanish, and, since 2026-11-27, what else stock does not draw whole
or cuts inside a word in the generator's labels and the oscilloscope's menu, with a few
names of waveforms: seventeen, twenty-one and thirteen texts. They pass the same checks,
the builder's and stock's own routine in emulation, **but nobody who speaks those
languages has reviewed the wording and none has been seen on a unit**; each file says so.
A correction from a speaker is welcome.

## Build

```bash
sudo apt install gcc-arm-none-eabi
python3 build_link_image.py --stock APP_2C53T_V1.2.0_251015.bin --out APP_2C53T_V1.2.0_link.bin
```

`--generator-1hz` makes the generator's own keys give 1 Hz at 1 Hz (above).
`--generator-real-frequency` and `--meter-ac-note` change what two of stock's screens
print (above).
`--key-orders` adds the `KEY` request (above). Without it the image has no such request
and its key scan is stock's, byte for byte.
`--calibration-twice` and `--boxes-reset` add to it what is said above; without them the
image is the one `--key-orders` alone gives.
`--key-panels` and `--key-menu` add the second list of keys and the third (above); the
third needs the second and `--meter-stack`.
`--key-watch` adds the counts of the keyboard's keys and the lock (above; it needs
`--key-orders`), and `--generator-off-at-start` the output off at power-on. Either makes
`INFO` four bytes longer (Protocol). Without them the image is byte for byte the one the
other options give.
`--meter-trend` adds the multimeter's graph (above; it needs `--key-orders`), sets bit 3
of that same byte of `INFO`, and replaces one call of stock. Without it the image is byte
for byte the one the other options give, and the cave's limit, 8192 bytes before it, is
12288.
`--reset-twice` asks twice for Factory Reset's first option (above; it needs
`--calibration-twice`, whose gate and window it uses), and makes `INFO` those four bytes
longer too. Without it the image is byte for byte the one the other options give.
`--languages` adds the language call described above, `--language-menu` the list of
languages (one or the other), `--texts texts/es.txt` the Spanish texts (and
`--texts texts/es-english-rows.txt` after it, if the unit is to stay in Spanish), and the menu entries
are added like
this (each with the stock waveform, 0 to 12, whose picture it borrows after the `@`):

```bash
python3 build_link_image.py --stock APP_2C53T_V1.2.0_251015.bin --out APP_2C53T_V1.2.0_link.bin \
    --menu-wave "Triangle 25/75=triangle:25@2" --menu-wave "Gauss Pulse=gauss@12" \
    --menu-wave "Burst 10=burst@10" --menu-wave "AM 80%=am@11" --menu-usb-wave "USB Wave@0"
```

A shape is one of `fnlink.py wave`'s (`pulse:25` and `triangle:25` take a duty,
`harmonics:1:1,3:0.33` a list) or a text or CSV file with one period. Up to eight entries.

An entry's label is what the list shows in every language, and what `INFO` reports. To
give the entries a name of their own in one language, add `--menu-names` with the
language's code (`zh en ru ja es pt de ko`) and one name per entry, in order, an empty one
to keep the label:

```bash
    --menu-names "es=Triangular 25/75|Campana de Gauss|Ráfaga de 10 ciclos|Portadora modulada (AM)|Onda USB"
```

The builder checks each name against the 18 px font and the row of the list (100 x 36: two
lines at most, broken at a space) as it does the texts above. Stock's fonts have á, í, ó, ñ
and ü, but no é or ú: a name with one of those is refused, because the routine would stop
the text there.
Without any of these options the image has the link and nothing else. `--without-scope-hook` leaves the `fpga` task untouched (the SysTick hook is then the only
change, the same site OpenScope's stock_caplog uses on hardware). That image still offers
the link, memory read and the meter stream, and is the one to flash first.

The builder refuses any image whose sha256 is not V1.2.0 (`a17c5c35…c760`), checks the
stock facts the cave relies on, and re-reads its own output. With Ubuntu 24.04's
`gcc-arm-none-eabi 15:13.2.rel1-2` the results are in `reference/`: patch 3, the one that
has been on hardware, `*_patch4*.json` for patch 4 with and without `--languages`, and
`*_patch5*.json` for patch 5 without options and with five menu entries (`AM 80%=am@10` there),
and `*_patch6*.json` for patch 6: without options, with the example above, with it and
`--languages`, with it and `--language-menu`, with those two, `--texts texts/es.txt` and the `--menu-names` line above (`*_es.json`),
with all of that and `--texts texts/es-english-rows.txt` (`*_es_english_rows.json`), and
with `--language-menu` alone.
For patch 7: `*_patch7.json` without options, `*_patch7_generator_1hz.json` with that
option alone, and `*_patch7_menu_langmenu_es_english_rows_generator_1hz.json` with every
option of the example and `--generator-1hz`. For patch 8, the same three as
`*_patch8*.json`, the last of them the image on the unit; `*_patch8_screens.json` with
`--generator-real-frequency` and `--meter-ac-note` alone, and
`*_patch8_menu_langmenu_es_english_rows_generator_1hz_screens.json` with every option.
For patch 9: `*_patch9.json`, `*_patch9_generator_1hz.json` and `*_patch9_screens.json` as
before, `*_patch9_menu_langmenu_es_english_rows_generator_1hz_screens.json` with every
option but the key orders, `*_patch9_keys.json` with `--key-orders` alone and
`*_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys.json` with every option.
With `--calibration-twice` and `--boxes-reset`, which do not change it either:
`*_patch9_keys_calibration_twice_boxes_reset.json` with `--key-orders` and the two, and
`*_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys_meter_stack_calibration_twice_boxes_reset.json`
with every option.
With `--key-panels`: `*_patch9_keys_panels.json` with `--key-orders` and it, and
`*_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys_meter_stack_calibration_twice_window5_boxes_reset_panels.json`
with every option and `--calibration-window 5`.
With `--key-menu`: `*_patch9_keys_meter_stack_panels_menu.json` with `--key-orders`,
`--meter-stack`, `--key-panels` and it, and
`*_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys_meter_stack_calibration_twice_window5_boxes_reset_panels_menu.json`
with every option and `--calibration-window 5`.
With `--key-watch` and `--generator-off-at-start`: `*_patch9_keys_watch.json` with
`--key-orders` and the first, `*_patch9_generator_off.json` with the second alone, and
`*_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys_meter_stack_calibration_twice_window5_boxes_reset_panels_menu_watch_generator_off.json`
with every option and `--calibration-window 5`.
With `--reset-twice`: `*_patch9_keys_calibration_twice_boxes_reset_reset_twice.json` with
`--key-orders`, the gate's two and it, and
`*_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys_meter_stack_calibration_twice_window5_boxes_reset_panels_menu_watch_generator_off_reset_twice.json`
with every option and `--calibration-window 5`.
With `--meter-trend`: `*_patch9_keys_trend.json` with `--key-orders` and it, and
`*_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys_meter_stack_calibration_twice_window5_boxes_reset_panels_menu_watch_generator_off_reset_twice_trend.json`
with every option and `--calibration-window 5`.
Every one with `--key-orders` is of the code as it is now, in which a restart ends an
order, the multimeter's looks and, with `--calibration-twice`, the first long press. The
image on the unit is the one with every option but `--key-menu` as the code was before
all of that, `659a8978…5eab1`: its manifest is the one of that name at commit `bf62cce`.
With `--meter-stack`, which does not change the patch number: `*_patch9_meter_stack.json`
with it alone and `*_patch9_menu_langmenu_es_english_rows_generator_1hz_screens_keys_meter_stack.json`
with every option.

No patched image is distributed: it contains FNIRSI's firmware.

## Test (no hardware)

```bash
python3 -m pip install unicorn
python3 test/test_link_emu.py --stock APP_2C53T_V1.2.0_251015.bin --image APP_2C53T_V1.2.0_link.bin
python3 test/test_decode.py
python3 test/test_meter_stack.py --stock APP_2C53T_V1.2.0_251015.bin --image APP_2C53T_V1.2.0_link.bin
python3 test/test_key_mutants.py --stock APP_2C53T_V1.2.0_251015.bin   # about an hour: see below
```

`test/test_link_emu.py` runs the image's own code. One thing in it is the emulator's and
not the image's: unicorn 2.1.4 leaves the IT state of a conditional store behind when a
memory hook has seen that store, and the next block then runs as if inside an IT block,
with one of its first two instructions skipped. Up to patch 8 that made the emulated link
store a wrong kind for the report after a completed scope record, which no check looked
at; with the code elsewhere it made it send from a wrong address, which is how it was
found. The harness now clears that state at its hooks (`drop_stale_it` in
`test/usbemu.py`), and its first check after the image's RAM shows the emulator with and
without it on eight instructions.
Its transport lets one thread at a time into the emulator: `fnlink scope` reads the
reports in a thread of its own while its main loop writes, and from the commit that
gave it that thread to the one that gave the transport its lock the run ended there, in
a segmentation fault or an unmapped read.

`test/test_key_mutants.py` tests the tests of the key orders. It builds the image 87 times,
each time with one thing wrong in the code of the key orders (a condition an order has to
meet taken out, or a limit moved by one: a look of 149 scans, the DC look not asked for,
a held reading counted as quiet, an order sent over a key of the keyboard...), and runs the
key orders' part of `test/test_link_emu.py` on each. Every one has to make a check fail;
a change that no check notices is a condition nothing tests, and the script says which.
It found three such gaps while the key orders were being written (a limit of 100 ticks
that 101 passed, a register the stub was not shown to restore, and a count of frames only
the long random run met), and each now has its check. After those it builds fifteen more
with `--calibration-twice` and `--boxes-reset`, each with one thing wrong in their code
(the first AUTO held let through, the mode or the 3 s not looked at, MOVE held kept back
too, the boxes emptied in any mode, SAVE not sent...), against the same image built right;
and five for the first long press at a restart (not forgotten, forgotten one tick short
or one tick long, at every tick, or only in the link's modes).
And sixteen with `--key-panels` and `--calibration-window 5` (the blue key on every row of
a channel's panel, the level or the panel not looked at, PRM's panel taken for a channel's,
CH1 in the multimeter or with the menu up, the window left at 3 s...), the same way.
And thirty-seven with `--key-menu` on top of those (a key more or a key less on the menu's
list, in each panel and on the grid, a row, a place or a cell more, the panel told by the
whole byte, PRM with a panel up or in a function of the multimeter it is not for...).
And thirty-five with `--key-watch` (the power key dropped too, the lock with no end, 100
ticks short or 100 long, the bus not looked at, a restart that leaves it, a key counted
under the wrong code, the keyboard not looked at while an order waits, the two flags, the
fields not set up, the answer's bytes...).
And thirty with `--reset-twice` (the level, the setting or the option not looked at, the
setting with its high bits, the wrong setting, mode or key, the queue or the key task not
looked at, another key that does not start it over, the mark; and, since AUTO held goes
through the same lines in such an image, the calibration's mutants built that way).
And seventy-four with `--meter-trend` (PRM's readings at fewer decimals and what still starts them over, the rounding of a count made coarser, the two keys in the multimeter's list and the byte it goes by, in the image and in the tool; the keys in another mode, another key, the pace and its times, the
state not looked at, what is kept that should not be, the rounding, the sign, each of the
four changes that start the readings over, the oldest reading, each side of the band, the
place not cleared, the scale, the line not joined, the frame, the numbers, stock's routine
called with the graph on or not called with it off).
Eight of the 87 are for a restart: the boot never said young to the scan, said so one
tick short or one long, at every tick or only in the link's modes, the scan not taking
what it was told, and the order or the looks left standing.

`test/test_shown_value.py` recounts, from the logs of `sessions/`, the two facts about
stock's multimeter that the key orders' rule is built on: how often the number stock
keeps for the screen is the count before its decimal point, and for how many frames a
reading stays.

`test/test_meter_stack.py` is for `--meter-stack` (leave `--image` out and it applies that
one byte to stock itself). Stock's own routine creates its queues, timers and tasks on the
RAM its start-up leaves: for stock the eight stacks come out at the addresses
`fnlink.py tasks` read on the unit; for the image the task has 768 bytes, nothing before
it has moved and 712 bytes of the heap are still free. Then the task handles frames of
`sessions/` in each function they have, without and with the reference of PRM, and the
depths are the 280, 304 and 320 above. Run on an image without the option, four of its
checks fail.

`test/test_decode.py` needs nothing but Python: it decodes the real captures in `test/data/`
(the eight functions of the multimeter's key cycle on known inputs, and the instrument's own
generator on the scope)
and compares them with what the instrument showed. `test/test_bu86x.py`,
`test/test_response.py`, `test/test_frequency.py`, `test/test_pairs.py`, `test/test_steps.py`, `test/test_sweep.py`,
`test/test_inputs.py`, `test/test_curve.py`, `test/test_component.py`, `test/test_gain.py`, `test/test_junction.py`,
`test/test_current_check.py`
and `test/test_records.py` are of the same kind, for the second
multimeter's packets and its logs beside the 2C53T's, for `response` and its captures,
for `pairs`, `steps`, `sweep`, `curve`, `component` and `current-check`, and for what `scope` says of a
record that did not arrive and `levels`.

`test/usbemu.py` runs the image's real code in Unicorn against register-level models of the
USB device peripheral, USART2 and SPI3, with a minimal USB host:

- the unpatched image is enumerated first as a control and must come up as stock's
  `2e3c:5720` "AT32 Mass Storage";
- meter frames go through stock's real USART2 interrupt handler, byte by byte;
- acquisitions go through stock's real `fpga` task, and the patched task is compared with
  stock's — registers at every command boundary, SRAM, peripheral writes — for all nine
  commands and over 80 random scope states;
- every SRAM write made by cave code is audited.

What emulation cannot show: electrical behaviour, real host drivers, the effect of the
extra copy on acquisition timing, and whether a connected USB transceiver adds noise.

## Host tool

```bash
python -m pip install hidapi
python fnlink.py info
python fnlink.py dump-cal cal_0x08006000.bin     # 4 KB settings/calibration page, read twice
python fnlink.py cal-info before.bin after.bin   # where two such dumps differ (no device needed)
python fnlink.py cal-check cal_0x08006000.bin    # its signature and how many values of the table are out of range: places, never values
python fnlink.py cal-ram cal_0x08006000.bin      # whether stock's copy of the table in RAM is what the page has: counts, never values
python fnlink.py snapshot "stopped, 10us" 0x200000F8:56 0x20000EA8:96 --out session.txt
                                                 # labelled RAM blocks added to a text file, one call per step
python fnlink.py watch 0x2000013D:1 --seconds 5  # one small block read over and over: every change, with its time
python fnlink.py verify APP_2C53T_V1.2.0_link.bin
python fnlink.py read 0x20001060 16
python fnlink.py tasks                           # stock's tasks: stack size, in use, deepest since power-on
python fnlink.py status                          # generator settings, scope measurements, meter MAX/MEAN/MIN
python fnlink.py status --events                 # the same from the status stream (patch 3)
python fnlink.py keys --out keys.txt             # log what changes while you press the instrument's keys; typed lines are notes
python fnlink.py keys --guide "up,down,blue"     # the same, the tool saying which key to press next, one every 5 s
python fnlink.py wave sinc                       # patch 4: one period of a built-in shape into the generator
python fnlink.py wave harmonics --harmonics 1:1,3:0.33,5:0.2
python fnlink.py wave --file one_period.csv      # any count of numbers: resampled to 100, stretched to full scale
python fnlink.py wave --show                     # the table being played, drawn; writes nothing (any patch)
python fnlink.py wave --show --out sine.txt      # ... and saved, for `shapes`
python fnlink.py shapes sine.txt square.txt      # each table's RMS and rectified average against the first (no device)
python fnlink.py meter                           # live display digits, function, raw frame
python fnlink.py meter --second-meter           # the same, with a Brymen BM869s's readings between the frames (second_meter/)
python fnlink.py meter --seconds 600 > log.txt   # ten minutes by the instrument's clock, then stop
python fnlink.py pairs log.txt --csv log.csv     # what each meter read in a log and by how much they differ (no device)
python fnlink.py steps log.txt --csv steps.csv   # the levels a stepped source stayed on in a log, and both meters at each (no device)
python fnlink.py sweep dc --second-meter --out dc.txt   # patch 4: the generator steps its own output while both meters are logged
python fnlink.py freq 1000                       # patch 7: the generator's frequency, 1 to 50000 Hz; alone, it shows it
python fnlink.py amplitude 2.5                   # --key-orders: the generator's amplitude, 0.1 to 3.0 V, by stock's own keys; alone, it shows it
python fnlink.py waveform sine                   # --key-orders: the generator's waveform by its name or its number, by stock's own keys; alone, the list
python fnlink.py duty 25                         # --key-orders: the duty of its square or sawtooth, 0 to 100 %; alone, it shows it
python fnlink.py timebase 50us                   # --key-orders: the oscilloscope's time base, 10ns to 20s per division; alone, it shows it
python fnlink.py volts ch2 500mV                 # --key-orders: a channel's volts per division as the screen shows them; `volts ch2` shows them
python fnlink.py function ohm                    # --key-orders: the multimeter's function (auto dcv acv continuity diode ohm cap temp dcma acma dca aca),
                                                 # under `press`'s rules and with its looks; alone, it shows it
python fnlink.py press                           # patch 9 with --key-orders: the keys the mode takes and how the last order ended
python fnlink.py press right                     # one key, sent by the instrument's own scan; then what the mode shows.
                                                 # In the multimeter's voltage entry the tool first has it look at the leads
                                                 # in DC and in AC (with MOVE), and sends nothing if either is not under 1 V
python fnlink.py probe ch1 x10                   # --key-menu: a channel's probe factor, in its panel by stock's own keys; `probe ch1` shows it
python fnlink.py coupling ch2 dc                 # --key-menu: a channel's coupling, dc or ac; alone, it shows it
python fnlink.py fft ch1 on                      # --key-menu: a channel's FFT on or off; alone, it shows it
python fnlink.py display xy                      # --key-menu: the screen draws CH2 against CH1; `display yt` back; alone, it shows which
python fnlink.py press ch1                       # --key-panels: CH1's panel up; then `press down`, `press ok`, `press menu`
python fnlink.py press menu                      # --key-menu, in the oscilloscope: its menu up; then `press down`, `press ok` ... `press menu`
python fnlink.py press prm                       # --key-menu: the panel of the measurements (`press ok`: its grid); in the multimeter's
                                                 # DC volts and resistance, the reading relative to the one it has, and again, as it was
python fnlink.py press output                    # --key-panels, in the generator: the output off, and on again
python fnlink.py press --code 14                 # a key by stock's code, with no help from the tool: to see the image refuse
python fnlink.py trend                           # --meter-trend: the multimeter's graph as the image keeps it: on or off, its pace,
                                                 # the readings; `--seconds 10` counts the paints of its place in that time
python fnlink.py keyboard                        # --key-watch: the keys found on the keyboard since the link's state was set up, by code,
                                                 # how many were dropped under a lock, and whether one stands
python fnlink.py lock --seconds 30               # --key-watch: the keyboard's keys dropped for that long, all but power; Ctrl-C ends it
                                                 # too, and so does unplugging: the instrument takes them again 3 s after the last request
python fnlink.py lock --off                      # --key-watch: a lock taken off
python fnlink.py sweep frequency --second-meter --out f.txt   # patch 7: one sine at 15 frequencies from 20 Hz to 10 kHz
python fnlink.py sweep-read dc.txt --csv dc.csv  # what such a log says, again (no device)
python fnlink.py scope captures/                 # one file per record: 56 state bytes + 1024 samples; at its end, the link's count and any record that did not arrive.
                                                 # The reports are read in a thread of their own: hidapi keeps only 30 unread and a pair of records is 40
python fnlink.py levels captures/                # how wide each level of the records is, from a slow smooth ramp on the channels (no device)
python fnlink.py response captures/ --f0 100     # gain and phase of CH2 over CH1 at each tone of a multitone (no device)
python fnlink.py frequency captures/              # each channel's frequency counted on the samples, finer than the one on the screen (no device)
python fnlink.py curve captures/ --ohms 995.9    # current against voltage of a part behind a resistor, from both channels (no device)
python fnlink.py component captures/ --ohms 995.9  # what that part is: a resistor or a capacitor and its value, a diode, an LED, nothing, a short (no device);
                                                 # with --reverse FOLDER, a capture of it turned round, the two are told as one part
python fnlink.py transistor part --ohms 995.9    # six captures, part_12 to part_32, each pair of a part's three legs both ways: the base, NPN or PNP,
                                                 # a Darlington, and the collector where the two junctions are far enough apart (no device)
python fnlink.py junction part.txt --ohms 995.9  # the same from a `sweep dc` log with a second meter on the part, and the junction that fits (no device)
python fnlink.py current-check                   # before measuring a current: the meter's own readings say whether it is safe to
```

`meter` prints the reading with its unit (`9.827 kOhm`, `1.028 uF`), in AC V the frequency
stock shows (`2.349 V 49Hz`; only while stock's own state says AC voltage is what is being
measured, and with `Auto` for the function while its menu is on Automatic) and, while HOLD is on, what the instrument's frozen screen shows
next to the live reading (`0.0003 V HOLD:-0.0005V`). A `~` marks the frame or two around a
change of function or of range, when the display and stock's own unit do not agree yet. `scope` saves
each record raw and prints its settings and measurements
(`500mV/div X1  200us/div  Vpp 3.04V  1kHz`). The byte layouts behind both, and how each
field was established, are in [`docs/formats.md`](docs/formats.md).

`pairs` reads a log of `meter` back from the bytes on each line, not from the text beside
them: per meter and kind of reading, how many live readings, the lowest and highest, the
first and last (a drift shows there) and the mean, with the frequency stock shows in AC V
or what the second meter's other display had. Where both meters have readings of one unit
and nature (DC or AC), it gives the 2C53T against the second meter in percent: its lowest
reading against the other's highest, its highest against the other's lowest, and between
the means. Frames and packets that are not a live number (HOLD on either meter, an
overload, a display and a unit that do not agree yet) are counted apart. `--csv` writes
every live reading as a row, for a spreadsheet. `test/test_pairs.py` runs it over the nine
logs of 2026-11-30 and holds the write-ups' figures against it. `meter --seconds` was run on
the unit on 2026-12-01: asked for 20 s, it stopped by itself with 122 frames in 20.1 s.

`steps` is `pairs` for a source that moves in steps: it finds in a log the levels the 2C53T's
reading stayed on for 4 s or more (readings within four counts or 0.3 % of the level's middle
one), leaves out the first 2 s of each, and gives per level the 2C53T's mean, the second
meter's over the same seconds, and the difference, with the span of the differences in
percent at the end. One log then compares the two meters along a whole range instead of at
one point. [`bench/`](bench/README.md) has a source for it: a sketch for an Arduino Mega 2560
that holds 17 voltages from 0 to its supply through a resistor and a capacitor, up and down,
8 s each. The last 1.5 s of each level are left out too: the two meters do not show the next
step at the same moment. `test/test_steps.py` runs the command over a log built as that
source would give it, from real frames and packets with their digits changed, and over the
logs taken with the sketch on 2026-12-01
([`sessions/2026-12-01_staircase/`](sessions/2026-12-01_staircase/README.md)).

`sweep` makes the instrument its own source. The generator's table is the one thing the link
writes, so the tool can store a table, let both meters read what comes out, and store the
next, with nobody at the bench: the generator's clips on the 2C53T's own leads and on the
second meter's. `sweep dc` stores flat tables, which the generator plays as a steady voltage:
61 levels from 0.016 V to 2.99 V, or `--from 1.5 --to 2.2 --points 36 --back` for a closer look
at a stretch, up and down. `sweep amplitude` stores a sine at a tenth, two tenths ... of the
full scale. `sweep crest` stores a sine and then pulses of 50, 20, 10, 5, 3, 2 and 1 samples
of the hundred whose height keeps the sine's RMS (0.296 V at 3.0 V of amplitude), crest
factors of 1 to 9.95. It refuses to start unless the instrument is on its multimeter, in DC
voltage for `dc` and AC voltage for the others, and the generator on the entry of its
list that plays what the link sends; it reads every table back. The log (`--out`) is
`meter`'s, with a line before each step that says what the table holds. Each step lasts 6 s
(`dc`) or 8 s and the readings of its last 2.5 s are the ones kept. What it prints at the
end, and `sweep-read` from the log alone: each step on both meters and their difference;
for `dc`, the line through the second meter's readings against the table (volts a count,
the offset, the worst step) and where the 2C53T's display changes range, going up and coming
down; for the others, each meter's volts for a count of the table's RMS at every step
against the sine's. `sweep tones` stores a full-scale sine of 1, 2, 3, 4, 5, 7 and 10
periods, that many times the frequency set on the generator, to see how each meter follows
it upwards. `sweep frequency` (patch 7) does the same without touching the instrument: one
full-scale sine in the table and the generator's frequency set for each step with `FREQ`,
15 of them from 20 Hz to 10 kHz by default (`--from`, `--to`, `--points`), evenly apart on
a logarithmic axis, then the first again; it ends by putting back the frequency the
generator had, and says where the 2C53T's reading over the second meter's crosses 70.7 % of
what it is at the first. A step in which a meter's kept readings do not stay still (a lead that lost
its contact for a moment, a meter that had not arrived) is marked `~` and takes no part in
what is concluded. `test/test_sweep.py` runs them on a stand-in for the instrument
(`test/meterbuild.py`) and holds the figures of the sweeps taken on the unit on 2026-12-02
([`sessions/2026-12-02_sweep/`](sessions/2026-12-02_sweep/README.md)). The first table is
played once before the sweep counts, so that the first step is not a meter still arriving.

`current-check` is for the moment before a multimeter goes into a circuit as an ammeter: put
across a source instead of in series with its load, it is a short circuit through the meter. It
only reads the meter (a Brymen BM869s through its cable, or the 2C53T's own with `--meter
2c53t`) and asks for four readings in turn: the resistance that will limit the current, with the
source disconnected; the source's voltage, once it has seen the meter in DC volts; the voltage
after the resistor, which is lower when something else joins that point to ground; and only
then the current, which it compares with voltage over resistance. It stops at the first that
is wrong and says why, and no step is passed by an open circuit, which leads in the air give
too. `test/test_current_check.py` feeds it scripted readings, among them those of 2026-11-30,
the good circuit and the 258 mA of the meter put across the source. Its first run with a
meter, a Brymen BM869s on an Arduino's 5 V through 1 kΩ, passed with 5.05 mA against 5.07 mA
expected: [`sessions/2026-12-01_current_check/`](sessions/2026-12-01_current_check/README.md).
With `--meter 2c53t` it has not been run yet, nor with a circuit that should make it stop.

`shapes` says what an AC voltmeter should show of each waveform the generator plays, from the
tables themselves: the RMS about the mean, which is what a meter that measures the RMS shows,
and the rectified average, which a meter that averages shows scaled for a sine. With five
waveforms, a Brymen BM869s and stock's own meter both follow the RMS
([`sessions/2026-12-01_rms/`](sessions/2026-12-01_rms/README.md)).

`status` reads what stock keeps in RAM and the stream does not carry: the signal generator's
settings, the oscilloscope's own measurements with its RUN/STOP state, and the multimeter's
MAX / MEAN / MIN boxes. It needs no other firmware than the one with the link: it is four
`READ` requests. `status --watch 0.25` keeps reading and prints again when something changes.
From patch 3 the link also sends these blocks by itself to a host that subscribes to them
(`status --events`); `fnlink.py info` says whether the link on the unit does.

`wave` writes one period into the generator's table and reads it back. The shapes are `sine`,
`triangle`, `ramp`, `ramp-down`, `pulse`, `sinc`, `gauss`, `exp-decay`, `exp-rise`,
`half-sine`, `abs-sine`, `stairs`, `burst`, `am` and `harmonics`; `--duty` sets the high part
of `pulse` and the rising part of `triangle`, `--invert` turns any of them upside down. The
frequency and the amplitude stay the ones set on the instrument: set the amplitude first,
because the samples are scaled when they are stored. Changing the frequency afterwards keeps
the waveform; changing the waveform, the duty or the amplitude brings stock's own back.

## Protocol

Version 1. Patch 3 adds to it without changing anything a patch 2 host relies on: one more
subscription bit, one more event type, and four more bytes at the end of INFO. Patch 4 adds
one request and one feature bit, patch 5 one feature bit and four more bytes of INFO, patch
7 one request, one more bit of the subscription mask and two feature bits, patch 9 one
request and one feature bit.

One 64-byte report each way, no report id.

| | byte 0 | 1 | 2 | 3 | 4–7 | 8… |
|---|---|---|---|---|---|---|
| request | cmd | seq | len / mask | 0 | address (LE) | — |
| response | cmd \| 0x80 | seq | status | n | address (LE) | payload |
| event | type | seq | kind / channel | n | tick or offset (LE) | payload |

Requests and responses pair up strictly; events may arrive ahead of a response.

- `0x01` INFO: `"2C53LINK"`, protocol, patch, system mode, stream mask, tick count, link
  count, request count, meter frames seen, scope records captured, scope records skipped.
  From patch 3, a feature byte follows (payload byte 36): bit 0 = the link has the status
  stream, bit 1 (patch 4) = it has `WAVE`, bit 2 (patch 5) = the image added entries to the
  generator's menu, bit 3 (patch 7) = it has `FREQ`, bit 4 (patch 7) = `STREAM` takes bit 3 (what that bit covers goes by the patch number: see STREAM). Bits 5 and 6 are not of the protocol: they say the image was built with `--generator-real-frequency` and with `--meter-ac-note`. Bit 7 (patch 9) = it has `KEY`. A shorter INFO means no features. From patch 5, three more fields follow:
  the number of added entries (payload byte 37), the index of the one that plays what `WAVE`
  sent, or 0 (byte 38), and the address of an array of pointers to their names (bytes 40–43),
  which `READ` can follow.
- `0x02` READ: up to 56 bytes from `0x08000000`–`0x080FFFFF` or `0x20000000`–`0x20037FFF`.
- `0x03` STREAM: byte 2 is the subscription mask (1 meter, 2 scope, 4 status from patch 3;
  a link that does not know a bit answers status 3). Every session starts unsubscribed.
  From patch 7, bit 3 (8) is not a stream: while it is set the link stays on the bus in
  system modes 0 and 5 as well as 1 to 3, and from patch 8 in mode 9, the oscilloscope with
  a panel or its menu up. It is cleared like the rest: by a mask without it, by a new session, and when
  stock itself disconnects.
- `0x04` WAVE (patch 4): byte 2 is the number of samples (1 to 28), bytes 4–7 the position of
  the first one in the generator's table (0 to 99), and the samples follow from byte 8 as
  16-bit little-endian values from 0 to 4094 (anything above counts as 4094). The response
  carries two bytes: the amplitude the samples were scaled by, in tenths of a volt, and the
  index of the waveform stock will go back to. A whole table is four requests. Status 2 if
  position + count goes past 100, status 3 for a count of 0 or above 28.
- `0x05` FREQ (patch 7): bytes 4–7 are the frequency in hertz, 1 to 50000. The response
  carries six bytes: the divider given to the timer (32 bits), its period, and 1 if the
  generator's output is on, 0 if it is off, in which case the frequency is stored and the
  timer left alone. Status 2 for 0 or above 50000. A link without it answers status 1.
- INFO's byte 47, in an image built with `--calibration-twice` or `--boxes-reset` (0
  otherwise): bit 0 = AUTO held is asked for twice, bit 1 = SAVE and the request below
  empty the multimeter's boxes. Such an image answers KEY with twenty bytes: after the
  sixteen, the mode a long press of AUTO is waiting for its second in (0 for none), how
  many were kept back and how many let through, and how many times the boxes were
  emptied, each up to 255 and counted from when the link's state was set up, which is
  not every power-on (Known limits). With bit 1, a KEY request for no key
  (byte 2 = 0) with `0x42` in byte 3 empties the boxes if the mode is 1.
  Bit 2 = the image has the second list of keys (`--key-panels`), bit 3 = the third
  (`--key-menu`). The high nibble is the
  window of bit 0 in seconds when it is not 3 (`--calibration-window`), and 0 when it is.
- INFO in an image built with `--key-watch` or `--generator-off-at-start` is 48 bytes
  where it was 44. Byte 52: bit 0 = the keyboard's keys are counted and can be locked,
  bit 1 = the generator's output starts off, bit 4 = up and down are in the multimeter's
  list of keys for an order (with the graph). Bytes 54 and 55: the MCU's flash size
  register (`0x1FFFF7E0`), in KB, as the chip has it. An image with the first answers KEY
  with forty-six bytes: after the twenty (the gate's four are 0 without its options),
  whether a lock stands, how many keys were dropped under one, and twenty-four counts of
  the keys found on the keyboard, the one of code *n* at byte 30 + *n*, each up to 255.
  A KEY request for no key with `0x4C` in byte 3 starts a lock, or renews it, for 3000
  ticks; with `0x55` it ends it.
- INFO in an image built with `--meter-trend` is those 48 bytes too, with bit 3 of byte
  52. The graph has no request of its own: a host reads it with `READ` from the link's
  RAM, 240 bytes at `0x20037A7C`, or `0x20037A9C` in an image with `--key-watch`: the
  mark `0x5254`, a byte that is 1 with the graph on the screen, the pace (0, 1, 2), a
  word with the function, the unit code, the decimals and PRM's reference of what is
  kept, how many readings, a spare byte, a 16-bit count of the paints, the tick count
  from which the next reading is kept, and 112 signed 16-bit counts, the oldest first.
- INFO in an image built with `--reset-twice` is those 48 bytes too, with bit 2 of byte
  52: Factory Reset's first option is asked for twice. In such an image the gate's first
  byte in KEY's answer (byte 24) is `0x80` while that option's first press waits for its
  second, and the mode, as before, while a long press of AUTO does; the two counts after
  it are of both.
- `0x06` KEY (patch 9, and only an image built with `--key-orders`: feature bit 7): byte 2
  is one of stock's key codes, or 0 to ask how the last order stands; bytes 4–7 have to be
  `0x3159454B` (`"KEY1"`), or the answer is status 2. The response carries sixteen bytes:
  the number of the order it is about, its result, its code, the system mode, how many
  orders the scan has sent since the link's state was set up (32 bits), and the multimeter's looks: the scans
  (of 10 ms) the look in DC volts still counts for, and the one in AC volts (16 bits each,
  0 for none), the voltage function being watched (1 DC, 2 AC, 0 none), and of the run
  under 1 V it is in: its scans (up to 150), the frames of the meter chip in it and the
  scans since the last frame. Results: 0 no order yet, 1 waiting for the scan, 2 sent,
  3 not on the list for the mode, 4 stock busy, 5 the looks were there and the multimeter
  did not stay under 1 V for 200 ms in the order's second, 6 dropped after a second,
  7 refused because another is waiting (nothing stored: the number is the waiting one's),
  8 the key wants the two looks of the multimeter and they are not both there. Codes: 2 AUTO, 4 MOVE, 5 SELECT, 10 MENU, 11
  up, 12 down, 13 left, 14 right, 15 the blue key, 17, 18 and 19 to the multimeter, the
  oscilloscope and the generator. A change of mode takes the bus away for a second, as it
  does when the key is pressed by hand; the order's number and result are still there
  when the link is back.
- Status: 0 ok, 1 unknown command, 2 range refused, 3 bad length.
- `0x90` meter event: kind 1 (12-byte `5A A5` frame) or 2 (10-byte `AA 55` echo); payload =
  frame (12), last function word sent to the meter chip, system mode, 2 spare, 40 bytes of
  stock's meter state from `0x20001020`.
- `0xA0` scope record header: channel, tick, 56 bytes of scope state (`state[0x00..0x37]`).
- `0xA1` scope record data: channel, offset, up to 56 samples. 20 reports per record.
- `0xB0` status event (patch 3): one block of stock's SRAM every 100 ms, the ones that apply
  to the current mode in turn. Byte 2 says which: 1 the generator's 10 settings bytes (scope
  and generator modes); 2 and 3 the scope's own measurements of CH1 and CH2, 48 bytes, with
  the run/stop byte after them (scope mode); 4 meter state bytes 40 to 55, the ones a meter
  event has no room for (meter mode). Bytes 4–7 are the tick.

What is inside a meter frame and a scope record: [`docs/formats.md`](docs/formats.md).

USB ids default to `1209:0001`, the pid.codes test PID, which is for private testing only
(`--vid/--pid` change them).

## Known limits

- V1.2.0 only.
- The link is connected in every measurement mode, cable or not.
- The link leaves the bus at every mode change and is back one to two seconds later, and is
  lost while a menu or a panel is up: the host has to reopen the device. A host that sets
  bit 3 of `STREAM`'s mask keeps it through the screen of the modes (patch 7) and under the
  oscilloscope's panels and its menu (patch 8; patch 7 loses the link there), all seen on
  the unit. It still leaves on entering Settings and USB Sharing, and in the modes nobody
  has characterised (6, 8, 10, 11, 12).
- `FREQ` and stock's own keys write the same word and the same timer. A key that changes the
  frequency in the very millisecond a `FREQ` arrives can leave the timer with one's period
  and the other's divider until the next change of frequency.
- After `FREQ` the generator's screen shows the frequency it drew last, not the one set.
- A scope record is 20 reports. Measured: about 33 records per second with one channel on,
  10 pairs per second with both at 2 ms per division; acquisitions that do not fit are
  skipped whole.
- `SET_REPORT` over the control endpoint is not implemented; hosts must use the interrupt
  OUT endpoint.
- The link's state is cleared when its own mark is not in it, and at no other time. On
  the unit it outlived a power-off (2026-12-09: the count of records and the records'
  numbers went on where they were, and the tick count started again). So what the tool
  prints as "so far" or "in the link's count" is not a count since power-on, and the last
  order `press` reports can be one from before it. By the code the wave `WAVE` stored for
  the `--menu-usb-wave` entry is kept in the same way; that was not looked at on the unit.
  What has to end with a restart is ended by the code that owns it: a session's streams
  and its report in flight when a host configures the link; an order still waiting and
  the multimeter's looks by the first key scan of a boot; and the first long press of
  AUTO in the first 3000 ticks of a boot. The last two are in the code as it is now, not
  in the image on the unit, where the order and the looks end by tick counts compared
  and the long press does not end: what that leaves open there is in the
  [results of 2026-12-09](docs/hardware_results_2026-12-09.md#the-links-state-after-a-restart-gone-through).
- With `--meter-trend`: a change of range empties the graph, since its readings are the
  counts on the screen; the numbers beside it have no unit; a time with nothing to keep
  leaves no gap in it; one reading far from the others sets the scale for as long as it
  is in the graph; and up
  and down have been run through stock's handlers in the multimeter's plain screen only.
  With PRM on the readings stay at the fewest decimals stock's number has had since the
  graph started. On the unit (2026-12-12, the evening) the orders of up and down and PRM's
  readings were tried in DC voltage with the leads in the air, at the first pace; an image
  built before that day's last change keeps, with PRM on, only readings within 3.2767 mV
  of the reference and takes no order of up or down. In the lists of readings kept on the
  unit one in eight equals the one before it, with PRM and without; why is not
  established. A change of range with a signal on the leads has not been on the unit.
- With `--reset-twice` the first press on Factory Reset's first option does nothing and
  the screen does not say why; the second, if it is the next key and within the window,
  resets as stock does. It has not been on a unit.
- Under a lock of `--key-watch` the keyboard does nothing but power, and the screen does
  not say so. A host that stops asking, or a cable pulled, gives the keys back within 3 s,
  at the first key pressed after that.
- The meter's MIN box, the generator's settings and the scope's own measurements are not in
  the meter and scope streams. A host reads them with `READ` (`fnlink.py status`) or, from
  patch 3, subscribes to the status stream. Part of their layout is still assumed, see
  `docs/stock_v120_notes.md`.
- `snapshot` and `watch` exist to look at stock while it runs without a debug probe: a set of
  RAM blocks at each step of a procedure, or one counter followed in time (a `READ` takes about
  2 ms, which is the resolution). What they save is meant to be passed on, so both refuse the
  settings/calibration page and the RAM tables stock loads the calibration into
  (`--allow-calibration` overrides). The link still only reads, and only flash and RAM: peripheral
  registers are refused by the patch itself.
- [`sessions/`](sessions/2026-11-25_openscope_parity/README.md) holds what was saved that way
  for OpenScope-2C53T's open questions about stock, and `tools/paused_view_check.py` compares
  what stock draws while stopped with the record it captured.
  [`sessions/2026-11-25_meter_functions/`](sessions/2026-11-25_meter_functions/README.md) has
  the meter's state in each of its twelve functions and the buzzer's counter during a
  continuity test; `tools/exti3_gate.py` and `tools/buzzer_tail_check.py` go with it.
  [`sessions/2026-11-25_generator_ch2_boxes/`](sessions/2026-11-25_generator_ch2_boxes/README.md)
  has the generator's menu entry by entry, CH2 with a signal and the units of the meter's boxes.
  [`sessions/2026-11-25_coupling_probe_time_bases/`](sessions/2026-11-25_coupling_probe_time_bases/README.md)
  has CH1's coupling, the X10 probe setting of both channels and 2 us per division.
  [`sessions/2026-11-26_trigger_edge_slow_time_bases/`](sessions/2026-11-26_trigger_edge_slow_time_bases/README.md)
  has the trigger's edge and two slow time bases, and
  [`sessions/2026-11-26_trigger_coupling_fft_auto/`](sessions/2026-11-26_trigger_coupling_fft_auto/README.md)
  the trigger's mode and channel, CH2's coupling, the FFT rows and what the AUTO key does
  to the oscilloscope's state.
  [`sessions/2026-11-26_measurements_fft_pointer/`](sessions/2026-11-26_measurements_fft_pointer/README.md)
  has stock's measurements with screens to compare, and the block the FFT pointer points
  at.
  [`sessions/2026-11-26_keys/`](sessions/2026-11-26_keys/README.md) has what each key
  changes in the multimeter, the generator and the oscilloscope, from logs in which the
  tool asks for each key and writes it down, the keys inside two of the oscilloscope's
  panels and the cursors among them; the table of keys by mode is in
  [`docs/stock_v120_notes.md`](docs/stock_v120_notes.md).
- The second multimeter of the comparisons, a Brymen BM869s, can be read through its USB
  cable with [`second_meter/bu86x.py`](second_meter/README.md) (read-only).
  [`docs/brymen_bm869s_packets.md`](docs/brymen_bm869s_packets.md) has what the meter
  sends in each of its functions, from a log of 75 steps. `fnlink.py meter --second-meter`
  logs it between the 2C53T's frames; the first four comparisons taken that way, a voltage
  and three currents, are in
  [`sessions/2026-11-30_two_meters/`](sessions/2026-11-30_two_meters/README.md), and AC
  voltage at 20 Hz, 50 Hz, 400 Hz and 1 kHz in
  [`sessions/2026-11-30_acv_pairs/`](sessions/2026-11-30_acv_pairs/README.md).
- The response of a circuit at seven frequencies from one capture: the generator plays
  seven tones at once from its table, the oscilloscope's two channels look at what goes in
  and what comes out, and `fnlink.py response` fits each tone in both.
  [`docs/response.md`](docs/response.md) has the method, what the two channels differ by
  with the same signal on both, and a resistor and a capacitor measured with it
  ([`sessions/2026-12-01_response/`](sessions/2026-12-01_response/README.md)); then the
  same at 2.2 to 46 Hz with a 100 µF capacitor, why the tones are odd ones, and that the
  generator set to 1 Hz plays 2.2 Hz
  ([`sessions/2026-12-01_low_frequency/`](sessions/2026-12-01_low_frequency/README.md)).
- The curve of a part, current against voltage, from one capture of both channels with a
  resistor in series: [`docs/curve.md`](docs/curve.md) has the method, an LED and two diodes
  measured with it, a point of each by a Brymen BM869s (within 8 mV), and that the levels
  the records come in are not equally wide
  ([`sessions/2026-12-01_curve/`](sessions/2026-12-01_curve/README.md)). The same readings
  give the generator's output on its "Direct current" entry: 2.499 V for 2.5 V set, falling
  as through 52 Ω.
- A junction's curve to a tenth of a millivolt, with the generator stepped over the link
  and a Brymen BM869s across the part: [`docs/junction.md`](docs/junction.md). A BD139
  wired as a diode gives 59.4 mV for each tenfold of current, the textbook figure, with
  0.06 mV rms left; a 1N4148 108.4 mV, a red LED 90.1 mV. The oscilloscope's curve of the
  same parts is within 15 mV of it from 500 µA up and does not measure the slope
  ([`sessions/2026-12-02_junctions/`](sessions/2026-12-02_junctions/README.md)).
- DC volts from 0 to 5 V in 17 steps played by an Arduino, both meters logged along them
  ([`bench/`](bench/README.md), `fnlink.py steps`): the 2C53T is 0.00 to 0.05 % under a Brymen
  BM869s on its range of three decimals and 0.01 to 0.11 % over it on its range of four,
  and it reads 1.87 V on one range coming down and on the other going up
  ([`sessions/2026-12-01_staircase/`](sessions/2026-12-01_staircase/README.md)).
- The generator as a source set over the link (`fnlink.py sweep`), a Brymen BM869s beside
  stock's meter: a flat table is a DC voltage, 0.8010 mV a count over 61 levels with none
  further than 0.27 mV from the line; stock's DC display goes to three decimals past
  1.983 V going up and back to four past 1.801 V coming down; a 50 Hz sine from 0.105 to
  1.05 V is read by stock within 0.12 % of the table's RMS; pulses of the sine's RMS are
  read 0.26 % low at a crest factor of 1 and 7.92 % low at 9.95, all of which is the
  meter's response and none its crest factor: against the Brymen it is 0.5 % low at 1 kHz,
  3.7 % at 2, 13 % at 3, 30 % at 4, 51 % at 5, 79 % at 7 and 95 % at 10 kHz, and that
  response takes from each pulse what was measured within 0.27 of a point; and stock shows
  a frequency in AC volts when it reads 1.0085 V or more and 0 Hz when it reads 0.9473 V
  or less, in all 69 settled readings so far
  ([`sessions/2026-12-02_sweep/`](sessions/2026-12-02_sweep/README.md)).
- The meters' inputs, each measured with the other: stock's AC voltage input is 11.1 MΩ by
  the Brymen in ohms, and its DC voltage input takes half of a voltage in series with the
  Brymen's 10 MΩ, within 1.5 %
  ([`sessions/2026-12-02_inputs/`](sessions/2026-12-02_inputs/README.md)).
- Going back to stock: flash `APP_2C53T_V1.2.0_251015.bin` through the factory IAP drive.

## Safety

- **Flash only through the factory IAP drive** (hold MENU, press and hold Power until
  `Firmware upgrade` is on the screen, release Power, then connect USB). The factory
  bootloader and the calibration page are outside what that path writes, so the official
  image can always be put back the same way.
- **On macOS do not copy with Finder.** The bootloader programs whatever reaches the data
  area in arrival order. Use `scripts/iap_flash.py` from OpenScope-2C53T.
- **Never remove the MCU's flash access protection** (ROM DFU `unprotect`, an SWD
  `unlock`, Artery ISP, answering yes to a debugger's "unsecure?" prompt). Doing so
  mass-erases the flash, including the factory calibration, which cannot be recreated.
- **V1.2.0 on a 2C53T only.** The builder refuses any other image. Do not flash the result
  on a 2C23T or a 2C53P.
- **Back up the settings/calibration page before changing any setting** after the first
  flash: `python fnlink.py dump-cal cal_0x08006000.bin`. Flash the `--without-scope-hook`
  image first for this.

- **Key orders press keys on an instrument that may be connected to something.** An image
  has them only if it was built with `--key-orders`. The list of keys is short and fixed
  in the image, and the keys that would put the multimeter's own source on the leads are
  refused unless its screen has shown under 1 V in DC and in AC just before, but that is
  a check of the screen, not a protection: keep the leads off anything that another
  function of the multimeter should not be put on while a host can send keys. And
  nothing here has established that the multimeter's input is isolated from the USB
  cable's ground: with the cable in, treat the leads as if it were not, and put nothing
  on them that is not isolated from the mains.

There is no warranty of any kind. You are modifying the firmware of a measuring instrument
at your own risk.

## More

- [`docs/stock_v120_notes.md`](docs/stock_v120_notes.md): the facts about stock V1.2.0 and
  the factory bootloader that this patch relies on, with how each one was established.
- [OpenScope-2C53T](https://github.com/DavidClawson/OpenScope-2C53T): the open firmware
  project whose reverse-engineering notes made this possible.

## Licence

Copyright (C) 2026 Gonzalo Mejías. GPL-3.0-or-later, see [`LICENSE`](LICENSE).

This project is not affiliated with FNIRSI. The repository contains no FNIRSI firmware:
the builder needs your own copy of the official image, and patched images must not be
redistributed.
