#!/usr/bin/env python3
"""The figures of "The meters' inputs" in docs/hardware_results_2026-11-25.md against the logs of
sessions/2026-12-02_inputs/ and the DC sweeps of sessions/2026-12-02_sweep/: no device is needed."""
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fnlink  # noqa: E402

failures = checks = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures, checks
    checks += 1
    if not ok:
        failures += 1
        print("FAIL  %s%s" % (name, "  (" + detail + ")" if detail else ""))


INPUTS = ROOT / "sessions" / "2026-12-02_inputs"
SWEPT = ROOT / "sessions" / "2026-12-02_sweep"


def live(name: str, meter: str) -> list:
    return [r["si"] for r in fnlink.read_meter_log(INPUTS / name)[0] if r["meter"] == meter and r["si"] is not None]


def dead(name: str, meter: str) -> int:
    return sum(1 for r in fnlink.read_meter_log(INPUTS / name)[0] if r["meter"] == meter and r["si"] is None)


ohms = live("ohms_on_2c53t_ac.txt", "second")
check("the Brymen in ohms on the 2C53T in AC voltage: 102 readings, 86 of them 11.0 to 11.3 MOhm, median 11.14, none over 17.7",
      len(ohms) == 102 and sum(1 for x in ohms if 11.0e6 <= x <= 11.3e6) == 86 and round(statistics.median(ohms) / 1e6, 2) == 11.14
      and round(max(ohms) / 1e6, 1) == 17.7, "%d %d %.3f" % (len(ohms), sum(1 for x in ohms if 11.0e6 <= x <= 11.3e6), statistics.median(ohms) / 1e6))
mine = live("ohms_on_2c53t_ac.txt", "2C53T")
check("... while the 2C53T shows 0.0000 V in 113 of its 117 frames", len(mine) == 115 and mine.count(0.0) == 113
      and dead("ohms_on_2c53t_ac.txt", "2C53T") == 2, "%d %d" % (len(mine), mine.count(0.0)))
ohms = live("ohms_on_2c53t_dc.txt", "second")
volts = live("ohms_on_2c53t_dc.txt", "2C53T")
check("the Brymen in ohms on the 2C53T in DC voltage finds no steady value: 17.7 to 50.0 MOhm in 72 readings and 30 packets over range, "
      "the 2C53T reading 0.02 to 0.63 V",
      len(ohms) == 72 and round(min(ohms) / 1e6, 1) == 17.7 and round(max(ohms) / 1e6, 1) == 50.0 and dead("ohms_on_2c53t_dc.txt", "second") == 30
      and round(min(volts), 2) == 0.02 and round(max(volts), 2) == 0.63)

kind, head, steps = fnlink.read_sweep_log(INPUTS / "series_dc.txt")
ratios, sums, wide = [], [], []
for s in steps:
    a, b = [r["si"] for r in s["stock"]], [r["si"] for r in s["second"]]
    given = 0.0008010 * s["mean"] - 0.00073                 # the output's line of 2026-12-02_sweep/dc.txt
    ratios.append(statistics.mean(a) / statistics.mean(b))
    sums.append(100 * ((statistics.mean(a) + statistics.mean(b)) / given - 1))
    wide += [(max(a) - min(a)) / statistics.mean(a), (max(b) - min(b)) / statistics.mean(b)]
check("in series across the generator each meter takes half: the 2C53T's mean over the Brymen's is 1.007, 1.004, 1.001, 1.008, 1.014, 0.991 and 1.014",
      [round(x, 3) for x in ratios] == [1.007, 1.004, 1.001, 1.008, 1.014, 0.991, 1.014], str([round(x, 3) for x in ratios]))
check("... the two together -1.03 to +0.47 % from what the generator gives, and every step's readings moving, 1.5 to 21.5 % of themselves",
      round(min(sums), 2) == -1.03 and round(max(sums), 2) == 0.47 and all(fnlink._moving(s["stock"]) and fnlink._moving(s["second"]) for s in steps)
      and round(100 * min(wide), 1) == 1.5 and round(100 * max(wide), 1) == 21.5, "%.2f %.2f %.3f %.3f" % (min(sums), max(sums), min(wide), max(wide)))
hum = fnlink.read_meter_log(INPUTS / "series_both_ac.txt")[0]
seen = [r for r in hum if r["meter"] == "second" and r["si"] is not None]
check("the same circuit with both meters in AC volts: the Brymen 0.64 to 3.21 V, its counter between 49 and 50.2 Hz in every packet",
      round(min(r["si"] for r in seen), 2) == 0.64 and round(max(r["si"] for r in seen), 2) == 3.21
      and all(49.0 <= float(r["extra"].split()[0]) <= 50.2 for r in seen), str(sorted({r["extra"] for r in seen})[:3]))
check("with each meter on the other's leads, 30 s of moving them: the 2C53T 1.0476 to 1.0477 V, the Brymen 1.0531 to 1.0532 V",
      (min(live("leads_crossed.txt", "2C53T")), max(live("leads_crossed.txt", "2C53T"))) == (1.0476, 1.0477)
      and (min(live("leads_crossed.txt", "second")), max(live("leads_crossed.txt", "second"))) == (1.0531, 1.0532))


def late(name: str, after: float = 1.0) -> dict:
    """For each meter, per step that stayed still, the furthest it is from where it ends from AFTER seconds past the
    step's line on, in volts."""
    path = SWEPT / name
    marks, frames = [], 0
    for text in path.read_text().splitlines():
        if fnlink.METER_LOG_FRAME.match(text):
            frames += 1
        elif fnlink.SWEEP_MARK.match(text):
            marks.append(frames)
    at, placed, times = 0, [], []
    for r in fnlink.read_meter_log(path)[0]:
        placed.append((at, r))
        if r["meter"] == "2C53T":
            times.append(r["seconds"])
            at += 1
    steps = fnlink.read_sweep_log(path)[2]
    out = {"2C53T": [], "second": []}
    for k, mark in enumerate(marks[:-1]):
        if fnlink._moving(steps[k]["stock"]) or fnlink._moving(steps[k]["second"]):
            continue
        for who in out:
            seg = [(r["seconds"] - times[mark], r["si"]) for where, r in placed
                   if mark <= where < marks[k + 1] and r["meter"] == who and r["si"] is not None]
            final = statistics.mean(v for _, v in seg[-5:])
            out[who].append(max(abs(v - final) for t, v in seg if t >= after))
    return out


for name, count in (("dc.txt", 55), ("dc_range.txt", 68)):
    far = late(name)
    check("%s: from 1 s after a step of the generator alone, the middle of %d steps has neither meter over 0.1 mV from where it ends" % (name, count),
          len(far["2C53T"]) == count and statistics.median(far["2C53T"]) < 0.000101 and statistics.median(far["second"]) < 0.000101,
          "%d %.5f %.5f" % (len(far["2C53T"]), statistics.median(far["2C53T"]), statistics.median(far["second"])))
far = late("dc_check.txt")
check("dc_check.txt: after steps of 745 mV, the same in each of the four", len(far["second"]) == 4 and max(far["2C53T"] + far["second"]) < 0.000101,
      str(far))

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
