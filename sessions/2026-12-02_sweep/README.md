# The generator as the source: sweeps of 2026-12-02

Logs of `fnlink.py sweep ... --second-meter --out` on the owner's Mac: the generator on its
entry "USB Wave" at 50 Hz and 3.0 V, its clips on the leads of the 2C53T's own multimeter
and of a Brymen BM869s, nothing else connected, and the tool storing one table after
another. `fnlink.py sweep-read FILE` gives each summary again. Written up in
[`docs/hardware_results_2026-11-25.md`](../../docs/hardware_results_2026-11-25.md), "The
generator as a source".

| File | Sweep | Steps | What happened in it |
|---|---|---|---|
| `dc_check.txt` | `dc --points 5 --dwell 4` | 5 | the first: a flat table comes out as a steady voltage |
| `dc_range.txt` | `dc --from 1.5 --to 2.2 --points 36 --back` | 71 | two steps with a pair of low packets from the Brymen |
| `dc.txt` | `dc` | 61 | the 2C53T's lead without contact through steps 36 to 40 |
| `amplitude_8s.txt` | `amplitude --back` | 19 | the Brymen still arriving at the lowest step, both ways |
| `amplitude_20s.txt` | `amplitude --back --dwell 20` | 19 | the 2C53T's lead without contact for a moment in steps 17 and 18 |
| `crest_lead_lost.txt` | `crest` | 9 | the 2C53T's lead loses its contact at the end of step 5 and does not get it back |
| `crest.txt` | `crest` | 9 | clean |

What was asked for `dc_check`, `dc_range`, `amplitude_8s` and `crest_lead_lost` was each of
the generator's clips on two leads at once; for `crest`, `amplitude_20s` and `dc`, taken
after them, each clip on the 2C53T's lead alone and the Brymen's hanging from it by a
crocodile lead.

**A lead without contact.** In three of the seven files the 2C53T has readings that are not
the output's while the Brymen, on the same two points, has none: towards zero in DC
(`dc.txt`: 1.31, 0.0044, -0.0048 V where the output was 1.75 to 1.95 V), upwards in AC
(`amplitude_20s.txt`: 0.456 V on 0.3155 V; `crest_lead_lost.txt`: 1.47 V rising to 1.89 V
and "50 Hz", through the final sine too), in bursts and at no fixed interval. Which contact
it is has not been found. `sweep-read` marks such steps with `~` and leaves them out of what
it concludes. The Brymen has two of its own, in `dc_range.txt`: two packets 3.7 mV low in
step 7 and two 4.9 mV low in step 58.

`test/test_sweep.py` holds the figures of the write-up against these files.
