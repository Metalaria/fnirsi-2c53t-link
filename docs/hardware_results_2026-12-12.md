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
of what is drawn. They are one column wide now (`README.md`), and the image with them was
flashed that afternoon (below).

## The second image, with the joins one column wide

Built with the same options: sha256
`a855b3d3c279c2e921ec9759f182a4640908f2ae549cc511ae0c33a3b8b29073`, 760740 bytes, ending at
`0x080C0BA4`, in the same flash page as the first. `second_image.txt` has what was printed.

- Before flashing: `verify` against the first image, 760716 of 760716 bytes, the
  application area exactly it; and a dump of the settings page.
- The flashing tool: `Size: 743 KB (760740 bytes)`, `SHA256: a855b3d3c279c2e9...`, the
  image written, `Firmware flashed`.
- After it: `verify` against the second image, 760740 of 760740 bytes, the application
  area exactly it; `cal-info` on the two dumps, the calibration table identical in both;
  `info` with the multimeter as the mode and the graph's line.
- `function dcv`, up by hand, and `trend`: the graph on the screen, a reading every
  0.536 s, 112 kept of 112, 1225 paints so far.

The owner's photograph of the screen with this image, DC voltage with the leads in the
air: the reading -0.0084 V; in the frame a line one column wide that goes up and down
across its height, over the whole width of the plot; at the right `0.0136`, `1min` and
`-0.0120`.

## The paces, HOLD and PRM with the graph on (the afternoon)

`paces_hold_prm.txt` has what was printed. DC voltage, the leads in the air. Up and down
were pressed by hand: `fnlink.py press up` and `press down` were tried first and the tool
refused them, the two not being among the keys an order may send in the multimeter, and
sent nothing. The blue key and PRM went as orders.

The time between two readings of `trend` is taken from the paints counted, at the 5.99 a
second of the morning.

| What | Read | So |
|---|---|---|
| The graph off, first pace | 12 kept, then 112 after 724 paints | readings are kept with the boxes on the screen, as in the morning |
| Five minutes | 4 kept, then 49 after 725 paints (121.0 s) | 45 readings, 2.69 s each; the image's period is 2.679 s |
| Fifteen minutes | 2 kept, then 17 after 726 paints (121.2 s) | 15 readings, 8.08 s each; the period is 8.036 s |
| HOLD, at five minutes | 6 kept; the blue key, sent, `HOLD on`; 6 kept and 1 paint more; 10 s later 6 kept and no paint more; the blue key, sent, `HOLD off`; 5 s later 9 kept, 34 paints more | nothing is kept with HOLD, and stock does not paint the place with HOLD on |
| PRM off, at five minutes | PRM, sent, the meter's line without REF; 8 s later 4 kept, `DC Voltage, in V with 4 decimals` | the graph started over at the key |
| PRM on | PRM, sent, `REF on`; 8 s later 1 kept, `DC Voltage, less PRM's reference, in mV with 4 decimals` | it started over, and one reading was kept where four were due |

With PRM on stock's number is in mV with 4 decimals. The image keeps a reading as its
counts, the number times ten to its decimals, in 16 bits, and does not keep one of more
than 32767 (`link.c`, `trend_counts`): in mV with 4 decimals that is 3.2767 mV. With the
leads in the air the reading moves by some 15 mV either way (the morning's graph), so few
readings less the reference are within that. The readings that were not kept were not
logged, so this is the code's reading of the one kept, not a count of them.

## PRM's number, read for the change that followed

`prm_decimals.txt`: with PRM on and the leads in the air, `trend` six times, 2 s apart.
The readings are in mV with 4 decimals (`-2.9000`, `-1.3000`, `-1.5000`) and, once, with
3 (`-12.500`); between them the graph has 0, 1 or 2 readings kept. The owner's video of
the screen in that state: `REF` at the top left, `-1.8000 mV` and later `-10.700 mV`; in
the graph one reading at its left edge, and beside it `-1.4000`, `1min`, `-1.8000`, later
`-10.696`, `1min`, `-10.704`.

So two things kept the graph empty with PRM on, both by the code: a reading of 3.2768 mV
to 9.9999 mV is more than 32767 counts at 4 decimals and was not kept, and each time the
number went from 4 decimals to 3 or back the readings started over.

The code was changed that afternoon (README): with PRM on the decimals alone do not start
the readings over, the ones kept go to the fewer decimals, and a reading of too many
counts is kept at fewer. And up and down are in the multimeter's list of keys for an
order. Both in emulation first; the image with them was flashed that evening (below).

Earlier that afternoon, with the orders' answers not shown: an order of the blue key
after which the place went on being painted and readings were kept, and a second one
after which the paints stopped (2 in 5 s, none in the 17 s after). What the first
answered is not known. Under that HOLD each order of PRM was followed by one paint and
an empty graph.

## The third image, in the evening

With those two changes and the same options: sha256
`26001a93d7643ccb1629e8bd4e4c5d701f4ffd3ffdc7eede7f60d6a18ee5c41c`, 760964 bytes, ending at
`0x080C0C84`. `third_image.txt` has what was printed.

- Before flashing, with the second image: `ms[0xF5D]` read as `00`, and up, down, up, down
  pressed by hand under `fnlink.py keys` (`keys_up_down.txt`): four presses in 24 s, 347
  reads of the seven blocks of stock's state, and no change in any of them. Then `verify`
  against the second image, 760740 of 760740 bytes, and a dump of the settings page.
- The flashing tool: `Size: 743 KB (760964 bytes)`, `SHA256: 26001a93d7643ccb...`,
  `Firmware flashed`.
- After it: `verify` against the third image, 760964 of 760964 bytes, the application
  area exactly it; the calibration table identical in the dumps of before and after;
  `info` with the graph's line and `the two keys go as orders too`.
- `press down`: sent by the scan, and `trend` has the graph not on the screen. `press up`:
  sent, and the graph on the screen at its first pace.
- `press prm`: sent, `REF on`. Twenty seconds later 39 readings kept, in mV with 3
  decimals, from -6.100 to 23.900 (`trend_prm_1.txt`); ten seconds after that 58, the 39
  first among them unchanged (`trend_prm_2.txt`). `press prm` again: sent, no `REF`, and
  5 s later 10 kept, in V with 4 decimals.
- The owner's video of the screen in between: `REF`, `4.7000 mV`, the graph with its line
  advancing from the left and `23.900`, `1min`, `-6.100` beside it.

So with PRM on the readings are kept across the change of decimals of stock's number, and
the two keys go as orders. In the 58 readings one in eight equals the one before it
(places 15, 23, 31, 39, 47 and 55), as in the morning's 112 without PRM (places 9, 25, 33,
41, 49, 96 and 104 of `trend_1.txt`).

## Not established

- Why one reading in eight of the graph equals the one before it.
- The graph at five and fifteen minutes over the whole of that time: two minutes of each
  were timed.
- A change of range with a signal on the leads, with the graph on.
- With PRM on, which readings are kept and which are not: one kept was seen, the others
  were not logged.
- What the first order of the blue key of the afternoon answered.
- `--reset-twice` on the unit: Factory Reset's first option was not gone to.
- Why one reading of the second photograph is at 1.4183 V with the others near 1.51.
