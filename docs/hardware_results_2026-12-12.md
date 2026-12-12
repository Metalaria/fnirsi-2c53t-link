# On the unit, 2026-12-12: the longest image, and the multimeter's graph

One unit, stock V1.2.0. The logs are in `sessions/2026-12-12_meter_trend/`.

## The image

Built with every option, `--reset-twice` and `--meter-trend` included: sha256
`e37b39398c1774cec2da3e1f6eb4dc9b57af7cf158ca2ec9fc41d23cb3bd4d48`, 760716 bytes, ending at
`0x080C0B8C`. It is the first image flashed that ends past `0x080C07FF`, in a flash page
that neither stock's image nor any image flashed before reaches.

- The factory bootloader took it: the flashing tool ended without an error and the
  instrument started in the multimeter.
- `fnlink.py verify`: 760716 of 760716 bytes read, the application area exactly the image.
- `fnlink.py cal-info` on the dump taken before flashing and the one after: the calibration
  table identical in both.
- `info`: the two new lines, of Factory Reset asked for twice (within 5 s) and of the graph.

That the bootloader takes an image that long was read in its code on 2026-12-10
(`hardware_results_2026-12-10.md`); this is the first time one was flashed.

## How often the boxes' place is painted

`fnlink.py trend --seconds 10`, in DC voltage with the leads in the air: 60 paints in
10.0 s, 5.99 a second. `fnlink.py meter --seconds 20` right after: 122 frames of the meter
chip in 20.0 s, 6.04 a second. So the display task paints the place once a frame, and the
graph's first pace, a reading every 536 ms, has three paints to a reading.

## The readings kept

- Three seconds after `function dcv`, with the boxes on the screen: 6 readings kept, of DC
  Voltage in V with 4 decimals. They are kept with the graph off.
- After up, by hand: the graph on the screen, 112 kept of 112.
- The 112 readings read right after the 20 s of `meter`: the last 38 of them are in that
  log, in their order, and the frames they match are 0.532 s apart on average. 20 s at
  536 ms a reading are 37.
- After up three times and down, by hand: the graph not on the screen, the first pace, 16
  kept. The paces of five and fifteen minutes were on the screen for those keys only;
  nothing was timed at them.

## The screen (the owner's photographs)

- DC voltage, the leads in the air, the graph on: the frame where the three boxes are, a
  line that goes up and down across its whole height, and at the right `0.0155`, `1min`
  and `-0.0154`. The reading is -0.0016 V.
- Automatic, the generator's sine on the leads (its red clip on the red lead, its black
  one on the black), the graph on: the reading 1.5139 V; the line near the top with steps
  of a row, one reading down at the bottom, and at the right `1.5139`, `1min`, `1.4183`.
- Automatic with that signal, the boxes on the screen: the three labels and no values.
  That is stock's own: on 2026-11-30, with an image that had none of this, the same
  function with 1.5050 V on the leads had the three boxes empty
  (`sessions/2026-11-30_acv_pairs/automatic_400hz_status.txt`). In DC voltage chosen by
  its key the boxes had values this day too (`meter_1.txt`: the two that the state's 40
  bytes hold).

The owner: the graph's lines are a little thick. With a reading that jumps about, as with
the leads in the air, the joins from one reading to the next, two columns wide, are most
of what is drawn. They are one column wide now (`README.md`); that has not been on the unit.

## Not established

- The graph at its paces of five and fifteen minutes over that time.
- A change of range, HOLD and PRM's reference with the graph on.
- `--reset-twice` on the unit: Factory Reset's first option was not gone to.
- Why one reading of the second photograph is at 1.4183 V with the others near 1.51.
