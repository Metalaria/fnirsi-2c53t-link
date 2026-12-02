# The two meters' inputs, and their leads: 2026-12-02

Logs of `fnlink.py meter --second-meter` and of one `sweep dc` on the owner's Mac, the
2C53T's multimeter and a Brymen BM869s. Through all of them each meter had the other's
leads: after the losses of contact of
[`../2026-12-02_sweep/`](../2026-12-02_sweep/README.md) the four plugs were crossed and left
so. Written up in
[`docs/hardware_results_2026-11-25.md`](../../docs/hardware_results_2026-11-25.md), "The
meters' inputs".

| File | What was connected | What it says |
|---|---|---|
| `leads_crossed.txt` | both meters in AC volts on the generator's 1 kHz sine; nothing touched for 10 s, then each meter's leads moved for 10 s | neither moves: the 2C53T 1.0476 to 1.0477 V, the Brymen 1.0531 to 1.0532 V |
| `ohms_on_2c53t_ac.txt` | the meters' leads joined, the Brymen in ohms, the 2C53T in AC voltage | 86 of the Brymen's 102 readings are 11.0 to 11.3 MOhm (median 11.14); the rest reach 17.7 |
| `ohms_on_2c53t_dc.txt` | the same, the 2C53T in DC voltage | no steady value: 17.7 to 50.0 MOhm and 30 packets over range, the 2C53T reading 0.02 to 0.63 V |
| `series_dc.txt` | `sweep dc --from 0.5 --to 2.9 --points 7` with the two meters in series across the generator, both in DC volts | each reads half: the 2C53T's mean over the Brymen's is 0.991 to 1.014 at the seven levels; no reading stays still |
| `series_both_ac.txt` | the same circuit, 2.9 V DC left on the generator, both meters in AC volts | 50 Hz on both: 0.64 to 3.2 V |

Two more runs of that morning are not here because they say nothing: one, meant to repeat
`leads_crossed.txt` with the leads back in their own meters, was taken with the leads still
crossed and with neither meter on the generator's sine; the other, the 2C53T in resistance
on the Brymen in DC volts, has the 2C53T over range and the Brymen at 0 V, which is also
what two meters not joined to each other show.

Which contact failed in the sweeps was not found. What these logs add is that after the
plugs were taken out and put back, in the other meter, 30 s of moving the leads disturbed
neither.

`test/test_inputs.py` holds the figures of the write-up against these files.
