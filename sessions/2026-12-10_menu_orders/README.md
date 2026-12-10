# 2026-12-10: the third list of keys as orders, on the unit

The unit flashed that day with an image built with `--key-menu` besides what the one
before had (`5904cb71...9f74`, patch 9), and the tool at the commit that added the option.
Nothing on the inputs; in the multimeter the leads joined together. The logs are what the
tool printed, under the names below; the owner's steps were in Spanish and the files
were renamed. The table is in
[`docs/hardware_results_2026-12-10.md`](../../docs/hardware_results_2026-12-10.md#the-third-list-as-orders-on-the-unit).

- [`info_before.txt`](info_before.txt), [`info_after.txt`](info_after.txt),
  [`verify.txt`](verify.txt): `fnlink.py info` before and after the flash, and the
  application area read back against the image.
- [`menu.txt`](menu.txt): `press menu`, six downs, `ok`, `down`, `ok` and a read of
  `ms[0x3C]`, `ok` and the read again, `menu`, `menu`. Orders 1 to 13.
- [`grid.txt`](grid.txt): `press prm` and `ok` three times, with CH1's word of
  measurements read after each `ok`. Orders 14 to 17.
- [`refusals.txt`](refusals.txt): with that panel still up, `press up` (refused by the
  tool), `press --code 11` (refused by the image, order 18) and `press menu` (order 19).
- [`named_orders.txt`](named_orders.txt): `probe ch1 x10`, `probe ch1 x1`,
  `coupling ch2 ac`, `coupling ch2 dc`, `fft ch1 on`, `fft ch1 off`, and `volts ch1` with
  the probe at X10. Thirty keys, orders 20 to 49.
- [`meter_prm.txt`](meter_prm.txt): `press meter`, `function dcv`, `press`, `press prm`,
  `press right`, `press prm` (in continuity), `function acv`, `press prm`,
  `press --code 7`, `function dcv`.
- [`auto_count_1.txt`](auto_count_1.txt) to [`auto_count_3.txt`](auto_count_3.txt): the
  mode and the count of AUTO held from `press` alone: before the owner held AUTO, after
  it, and after the unit was switched off and on.
- [`after_restart.txt`](after_restart.txt): `press ok`, `press ok`, `press scope` after
  that restart. Orders 64 to 66.
- [`grid_wait_1.txt`](grid_wait_1.txt), [`grid_wait_2.txt`](grid_wait_2.txt): `press prm`,
  `press ok`, then the time of day and `read 0x20001060 4` forty times a second apart,
  `press menu`. The first is the last of four runs of its step, which wrote the same
  file: two stopped at the first order because the unit was in the multimeter, and one
  went as this one did, with orders 67 to 69.
- [`meter_prm_wait.txt`](meter_prm_wait.txt): `press meter`, `function dcv`, 3 s,
  `press prm`, `press right`, `press prm`, `press`.
- [`auto_count_4.txt`](auto_count_4.txt), [`auto_count_5.txt`](auto_count_5.txt): the
  count before the unit was switched off and on again, and 36.8 s after. A first run of
  the second, at 7.4 s, read 2 kept back; the file was written over.
- [`grid_wait_3.txt`](grid_wait_3.txt): as the other two with `ok` three times, and
  `read 0x20000144 2` at each of the forty.
- [`watch_keys.txt`](watch_keys.txt): `info`, `read 0x20001058 16`,
  `watch 0x20002D56:2 --seconds 600` with the unit left alone, and `info` again.
- [`prm_note.txt`](prm_note.txt), that afternoon with the tool one commit on: `press meter`,
  `function dcv`, `press prm`, 3 s, `press prm`, `press prm`, `press scope`. Orders 101 to
  110; an earlier run of the same step wrote the same file.
- [`restart_before.txt`](restart_before.txt), [`restart_watch.txt`](restart_watch.txt): the
  time of day, `info` and the count of AUTO held; then, the unit switched off and on and
  not touched again, the same three, `watch 0x20002D56:2 --seconds 90`, and the three
  once more.
