#!/usr/bin/env python3
"""Checks of `fnlink.py junction` and the figures of docs/junction.md against the logs and records of
sessions/2026-12-02_junctions/: no device is needed."""
import io
import math
import shutil
import statistics
import sys
import tempfile
from contextlib import redirect_stdout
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


def run(*args) -> tuple:
    out, err = io.StringIO(), io.StringIO()
    old, sys.stderr = sys.stderr, err
    try:
        with redirect_stdout(out):
            rc = fnlink.main([str(a) for a in args])
    finally:
        sys.stderr = old
    return rc, out.getvalue().splitlines(), err.getvalue()


# ---- the fit, on a junction that is known
N, SATURATION, OHMS = 1.9, 3e-9, 3.0
built = [(i, N * fnlink.JUNCTION_KT_Q * math.log(i / SATURATION) + OHMS * i, 0.0) for i in (2e-5 * 1.06 ** k for k in range(82))]
fit = fnlink.junction_fit(built, 20e-6, 1.0)
check("a junction of n = 1.9, 3 nA and 3 ohm in series comes back from 82 of its points as that, with nothing left",
      abs(fit["n"] - N) < 1e-6 and abs(fit["saturation"] / SATURATION - 1) < 1e-6 and abs(fit["ohms"] - OHMS) < 1e-6 and fit["left"] < 1e-9
      and fit["points"] == 82 and abs(fit["decade"] - N * fnlink.JUNCTION_KT_Q * math.log(10)) < 1e-9, str(fit))
check("its voltage at a current is read between the two points around it, and is nothing outside them",
      abs(fnlink.junction_voltage_at(built, 1e-3) - (N * fnlink.JUNCTION_KT_Q * math.log(1e-3 / SATURATION) + OHMS * 1e-3)) < 2e-5
      and fnlink.junction_voltage_at(built, 1e-5) is None and fnlink.junction_voltage_at(built, 1.0) is None)
try:
    fnlink.junction_fit(built[:4], 20e-6, 1.0)
    refused = ""
except fnlink.LinkError as e:
    refused = str(e)
check("four points are not fitted", "no junction to fit: 4 points" in refused, refused)

# ---- the five sweeps of 2026-12-02
SWEEPS = ROOT / "sessions" / "2026-12-02_junctions" / "sweep"
SCOPE = ROOT / "sessions" / "2026-12-02_junctions" / "scope"


def of(name: str) -> tuple:
    points, offset = fnlink.junction_points(fnlink.read_sweep_log(SWEEPS / name)[2], 995.9)
    return points, offset, fnlink.junction_fit(points, 20e-6, 1.0)


for name, decade, n, ohms, left, count, at in (
        ("bd139.txt", 59.4, 1.00, -0.2, 0.06, 82, (0.5563, 0.6156, 0.6332)),
        ("bc547b.txt", 61.7, 1.04, -0.1, 0.13, 81, (0.5822, 0.6440, 0.6623)),
        ("1n4148.txt", 108.4, 1.83, 3.1, 0.22, 85, (0.5006, 0.6122, 0.6478)),
        ("led.txt", 90.1, 1.52, 6.4, 0.43, 44, (1.7337, 1.8290, None))):
    points, offset, fit = of(name)
    got = tuple(fnlink.junction_voltage_at(points, a) for a in (1e-4, 1e-3, 2e-3))
    check("%s: %.1f mV for a tenfold of current, n = %.2f, %.1f ohm in series, %.2f mV rms left over %d points"
          % (name, decade, n, ohms, left, count),
          round(1000 * fit["decade"], 1) == decade and round(fit["n"], 2) == n and round(fit["ohms"], 1) == ohms
          and round(1000 * fit["left"], 2) == left and fit["points"] == count,
          "%.1f %.2f %.1f %.2f %d" % (1000 * fit["decade"], fit["n"], fit["ohms"], 1000 * fit["left"], fit["points"]))
    check("... and its voltage at 100 uA, 1 mA and 2 mA",
          all((g is None and w is None) or (g is not None and w is not None and round(g, 4) == w) for g, w in zip(got, at)), str(got))
check("the source's offset comes from each sweep's own first step: -0.22 mV for the first of the afternoon, -0.72 to -0.82 mV for the rest",
      [round(1000 * of(n)[1], 2) for n in ("1n4148.txt", "bc547b.txt", "bd139.txt", "led.txt")] == [-0.22, -0.72, -0.72, -0.82],
      str([round(1000 * of(n)[1], 2) for n in ("1n4148.txt", "bc547b.txt", "bd139.txt", "led.txt")]))
check("the points of 2026-12-01 by the Brymen on the resistor: the 1N4148 at 1.7746 mA is 0.6411 V here (0.6399 V then), the LED at 658.2 uA 1.8099 V (1.8097 V)",
      round(fnlink.junction_voltage_at(of("1n4148.txt")[0], 1.7746e-3), 4) == 0.6411
      and round(fnlink.junction_voltage_at(of("led.txt")[0], 658.2e-6), 4) == 1.8099)

points, offset, _ = of("1n4148.txt")
more, loses = [], []
for (amperes, volts, table), step in zip(points, fnlink.read_sweep_log(SWEEPS / "resistor.txt")[2]):
    across = statistics.mean(r["si"] for r in step["second"][-3:])
    through = -across / 995.9                               # the meter's red lead was on the part's end
    if 5e-6 < through < 3e-4:
        more.append(1e6 * (through - amperes))
    if through >= 3.4e-4:
        loses.append((table * fnlink.JUNCTION_COUNT_VOLTS + offset - (volts - across)) / through)
check("with the meter across the resistor instead: the generator loses 51.7 to 53.0 ohm of volts for each ampere from 0.34 mA up, median 52.4",
      len(loses) == 70 and round(min(loses), 1) == 51.7 and round(max(loses), 1) == 53.0 and round(statistics.median(loses), 1) == 52.4,
      "%d %.1f %.1f %.1f" % (len(loses), min(loses), max(loses), statistics.median(loses)))
check("... and below 0.3 mA that sweep has 0.7 to 3.8 uA more than the other's voltages allow",
      len(more) == 17 and round(min(more), 1) == 0.7 and round(max(more), 1) == 3.8, "%d %.2f %.2f" % (len(more), min(more), max(more)))

# ---- the command
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    rc, said, err = run("junction", SWEEPS / "bd139.txt", "--ohms", 995.9, "--csv", tmp / "bd139.csv")
    rows = (tmp / "bd139.csv").read_text().splitlines()
    check("the command says the same of the BD139, and writes its hundred points",
          rc == 0 and "junction     59.4 mV for each tenfold of current: n = 1.00 at 25 degC, 4.38e-14A of saturation current, -0.2 ohm in series" in said
          and "fit          82 points from 30uA to 2.25mA; 0.06 mV rms left, none over 0.20 mV" in said
          and "the source   0.8010 mV a count of the table and -0.72 mV at none" in said and "at 1mA       0.6156 V" in said
          and rows[0] == "table,volts,amperes,way" and len(rows) == 101 and rows[1].endswith(",up"), "\n".join(said))
    rc, said, err = run("junction", SWEEPS / "bc547b_up_and_back.txt", "--ohms", 995.9, "--csv", tmp / "back.csv")
    rows = (tmp / "back.csv").read_text().splitlines()
    check("the BC547B left alone for three minutes and swept up and back: 60.5 mV a tenfold going up, 60.7 coming down, and at the same table "
          "0.47 mV less coming down",
          rc == 0 and "junction     60.5 mV for each tenfold of current: n = 1.02 at 25 degC, 2.19e-14A of saturation current, -0.1 ohm in series" in said
          and "coming down  60.7 mV for each tenfold of current: n = 1.03, 0.2 ohm in series; 0.07 mV rms left" in said
          and "the two      at the same table the part has -0.47 mV coming down against going up (the middle one of 81; -0.97 to +0.10)" in said
          and len(rows) == 201 and rows[-1].endswith(",down") and rows[100].endswith(",up"), "\n".join(said))
    rc, said, err = run("junction", SWEEPS / "resistor.txt", "--ohms", 995.9)
    check("a sweep with the meter across the resistor is refused: it is not a junction", rc == 2 and "this is not a junction with a resistance in series" in err, err)
    rc, said, err = run("junction", ROOT / "sessions" / "2026-12-02_sweep" / "crest.txt", "--ohms", 995.9)
    check("a sweep of another kind is refused", rc == 2 and "is a crest sweep: a junction takes `sweep dc`" in err, err)
    rc, said, err = run("junction", ROOT / "sessions" / "2026-12-02_sweep" / "dc.txt", "--ohms", 995.9)
    check("a DC sweep with nothing but the meters on the generator is refused too", rc == 2 and ("no junction to fit" in err or "not a junction" in err
                                                                                           or "does not rise" in err), err)

    # ---- the oscilloscope's curves of the same afternoon
    def curve(name: str) -> dict:
        rc, said, err = run("curve", SCOPE / name, "--ohms", 995.9, "--base", SCOPE / "same_signal")
        return {l.split()[1]: float(l.split()[2]) for l in said if l.startswith("at ") and l.split()[1][0].isdigit()}

    got = {name: curve(name) for name in ("1n4148_first", "1n4148_last", "1n5408", "6a6", "bc547b", "bc517")}
    check("`curve` of the six captures: at 1 mA the 1N4148 0.623 and 0.627 V, the 1N5408 0.569 V, the 6A6 0.495 V, the BC547B 0.635 V, the BC517 1.130 V",
          [got[n]["1mA"] for n in ("1n4148_first", "1n4148_last", "1n5408", "6a6", "bc547b", "bc517")] == [0.623, 0.627, 0.569, 0.495, 0.635, 1.130], str(got))
    check("... and at 100 uA 0.469 and 0.462, 0.444, 0.400, 0.609 and 1.024 V",
          [got[n]["100uA"] for n in ("1n4148_first", "1n4148_last", "1n5408", "6a6", "bc547b", "bc517")] == [0.469, 0.462, 0.444, 0.400, 0.609, 1.024])
    points = of("1n4148.txt")[0]
    apart = [1000 * (got[n][label] - fnlink.junction_voltage_at(points, a)) for n in ("1n4148_first", "1n4148_last")
             for label, a in (("500uA", 5e-4), ("1mA", 1e-3), ("2mA", 2e-3))]
    low = [1000 * (got[n]["100uA"] - fnlink.junction_voltage_at(points, 1e-4)) for n in ("1n4148_first", "1n4148_last")]
    check("against the multimeter's curve of the same 1N4148, `curve` is within 15 mV from 500 uA up and 32 and 39 mV low at 100 uA",
          max(abs(x) for x in apart) < 15.0 and [round(x) for x in low] == [-32, -39], "%s %s" % ([round(x, 1) for x in apart], low))
    mixed = tmp / "mixed"
    mixed.mkdir()
    for folder in ("same_signal", "1n4148_first"):
        for f in (SCOPE / folder).iterdir():
            shutil.copy(f, mixed / f.name)
    rc, said, err = run("curve", SCOPE / "6a6", "--ohms", 995.9, "--base", mixed)
    check("a reference folder with a second capture in it, CH2 on the part, is refused and not taken for one signal on both channels",
          rc == 2 and "is not the same signal on both channels" in err and "Records of two captures in one folder?" in err, err)

# ---- the same transistor held between two fingers
held = [(r["seconds"], r["si"]) for r in fnlink.read_meter_log(ROOT / "sessions" / "2026-12-02_junctions" / "bc547b_held.txt")[0]
        if r["meter"] == "second" and r["si"] is not None]
began = held[0][0]


def during(first: float, last: float) -> list:
    return [v for t, v in held if first <= t - began < last]


check("held: 0.6648 to 0.6650 V in the first 10 s, 0.6614 to 0.6619 V from 20 to 30 s, over 2.5 V from 32 to 52 s, 0.6616 to 0.6621 V "
      "from 56 to 65 s, and 0.6632 to 0.6635 V by 95 to 105 s",
      (min(during(0, 10)), max(during(0, 10))) == (0.6648, 0.6650) and (min(during(20, 30)), max(during(20, 30))) == (0.6614, 0.6619)
      and min(during(32, 52)) > 2.5 and (min(during(56, 65)), max(during(56, 65))) == (0.6616, 0.6621)
      and (min(during(95, 105)), max(during(95, 105))) == (0.6632, 0.6635),
      "%s %s %s %s %s" % ((min(during(0, 10)), max(during(0, 10))), (min(during(20, 30)), max(during(20, 30))), min(during(32, 52)),
                         (min(during(56, 65)), max(during(56, 65))), (min(during(95, 105)), max(during(95, 105)))))

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
