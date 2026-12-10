# 2026-12-10: the oscilloscope's menu and the rest of its panels, by hand

Read-only. The unit with the image it carries (`659a8978...5eab1`, patch 9) and the tool at
commit `0eaf14f`: `fnlink.py keys --guide KEY,... --step 6` saying which key to press and
logging the bytes that changed; the link stays while the menu or a panel is up because the
tool asks it to. Both channels were on. The guide's labels are the words typed for it, in
Spanish: `abajo` is down, `arriba` up, `derecha` right, `azul` the blue key.

- [`menu_list.txt`](menu_list.txt): MENU, eight downs, seven ups, MENU. The entry's byte
  `ms[0xF6A]` went `00 01 02 03 04 05 16 27`, the eighth down changed nothing, and back
  `26 25 24 23 22 11 00`; MENU closed the menu (`ms[0xF68]` 9 to 2).
- [`display_mode.txt`](display_mode.txt): MENU, the blue key (`ms[0xF69]` 0 to 1), then
  the blue key twice on row 0 and twice on row 1: `ms[0x34]` 0 to 1 and back, on either
  row. MENU went back to the list (`ms[0xF69]` 1 to 0, the row to 0).
- [`cursors.txt`](cursors.txt): entry 1. On row 0 the blue key took `ms[0x23A]` from 0 to
  1, with bytes between `ms[0x23E]` and `ms[0x25D]` written, and `ms[0xF69]` read 2 at
  that read and 1 at the next, 72 ms later; again, back to 0. On row 1, to 2, and again
  to 0.
- [`measurements_ch1.txt`](measurements_ch1.txt): PRM (`09 01 02 00` in `ms[0xF68..0xF6B]`),
  the blue key (`ms[0xF69]` 1 to 2: the grid), then the blue key twice on each of three
  cells: `ms[0x4C]` `35` to `34` and back on the first (bit 0), `35` to `25` and back after
  right (`ms[0xF6B]` `00` to `40`, bit 4), `35` to `15` and back after down (`40` to `50`,
  bit 5). MENU closed everything from the grid: `09 02 02 50` to `02 00 00 00`.
- [`measurements_ch2.txt`](measurements_ch2.txt): PRM, down (row 1), the blue key (the
  grid), the blue key twice: `ms[0x4E]` `25` to `24` and back. MENU closed everything.
- [`persistence.txt`](persistence.txt): entry 6, reached with `ms[0xF6A]` `16`. The blue
  key twice on each of rows 1, 2 and 3: `ms[0x3C]` to the row's number and back to 0.
- [`mathematics.txt`](mathematics.txt): entry 7, reached with `ms[0xF6A]` `27`. On row 1
  the blue key took `ms[0x35]` to 1 and back to 0; right took `ms[0xF6B]` from 1 to 5,
  where the blue key took `ms[0x35]` to 5 and back to 0.
- [`ch2_rows.txt`](ch2_rows.txt): CH2's panel by its key, the blue key twice on rows 1, 2
  and 3: `ms[7]` 0 to 1 and back, `ms[1]` 1 to 0 and back, `ms[0xB]` 0 to 1 and back. MENU
  closed the panel.
- [`final.txt`](final.txt): `fnlink.py status`, its oscilloscope lines, after the last.

After the four logs that went in from the list (the display's mode, the cursors, the
persistence, the mathematics) `fnlink.py info` read mode 9, the list still up; each of
the logs after them starts in mode 2. CH1's range, `ms[2]`, is 6 in the header of the
first two logs and 4 from the third on: no key of a log changed it, and nothing was
logging in between.

The table is in [`docs/hardware_results_2026-12-10.md`](../../docs/hardware_results_2026-12-10.md).
