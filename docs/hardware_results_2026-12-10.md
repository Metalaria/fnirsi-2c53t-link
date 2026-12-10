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
