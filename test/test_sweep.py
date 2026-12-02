#!/usr/bin/env python3
"""Checks of `fnlink.py sweep` and `sweep-read` against a stand-in for the instrument (test/meterbuild.py):
no device is needed."""
import argparse
import io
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
    check("dc and back on the bench: 121 tables written, a line before each, the head first, and the stream closed after",
          rc == 0 and bench.writes == 121 and len(marks) == 121 and fnlink.SWEEP_HEAD.match(log[0]) is not None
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
          rc == 0 and bench.writes == 10 and len(per) == 2 and all("0.8000 mV for a count of rms at step 10" in l for l in per)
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
          isinstance(rc, str) and "frames stopped" in rc and 0 < bench.writes < 61 and not bench.streaming, str(rc))
    rc, said, bench = run("dc", tmp / "alone.txt", second=False, points=5)
    check("without a second meter the steps have stock's readings alone and the output's line is by the 2C53T",
          rc == 0 and any("by the 2C53T, 0.79" in l for l in said) and not any(l.startswith("difference") for l in said)
          and all("none" in l for l in said if l[:6].strip().isdigit()), "\n".join(said))
    rc, said, bench = run("tones", tmp / "tones.txt")
    check("tones on the bench: eight steps, all against the first",
          rc == 0 and bench.writes == 8 and any(l.startswith("2C53T        0.8000 mV for a count of rms at step 1;") for l in said), "\n".join(said[-3:]))
    # ---- a lead that loses its contact for a moment
    rc, said, bench = run("dc", tmp / "lost.txt", bench=Bench(lost=range(138, 141)), points=9)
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

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
