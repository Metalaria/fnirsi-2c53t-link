#!/usr/bin/env python3
"""Checks of `fnlink.py curve` on built records: a part of known curve behind a resistor, with the two
channels made to differ as the instrument's do."""
import io
import math
import random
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


# The state bytes of a real record at 2 ms and 1 V per division, both channels on.
FIRST = sorted((ROOT / "sessions" / "2026-12-01_response" / "same_signal").glob("*_ch1_*.hex"))[0]
STATE = bytes.fromhex("".join(l for l in FIRST.read_text().splitlines() if not l.startswith("#")))[:56]
OHMS, IS, NVT = 995.9, 1e-18, 0.045                         # the part: I = IS (exp(V / NVT) - 1)
GAIN, OFFSET = 0.9928, -0.0171                              # CH2 against CH1, as a capture of 2026-12-01 had them


def through(volts: float) -> float:
    return IS * (math.exp(volts / NVT) - 1)


def solve(f, target: float, hi: float) -> float:
    lo = 0.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if f(mid) > target else (mid, hi)
    return lo


def across(v1: float) -> float:
    """The voltage across the part with v1 before the resistor."""
    return solve(lambda v: v + OHMS * through(v), v1, max(v1, 0.0))


def write(folder: Path, part, pairs: int = 6, swing: float = 1.48, lift: int = 0) -> None:
    folder.mkdir()
    rng = random.Random(2)
    for n in range(pairs):
        phase = rng.random() * 2 * math.pi
        v1 = [1.5 + swing * math.sin(2 * math.pi * 100 * 80e-6 * i + phase) for i in range(1023)]
        d1 = bytes([0] + [min(255, max(0, round(137 + v * 25 + rng.gauss(0, 0.4)) + lift)) for v in v1])
        d2 = bytes([0] + [min(255, max(0, round(82 + (GAIN * part(v) + OFFSET) * 25 + rng.gauss(0, 0.4)))) for v in v1])
        (folder / ("scope_%06d_ch1_t%d.bin" % (2 * n, 1000 + 100 * n))).write_bytes(STATE + d1)
        (folder / ("scope_%06d_ch2_t%d.bin" % (2 * n + 1, 1001 + 100 * n))).write_bytes(STATE + d2)


def refused(call) -> str:
    try:
        call()
    except fnlink.LinkError as e:
        return str(e)
    return ""


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    write(tmp / "same", lambda v: v)
    write(tmp / "part", across)
    write(tmp / "resistor", lambda v: v * 2200.0 / (2200.0 + OHMS))
    write(tmp / "still", across, swing=0.0)
    write(tmp / "clipped", across, lift=60)
    match = fnlink.channel_match(tmp / "same")
    check("the same signal on both channels gives back the line they were built with, and a mean of CH2 for each level of CH1",
          abs(match["gain"] - GAIN) < 0.002 and match["left"] < 0.03 and len(match["levels"]) >= 70
          and all(abs(mean - (match["gain"] * x + match["offset"])) < 0.03 for x, (mean, n) in match["levels"].items() if n >= 8))
    points, pairs, period = fnlink.curve_points(tmp / "part", OHMS, match)
    check("a point per level of CH1, in order, each from eight samples or more",
          pairs == 6 and period == 80e-6 and 70 <= len(points) <= 76 and all(n >= 8 for _, _, n in points)
          and len({round(v + OHMS * i, 2) for v, i, _ in points}) >= 60)
    want = {a: solve(through, a, 3.0) for a in (100e-6, 500e-6, 1e-3)}
    got = {a: fnlink.curve_voltage_at(points, a) for a in want}
    check("the voltage at 100 uA, 500 uA and 1 mA within 5 mV of the part's own, with a count of 40 mV on each channel",
          all(abs(got[a] - want[a]) < 0.005 for a in want), str([(round(got[a], 4), round(want[a], 4)) for a in want]))
    check("a current the sweep does not reach has no voltage", fnlink.curve_voltage_at(points, 5e-3) is None)
    idle = [i for v, i, _ in points if v < 0.4]
    check("below conduction the current is within 5 uA of zero on average", abs(sum(idle) / len(idle)) < 5e-6)
    bare, _, _ = fnlink.curve_points(tmp / "part", OHMS)
    idle = [i for v, i, _ in bare if v < 0.4]
    check("without the reference capture the channels' difference shows as a current that is not there",
          abs(sum(idle) / len(idle)) > 10e-6)
    line, _, _ = fnlink.curve_points(tmp / "resistor", OHMS, match)
    ratios = [v / i for v, i, _ in line if i > 200e-6]
    check("a resistor in the part's place: a straight line of its own value within 4 %",
          all(abs(r / 2200.0 - 1) < 0.04 for r in ratios), "%.0f to %.0f" % (min(ratios), max(ratios)))
    shown = io.StringIO()
    with redirect_stdout(shown):
        rc = fnlink.main(["curve", str(tmp / "part"), "--ohms", str(OHMS), "--base", str(tmp / "same"), "--csv", str(tmp / "out.csv")])
    text = shown.getvalue()
    rows = (tmp / "out.csv").read_text().splitlines()
    slope = float(text.split("slope        ")[1].split(" mV")[0])
    check("the command: the reference line, the voltages at the round currents, the slope and the drawing",
          rc == 0 and "reference    CH2 = 0.99" in text
          and abs(float(text.split("at 1mA ")[1].split(" V")[0]) - want[1e-3]) < 0.005
          and abs(float(text.split("at 100uA ")[1].split(" V")[0]) - want[100e-6]) < 0.005
          and "from 100uA to 1mA" in text and abs(slope - 1e3 * NVT * math.log(10)) < 6 and text.count("#") >= 30, text)
    check("--csv: a header and a row for each point", rows[0] == "volts,amperes,samples" and len(rows) == len(points) + 1)
    check("refused: no sweep, a clipped record, a resistor of zero, a folder without pairs",
          "CH1 does not sweep in any of the 6 pairs" in refused(lambda: fnlink.curve_points(tmp / "still", OHMS))
          and "clipped" in refused(lambda: fnlink.curve_points(tmp / "clipped", OHMS))
          and "--ohms" in refused(lambda: fnlink.curve_points(tmp / "part", 0.0))
          and "both channels must be on" in refused(lambda: fnlink.curve_points(tmp, OHMS))
          and "both channels must be on" in refused(lambda: fnlink.channel_match(tmp)))

# ---------------------------------------------------------------- the LED of sessions/2026-12-01_curve
LED = ROOT / "sessions" / "2026-12-01_curve"
match = fnlink.channel_match(LED / "same_signal")
counts = sorted(n for _, n in match["levels"].values())
away = [abs(mean - (match["gain"] * x + match["offset"])) for x, (mean, n) in match["levels"].items() if n >= 8]
check("session, same signal: 6138 samples on 75 levels, eleven of them with fewer than 20, the median with 74, the ends with 466 and 335",
      sum(counts) == 6138 and len(counts) == 75 and sum(1 for c in counts if c < 20) == 11 and counts[1:5] == [4, 5, 6, 11]
      and counts[len(counts) // 2] == 74 and counts[-2:] == [335, 466], str(counts))
check("session, same signal: CH2 = 0.9923 CH1 - 0.0277 V with 33 mV left; a level's mean up to 54 mV from that line, over 20 mV at 30 of 71",
      round(match["gain"], 4) == 0.9923 and round(match["offset"], 4) == -0.0277 and round(match["left"] * 1e3) == 33
      and round(max(away) * 1e3) == 54 and len(away) == 71 and sum(1 for d in away if d > 0.02) == 30)


def at_rest(reference) -> tuple:
    pts, _, _ = fnlink.curve_points(LED / "led", 995.9, reference)
    top = max(pts, key=lambda q: q[1])
    idle = [i for v, i, _ in pts if v < 0.25 * top[0]]
    return round(sum(idle) / len(idle) * 1e6, 1), round(max(abs(i) for i in idle) * 1e6, 1)


line_only = dict(match, levels={x: (match["gain"] * x + match["offset"], 99) for x in match["levels"]})
check("session, the LED not conducting: 43.8 uA found with no reference, 13.9 with the line alone, 1.0 level by level",
      [at_rest(None), at_rest(line_only), at_rest(match)] == [(43.8, 68.6), (13.9, 37.7), (1.0, 5.2)],
      str([at_rest(None), at_rest(line_only), at_rest(match)]))
points, pairs, period = fnlink.curve_points(LED / "led", 995.9, match)
top = max(points, key=lambda q: q[1])
volts = [round(fnlink.curve_voltage_at(points, a), 3) for a in (50e-6, 100e-6, 200e-6, 500e-6, 1e-3)]
check("session, the LED: 1.696, 1.716, 1.742, 1.789 and 1.821 V at 50, 100, 200 and 500 uA and 1 mA; the sweep ends at 1.826 V and 1.07 mA",
      volts == [1.696, 1.716, 1.742, 1.789, 1.821] and pairs == 6 and len(points) == 69
      and round(top[0], 3) == 1.826 and round(top[1] * 1e3, 2) == 1.07 and fnlink.curve_voltage_at(points, 2e-3) is None, str(volts))
with tempfile.TemporaryDirectory() as tmp:
    names = sorted((LED / "led").glob("*.hex"), key=lambda n: int(n.stem.rsplit("_t", 1)[1]))
    halves = []
    for k, part in enumerate((names[:6], names[6:])):
        folder = Path(tmp) / str(k)
        folder.mkdir()
        for n in part:
            (folder / n.name).write_text(n.read_text())
        pts, _, _ = fnlink.curve_points(folder, 995.9, match)
        halves.append([fnlink.curve_voltage_at(pts, a) for a in (50e-6, 100e-6, 200e-6, 500e-6, 1e-3)])
    apart = [round(abs(a - b) * 1e3) for a, b in zip(*halves)]
    check("session, the LED: the first three pairs and the last three agree within 2 mV, and 5 mV at 200 uA", apart == [0, 0, 5, 2, 1], str(apart))
shown = io.StringIO()
with redirect_stdout(shown):
    fnlink.main(["curve", str(LED / "led"), "--ohms", "995.9", "--base", str(LED / "same_signal")])
check("session, the LED: the command says 105 mV for each tenfold of current from 100 uA to 1 mA, and that the reference is level by level",
      "slope        105 mV for each tenfold of current, from 100uA to 1mA" in shown.getvalue() and "taken level by level" in shown.getvalue())
status = (LED / "status.txt").read_text()
check("session: status says the generator's own sine at 100 Hz and 3.0 V, and 2 ms and 1 V per division on both channels",
      "Sine Wave (index 0), 100Hz, duty 50 %, 3.0 V" in status and "RUN, 2ms/div, CH1 1V/div X1 DC, CH2 1V/div X1 DC, channels CH1+CH2" in status)

# ---------------------------------------------------------------- the two diodes, and the Brymen's points
sys.path.insert(0, str(ROOT / "second_meter"))
import bu86x  # noqa: E402
import re  # noqa: E402

diodes = fnlink.channel_match(LED / "diodes_same_signal")
CURRENTS = (50e-6, 100e-6, 200e-6, 500e-6, 1e-3, 2e-3)


def traced(name: str, reference) -> tuple:
    pts, used, _ = fnlink.curve_points(LED / name, 995.9, reference)
    best = max(pts, key=lambda q: q[1])
    return pts, used, [round(fnlink.curve_voltage_at(pts, a), 3) for a in CURRENTS], (round(best[0], 3), round(best[1] * 1e3, 2))


p48, used48, v48, top48 = traced("1n4148", diodes)
p07, used07, v07, top07 = traced("1n4007", diodes)
check("session, the 1N4148: 0.429 to 0.637 V from 50 uA to 2 mA, the sweep ending at 0.643 V and 2.22 mA",
      v48 == [0.429, 0.461, 0.498, 0.578, 0.622, 0.637] and top48 == (0.643, 2.22) and used48 == 6 and len(p48) == 72, str((v48, top48)))
check("session, the 1N4007: 0.447 to 0.630 V from 50 uA to 2 mA, the sweep ending at 0.633 V and 2.23 mA",
      v07 == [0.447, 0.466, 0.492, 0.562, 0.616, 0.630] and top07 == (0.633, 2.23) and used07 == 6 and len(p07) == 72, str((v07, top07)))
readings = {}
label = None
for line in (LED / "brymen_dc.txt").read_text().splitlines():
    if line.startswith("#"):
        if "as the part" in line:
            label = (line.split()[2] if "LED" not in line else "LED", "before")
        elif "on the part" in line:
            label = (label[0], "across")
        continue
    m = re.match(r"\s*([\d.]+) s  ((?:[0-9a-f]{2} ){23}[0-9a-f]{2})  (.*)", line)
    packet = bytes.fromhex(m.group(2))
    assert bu86x.reading_text(packet) == m.group(3), line
    readings.setdefault(label, []).append(bu86x.decode_packet(packet)["main"]["value"])
check("the Brymen's DC readings: six packets at each of the six places, each line what its bytes say, 35 of 36 the same as their fellows",
      sorted(readings) == sorted((p, w) for p in ("1N4007", "1N4148", "LED") for w in ("before", "across"))
      and all(len(v) == 6 for v in readings.values()) and sum(len(set(v)) for v in readings.values()) == 7)
point = {}
for part, name, reference in (("LED", "led", match), ("1N4148", "1n4148", diodes), ("1N4007", "1n4007", diodes)):
    before, across_part = min(readings[(part, "before")]), readings[(part, "across")][0]
    amperes = (before - across_part) / 995.9
    pts, _, _ = fnlink.curve_points(LED / name, 995.9, reference)
    point[part] = (round(before, 4), round(across_part, 4), round(amperes * 1e6, 1), round((fnlink.curve_voltage_at(pts, amperes) - across_part) * 1e3, 1))
check("the curve against the Brymen at the Brymen's current: 7.7 mV under for the LED, 5.1 mV under for the 1N4148, the same for the 1N4007",
      point == {"LED": (2.4652, 1.8097, 658.2, -7.7), "1N4148": (2.4072, 0.6399, 1774.6, -5.1), "1N4007": (2.4072, 0.6324, 1782.1, -0.0)}, str(point))
drop = point["LED"][0] - point["1N4148"][0]
check("the generator's Direct current entry at 2.5 V: 58.0 mV less with the diodes' current than with the LED's, 52 ohm, 2.499 V with nothing drawn",
      round(drop * 1e3, 1) == 58.0
      and [round(drop / ((point[p][2] - point["LED"][2]) * 1e-6), 1) for p in ("1N4148", "1N4007")] == [52.0, 51.6]
      and round(point["LED"][0] + point["LED"][2] * 1e-6 * 52.0, 3) == 2.499
      and "Direct current (index 9), 100Hz, duty 50 %, 2.5 V" in (LED / "brymen_dc.txt").read_text())
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    for n in sorted((LED / "1n4007").glob("*.hex")):
        (tmp / n.name).write_text(n.read_text())
        raw = bytes.fromhex("".join(l for l in n.read_text().splitlines() if not l.startswith("#")))
        tick = int(n.stem.rsplit("_t", 1)[1])
        flat = raw[:56] + bytes([0] + [137 if "_ch1_" in n.name else 82] * 1023)        # an earlier run with nothing on the probes
        (tmp / n.name.replace("_t%d" % tick, "_t%d" % (tick - 52940)).replace(".hex", ".bin")).write_bytes(flat)
    sweeping, still = fnlink.curve_pairs(tmp)
    again, _, _ = fnlink.curve_points(tmp, 995.9, diodes)
    shown = io.StringIO()
    with redirect_stdout(shown):
        fnlink.main(["curve", str(tmp), "--ohms", "995.9", "--base", str(LED / "diodes_same_signal")])
    check("a folder written to twice: the six pairs in which CH1 does not sweep are left out and counted, and the curve is the same",
          len(sweeping) == 6 and still == 6 and again == p07 and "left out     6 more pairs in which CH1 does not sweep" in shown.getvalue())

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
