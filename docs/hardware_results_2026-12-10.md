# On the unit, 2026-12-10: five settings asked for by their value

Same unit, with the image it had (`659a8978...eab1`; nothing was flashed) and the tool of
this repository at `51cc3c0`: `fnlink.py waveform`, `duty`, `timebase`, `volts` and
`function`, which order stock's own keys one at a time and read stock's bytes after each.
The log is in [`sessions/2026-12-10_named_orders`](../sessions/2026-12-10_named_orders), and
`test/test_sweep.py` checks that the keys in it are the ones the tool's tables give for
each order.

The log has 21 orders with their keys, 77 keys in all, every one followed by stock's
bytes saying what that key does; of one more order only the last two lines were kept. The
tool prints a line when an order is refused as busy and given again, and the log has
none. One order sent no key because the image's rule for it was not met, and one was
refused by the tool; both are below.

## The generator's waveform and duty

The generator was on its list of waveforms, playing a square of 5 kHz at 3.0 V with a
duty of 50 %. Nothing was on its clips.

| Asked for | Keys the tool ordered | Stock's bytes afterwards |
|---|---|---|
| `waveform square` | none: it was that | |
| `duty 25` | blue, down, blue, down five times, left, down twice, blue, MENU | duty 25 % |
| `duty 50` | blue, down, blue, up five times, left, up twice, blue, MENU | duty 50 % |
| `waveform sine` | up | waveform 0 |
| `waveform square` | down | waveform 1 |
| `waveform sine` again | up | waveform 0 |
| `waveform square` again | not in the log: only its last two lines were kept | waveform 1 |

So on the unit, from the list: the blue key goes in to the rows, down reaches the duty's
row, the blue key goes into it on the digit of the units, up and down are one percent,
left goes to the tens, where they are ten, the blue key comes out and MENU goes back to
the list; and on the list up is the waveform before and down the one after. That is what
stock's handlers did in emulation.

`duty 30` asked while on the sine was refused by the tool with nothing sent (exit code 2):
that waveform's screen has no row for the duty.

## The oscilloscope's two scales

Both channels on at 1 V per division, 2 ms per division, the arrows' byte 0x00. The
probes were as they had been left; no signal was needed.

| Asked for | Keys the tool ordered | Stock's bytes afterwards |
|---|---|---|
| `timebase 50us` | right five times | 50 us per division |
| `timebase 20ms` | left eight times | 20 ms |
| `timebase 2ms` | right three times | 2 ms |
| `volts ch1 100mV` | down three times | CH1 100 mV per division |
| `volts ch1 5V` | up five times | CH1 5 V |
| `volts ch1 1V` | down twice | CH1 1 V |
| `volts ch2 500mV` | MOVE, down, MOVE | CH2 500 mV, CH1 as it was |
| `volts ch2 1V` | MOVE, up, MOVE | CH2 1 V, CH1 as it was |

After every one of them the arrows' byte read 0x00 again.

## The multimeter's function

With the two leads in the air, from Automatic:

| Asked for | Keys the tool ordered | Stock's bytes afterwards |
|---|---|---|
| `function dcv` | right | the voltage entry, DC |
| `function acv` | MOVE | the voltage entry, AC |
| `function dcv` | MOVE | the voltage entry, DC |
| `function temp` | none | the voltage entry, AC |

Right from Automatic went with no look asked for, which is the image's rule there. For
`function temp` the way is left four times, and left in the voltage entry wants the two
looks. The one in DC volts was made. In AC volts, where the tool's looks go with MOVE,
the multimeter did not stay under 1 V for 1.5 s: no left was sent, the command ended
with the tool's error, and the instrument was left in AC volts, as the tool said. What
the screen showed in AC volts with the leads in the air was not noted then. Asked for it
after the session, the owner sent ten seconds of video of the screen in AC volts: the
reading went between 0.8827 and 0.8889 V, with "? Hz" for its frequency and 1.0663 V,
533.15 mV and 0.0000 mV in the boxes of the highest, the mean and the lowest; and wrote
that it read 0.5271 V when he sent it. The highest of those is over the 1 V of the rule
and the others under it.

The owner was then asked to join the two leads with a crocodile lead; resistance read
0.0000 kOhm in what follows. From there:

| Asked for | Keys the tool ordered | Stock's bytes afterwards |
|---|---|---|
| `function temp` | left four times, after the looks in AC and in DC | temperature |
| `function dcv` | right four times | the voltage entry, DC |
| `function ohm` | right twice, after the looks in DC and in AC | resistance, 0.0000 kOhm |
| `function diode` | left, MOVE | continuity and diode: the diode, 0.0000 V |
| `function dcv` | left | the voltage entry, DC |

The four lefts went by Automatic and the two currents and the four rights came back the
same way; after each key the tool found the entry it expected and one of that entry's
functions being measured. After the left from resistance to the entry of continuity and
the diode the tool sent MOVE, which it does only when what is being measured there is
not what was asked for, and then it was the diode.

## What was not done on the unit

- The ends of each scale: 10 ns and 20 s, the first and the last range, a duty of 0 and
  of 100, the first and the last waveform of the list.
- One channel on alone, and a channel that is off.
- SELECT: the arrows were on the scales every time, so no order needed it.
- The way back to a row of the generator: every order there started on the list.
- The sawtooth, an entry the image added to the list, a probe at X10.
- `function` to Automatic, continuity, capacitance or a current as what was asked for.
- An order refused as busy and given again.

Those are in `test/test_link_emu.py`, with stock's own handlers run in emulation.

## The oscilloscope's menu and the rest of its panels, by hand

Read-only, the same morning, with the same image and the tool at commit `0eaf14f`:
`fnlink.py keys --guide ... --step 6` naming a key every six seconds and logging the
bytes that changed after each. Eight logs, 96 keys, in
[`sessions/2026-12-10_menu_keys`](../sessions/2026-12-10_menu_keys). Both channels were on.
The middle column is what stock's handler for the key does in emulation.

| Keys | Stock's handler, in emulation | On the unit |
|---|---|---|
| MENU in the oscilloscope | mode 9 with `ms[0xF69]` 0: the list of the menu's eight entries | `ms[0xF68]` 2 to 9, five times |
| Eight downs and seven ups on the list | the entry in the low four bits of `ms[0xF6A]`, the first entry drawn in the high four; both stop at the ends | `00 01 02 03 04 05 16 27`, the eighth down nothing, `26 25 24 23 22 11 00` |
| MENU on the list | the menu closed | `ms[0xF68]` 9 to 2 |
| The blue key on entries 0, 1, 6 and 7 of the list | `ms[0xF69]` 0 to 1 and nothing else | so, with `ms[0xF6A]` `00`, `01`, `16` and `27` |
| The display's mode (entry 0): the blue key twice on row 0 and twice on row 1 | `ms[0x34]` between 0 and 1, on either row | 0 to 1 and back, on each row |
| The cursors (entry 1): the blue key twice on row 0 and twice on row 1 | `ms[0x23A]` to 1 on row 0 and to 2 on row 1, with bytes between `ms[0x23E]` and `ms[0x25D]` written, and back to 0 | so. On row 0 `ms[0xF69]` read 2 at the read that showed the change and 1 at the next, 72 ms later |
| PRM in the oscilloscope | `09 01 02 00` in `ms[0xF68..0xF6B]`, and `ms[0x355]` 1 | `09 01 02 00`, twice (`ms[0x355]` is not in the log's blocks) |
| The measurements: the blue key on row 0, and after a down on row 1 | `ms[0xF69]` 1 to 2: the grid of that channel | so |
| The grid, CH1: the blue key twice on a cell, right, twice, down, twice | one bit of `ms[0x4C]`, the cell's number; right adds four to the cell, in the high four bits of `ms[0xF6B]`, and down one | `35` to `34` and back; `ms[0xF6B]` `00` to `40`, `35` to `25` and back; `40` to `50`, `35` to `15` and back |
| The grid, CH2: the blue key twice | bit 0 of `ms[0x4E]` | `25` to `24` and back |
| MENU on the grid, the panel put up by PRM | everything closed: mode 2 | `09 02 02 50` to `02 00 00 00`, and from `09 02 02 01` |
| The persistence (entry 6): the blue key twice on each of rows 1, 2 and 3 | `ms[0x3C]` to the row's number, and to 0 when it is that already | 0 to 1 and back, to 2 and back, to 3 and back |
| The mathematics (entry 7): the blue key twice on row 1, right, twice | `ms[0x35]` to the place's number and to 0 when it is that; right takes `ms[0xF6B]` from 1 to 5 | 0 to 1 and back; `ms[0xF6B]` 1 to 5; 0 to 5 and back |
| MENU inside a panel the list led to | back to the list: `ms[0xF69]` 1 to 0 and the row to 0 | so, four times |
| CH2's panel: the blue key twice on rows 1, 2 and 3 | `ms[7]`, `ms[1]` and `ms[0xB]`, each between 0 and 1, as CH1's `ms[6]`, `ms[0]` and `ms[0xA]` on 2026-12-04 | `ms[7]` 0 to 1 and back, `ms[1]` 1 to 0 and back, `ms[0xB]` 0 to 1 and back |

Not pressed: up and left inside these panels and on the grid; places 2, 3, 4, 6, 7 and 8
of the mathematics; the other cells of the grid; the first row of the persistence and of
the mathematics. No screen was photographed, so what each row and each cell is called on
the screen is not in this session: the names used here are the menu's entries in the
code's order.
Between the logs: after each of the four that went in from the list the mode read 9, the
list still up, and the next log starts in mode 2; CH1's range, `ms[2]`, is 6 in the
header of the first two logs and 4 from the third on, and `fnlink.py status` after the
last says 200 mV per division. Nothing was logging in between.

## A third list of keys, and what a restart forgets (the code)

From those logs and the ones of 2026-12-04, `--key-menu` adds to the image's list the
keys that were pressed, where they were pressed (README, "A third list of keys"), and the
tool has `probe`, `coupling` and `fft`, which order a channel's key, down to the row, the
blue key and MENU, reading stock's bytes after each. The image the unit had that morning
was built before the option; the orders on the unit, with an image that has it, are in
the next section.

In the emulated test stock's own handler is run for every key the image takes: on the
list at each of its eight entries, in each panel on each row, on each of the grid's
twelve cells for each channel, from the list and from a key. None reaches stock's save,
its flash routine, the power function, the option bytes or the calibration; each changes
the bytes of the table above and no other outside the trace. Three things came out of
those runs that the list goes by. Stock's handlers tell the panel by the low four bits
of `ms[0xF6A]`, so the image does too. With the cursor on a row a panel does not have
the blue key would store that number as the setting (4 or 5 as the persistence, 9 as
the mathematics); stock's own keys do not leave it there, and the image takes nothing
but MENU there. And PRM in the multimeter's AC volts also writes the byte of the
function, 2 to 1, which the unit has not been seen to do: the list has PRM in DC volts
and in resistance, where it was pressed on 2026-12-04, and in no other function.

The same commit ends at a restart what the key scan keeps, an order still waiting and
the multimeter's two looks: [results of 2026-12-09](hardware_results_2026-12-09.md#the-links-state-after-a-restart-gone-through),
where it was left open.

## The third list as orders, on the unit

The same day the unit was flashed with an image that has `--key-menu` besides what the
one before had (`5904cb71...9f74`, 759100 bytes; `fnlink.py verify` read it back and it
matched), from the tool at the commit that added the option. `INFO` has the line of the
third list after the flash and not before. The logs are in
[`sessions/2026-12-10_menu_orders`](../sessions/2026-12-10_menu_orders), and
`test/test_sweep.py` holds what follows against them. Nothing was connected to the
inputs; for the multimeter the leads were joined together.

| What was ordered | What the logs have |
|---|---|
| `press menu`, `down` six times, `ok`, `down`, `ok`, `ok`, `menu`, `menu` | Thirteen orders, all sent. The tool named the entry the cursor was on after each down, the persistence at the sixth; inside its panel `ms[0x3C]` read 1 after the blue key on row 1 and 0 after the next; the first MENU went back to the list and the second to the oscilloscope |
| `press prm`, `ok`, `ok`, `ok` | The panel of the measurements, its grid on cell 0 of CH1, and CH1's word `35 0f`, `34 0f`, `35 0f` after the three blue keys |
| `press up` and `press --code 11` with that panel up | The tool refused the first with nothing sent, the image the second. (What the tool listed there is the last paragraph of this section.) |
| `probe ch1 x10`, `probe ch1 x1`, `coupling ch2 ac`, `coupling ch2 dc`, `fft ch1 on`, `fft ch1 off` | Six orders, 30 keys, the keys the tool's table gives (the channel's key, down to the row, the blue key, MENU), and after each the setting asked for. With the probe at X10 the tool read CH1 at 10 V per division |
| `press prm` in the multimeter, right after `function dcv` | Sent, and no reference came on: the screen's byte `ms[0xF35]` read 1 on the line before the order |
| `press prm` 3 s after `function dcv`, `press right`, `press prm` | The reference came on (`REF on`); the right arrow was refused, with the reason that no look can be made while the reference is on; the second PRM took the reference off |
| `press prm` in continuity and in AC volts, `press --code 7` in AC volts | The tool refused the first two with nothing sent, the image the third |
| The grid left up, three times: `press prm`, `ok` (and `ok` twice more the third time), then 40 reads a little over a second apart | `ms[0xF68..0xF6B]` read `09 02 02 00` in every one of the 120 reads, over 45 s, 46 s and 52 s: the grid does not close by itself in that time. `press menu` closed it each time |

So stock's handler for PRM in the multimeter does what the emulator had it do: nothing
unless the screen has a number (`ms[0xF35]` 0), which right after a change of function it
does not have yet. `fnlink.py press prm` now reads the flag of the reference before and
after, and when it has not changed says so, with the screen's byte it read, and returns 1.
That afternoon the same two orders were given with that tool: the first `press prm`,
right after `function dcv`, printed the line with the byte at 1 and returned 1; the
second, 3 s later, put the reference on, and a third took it off (`prm_note.txt`).

### Restarts and AUTO held

The unit was switched off and on twice with its Power key. Both times the link's state
came through, as on 2026-12-09: the orders' numbers ran on (62 before the first and 64
after it, with one key of `function` between them; 84 before the second and 86 after
it, with a `press scope` between them) and so did the counts of AUTO held. After the
first, `press ok` twice and `press scope` were sent as usual. The unit started in the multimeter
both times; the link answered 7.4 s after the second (pasted from the terminal, the file
was written over by the next run).

The count of AUTO held that the image kept back read 0 before the owner held AUTO once,
1 after it, 2 after the first restart, 2 thirteen minutes later and at 7.4 s after the
second restart, and 3 at 36.8 s after it; none was let through and none was waiting at
any of those reads. Two of those three were not asked for by the steps of the session;
each came within a minute of a restart. Whether the key was held by hand then is not
known, and neither is anything else that could have produced them.
Afterwards the key scan's word (`0x20002D56`, two bytes) was read every 2 ms for ten
minutes with the unit left alone in the oscilloscope: 296819 reads, no bit set, the mode
2 before and after and the up time running on. That watch did not include a restart.

One more did. With the unit up for 6157.6 s the count read 3; the unit was switched off
and on and not touched again; the count read 3 at 7.9 s of the new boot and 3 at 98.4 s,
and for the 90 s between the two the key scan's word was read every 2 ms, 44600 reads,
with no bit set (`restart_before.txt`, `restart_watch.txt`). So a restart does not by
itself add to the count, and in that hour and three quarters nothing else did. The two
that no step asked for are still not explained.

The check for which the restart was made cannot be read from these counts: the image
reports a first AUTO held as waiting only for the 5 s of its window, and a restart takes
longer. That a restart forgets the first one is in the emulated test only.

Two more things of the session are not explained. With the grid up after the three
blue keys of the second row of the table, the tool's `press up` listed the keys of the
panel one level down (menu, down, ok), which it does when `ms[0xF69]` reads 1; the four
bytes were not logged at that moment, and the three waits above, one of them after the
same three blue keys, did not repeat it. And twice the unit was found in the multimeter
when the last order had left it in the oscilloscope and the owner had not touched it;
no restart had been asked for, and the up time was not read at either. Those two are
from the terminal: the logs that were kept do not have them.

## The generator's output across a power-off

In the afternoon, with nothing on the instrument but the USB cable, the unit was switched
off and on twice from the generator
([`sessions/2026-12-10_xy_and_save`](../sessions/2026-12-10_xy_and_save)):

| Before the power-off | Saved page afterwards (output, waveform) | RAM afterwards |
|---|---|---|
| the square playing; the output turned off with the blue key held (RAM `00 01`) | not read then | `01 01`: the output on |
| the waveform changed to the sine and the output turned off (RAM `00 00`; the page still `01 01`) | `00 00` | `00 00`: the output off |

So the second power-off saved the output as it was and the next start restored it, as the
code has it (`docs/stock_v120_notes.md`). The first did not carry the output over: it came
back on. The page was not read before or after that one, so whether it was not saved or
was saved with the output on is not known, nor why; the one difference between the two in
the logs is that the waveform was changed before the second.

Both starts ended in the multimeter: mode 1 at 5.4 s and at 5.3 s of the new boot, with
the generator the last mode used. On [2026-12-11](hardware_results_2026-12-11.md) the
keys counted after each of three more starts were MENU held, the right arrow and the blue
key, which go through the screen of the modes. A unit that had restarted by itself would be found in the multimeter,
which is where it was found twice that morning (above); the up time was not read then,
so whether it had restarted is not known.

## The screen in X-Y

MENU, the blue key, the blue key again, MENU and MENU, each ordered by `press` in the
oscilloscope: stock's byte `ms[0x34]` read 1 after the second blue key, and after the same
five keys once more it read 0. In between the screen drew CH2 against CH1 (the owner's
photograph: one curve from the lower left, a short rise and then flat at about 0.6 V, with
a 1N4148 behind 2 kohm on the generator's sine). The last of the scope's 56 state bytes
but three is that byte: `...ff0001000000` and `...ff0000000000` in the logs' `scope`
lines. `fnlink.py display` does the five keys by name since 2026-12-11
([`component.md`](component.md#the-curve-on-the-instruments-own-screen)).

## The bootloader's code and the flash behind the image

Asked before letting the image grow: what the factory bootloader takes, and what is in the
flash after the image. Read-only, over the link, that afternoon;
[`sessions/2026-12-10_flash_map`](../sessions/2026-12-10_flash_map) has what was printed.

The bootloader's code on this unit is the one OpenScope-2C53T has archived from another
unit (`archive/factory_iap_bootloader_2C53T.bin`): the twelve pages from `0x08000000` to
`0x08005FFF` have the same SHA-256 page by page, by its first twelve digits. That dump's
code ends at `0x08005873`; the two pages after it, to `0x08006FFF`, are the settings and
the flag of an update, which are each unit's own and were not compared. So what has been
read in that dump's code holds for this unit: an application of up to the flash's size
less `0x7000`, 1019904 bytes with 1 MB, each page erased as it is programmed. The largest
image flashed on the unit is the one it has, 759100 bytes.

Stock's image is 751232 bytes and ends at `0x080BE680`; the link's code goes after it, at
`0x080BE700`, and the 8192 bytes it is held to are the builder's own limit. Nothing in
stock's image points past its end but the last entry of its start-up table, which is the
SRAM to be zeroed and is not read from the flash.

The flash after the image is not empty. From `0x080C0800` to `0x080C47FF`, the eight
pages after the image's last one, 16162 of 16384 bytes are not `FF`; from there to
`0x08100000` every byte is. Those eight pages are not firmware: no aligned word of them is
an address of the application or of the SRAM, 90.7 % of their bytes are zero, and each
page that is not all zeros starts with `2e 20 20 20 20 20 20 20 20 20 20 10`, the entry
`.` of a FAT directory. The names in them are `.`, `..` and 8.3 short names of folders
called after applications' packages, as Android makes on a volume it mounts.

The owner's first update of this unit, more than a year before, was made from an Android
tablet. The bootloader programs the data blocks it is sent in the order they come
(OpenScope-2C53T, `factory_iap_bootloader_usb_update_path_2026-11-20.md`, 5.3), and the
sizes fit that: 751232 bytes are 367 sectors of 2048, which end at `0x080BE800`, and from
there to `0x080C47FF` there are twelve more. The images of the link, written with the
directory entry first, have since rewritten the first four of the twelve. Which version
was written in that first update is not known.

Neither stock's image nor the bootloader's code reads those pages, and a longer image
erases each as it is programmed.
