# The Brymen BM869s through its cable, function by function, 2026-11-30

`bm869s_functions.txt` is the log of `second_meter/bu86x.py guide second_meter/bm869s_guide.txt`
on the owner's Brymen BM869s, through its BU-86X cable, from a Mac: the first packets of this
meter kept in the repository. Each line of a step is one packet as the meter sent it, 24 bytes,
with the characters of its two displays as the tool reads them. Written up in
[`docs/brymen_bm869s_packets.md`](../../docs/brymen_bm869s_packets.md).

The file holds three runs, as the tool appended them:

| Run | Began | Steps taken | Packets |
|---|---|---|---|
| 1 | 10:46:46 | 3, then interrupted | 18 |
| 2 | 10:47:38 | 4, then interrupted | 24 |
| 3 | 10:48:58 | all 75 | 450 |

The third is the one written up. The steps are those of the guide: block A, every position of
the selector with presses of SELECT, without leads; block B, the buttons with the selector on DC
volts; block C, the leads apart and touching in resistance, continuity and diode, and DC volts
on the 5 V pin of an Arduino. No note was typed at any step, so what the display itself showed
is not in the log beyond what the packets say.

`test/test_bu86x.py` holds what the write-up says against this file.
