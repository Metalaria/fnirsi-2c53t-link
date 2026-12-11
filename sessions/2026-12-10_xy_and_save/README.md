# 2026-12-10, afternoon: the generator's output across a power-off, and the screen in X-Y

The unit with the image of that day (`5904cb71...9f74`), which restores the generator's
output as stock does, and `fnlink.py press`, `waveform`, `freq`, `read` and `status`. The
files are what they printed, each command followed by a line `rc=` with what it returned.
What they say is in
[`docs/hardware_results_2026-12-10.md`](../../docs/hardware_results_2026-12-10.md#the-generators-output-across-a-power-off).

`read 0x20000F50 10` is the generator in RAM: the output, the waveform, two bytes, the
frequency, the duty and the amplitude. `read 0x08006020 12` is the saved page from its
offset `0x20`: its fifth and sixth bytes are the output and the waveform as saved.

- [`output_off_before.txt`](output_off_before.txt): to the generator, which was playing
  its square with the output on; the blue key held, ordered, turns the output off. Nothing
  was on the instrument but the USB cable.
- [`output_off_after.txt`](output_off_after.txt): after the owner switched the unit off
  with its power key and on again.
- [`sine_off_before.txt`](sine_off_before.txt): to the generator again; the waveform to
  the sine, the output off, and the page read.
- [`sine_off_after.txt`](sine_off_after.txt): after a second power-off and on: the page
  and the RAM, and then the square and the output put back as they were.
- [`xy_on.txt`](xy_on.txt): the generator to the sine and 100 Hz, and in the oscilloscope
  MENU, the blue key twice and MENU twice, each ordered by `press`, with `read
  0x2000012C 1`, stock's byte `ms[0x34]`, after the second blue key. On a breadboard: the
  generator's sine through a resistor of 2 kohm to a 1N4148 and the generator's ground,
  CH1 on the generator's end of the resistor and CH2 on the diode.
- [`xy_off.txt`](xy_off.txt): the same five keys again, and the same read.

Not kept: the owner's photograph of the screen between the last two, one curve from the
lower left, a short rise and then flat at about 0.6 V. A read of the page and of the RAM
made between the first two logs and their second, `01 01` in both, is from the terminal
only.
