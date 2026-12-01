# A bench that moves by itself

What is here makes a source step through known levels on its own, so that a log of
`fnlink.py meter --second-meter` holds a whole range and nobody has to touch anything while
it is taken. Nothing here talks to the instruments: the sketch plays its levels and
`fnlink.py steps` finds them in the log afterwards.

**Not run yet.** The sketch has not been compiled or loaded on a board by whoever wrote it,
and `steps` has only read built logs and one real log with a single level
(`test/test_steps.py`). What follows is what the sketch is written to do.

## `staircase/`: 17 DC voltages from one pin

For an Arduino Mega 2560. Pin 5 is a PWM output of Timer 3, which the sketch runs without
prescaler (about 31 kHz). Outside the board:

    pin 5 ----[ 1 kOhm ]----+---- output
                            |
                         100 uF   (an electrolytic: its negative lead to ground)
                            |
    GND --------------------+---- ground

The resistor and the capacitor turn the pulses into a steady voltage (their corner is at
1.6 Hz) and the resistor is all that stands between the pin and whatever the output touches:
the most that can be asked of the pin is the supply over 1 kOhm, 5 mA with 5 V.

The levels are 0, 16, 32 ... 240 and 255 parts in 255 of the board's supply, held 8 s each:
up, back down, then 20 s at zero and round again, 284 s a round. The board's own LED changes
with every level.

Both meters in DC volts between output and ground, and:

    python fnlink.py meter --second-meter --seconds 300 > staircase.txt     # a round and 16 s more: every level whole, whenever it starts
    python fnlink.py steps staircase.txt --csv staircase.csv

A meter of 10 MOhm on the output lowers it by one part in ten thousand through the 1 kOhm;
both meters are on the same point, so it is the same for both.
