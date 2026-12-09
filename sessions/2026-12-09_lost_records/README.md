# 2026-12-09: 1000 records at 2 ms per division, with what `scope` says of the ones that did not arrive

The same unit and image, the tool at `2a1f812`, on the owner's Mac (a MacBook Pro of 2017).
Nothing was asked of the signal; the oscilloscope was at 2 ms and 1 V per division on both
channels, trigger Auto. Written up in
[`docs/hardware_results_2026-12-09.md`](../../docs/hardware_results_2026-12-09.md).

| File | What it is |
|---|---|
| `records_1000.txt` | the output of `fnlink.py scope DIR --count 1000`: a line for each record saved, then the closing lines, twelve of them for records that did not arrive whole |
| `records_1000_thread.txt` | the same a quarter of an hour later with the tool at `59f7b98`, which reads the reports in a thread of its own: none lost |

The records themselves are not kept.

`test/test_records.py` holds the figures of the write-up against this file.
