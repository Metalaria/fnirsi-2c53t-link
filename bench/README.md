# A bench that moves by itself

What is here makes a source step through known levels on its own, so that a log of
`fnlink.py meter --second-meter` holds a whole range and nobody has to touch anything while
it is taken. Nothing here talks to the instruments: the sketch plays its levels and
`fnlink.py steps` finds them in the log afterwards.

It was run on 2026-12-01: the sketch built with arduino-cli 1.1.1 and the core `arduino:avr`
1.8.8 (2236 bytes) and loaded on a Mega 2560, and both meters logged along it. What it gave
is at the end.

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

## What it gave, 2026-12-01

[`sessions/2026-12-01_staircase/`](../sessions/2026-12-01_staircase/README.md), a Brymen
BM869s and the 2C53T's own meter, 300 s:

- The 33 levels of a round are in the log, each found for 5.8 to 7.8 s of its 8 s.
- By the Brymen the top level is 4.9727 V and the others are 0.4 to 5.7 mV under 16/255 of
  it each: the levels are not exact parts of the supply, which does not matter to a
  comparison of two meters on the same point.
- Both meters still move 1 to 2 mV for 3 to 4 s after each step, far longer than the
  filter's 0.1 s. It is not the meters: stepped by the generator alone on 2026-12-02 they
  are within 0.1 mV of their final reading a second after each step
  ([`sessions/2026-12-02_inputs/`](../sessions/2026-12-02_inputs/README.md)). Whether it is
  the capacitor or the board is not established. `steps` leaves out the first 2 s of each level and
  its last 1.5 s; coming down and going up, the same level differs by up to 0.7 mV on the
  Brymen.
- The two meters: see the write-up in
  [`docs/hardware_results_2026-11-25.md`](../docs/hardware_results_2026-11-25.md), "DC
  volts along a staircase".
