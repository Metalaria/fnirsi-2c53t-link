#!/usr/bin/env python3
"""Checks of `fnlink.py sweep` and `sweep-read` against a stand-in for the instrument (test/meterbuild.py):
no device is needed."""
import argparse
import io
import math
import re
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "test"))
import fnlink  # noqa: E402
from meterbuild import Bench, Second  # noqa: E402

failures = checks = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures, checks
    checks += 1
    if not ok:
        failures += 1
        print("FAIL  %s%s" % (name, "  (" + detail + ")" if detail else ""))


def refused(fn) -> str:
    try:
        fn()
    except fnlink.LinkError as e:
        return str(e)
    return ""


def shape(samples, amplitude: int = 30) -> dict:
    s = fnlink.table_shape(fnlink.wave_stored(samples, amplitude))
    s["crest"] = max(s["high"] - s["mean"], s["mean"] - s["low"]) / s["rms"] if s["rms"] else 0.0
    return s


# ---- the tables
dc = fnlink.sweep_tables("dc", 30)
check("dc: 61 flat tables from the lowest the generator stores, 20, to the highest at 3.0 V, 3741, evenly",
      len(dc) == 61 and all(len(set(s)) == 1 and label == "flat" for label, s in dc) and shape(dc[0][1])["low"] == 20
      and 3739 <= shape(dc[-1][1])["high"] <= 3741 and all(60 <= shape(b[1])["mean"] - shape(a[1])["mean"] <= 64 for a, b in zip(dc, dc[1:])),
      "%s %s" % (shape(dc[0][1])["low"], shape(dc[-1][1])["high"]))
part = fnlink.sweep_tables("dc", 30, points=36, low=1.5, high=2.2, back=True)
check("dc: --from 1.5 --to 2.2 in 36 levels and back is 71 steps of 20 mV that end where they began",
      len(part) == 71 and abs(shape(part[0][1])["mean"] * 0.0008 - 1.5) < 0.001 and abs(shape(part[35][1])["mean"] * 0.0008 - 2.2) < 0.001
      and part[0][1] == part[-1][1] and part[34][1] == part[36][1])
amp = fnlink.sweep_tables("amplitude", 30)
rms = [shape(s)["rms"] for _, s in amp]
check("amplitude: ten sines about mid scale, the RMS of each its part of the last one's within a count",
      len(amp) == 10 and [label for label, _ in amp][::3] == ["sine at 10 %", "sine at 40 %", "sine at 70 %", "sine at 100 %"]
      and all(abs(r - rms[-1] * (k + 1) / 10) < 1.0 for k, r in enumerate(rms)) and abs(rms[-1] * 0.0008 - 1.0527) < 0.0005
      and all(abs(shape(s)["mean"] - 1880.5) < 0.6 for _, s in amp), str([round(r, 1) for r in rms]))
crest = fnlink.sweep_tables("crest", 30)
check("crest: a sine, pulses of 50, 20, 10, 5, 3, 2 and 1 samples and the sine again, all of one RMS within 0.1 %, 0.296 V",
      [label for label, _ in crest] == ["sine"] + ["pulse of %d sample%s" % (w, "" if w == 1 else "s") for w in (50, 20, 10, 5, 3, 2, 1)] + ["sine"]
      and max(shape(s)["rms"] for _, s in crest) / min(shape(s)["rms"] for _, s in crest) < 1.001
      and abs(shape(crest[0][1])["rms"] * 0.0008 - 0.2962) < 0.0003, str([round(shape(s)["rms"], 2) for _, s in crest]))
check("crest: the crest factors are 1.41, 1, 2, 3, 4.36, 5.69, 7 and 9.95",
      [round(shape(s)["crest"], 2) for _, s in crest[:8]] == [1.41, 1.0, 2.0, 3.0, 4.36, 5.69, 7.0, 9.95],
      str([round(shape(s)["crest"], 2) for _, s in crest]))
tones = fnlink.sweep_tables("tones", 30)
check("tones: a full-scale sine of 1, 2, 3, 4, 5, 7 and 10 periods and of 1 again, all of the RMS of the first within 0.01 %",
      [label for label, _ in tones] == ["sine, 1 period"] + ["sine, %d periods" % n for n in (2, 3, 4, 5, 7, 10)] + ["sine, 1 period"]
      and all(abs(shape(s)["rms"] / shape(tones[0][1])["rms"] - 1) < 1e-4 for _, s in tones) and tones[0][1] == amp[-1][1]
      and sum(1 for a, b in zip(tones[6][1], tones[6][1][1:] + tones[6][1][:1]) if a < 2047 <= b) == 10, str([round(shape(s)["rms"], 2) for _, s in tones]))
check("the tables are refused when they cannot be made: no amplitude, a level out of reach, one step, an unknown kind",
      "amplitude is 0 V" in refused(lambda: fnlink.sweep_tables("dc", 0)) and "from 0.016 to 2.993 V" in refused(lambda: fnlink.sweep_tables("dc", 30, high=3.2))
      and "two steps or more" in refused(lambda: fnlink.sweep_tables("dc", 30, points=1))
      and "one of" in refused(lambda: fnlink.sweep_tables("square", 30)))
check("at 2.0 V of amplitude the reach is shorter and the tables fit in it",
      abs(shape(fnlink.sweep_tables("dc", 20)[-1][1], 20)["mean"] * 0.0008 - 2.0008) < 0.001)


def run(kind: str, out: Path, bench: Bench = None, second: bool = True, **more) -> tuple:
    """(exit code or the refusal, what was printed, the bench) of a sweep on a bench."""
    bench = bench or Bench(measuring=1 if kind == "dc" else 2)
    args = argparse.Namespace(kind=kind, out=out, second_meter=False, points=0, low=None, high=None, back=False, dwell=0, timeout=50)
    for name, value in more.items():
        setattr(args, name, value)
    said = io.StringIO()
    with redirect_stdout(said):
        try:
            rc = fnlink.cmd_sweep(fnlink.Link(bench), args, second=Second(bench, ac=kind != "dc") if second else None)
        except fnlink.LinkError as e:
            rc = str(e)
    return rc, said.getvalue().splitlines(), bench


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    # ---- dc
    rc, said, bench = run("dc", tmp / "dc.txt", back=True)
    log = (tmp / "dc.txt").read_text().splitlines()
    marks = [l for l in log if fnlink.SWEEP_MARK.match(l)]
    check("dc and back on the bench: 121 tables written after the first is played once to settle, a line before each, the head first, and the stream closed after",
          rc == 0 and bench.writes == 122 and len(marks) == 121 and fnlink.SWEEP_HEAD.match(log[0]) is not None
          and "generator on USB Wave, 50 Hz, 3.0 V" in log[0] and not bench.streaming, "%s %d %d" % (rc, bench.writes, len(marks)))
    frames = sum(1 for l in log if fnlink.METER_LOG_FRAME.match(l))
    check("every frame the instrument sent is in the log, those that came ahead of an answer too, and the second meter's packets",
          frames == bench.frames and sum(1 for l in log if fnlink.METER_LOG_SECOND.match(l)) > 0.8 * frames, "%d %d" % (frames, bench.frames))
    kind, head, steps = fnlink.read_sweep_log(tmp / "dc.txt")
    check("read back: each step lasts its 6 s and keeps the frames and packets of its last 2.5 s",
          kind == "dc" and len(steps) == 121 and all(5.8 < s["seconds"] < 6.5 for s in steps)
          and all(14 <= len(s["stock"]) <= 16 and 11 <= len(s["second"]) <= 14 for s in steps),
          str(sorted(set((len(s["stock"]), len(s["second"])) for s in steps))))
    text = "\n".join(said)
    line = next(l for l in said if l.startswith("the output"))
    check("the output's line is the bench's: 0.8000 mV a count and +0.40 mV, no step 0.1 mV from it",
          "by the second meter, 0.8000 mV a count of the table and +0.4" in line and float(line.split("further than ")[1].split(" mV")[0]) < 0.1, line)
    ranges = [l for l in said if l.startswith("range")]
    check("the two changes of range are told, each with its direction: up past 1.95 V, down past 1.75 V",
          len(ranges) == 2 and ranges[0].startswith("range        4 decimals at 1.9") and ranges[0].endswith("going up")
          and "3 at 1.95" in ranges[0] and ranges[1].startswith("range        3 decimals at 1.7") and ranges[1].endswith("going down"), str(ranges))
    diff = next(l for l in said if l.startswith("difference"))
    lows = [float(l.split(", ")[-1].split(" %")[0]) for l in said if l[:6].strip().isdigit() and "%" in l]
    check("stock against the second meter comes out as built: +0.06 % on four decimals, -0.03 % on three, within a count",
          "over the 121 steps" in diff and min(lows) > -0.07 and max(lows) < 0.75
          and all(abs(v - 0.06) < 0.03 for l, v in zip([l for l in said if l[:6].strip().isdigit() and "%" in l], lows) if 0.5 < float(l.split()[2]) < 1.7)
          and all(abs(v + 0.03) < 0.03 for l, v in zip([l for l in said if l[:6].strip().isdigit() and "%" in l], lows) if float(l.split()[2]) > 2.1), diff)
    shown = io.StringIO()
    with redirect_stdout(shown):
        rc = fnlink.main(["sweep-read", str(tmp / "dc.txt"), "--csv", str(tmp / "dc.csv")])
    rows = (tmp / "dc.csv").read_text().splitlines()
    check("sweep-read gives the same lines from the log alone, and a row per step",
          rc == 0 and shown.getvalue().splitlines()[:-1] == said[max(k for k, l in enumerate(said) if l.startswith("sweep        dc: ")):]
          and rows[0].startswith("step,table,low,high,mean,rms,stock_volts") and len(rows) == 122 and rows[1].split(",")[:4] == ["1", "flat", "20", "20"],
          shown.getvalue()[:300])
    # ---- amplitude
    rc, said, bench = run("amplitude", tmp / "amp.txt")
    per = [l for l in said if l.startswith(("2C53T ", "second meter "))]
    check("amplitude on the bench: ten steps of 8 s, and each meter gives the same volts for a count of RMS at all of them within 0.1 %",
          rc == 0 and bench.writes == 11 and len(per) == 2 and all("0.8000 mV for a count of rms at step 10" in l for l in per)
          and all(abs(float(x.split(": ")[1].split(" %")[0])) < 0.1 for l in per for x in l.split("against that, ")[1].split(", ")), "\n".join(per))
    # ---- crest
    rc, said, bench = run("crest", tmp / "crest.txt")
    rows = [l for l in said if l[:6].strip().isdigit()]
    per = {name: next(l for l in said if l.startswith(name + " ")) for name in ("2C53T", "second meter")}
    check("crest on the bench: nine steps; the second meter stays on the tables' RMS, stock falls 0.4 % a unit of crest factor, 3.4 % at 9.95",
          rc == 0 and len(rows) == 9 and "8: -3.3" in per["2C53T"] and "5: -1.1" in per["2C53T"] and "8: +0.0" in per["second meter"].replace("-0.0", "+0.0"),
          "\n".join(per.values()))
    check("crest: the frequency stock shows is in each line, 50 Hz down to the pulse of five samples and 0 Hz below",
          rows[0].endswith("50 Hz") and rows[4].endswith("50 Hz") and rows[5].endswith("0 Hz") and not rows[5].endswith("50 Hz") and rows[7].endswith("0 Hz"),
          "\n".join(rows))
    # ---- what is refused, before anything is written
    for name, bench, kind, words in (
            ("the multimeter on AC voltage for a DC sweep", Bench(measuring=2), "dc", "measuring AC Voltage: this sweep takes DC Voltage"),
            ("the multimeter on DC voltage for a crest sweep", Bench(measuring=1), "crest", "measuring DC Voltage: this sweep takes AC Voltage"),
            ("the instrument on its oscilloscope", Bench(mode=2), "dc", "on its oscilloscope: put it on its multimeter"),
            ("the generator on another entry of its list", Bench(waveform=0), "dc", "the generator is on Sine Wave: select \"USB Wave\""),
            ("a link that cannot write the table", Bench(features=1), "dc", "cannot write the generator's table"),
            ("an amplitude of 0 V", Bench(amplitude=0), "dc", "amplitude is 0 V")):
        rc, said, bench = run(kind, tmp / "no.txt", bench=bench)
        check("refused: " + name, isinstance(rc, str) and words in rc and bench.writes == 0, str(rc))
    rc, said, bench = run("dc", tmp / "no.txt", dwell=2.0)
    check("refused: steps shorter than what is kept of each", isinstance(rc, str) and "3.5 s at least" in rc and bench.writes == 0, str(rc))
    rc, said, bench = run("dc", tmp / "cut.txt", bench=Bench(frames_stop_after=200))
    check("frames that stop in the middle end the sweep with what happened, and the stream is closed",
          isinstance(rc, str) and "frames stopped" in rc and 0 < bench.writes < 62 and not bench.streaming, str(rc))
    rc, said, bench = run("dc", tmp / "alone.txt", second=False, points=5)
    check("without a second meter the steps have stock's readings alone and the output's line is by the 2C53T",
          rc == 0 and any("by the 2C53T, 0.79" in l for l in said) and not any(l.startswith("difference") for l in said)
          and all("none" in l for l in said if l[:6].strip().isdigit()), "\n".join(said))
    rc, said, bench = run("tones", tmp / "tones.txt")
    check("tones on the bench: eight steps, all against the first",
          rc == 0 and bench.writes == 9 and any(l.startswith("2C53T        0.8000 mV for a count of rms at step 1;") for l in said), "\n".join(said[-3:]))
    # ---- a lead that loses its contact for a moment
    rc, said, bench = run("dc", tmp / "lost.txt", bench=Bench(lost=range(175, 178)), points=9)
    rows = [l for l in said if l[:6].strip().isdigit()]
    clean = run("dc", tmp / "clean.txt", points=9)[1]
    check("three frames without contact in what is kept of step 4: the step is marked on the 2C53T's side and named, and has no difference",
          rc == 0 and "%" not in rows[3] and ") ~" in rows[3].split(" V ")[1] and not any("~" in l for l in rows[:3] + rows[4:])
          and any(l.startswith("moving       ~") and l.endswith("step 4: left out of what follows") for l in said), "\n".join(said[-16:]))
    check("... and what follows from the steps is what the other eight say: the same output's line and range as without the loss",
          [l for l in said if l.startswith(("the output", "range"))] == [l for l in clean if l.startswith(("the output", "range"))]
          and any("over the 8 steps" in l for l in said) and any("over the 9 steps" in l for l in clean))
    with redirect_stdout(io.StringIO()):
        fnlink.main(["sweep-read", str(tmp / "lost.txt"), "--csv", str(tmp / "lost.csv")])
    check("the file says which meter moved, step by step",
          [r.split(",")[-1] for r in (tmp / "lost.csv").read_text().splitlines()] == ["moving", "", "", "", "2C53T", "", "", "", "", ""])
    rc, said, bench = run("dc", tmp / "many.txt", bench=Bench(lost=range(40, 2000, 7)), points=20)
    check("when most steps moved they are counted, not listed, and it says which meter",
          rc == 0 and any(l.startswith("moving       ~ a meter's readings did not stay still in what is kept of 20 of the 20 steps "
                                       "(the 2C53T in 20, the second meter in 0)") for l in said), "\n".join(l for l in said if l.startswith("moving")))
    errors = io.StringIO()
    old, sys.stderr = sys.stderr, errors
    try:
        rc = fnlink.main(["sweep-read", str(ROOT / "sessions" / "2026-11-30_two_meters" / "pair_dcv_5v.txt")])
    finally:
        sys.stderr = old
    check("sweep-read refuses a log that `sweep` did not write", rc == 2 and "has no step written by `sweep`" in errors.getvalue())

# ---- the sweeps taken on the unit on 2026-12-02
SWEPT = ROOT / "sessions" / "2026-12-02_sweep"


def told(name: str) -> list:
    return fnlink.sweep_lines(*fnlink.read_sweep_log(SWEPT / name))[0]


def line(lines: list, start: str) -> str:
    return next((l for l in lines if l.startswith(start)), "")


said = told("dc_check.txt")
check("the first sweep on the unit: a flat table is a steady voltage, five levels, 0.8015 mV a count by the second meter",
      len([l for l in said if l[:6].strip().isdigit()]) == 5 and "0.8015 mV a count of the table and -0.67 mV at none; no step further than 0.16 mV" in line(said, "the output")
      and " 0.0153 V (16)" in said[2] and " 2.997 V (16)" in said[6], "\n".join(said))
said = told("dc_range.txt")
check("1.5 to 2.2 V and back in steps of 20 mV: the display changes range past 1.9830 V going up and past 1.801 V coming down",
      [l for l in said if l.startswith("range")] == ["range        4 decimals at 1.9830 V, 3 at 2.002 V, going up",
                                                     "range        3 decimals at 1.801 V, 4 at 1.7831 V, going down"]
      and line(said, "moving").endswith("steps 7, 58: left out of what follows")
      and line(said, "difference") == "difference   -0.05 % to +0.07 % over the 69 steps above twenty counts with both meters"
      and "0.8013 mV a count of the table and -0.63 mV at none; no step further than 0.30 mV" in line(said, "the output"), "\n".join(said[-5:]))
kind, head, steps = fnlink.read_sweep_log(SWEPT / "dc_range.txt")
low = [100 * (sum(r["si"] for r in s["stock"]) / len(s["stock"]) / (sum(r["si"] for r in s["second"]) / len(s["second"])) - 1)
       for s in steps if s["n"] not in (7, 58) and fnlink._volts_decimals(s["stock"]) == 4]
high = [100 * (sum(r["si"] for r in s["stock"]) / len(s["stock"]) / (sum(r["si"] for r in s["second"]) / len(s["second"])) - 1)
        for s in steps if fnlink._volts_decimals(s["stock"]) == 3]
check("... and on four decimals the 2C53T is +0.055 to +0.067 % over the second meter in 38 steps, on three -0.053 to +0.006 % in 31",
      len(low) == 38 and round(min(low), 3) == 0.055 and round(max(low), 3) == 0.067 and len(high) == 31 and round(min(high), 3) == -0.053
      and round(max(high), 3) == 0.006, "%d %.3f %.3f %d %.3f %.3f" % (len(low), min(low), max(low), len(high), min(high), max(high)))
said = told("dc.txt")
check("the whole reach in 61 levels: 0.8010 mV a count, no step 0.3 mV from the line; five steps with the 2C53T's lead loose are left out",
      line(said, "moving").endswith("steps 1, 36, 38, 39, 40: left out of what follows")
      and "0.8010 mV a count of the table and -0.73 mV at none; no step further than 0.27 mV" in line(said, "the output")
      and line(said, "difference") == "difference   -0.05 % to +0.16 % over the 56 steps above twenty counts with both meters"
      and not line(said, "range"), "\n".join(said[-4:]))
said = told("amplitude_20s.txt")
mine, other = line(said, "2C53T "), line(said, "second meter ")
parts = [float(x.split(": ")[1].split(" %")[0]) for x in mine.split("against that, ")[1].split(", ")]
check("a sine from a tenth of the full scale to all of it, 20 s a step: the 2C53T within -0.12 to +0.01 % of the table's RMS at all 16",
      line(said, "moving").endswith("steps 17, 18: left out of what follows") and len(parts) == 16 and min(parts) == -0.12 and max(parts) == 0.01
      and "0.7998 mV for a count of rms at step 10" in mine, mine)
check("... the second meter 1.02 % under it at a tenth, going up and coming down alike, 0.60 % at two tenths, 0.26 % at four",
      "0.8002 mV for a count of rms at step 10" in other and "1: -1.02 %, 2: -0.60 %, 3: -0.42 %, 4: -0.26 %" in other
      and other.endswith("19: -1.02 %"), other)
check("... and stock shows a frequency, 50 Hz, only at the full scale",
      [l.split()[-2] for l in said if l[:6].strip().isdigit()] == ["0"] * 9 + ["50"] + ["0"] * 9)
said = told("amplitude_8s.txt")
check("at 8 s a step the second meter had not arrived at the two ends: both are marked",
      line(said, "moving").endswith("steps 1, 19: left out of what follows") and "(13) ~" in said[2])
said = told("crest.txt")
check("pulses of one RMS: the 2C53T falls from the sine's reading by 0.26 % at a crest factor of 1 to 7.92 % at 9.95",
      line(said, "2C53T ").endswith("2: -0.26 %, 3: -0.33 %, 4: -0.68 %, 5: -1.48 %, 6: -2.50 %, 7: -3.85 %, 8: -7.92 %, 9: +0.00 %")
      and not line(said, "moving"), line(said, "2C53T "))
check("... and the second meter stays within 0.32 % of it",
      line(said, "second meter ").endswith("2: -0.05 %, 3: +0.21 %, 4: +0.30 %, 5: +0.27 %, 6: +0.20 %, 7: +0.10 %, 8: -0.32 %, 9: -0.03 %"),
      line(said, "second meter "))
said = told("crest_lead_lost.txt")
check("the run before it, in which the 2C53T's lead lost its contact: six of the nine steps are marked, the last sine among them",
      line(said, "moving").endswith("steps 2, 5, 6, 7, 8, 9: left out of what follows") and " 1.7453 V (15) ~" in said[10]
      and line(said, "2C53T ").endswith("3: -0.33 %, 4: -0.68 %"), "\n".join(said[-4:]))

# ---- the tones: how far up the 2C53T's AC voltage follows, and what that does to the pulses
def over(name: str) -> list:
    """The 2C53T's reading over the second meter's at each step of a sweep."""
    return [row[6] / row[8] for row in fnlink.sweep_lines(*fnlink.read_sweep_log(SWEPT / name))[1]]


slow, fast = over("tones_50hz.txt"), over("tones_1khz.txt")
check("tones with the generator on 1 kHz: against the second meter the 2C53T is 0.51 % low at 1 kHz, 3.67 % at 2, 12.96 % at 3, 30.3 % at 4, "
      "50.55 % at 5, 79.06 % at 7 and 95.16 % at 10 kHz, and back at 0.51 % on the first tone again",
      [round(100 * (x - 1), 2) for x in fast] == [-0.51, -3.67, -12.96, -30.3, -50.55, -79.06, -95.16, -0.51], str([round(100 * (x - 1), 2) for x in fast]))
check("tones with the generator on 50 Hz: within 0.1 % of the second meter up to 200 Hz, then 0.23, 0.60 and 1.34 % low at 250, 350 and 500 Hz",
      [round(100 * (x - 1), 2) for x in slow] == [0.06, 0.09, 0.01, -0.09, -0.23, -0.6, -1.34, -0.06], str([round(100 * (x - 1), 2) for x in slow]))
said = told("tones_1khz.txt")
check("... the second meter itself 0.67 % under the table's RMS at 10 kHz, and stock showing 1000 and 1999 Hz and then 0 Hz from 3 kHz up",
      line(said, "second meter ").endswith("2: -0.10 %, 3: -0.19 %, 4: -0.26 %, 5: -0.35 %, 6: -0.43 %, 7: -0.67 %, 8: +0.00 %")
      and [l.split()[-2] for l in said if l[:6].strip().isdigit()] == ["1000", "1999", "0", "0", "0", "0", "0", "1000"], line(said, "second meter "))

RESPONSE = [(50.0, 1.0), (500.0, 1.0)] + [(1000.0 * n, x) for n, x in zip(fnlink.SWEEP_TONES, fast)]


def response(hz: float) -> float:
    """The 2C53T's reading over the second meter's at a frequency, between the tones measured, on logarithmic axes."""
    if hz <= RESPONSE[0][0]:
        return 1.0
    pairs = list(zip(RESPONSE, RESPONSE[1:]))
    (f0, h0), (f1, h1) = next((p for p in pairs if hz <= p[1][0]), pairs[-1])
    return math.exp(math.log(h0) + (math.log(hz) - math.log(f0)) * (math.log(h1) - math.log(h0)) / (math.log(f1) - math.log(f0)))


def through(table: list, hz: float) -> float:
    """What is left of the RMS of a table played in steps at HZ after that response."""
    n, mean = len(table), sum(table) / len(table)
    power = []
    for k in range(n):
        re = sum((v - mean) * math.cos(2 * math.pi * k * i / n) for i, v in enumerate(table))
        im = sum((v - mean) * math.sin(2 * math.pi * k * i / n) for i, v in enumerate(table))
        power.append(re * re + im * im)
    whole = kept = 0.0
    for h in range(1, 3000):
        p = power[h % n] * (math.sin(math.pi * h / n) / (math.pi * h / n)) ** 2
        whole += p
        kept += p * response(h * hz) ** 2
    return math.sqrt(kept / whole)


sine = through(fnlink.wave_stored(crest[0][1], 30), 50.0)
expected = [100 * (through(fnlink.wave_stored(s, 30), 50.0) / sine - 1) for _, s in crest[1:8]]
measured = [-0.26, -0.33, -0.68, -1.48, -2.50, -3.85, -7.92]
check("that response alone takes from the pulses what the crest sweep found: -0.29, -0.46, -0.84, -1.61, -2.64, -4.01 and -8.19 %, "
      "each within 0.27 of a point of the measured",
      [round(x, 2) for x in expected] == [-0.29, -0.46, -0.84, -1.61, -2.64, -4.01, -8.19]
      and max(abs(a - b) for a, b in zip(expected, measured)) < 0.275, str([round(x, 2) for x in expected]))
half = next(f for f in range(3000, 5000, 10) if response(f) < 1 / math.sqrt(2))
check("... and it is 3 dB down at 3.9 kHz", 3900 <= half <= 3960, str(half))

# ---- when stock shows a frequency in AC volts
def kind_of(shown: set) -> str:
    """Whether a set of displayed frequencies is all 0 Hz, all something else, or both."""
    return "none" if shown == {"0 Hz"} else "mixed" if "0 Hz" in shown else "some"


settled = []            # (the 2C53T's reading, the frequency it shows) at every step of the AC sweeps in which it stayed still ...
for name in ("amplitude_20s.txt", "amplitude_8s.txt", "crest.txt", "tones_50hz.txt", "tones_1khz.txt"):
    kind, head, steps = fnlink.read_sweep_log(SWEPT / name)
    for s in steps:
        if s["stock"] and not fnlink._moving(s["stock"]):
            settled.append((sum(r["si"] for r in s["stock"]) / len(s["stock"]), kind_of({r["extra"] for r in s["stock"]})))
for path in sorted((ROOT / "sessions" / "2026-12-01_rms" / "on_the_board").glob("2c53t_*.txt")) + \
        sorted((ROOT / "sessions" / "2026-11-30_acv_pairs").glob("pair_acv_*.txt")):      # ... and in the logs of one waveform each
    got = [r for r in fnlink.read_meter_log(path)[0] if r["meter"] == "2C53T" and r["si"] is not None and r["nature"] == "AC"]
    settled.append((sum(r["si"] for r in got) / len(got), kind_of({r["extra"] for r in got})))
none = [v for v, hz in settled if hz == "none"]
some = [v for v, hz in settled if hz == "some"]
check("in 69 settled readings of AC volts stock shows 0 Hz whenever it reads 0.9473 V or less (50 of them) and a frequency whenever it reads "
      "1.0085 V or more (19): sines, a square, a triangle, rectified sines, pulses; 20 Hz to 10 kHz",
      len(settled) == 69 and len(none) == 50 and len(some) == 19 and round(max(none), 4) == 0.9473 and round(min(some), 4) == 1.0085,
      "%d %d %d %.4f %.4f" % (len(settled), len(none), len(some), max(none), min(some)))

# ---- the chip's own frame says the frequency, and says none under about 1 V
frames = []             # (the two bytes of the frame, the word stock keeps, the reading) of every AC frame of five sweeps
for name in ("amplitude_20s.txt", "amplitude_8s.txt", "crest.txt", "tones_50hz.txt", "tones_1khz.txt"):
    for text in (SWEPT / name).read_text().splitlines():
        m = fnlink.METER_LOG_FRAME.match(text)
        if m:
            raw, state = bytes.fromhex(m.group(3)), bytes.fromhex(m.group(4))
            if fnlink.MEASURING_NATURE.get(state[6], "") == "AC":
                frames.append((int.from_bytes(raw[10:12], "big"), state[18] | state[19] << 8,
                               fnlink.decode_meter_event(raw, state, None)["si"]))
with_one = [v for hz, _, v in frames if hz and v is not None]
without = [v for hz, _, v in frames if not hz and v is not None]
check("the frequency stock shows is bytes 10 and 11 of the meter chip's own frame: in 4294 AC frames of five sweeps they are zero in "
      "3606, every one with a reading of 0.9505 V or less, and not in 688, every one at 1.0108 V or more; stock's word is the "
      "frame's but in 40 frames, one behind",
      len(frames) == 4294 and sum(1 for hz, _, _ in frames if not hz) == 3606 and round(max(without), 4) == 0.9505
      and round(min(with_one), 4) == 1.0108 and sum(1 for hz, word, _ in frames if hz != word) == 40,
      "%d %d %.4f %.4f %d" % (len(frames), sum(1 for hz, _, _ in frames if not hz), max(without), min(with_one),
                              sum(1 for hz, word, _ in frames if hz != word)))

# ---- patch 7: the generator's frequency, and a sweep of it
swept = fnlink.sweep_tables("frequency", 30)
check("frequency: by default one full-scale sine at 15 frequencies from 20 Hz to 10 kHz, evenly apart on a logarithmic axis, and "
      "at 20 Hz again",
      len(swept) == 16 and [t[2] for t in swept][:4] == [20, 31, 49, 76] and swept[14][2] == 10000 and swept[15][2] == 20
      and all(t[1] == tones[0][1] for t in swept) and [t[0] for t in swept][:2] == ["sine at 20 Hz", "sine at 31 Hz"]
      and all(abs(math.log(b[2] / a[2]) - math.log(500) / 14) < 0.03 for a, b in zip(swept[:14], swept[1:15])), str([t[2] for t in swept]))
check("frequency: whole hertz between 1 and 50000; steps that round to the same hertz are one",
      [t[2] for t in fnlink.sweep_tables("frequency", 30, 4, 1, 3)] == [1, 2, 3, 1]
      and "whole hertz" in refused(lambda: fnlink.sweep_tables("frequency", 30, 5, 0, 100))
      and "whole hertz" in refused(lambda: fnlink.sweep_tables("frequency", 30, 5, 10, 50001))
      and "whole hertz" in refused(lambda: fnlink.sweep_tables("frequency", 30, 5, 10.5, 100))
      and "whole hertz" in refused(lambda: fnlink.sweep_tables("frequency", 30, 1, 10, 100)))
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    rc, said, bench = run("frequency", tmp / "f.txt", bench=Bench(measuring=2, stock_corner=4000.0))
    log = (tmp / "f.txt").read_text().splitlines()
    marks = [fnlink.SWEEP_MARK.match(l).group(3) for l in log if fnlink.SWEEP_MARK.match(l)]
    check("frequency on the bench: the first frequency is set before step 1, then each step's, and the 50 Hz it had is put back",
          rc == 0 and bench.asked == [20] + [t[2] for t in swept] + [50] and bench.hertz == 50
          and marks == [t[0] for t in swept] and line(said, "frequency ") == "frequency    back at the 50 Hz the generator had", str(bench.asked))
    kind, head, steps = fnlink.read_sweep_log(tmp / "f.txt")
    lines, rows = fnlink.sweep_lines(kind, head, steps)
    ratio = {int(row[1].split()[2]): row[6] / row[8] for row in rows[:15]}
    check("frequency on the bench: a 2C53T with one pole at 4 kHz reads what that pole leaves at each frequency within 0.1 %, and "
          "shows the frequency set",
          kind == "frequency" and all(abs(r / ratio[20] * math.sqrt(1 + (f / 4000.0) ** 2) - 1) < 1e-3 for f, r in ratio.items())
          and [l.split()[-2] for l in lines if l[:6].strip().isdigit()][:15] == [str(t[2]) for t in swept[:15]],
          str({f: round(r, 4) for f, r in ratio.items()}))
    half = line(lines, "half power ")
    check("frequency on the bench: the response against the first step, and 70.7 % crossed between 2640 and 4116 Hz, at 3.9 to 4.1 kHz",
          line(lines, "response ").startswith("response     the 2C53T over the second meter, against that at 20 Hz: 31 Hz ")
          and "between 2640 and 4116 Hz" in half and 3900 <= int(half.split(": ")[1].split()[0]) <= 4100, half)
    rc, said, bench = run("frequency", tmp / "f2.txt", bench=Bench(measuring=2, features=7, patch=6))
    check("frequency: refused on a patch without FREQ, with nothing sent to the generator",
          isinstance(rc, str) and "takes patch 7" in rc and bench.writes == 0 and bench.asked == [], str(rc))
    rc, said, bench = run("frequency", tmp / "f3.txt", bench=Bench(measuring=2, output_on=0), points=3)
    check("frequency: stops at the first step if the generator's output is off, and still puts the frequency back",
          isinstance(rc, str) and "output is off" in rc and bench.hertz == 50, str(rc))
    rc, said, bench = run("frequency", tmp / "f4.txt", bench=Bench(measuring=1))
    check("frequency: refused with the multimeter in DC volts", isinstance(rc, str) and "AC" in rc and bench.hertz == 50, str(rc))


def freq_said(bench: Bench, hertz) -> tuple:
    said = io.StringIO()
    with redirect_stdout(said):
        try:
            rc = fnlink.cmd_freq(fnlink.Link(bench), argparse.Namespace(hertz=hertz))
        except fnlink.LinkError as e:
            rc = str(e)
    return rc, said.getvalue().splitlines()


bench = Bench(measuring=2)
rc, said = freq_said(bench, 1000)
check("freq 1000: set, read back, and said with the divider, the period and what they make",
      rc == 0 and bench.hertz == 1000 and said[0] == "generator    1000 Hz (it had 50): divider 1199, period 1, which a clock of 240 MHz makes 1000 Hz", str(said))
rc, said = freq_said(bench, 1)
check("freq 1: a divider of 59999 and a period of 39, 1 Hz", rc == 0 and "divider 59999, period 39" in said[0] and said[0].endswith("makes 1 Hz"), str(said))
rc, said = freq_said(bench, 35000)
check("freq 35000: what the timer can do nearest under stock's arithmetic is said, 35294.1 Hz", rc == 0 and said[0].endswith("makes 35294.1 Hz"), str(said))
rc, said = freq_said(bench, None)
check("freq alone: shows the frequency and whether the output is on, and sets nothing", rc == 0 and said == ["generator    35000 Hz, output on"]
      and bench.asked == [1000, 1, 35000])
check("freq: 0, 50001 and a negative number are refused before anything is sent",
      all("1 to 50000" in freq_said(bench, hz)[0] for hz in (0, 50001, -5)) and bench.asked == [1000, 1, 35000])
old_bench = Bench(measuring=2, features=7, patch=6)
check("freq on a patch without FREQ: refused, and showing still works",
      "takes patch 7" in freq_said(old_bench, 100)[0] and freq_said(old_bench, None)[0] == 0 and old_bench.asked == [])
off = Bench(measuring=2, output_on=0)
rc, said = freq_said(off, 440)
check("freq with the output off: stored, and said that the timer was not touched", rc == 0 and off.hertz == 440 and any(l.startswith("output       off") for l in said))


# ---- patch 8: what `info` says the hold bit covers
def info_said(bench: Bench) -> list:
    said = io.StringIO()
    with redirect_stdout(said):
        fnlink.cmd_info(fnlink.Link(bench), argparse.Namespace())
    return [line for line in said.getvalue().splitlines() if line.startswith("hold ")]


check("info: no hold line from a link without the bit; patch 7 holds on the screen of the modes and says the oscilloscope's panels "
      "and menu take patch 8; patch 8 says those too",
      info_said(Bench(features=15, patch=6)) == []
      and info_said(Bench(features=31, patch=7))[0].endswith("the screen of the modes; under the oscilloscope's panels and its menu it takes patch 8")
      and info_said(Bench(features=31, patch=8))[0].endswith("the screen of the modes and under the oscilloscope's panels and its menu"),
      str(info_said(Bench(features=31, patch=7)) + info_said(Bench(features=31, patch=8))))
check("the names of the modes: 9 is the oscilloscope with a panel or its menu up, as the unit showed; 5 is the code's word alone",
      fnlink.MODES[9] == "oscilloscope with a panel or its menu up" and "not seen on the unit" in fnlink.MODES[5] and 6 not in fnlink.MODES)

# ---- patch 7 on the unit: the sweep of frequency and the generator at 1 Hz (sessions/2026-12-02_patch7_unit)
sys.path.insert(0, str(ROOT / "second_meter"))
import bu86x  # noqa: E402

UNIT7 = ROOT / "sessions" / "2026-12-02_patch7_unit"
kind, head, steps = fnlink.read_sweep_log(UNIT7 / "frequency.txt")
said = fnlink.sweep_lines(kind, head, steps)[0]
check("the unit's sweep of frequency: 16 steps, and the 2C53T's AC voltmeter over the Brymen's falls to 70.7 % at 3898 Hz",
      kind == "frequency" and len(steps) == 16 and said[-1].endswith("3898 Hz on a straight line in logarithmic axes"), said[-1])
shown, asked = {}, None       # the Brymen's second display in the last packet of each step, by the hertz asked for
for text in (UNIT7 / "frequency.txt").read_text().splitlines():
    if " sweep     step " in text:
        asked = int(text.split("sine at ")[1].split(" Hz")[0])
    m = fnlink.METER_LOG_SECOND.match(text)
    if m and asked:
        shown[asked] = bu86x.decode_packet(bytes.fromhex(m.group(1)))["second"]
off = []
for hertz, d in shown.items():
    divider = fnlink.GENERATOR_CLOCK // (200 * hertz) - 1                   # stock's arithmetic from 20 Hz up: a period of 1
    made = fnlink.GENERATOR_CLOCK / ((divider + 1) * 2) / fnlink.WAVE_POINTS
    count = 10.0 ** -(len(d["text"].split(".")[1])) * bu86x.SCALE[d["prefix"]]
    off.append(round((d["value"] - round(made / count) * count) / count))
check("... and at each of the 15 frequencies the Brymen shows the frequency the timer's whole divider makes of 240 MHz, to its "
      "four digits, or one count under at two of them (2643 Hz for the 2640 asked; 75.99 for 76.0023 and 4.123 kHz for 4123.7)",
      len(shown) == 15 and set(off) <= {0, -1} and [hz for hz, o in zip(shown, off) if o] == [76, 4116]
      and shown[2640]["text"] == "2.643" and shown[76]["text"] == "75.99" and shown[4116]["text"] == "4.123",
      str(sorted(zip(shown, off))))
USB1 = ROOT / "sessions" / "2026-12-09_one_hertz_usb_records"
for folder, name, rate, step, near, leaves, what in (
        (UNIT7, "one_hertz_a.txt", 5.09, 5, 0.0001, 0.002, "the generator set to 1 Hz with the keys, with --generator-1hz on the unit"),
        (UNIT7, "one_hertz_b.txt", 2.54, 5, 0.0001, 0.002, "the generator set to 1 Hz with the keys, with --generator-1hz on the unit"),
        (USB1, "one_hertz_usb_a.txt", 5.09, 1, 0.00009, 0.0025, "`fnlink.py freq 1` on the unit, a triangle after a resistor and a capacitor"),
        (USB1, "one_hertz_usb_b.txt", 2.55, 1, 0.00009, 0.0025, "`fnlink.py freq 1` on the unit, a triangle after a resistor and a capacitor")):
    pts = []
    for text in (folder / name).read_text().splitlines():
        tick, rest = text.split(" s  ", 1)                                  # the host's clock, then the 24 bytes and their text
        pts.append((float(tick), bu86x.decode_packet(bytes.fromhex(rest[:71]))["main"]["value"]))
    mean = sum(v for _, v in pts) / len(pts)

    def left(hertz: float) -> float:
        """What a constant and a sine of this frequency leave of the variation, by least squares."""
        s1 = [math.sin(2 * math.pi * hertz * t) for t, _ in pts]
        c1 = [math.cos(2 * math.pi * hertz * t) for t, _ in pts]
        ms, mc = sum(s1) / len(pts), sum(c1) / len(pts)
        s1, c1, y = [x - ms for x in s1], [x - mc for x in c1], [v - mean for _, v in pts]
        ss, cc, sc = sum(x * x for x in s1), sum(x * x for x in c1), sum(a * b for a, b in zip(s1, c1))
        ys, yc = sum(a * b for a, b in zip(y, s1)), sum(a * b for a, b in zip(y, c1))
        a, b = (ys * cc - yc * sc) / (ss * cc - sc * sc), (yc * ss - ys * sc) / (ss * cc - sc * sc)
        return 1 - (a * ys + b * yc) / sum(v * v for v in y)
    best = min(range(95000, 105001, step), key=lambda k: left(k / 100000.0)) / 100000.0
    check("%s: %s, 120 readings of the Brymen at %.2f a second, has a sine within %.5f Hz of 1 Hz that leaves under %.2f %% of the "
          "variation, and one of 2.2033 Hz leaves all of it" % (what, name, rate, near, leaves * 100),
          len(pts) == 120 and abs((len(pts) - 1) / (pts[-1][0] - pts[0][0]) - rate) < 0.01 and abs(best - 1.0) <= near
          and left(best) < leaves and left(2.2033) > 0.99, "%.5f %.4f %.4f" % (best, left(best), left(2.2033)))
    if folder == USB1:
        check("... its best frequency is %s Hz and its readings go from 0.6156 V to %s V"
              % (("0.99992", "2.3865") if name.endswith("a.txt") else ("1.00004", "2.3866")),
              "%.5f" % best == ("0.99992" if name.endswith("a.txt") else "1.00004")
              and "%.4f %.4f" % (min(v for _, v in pts), max(v for _, v in pts))
              == ("0.6156 2.3865" if name.endswith("a.txt") else "0.6156 2.3866"), "%.5f" % best)


def record_numbers(name: str) -> dict:
    """By channel, the (milliseconds, number) of each record in a kept output of `fnlink.py scope`."""
    out = {1: [], 2: []}
    for text in (USB1 / name).read_text().splitlines():
        m = re.match(r"\s*(\d+)\.(\d{3}) s  CH(\d)  seq\s+(\d+) ", text)
        out[int(m.group(3))].append((int(m.group(1)) * 1000 + int(m.group(2)), int(m.group(4))))
    return out


def gaps(rows: list) -> list:
    return [b[0] - a[0] for a, b in zip(rows, rows[1:])]


r = record_numbers("records_100.txt")
check("the unit's 100 records at 2 ms per division: 50 of each channel, numbered 1 to 50 with none missing, every 104 to 106 ms",
      all([n for _, n in r[ch]] == list(range(1, 51)) for ch in (1, 2))
      and (min(gaps(r[1])), max(gaps(r[1])), min(gaps(r[2])), max(gaps(r[2]))) == (104, 105, 104, 106),
      str((min(gaps(r[1])), max(gaps(r[1])), min(gaps(r[2])), max(gaps(r[2])))))
r = record_numbers("records_160.txt")
ch1, ch2 = [n for _, n in r[1]], [n for _, n in r[2]]
check("the unit's 160 records at 20 ms per division: CH2 has 131 to 210 and CH1 131 to 211 without 142, eighty each",
      ch2 == list(range(131, 211)) and ch1 == [n for n in range(131, 212) if n != 142], "%d %d" % (len(ch1), len(ch2)))
long = [(g, a[1], b[1]) for g, a, b in zip(gaps(r[1]), r[1], r[1][1:]) if g > 842]
check("... every interval of either channel is 820 to 842 ms but the one from CH1's 141 to its 143, 1677 ms; CH2's 141 to 142 "
      "and 142 to 143 are 839 and 838 ms",
      long == [(1677, 141, 143)] and min(gaps(r[1]) + gaps(r[2])) == 820 and max(gaps(r[2])) == 842
      and [g for g, a in zip(gaps(r[2]), r[2]) if a[1] in (141, 142)] == [839, 838], str(long))

# ---- the named orders on the unit, 2026-12-10: the keys the log has are the ones the tool's own tables and
# its way round the multimeter's menu give for each order
NAMED = [line for line in (ROOT / "sessions" / "2026-12-10_named_orders" / "unit.txt").read_text().splitlines() if not line.startswith("#")]


def named_orders(word: str) -> list:
    """(the line "... to be ...", its keys or None when no key line follows it) for each order of a command."""
    out = []
    for i, line in enumerate(NAMED):
        if line.startswith(word + " ") and ", to be " in line:
            keys = None
            for after in NAMED[i + 1:]:
                if ", to be " in after or after.startswith("$"):
                    break
                if after.startswith("keys "):
                    keys = [] if "none:" in after else after.split(": ", 1)[1].split()
                    break
            out.append((line, keys))
    return out


counted = [(int(line.split()[1]), len(line.split(": ", 1)[1].split())) for line in NAMED if line.startswith("keys ") and "none:" not in line]
check("named orders on the unit: each of the 21 lines of keys has as many as it says, 77 in all",
      len(counted) == 21 and all(a == b for a, b in counted) and sum(a for a, _ in counted) == 77, str(counted))

scale = {fnlink._eng(fnlink.seconds_per_div(i), "s"): i for i in range(fnlink.TIMEBASE_LAST + 1)}
moves = []
for line, keys in named_orders("timebase"):
    m = re.fullmatch(r"timebase     (\S+) per division, to be (\S+)", line)
    a, b = scale[m.group(1)], scale[m.group(2)]
    moves.append((m.group(1), m.group(2), keys == (["right"] * (a - b) if b < a else ["left"] * (b - a))))
check("... the time base: 2 ms to 50 us, to 20 ms and back to 2 ms, right for each index down and left for each up: 5, 8 and 3 keys",
      moves == [("2ms", "50us", True), ("50us", "20ms", True), ("20ms", "2ms", True)], str(moves))

ranges = {fnlink._eng(fnlink.volts_per_div(i), "V"): i for i in range(fnlink.VOLTS_LAST + 1)}
moves = []
for line, keys in named_orders("volts"):
    m = re.fullmatch(r"volts        CH([12]) (\S+) per division, to be (\S+)", line)
    a, b = ranges[m.group(2)], ranges[m.group(3)]
    steps = ["up"] * (b - a) if b > a else ["down"] * (a - b)
    moves.append((m.group(1), m.group(2), m.group(3), keys == (steps if m.group(1) == "1" else ["move"] + steps + ["move"])))
check("... the ranges: CH1 from 1 V to 100 mV, to 5 V and back, up for each index up and down for each down; CH2 to 500 mV and "
      "back, the same between two MOVEs; and after every order the arrows' byte is 0x00 again",
      moves == [("1", "1V", "100mV", True), ("1", "100mV", "5V", True), ("1", "5V", "1V", True), ("2", "1V", "500mV", True), ("2", "500mV", "1V", True)]
      and [line.split("(byte ")[1][:4] for line in NAMED if line.startswith("  arrows ")] == ["0x00"] * 8, str(moves))

moves = []
for line, keys in named_orders("duty"):
    m = re.fullmatch(r"duty         (\d+) %, to be (\d+) %", line)
    a, b = int(m.group(1)), int(m.group(2))
    tens = int((b - a) / 10)
    units = b - a - 10 * tens
    step = lambda n: ["up" if n > 0 else "down"] * abs(n)
    moves.append((a, b, keys == ["ok", "down", "ok"] + step(units) + ["left"] + step(tens) + ["ok", "menu"]))
shown = [(int(line.split("duty ")[1].split(" %")[0]), bytes.fromhex(line.split("raw ")[1])[8]) for line in NAMED if line.startswith("generator ")]
check("... the duty, from the list of waveforms: in with the blue key, down to its row and in, the units, left, the tens, out and "
      "MENU, 13 keys from 50 to 25 and 13 back; and stock's byte is the duty the tool says after each",
      moves == [(50, 25, True), (25, 50, True)] and len(shown) == 6 and all(a == b for a, b in shown)
      and [a for a, _ in shown[:2]] == [25, 50], "%s %s" % (moves, shown))

moves = []
for line, keys in named_orders("waveform"):
    m = re.fullmatch(r"waveform     (\d+) \(.*\), to be (\d+) \(.*\)", line)
    a, b = int(m.group(1)), int(m.group(2))
    moves.append((a, b, keys == (["down"] * (b - a) if b > a else ["up"] * (a - b))))
check("... the waveform, from the list: up to the sine and down to the square, a key each, three times; and asked for the one it "
      "was on, none", moves == [(1, 1, True), (1, 0, True), (0, 1, True), (1, 0, True)], str(moves))

moves = []
for line, keys in named_orders("function"):
    m = re.fullmatch(r"function     entry (\d) of the menu \(.*\), measuring (\d+) \(.*\), to be (\w+)", line)
    entry, measuring, name = int(m.group(1)), int(m.group(2)), m.group(3)
    to, wanted = fnlink.METER_NAMES[name]
    expected = []
    if entry != to:
        key, presses = fnlink.meter_route(entry, to)
        expected, measuring = [key] * presses, fnlink.METER_ENTRY_MEASURES[to][0]
    if measuring != wanted:
        expected.append("move")
    moves.append((entry, name, keys == expected if keys is not None else None))
check("... the function: right from Automatic to DC volts, MOVE to AC and back; with the leads in the air, to temperature, no "
      "key at all; with them joined, four lefts to temperature and four rights back, two rights to resistance, left and MOVE "
      "to the diode, left to DC volts: the way and the keys the tool's tables give",
      moves == [(0, "dcv", True), (1, "acv", True), (1, "dcv", True), (1, "temp", None), (1, "temp", True), (5, "dcv", True),
                (1, "ohm", True), (3, "diode", True), (2, "dcv", True)], str(moves))
ends = [line for line in NAMED if line in ("PARADO",) or line.endswith("-OK")]
check("... with the leads in the air the look in DC volts was made and the one in AC volts was not, and nothing was sent; the "
      "duty asked of a sine was refused with nothing sent; every other block ran to its end",
      ends == ["GEN-OK", "OSC-OK", "CH2-OK", "MUL-1-OK", "PARADO", "MUL-2-OK", "MUL-3-OK"]
      and sum("does not stay under 1 V" in line for line in NAMED) == 1 and sum("after 0 keys, `left` was not sent" in line for line in NAMED) == 1
      and sum(line.startswith("look         DC volts: under 1 V") for line in NAMED) == 3
      and sum(line.startswith("look         AC volts: under 1 V") for line in NAMED) == 2
      and sum(line.startswith("error: the duty is the square's and the sawtooth's") and line.endswith("Nothing was sent") for line in NAMED) == 1
      and "rc=2" in NAMED and not any(line.startswith("busy ") for line in NAMED), str(ends))

# ---- the oscilloscope's menu and the rest of its panels by hand on the unit, 2026-12-10: what the eight logs have,
# and every key of them a key the third list takes where it was pressed
MENU_KEYS = ROOT / "sessions" / "2026-12-10_menu_keys"
GUIDE_WORDS = {"MENU": "menu", "PRM": "prm", "CH2": "ch2", "abajo": "down", "arriba": "up", "derecha": "right", "azul": "ok"}


def keys_log(name: str) -> tuple:
    """A log of `keys --guide`: (how many keys its header says, [(the key's name, stock's four bytes ms[0xF68..0xF6B]
    when it was pressed, {(block, offset): (before, after)} of what changed until the next key)])."""
    said, ui, presses = None, None, []
    for line in (MENU_KEYS / (name + ".txt")).read_text().splitlines():
        if line.startswith("20001058"):
            ui = list(bytes.fromhex(line.split()[2])[8:12])
        m = re.match(r"\s+(\d+) keys, one every", line)
        if m:
            said = int(m.group(1))
        m = re.match(r"\s*[0-9.]+ s  (press|ui|scope\+?|cursors)\s+(.*)", line)
        if m is None:
            continue
        if m.group(1) == "press":
            presses.append((GUIDE_WORDS[m.group(2).strip()], tuple(ui), {}))
            continue
        for at, before, after in re.findall(r"\[(0x[0-9A-Fa-f]+|\d+)\] ([0-9a-f]{2})>([0-9a-f]{2})", m.group(2)):
            offset = int(at, 0)
            presses[-1][2].setdefault((m.group(1), offset), (int(before, 16), int(after, 16)))
            presses[-1][2][m.group(1), offset] = (presses[-1][2][m.group(1), offset][0], int(after, 16))
            if m.group(1) == "ui":
                ui[offset - 0xF68] = int(after, 16)
    return said, presses


MENU_LOGS = {name: keys_log(name) for name in ("menu_list", "display_mode", "cursors", "measurements_ch1", "measurements_ch2",
                                               "persistence", "mathematics", "ch2_rows")}
THIRD = fnlink.FEATURE2_PANELS | fnlink.FEATURE2_MENU
taken = [(name, key, at) for name, (_, presses) in MENU_LOGS.items() for key, at, _ in presses
         if key not in fnlink.key_names(at[0], THIRD, bytes(8) + bytes(at) + bytes(4))]
counts = {name: (said, len(presses)) for name, (said, presses) in MENU_LOGS.items()}
check("the menu by hand on the unit: the eight logs have the keys their headers say, 96 in all, and each is a key the third "
      "list takes in the mode, at the level, in the panel and on the row it was pressed",
      all(a == b for a, b in counts.values()) and sum(b for _, b in counts.values()) == 96 and not taken, "%s %s" % (counts, taken))
walk = [changed["ui", 0xF6A][1] if ("ui", 0xF6A) in changed else None for key, _, changed in MENU_LOGS["menu_list"][1] if key in ("down", "up")]
check("... the list: eight downs take the entry's byte through 01 02 03 04 05 16 27 and the eighth changes nothing; seven ups "
      "through 26 25 24 23 22 11 00; MENU puts the menu up, and closes it from the list",
      walk == [1, 2, 3, 4, 5, 0x16, 0x27, None, 0x26, 0x25, 0x24, 0x23, 0x22, 0x11, 0x00]
      and MENU_LOGS["menu_list"][1][0][2] == {("ui", 0xF68): (2, 9)} and MENU_LOGS["menu_list"][1][-1][2] == {("ui", 0xF68): (9, 2)},
      str(walk))


def blue(name: str, block: str, offset: int) -> list:
    """(the cursor's byte when the blue key was pressed, the byte before, after) for each blue key of a log that changed it."""
    return [(at[3],) + changed[block, offset] for key, at, changed in MENU_LOGS[name][1] if key == "ok" and (block, offset) in changed]


settings = {"display": blue("display_mode", "scope", 52), "cursors": blue("cursors", "cursors", 0x23A),
            "persistence": blue("persistence", "scope+", 60), "mathematics": blue("mathematics", "scope", 53),
            "probe": blue("ch2_rows", "scope", 7), "coupling": blue("ch2_rows", "scope", 1), "fft": blue("ch2_rows", "scope", 11)}
check("... the blue key inside the panels: the display's mode between 0 and 1 on either row; the cursors to 1 on row 0 and to 2 "
      "on row 1, and back to 0 from each; the persistence to the number of each of rows 1, 2 and 3 and back to 0; the "
      "mathematics to 1 on its place 1 and to 5 on its place 5, and back to 0; CH2's probe, coupling and FFT on its rows 1, 2 and 3",
      settings == {"display": [(0, 0, 1), (0, 1, 0), (1, 0, 1), (1, 1, 0)], "cursors": [(0, 0, 1), (0, 1, 0), (1, 0, 2), (1, 2, 0)],
                   "persistence": [(1, 0, 1), (1, 1, 0), (2, 0, 2), (2, 2, 0), (3, 0, 3), (3, 3, 0)],
                   "mathematics": [(1, 0, 1), (1, 1, 0), (5, 0, 5), (5, 5, 0)],
                   "probe": [(1, 0, 1), (1, 1, 0)], "coupling": [(2, 1, 0), (2, 0, 1)], "fft": [(3, 0, 1), (3, 1, 0)]}, str(settings))
cells = [(name, at[3] >> 4, at[3] & 0x0F, before ^ after) for name, offset in (("measurements_ch1", 76), ("measurements_ch2", 78))
         for key, at, changed in MENU_LOGS[name][1] if key == "ok" and at[1] == 2 for before, after in [changed["scope+", offset]]]
check("... the grid of the measurements: each blue key there changed one bit of the channel's byte, the number of the cell the "
      "cursor was on: cells 0, 4 and 5 of CH1 and cell 0 of CH2, twice each; and MENU closed it all from the grid, PRM having "
      "put the panel up",
      cells == [("measurements_ch1", c, 0, 1 << c) for c in (0, 0, 4, 4, 5, 5)] + [("measurements_ch2", 0, 1, 1)] * 2
      and all(MENU_LOGS[name][1][-1][0] == "menu" and MENU_LOGS[name][1][-1][2]["ui", 0xF68] == (9, 2)
              for name in ("measurements_ch1", "measurements_ch2")), str(cells))

# ---- the third list as orders on the unit, 2026-12-10: what the logs of the session have
ORDERS = ROOT / "sessions" / "2026-12-10_menu_orders"
ORDER_LOGS = {f.stem: f.read_text().splitlines() for f in sorted(ORDERS.glob("*.txt"))}
IN_TIME = ("menu", "grid", "refusals", "meter_prm", "after_restart", "grid_wait_1", "grid_wait_2", "meter_prm_wait", "grid_wait_3")


def orders_of(name: str) -> list:
    """(number, code, result) of every `order` line of a log that gives a number, with the `result` line after it."""
    out, lines = [], ORDER_LOGS[name]
    for n, line in enumerate(lines):
        m = re.match(r"order        number (\d+): .*\(code (\d+)\)", line)
        if m and n + 1 < len(lines) and lines[n + 1].startswith("result "):
            out.append((int(m.group(1)), int(m.group(2)), lines[n + 1][13:].split(":")[0]))
    return out


def reads_of(name: str, address: str) -> list:
    return [line.split("  ")[1].strip() for line in ORDER_LOGS[name] if line.startswith(address + "  ")]


numbers = [n for name in IN_TIME for n, _, _ in orders_of(name)]
sent = {name: [code for _, code, result in orders_of(name) if result == "sent by the instrument's key scan"] for name in IN_TIME}
check("the third list on the unit: the image read back is the one flashed, and INFO has the line of the third list after it and "
      "not before; the orders' numbers only go up through the nine logs, across both restarts, from 1 to 90",
      any(line.startswith("MATCH ") for line in ORDER_LOGS["verify"])
      and ORDER_LOGS["verify"][1].split()[1] == ORDER_LOGS["verify"][2].split()[1]
      and any("a third list:" in line for line in ORDER_LOGS["info_after"]) and not any("a third list:" in line for line in ORDER_LOGS["info_before"])
      and numbers == sorted(set(numbers)) and numbers[0] == 1 and numbers[-1] == 90, str(numbers))
check("... the menu: MENU, six downs, the blue key, down, the blue key twice, MENU twice, thirteen orders all sent; ms[0x3C] read "
      "1 after the first blue key on row 1 and 0 after the second; the last MENU left mode 2",
      sent["menu"] == [10] + [12] * 6 + [15, 12, 15, 15, 10, 10] and len(orders_of("menu")) == 13
      and reads_of("menu", "20000134") == ["01", "00"] and "mode         2 (oscilloscope), from 9" in ORDER_LOGS["menu"],
      str(sent["menu"]))
check("... the grid: PRM and the blue key three times, all sent; CH1's word read 35 0f on the grid, 34 0f after the blue key "
      "there and 35 0f after another; in each of three waits on the grid, 40 reads over 45 s or more, ms[0xF68..0xF6B] read "
      "09 02 02 00 every time, and CH1's word 35 0f in the 40 of the third",
      sent["grid"] == [7, 15, 15, 15] and reads_of("grid", "20000144") == ["35 0f", "34 0f", "35 0f"]
      and all(reads_of(name, "20001060") == ["09 02 02 00"] * 40 for name in ("grid_wait_1", "grid_wait_2", "grid_wait_3"))
      and reads_of("grid_wait_3", "20000144") == ["35 0f"] * 40
      and sent["grid_wait_1"] == [7, 15, 10] and sent["grid_wait_2"] == [7, 15, 10] and sent["grid_wait_3"] == [7, 15, 15, 15, 10],
      str(sent))
check("... refusals: the tool refused `up` with nothing sent, the image refused its code 11, and MENU then left mode 2",
      ORDER_LOGS["refusals"][0].startswith("error: up is not a key the list has for mode 9") and ORDER_LOGS["refusals"][1] == "rc=2"
      and orders_of("refusals") == [(18, 11, "refused"), (19, 10, "sent by the instrument's key scan")], str(orders_of("refusals")))
named = [line.split(": ")[1].split() for line in ORDER_LOGS["named_orders"] if line.startswith("keys ")]
wanted = [[ch] + ["down"] * fnlink.CHANNEL_ROWS[row][0] + ["ok", "menu"]
          for row, ch in (("probe", "ch1"), ("probe", "ch1"), ("coupling", "ch2"), ("coupling", "ch2"), ("fft", "ch1"), ("fft", "ch1"))]
said = [line.split()[1:] for line in ORDER_LOGS["named_orders"] if re.match(r"(probe|coupling|fft)\s+CH\d \S+$", line)]
check("... probe, coupling and fft: six orders with the keys the tool's table of rows gives, 30 in all, and after each the "
      "setting it was asked for: CH1's probe X10 and X1, CH2's coupling AC and DC, CH1's FFT on and off",
      named == wanted and sum(len(k) for k in named) == 30
      and said == [["CH1", "X10"], ["CH1", "X1"], ["CH2", "AC"], ["CH2", "DC"], ["CH1", "on"], ["CH1", "off"]], "%s %s" % (named, said))


def prm_orders(name: str) -> list:
    """For each PRM order of a log: (the screen's byte on the last meter line before it, REF on the meter line after it)."""
    out, screen, lines = [], None, ORDER_LOGS[name]
    for n, line in enumerate(lines):
        m = re.match(r"meter .*screen byte (\d+)", line)
        if m:
            screen = int(m.group(1))
        if re.match(r"order .*\(code 7\), in mode 1", line) and lines[n + 1].startswith("result       sent"):
            out.append((screen, "REF on" in lines[n + 3]))
    return out


check("... PRM in the multimeter's DC volts: ordered with the screen's byte last read at 1, the key was sent and no reference "
      "came on; ordered 3 s after the function was set, it came on, the right arrow was then refused because no look can be "
      "made with the reference on, and a second PRM took it off; in continuity and in AC volts the tool refused `prm` and "
      "the image its code",
      prm_orders("meter_prm") == [(1, False)] and prm_orders("meter_prm_wait") == [(1, True), (0, False)]
      and any("no look can be made (the reference of PRM is on" in line for line in ORDER_LOGS["meter_prm_wait"])
      and sum(line.startswith("error: prm is not a key the list has for mode 1") for line in ORDER_LOGS["meter_prm"]) == 2
      and (62, 7, "refused") in orders_of("meter_prm"), "%s %s" % (prm_orders("meter_prm"), prm_orders("meter_prm_wait")))
kept = [int(re.search(r"kept back (\d+), let through 0 so far; none waiting", line).group(1))
        for name in ("auto_count_1", "auto_count_2", "auto_count_3", "auto_count_4", "auto_count_5") for line in ORDER_LOGS[name] if "AUTO held" in line]
watch = "\n".join(ORDER_LOGS["watch_keys"])
up = [float(x) for x in re.findall(r"uptime\s+([0-9.]+) s", watch)]
check("... AUTO held: the five counts kept are 0, 1, 2, 2 and 3 kept back, none let through and none waiting; after the restart "
      "the three orders of the log were sent; and in the watch of the key scan's word, 296819 reads in 600 s, no change, "
      "with mode 2 and one run of the up time before and after",
      kept == [0, 1, 2, 2, 3] and sent["after_restart"] == [15, 15, 18]
      and "reads     296819 in 600.00 s" in watch and "changes   0" in watch and watch.count("system mode  2 (oscilloscope)") == 2
      and len(up) == 2 and 600 < up[1] - up[0] < 620, "%s %s" % (kept, up))
note = ORDER_LOGS["prm_note"]
rcs = [line for line in note if line.startswith("rc=")]
again = [(float(up), int(kept)) for name in ("restart_before", "restart_watch")
         for up, kept in re.findall(r"uptime\s+([0-9.]+) s\nAUTO held    kept back (\d+), let through 0 so far; none waiting", "\n".join(ORDER_LOGS[name]))]
check("... the tool's line for a PRM that stock did not take, on the unit: right after the function was set the order was sent, "
      "the line says the reference is still off and that the screen's byte read 1, and the tool returned 1; 3 s later the "
      "reference came on and a third PRM took it off, each returning 0. And a restart with the unit not touched: 3 kept "
      "back with the unit up 6157.6 s, 3 at 7.9 s and at 98.4 s of the new boot, and no change in the 44600 reads of the "
      "key scan's word between those two",
      prm_orders("prm_note") == [(1, False), (0, True), (0, False)] and rcs == ["rc=0", "rc=0", "rc=1", "rc=0", "rc=0"]
      and sum("reference    not changed, still off" in line and "its byte read 1 before the order" in line for line in note) == 1
      and "mode         2 (oscilloscope), from 1" in note
      and again == [(6157.6, 3), (7.9, 3), (98.4, 3)]
      and "reads     44600 in 90.00 s" in "\n".join(ORDER_LOGS["restart_watch"]) and "changes   0" in ORDER_LOGS["restart_watch"],
      "%s %s %s" % (prm_orders("prm_note"), rcs, again))

# ---- the bootloader's code and the flash behind the image, read on the unit, 2026-12-10
FLASH = {f.stem: f.read_text() for f in (ROOT / "sessions" / "2026-12-10_flash_map").glob("*.txt")}
APP, SECTOR, STOCK_LEN, IMAGE_LEN = 0x08007000, 2048, 751232, 759100
run = re.search(r"0x([0-9A-F]{8}) a 0x([0-9A-F]{8}): (\d+) paginas, (\d+) bytes", FLASH["behind_map"])
first, last = int(run.group(1), 16), int(run.group(2), 16)
pages = re.findall(r"pagina 0x([0-9A-F]{8}): empieza ((?:[0-9a-f]{2} ){11}[0-9a-f]{2})  ceros +(\d+)", FLASH["behind_kind"])
stock_sectors = -(-STOCK_LEN // SECTOR)
check("the flash behind the image: the bootloader's twelve pages of code equal the archived ones; one run of pages that are "
      "not empty, from the page with the image's end to 0x080C47FF, and none after it to the end of the flash; the eight "
      "pages after the image's hold 16162 bytes that are not FF, no word that is an address, 14864 zeros, and every page "
      "that is not all zeros starts with the entry `.` of a FAT directory",
      FLASH["iap_code"].split() == ["24576", "bytes", "CODIGO-IAP-IGUAL"]
      and FLASH["behind_map"].count(" paginas, ") == 1 and "en 9 paginas de 128" in FLASH["behind_map"]
      and first == (APP + IMAGE_LEN) // SECTOR * SECTOR == 0x080C0000 and last == 0x080C47FF
      and "260096 bytes, 16162 distintos de FF" in FLASH["behind_count"] and "ultimo byte con datos en 0x080C47FF" in FLASH["behind_words"]
      and "palabras 0x0800xxxx-0x080Cxxxx: 0; palabras 0x2000xxxx-0x2003xxxx: 0" in FLASH["behind_words"] and "tabla en" not in FLASH["behind_words"]
      and "ceros 14864 (90.7 %)" in FLASH["behind_kind"] and len(pages) == 8
      and all(start == "2e 20 20 20 20 20 20 20 20 20 20 10" or int(zeros) == SECTOR for _, start, zeros in pages)
      and sum(1 for _, _, zeros in pages if int(zeros) == SECTOR) == 3, "%s %s" % (run.groups(), pages))
check("... and the sizes: stock's 751232 bytes are 367 sectors of 2048, which end at 0x080BE800; from there to the last byte "
      "that is not FF there are twelve sectors, 379 from the application's start; the image the unit has ends in the "
      "fourth of the twelve, so eight are left as they were",
      stock_sectors == 367 and APP + stock_sectors * SECTOR == 0x080BE800 and (last + 1 - 0x080BE800) // SECTOR == 12
      and (last + 1 - APP) == 379 * SECTOR and (APP + IMAGE_LEN - 0x080BE800) // SECTOR == 3 and len(pages) == 8,
      "%d %x" % (stock_sectors, last))

# ---- the generator's output across a power-off, and the screen in X-Y, 2026-12-10
SAVE = {f.stem: f.read_text() for f in (ROOT / "sessions" / "2026-12-10_xy_and_save").glob("*.txt")}


def reads(name, address):
    """The bytes of each `read` of an address in a log, in order."""
    return [m.split() for m in re.findall(r"^%s  ((?:[0-9a-f]{2} )+)" % address, SAVE[name], re.M)]


check("the output across a power-off: turned off with the blue key held and nothing else, the next start has it on, in the "
      "multimeter at 5.4 s; with the waveform changed to the sine as well, the page, which had on and square, has off and sine "
      "after the next start, and so has the RAM, in the multimeter at 5.3 s",
      [r[:2] for r in reads("output_off_before", "20000F50")] == [["01", "01"], ["00", "01"]]
      and "system mode  1 (multimeter)\nuptime       5.4 s" in SAVE["output_off_after"]
      and reads("output_off_after", "20000F50")[0][:2] == ["01", "01"]
      and reads("sine_off_before", "20000F50")[-1][:2] == ["00", "00"] and reads("sine_off_before", "08006020")[0][4:6] == ["01", "01"]
      and "system mode  1 (multimeter)\nuptime       5.3 s" in SAVE["sine_off_after"]
      and reads("sine_off_after", "08006020")[0][4:6] == ["00", "00"] and reads("sine_off_after", "20000F50")[0][:2] == ["00", "00"]
      and reads("sine_off_after", "20000F50")[-1][:2] == ["01", "01"], str(reads("sine_off_after", "20000F50")))
xy_keys = [re.findall(r"^order        number \d+: (MENU|the blue key) \(code \d+\), in mode (\d)", SAVE[n], re.M) for n in ("xy_on", "xy_off")]
check("the screen in X-Y: MENU, the blue key twice and MENU twice, ordered one at a time; stock's byte ms[0x34] reads 1 after "
      "the second blue key the first time and 0 the second, and it is the fourth from the end of the scope's state bytes",
      all(keys[-5:] == [("MENU", "2"), ("the blue key", "9"), ("the blue key", "9"), ("MENU", "9"), ("MENU", "9")] for keys in xy_keys)
      and reads("xy_on", "2000012C") == [["01"]] and reads("xy_off", "2000012C") == [["00"]]
      and re.findall(r"state [0-9a-f]{104}(..)000000$", SAVE["xy_on"], re.M)[-3:] == ["01", "01", "01"]
      and re.findall(r"state [0-9a-f]{104}(..)000000$", SAVE["xy_off"], re.M)[-3:] == ["00", "00", "00"]
      and "mode         2 (oscilloscope), from 9" in SAVE["xy_on"] and "mode         2 (oscilloscope), from 9" in SAVE["xy_off"],
      "%s %s %s" % (xy_keys, reads("xy_on", "2000012C"), reads("xy_off", "2000012C")))

# ---- the keys counted, the lock and the generator off at power-on, on the unit, 2026-12-11
WATCH = {f.stem: f.read_text() for f in (ROOT / "sessions" / "2026-12-11_key_watch").glob("*.txt")}


def keyboard_log(name):
    """(found, {code: count}, dropped, whether a lock stands) of a log of `fnlink.py keyboard`."""
    text = WATCH[name]
    found = int(re.search(r"^keyboard +(\d+) keys found", text, re.M).group(1))
    seen = {int(code): int(n) for n, code in re.findall(r"^  .{13} +(\d+)   \(code (\d+)\)$", text, re.M)}
    lock = re.search(r"^lock +(none|a host's lock stands).*; (\d+) keys dropped under a lock so far$", text, re.M)
    return found, seen, int(lock.group(2)), lock.group(1) != "none"


def generator_log(name):
    """The output's byte in RAM and, if the log has the page's line, the one saved, with the bytes after each."""
    ram = re.search(r"^20000F50  ((?:[0-9a-f]{2} ){12})", WATCH[name], re.M).group(1).split()
    page = re.search(r"^08006020  ((?:[0-9a-f]{2} ){12})", WATCH[name], re.M)
    return ram[0], ram[1:10], page.group(1).split()[4] if page else None, page.group(1).split()[5:] if page else None


logs = [keyboard_log(n) for n in ("keyboard_1", "keyboard_2", "keyboard_3", "keyboard_4", "keyboard_5", "lapse_before", "lapse_after")]
check("the keys counted, on the unit: every log's counts add up to the keys it says were found, none says a lock stands, "
      "and no count ever goes down; the first three logs are equal (no key by hand between the first two, two keys ordered "
      "by USB between the second and the third); power is counted once across each of the two power-offs, and the counts "
      "go on across them; code 23 is found once, in the stretch where the output was turned on",
      all(found == sum(seen.values()) and not locked for found, seen, _, locked in logs)
      and all(b[1].get(code, 0) >= n for a, b in zip(logs, logs[1:]) for code, n in a[1].items())
      and all(b[2] >= a[2] for a, b in zip(logs, logs[1:]))
      and logs[0] == logs[1] == logs[2] == (3, {14: 1, 15: 1, 22: 1}, 0, False)
      and [seen.get(1, 0) for _, seen, _, _ in logs] == [0, 0, 0, 0, 1, 2, 2]
      and [found for found, _, _, _ in logs] == [3, 3, 3, 10, 17, 25, 27]
      and [seen.get(23, 0) for _, seen, _, _ in logs] == [0, 0, 0, 0, 0, 1, 1]
      and WATCH["generator_on"].startswith("20000F50  01 01 "), str(logs))
lock_1 = WATCH["lock_1"].splitlines()
check("the lock, on the unit: MOVE three times and the right arrow once under it are the four it says it dropped; the "
      "power key under it took the unit off the bus and one key more was dropped, not two; and with the tool killed "
      "under a lock, MOVE before and the left arrow six seconds after are both found and one of the two is dropped",
      lock_1[1:] == ["lock         taken off; 4 keys were dropped under it", "  MOVE            3   (code 4)",
                     "  right           1   (code 14)"]
      and "device offline" in WATCH["lock_power"] and "taken off" not in WATCH["lock_power"]
      and logs[4][2] - logs[3][2] == 1 and logs[4][1][4] - logs[3][1][4] == 1 and logs[4][1][1] == 1
      and {code: n - logs[5][1].get(code, 0) for code, n in logs[6][1].items() if n != logs[5][1].get(code, 0)} == {4: 1, 13: 1}
      and logs[6][2] - logs[5][2] == 1, "%s %s" % (lock_1, logs[3:]))
gens = {n: generator_log(n) for n in ("generator_before", "generator_after_flash", "generator_after_restart", "generator_on",
                                      "generator_off")}
check("the generator off at power-on, on the unit: before flashing the output is 1 in RAM and in the page; after each of "
      "the three starts with the image it is 0 in RAM, and 1 in the page the two times the page was read; turned on, it is "
      "1; and the waveform, the frequency, the duty and the amplitude are the saved ones in every read",
      [gens[n][0] for n in gens] == ["01", "00", "00", "01", "00"]
      and [gens[n][2] for n in gens] == ["01", "01", None, None, "01"]
      and all(g[1] == "01 00 00 88 13 00 00 32 1e".split() for g in gens.values())
      and all(g[3] == "01 32 1e 88 13 00 00".split() for g in gens.values() if g[3]), str(gens))
info_new = WATCH["info_after"].splitlines()
check("the image on the unit: verify reads its 759468 bytes back and they are the image's; info has the three lines that "
      "the image of the day before had not, and the flash size register reads 1024 KB, 1019904 bytes less 0x7000",
      "read     759468 bytes" in WATCH["verify"] and WATCH["verify"].rstrip().endswith("is exactly this image")
      and len(set(re.findall(r"^(?:image|flash)    ([0-9a-f]{64})$", WATCH["verify"], re.M))) == 1
      and [line for line in info_new if line not in WATCH["info_before"].splitlines() and not line.startswith(("uptime", "link count", "seen"))]
      == [line for line in info_new if line.startswith(("keys         the keyboard's keys are counted", "generator    its output starts off", "flash  "))]
      and "flash        1024 KB by the MCU's own register: an application of up to 1019904 bytes" in info_new
      and 1024 * 1024 - 0x7000 == 1019904 and IMAGE_LEN + 368 == 759468
      and (APP + 759468 - 1) // SECTOR == (APP + IMAGE_LEN - 1) // SECTOR == 0x080C0000 // SECTOR, WATCH["verify"])

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
