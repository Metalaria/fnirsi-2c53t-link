#!/usr/bin/env python3
"""Checks of `fnlink.py shapes` and of the meters' readings of five waveforms, sessions/2026-12-01_rms."""
import io
import math
import re
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "second_meter"))
import bu86x  # noqa: E402
import fnlink  # noqa: E402

failures = checks = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures, checks
    checks += 1
    if not ok:
        failures += 1
        print("FAIL  %s%s" % (name, "  (" + detail + ")" if detail else ""))


# Shapes whose figures are known.
sine = [2047 + 2000 * math.sin(2 * math.pi * (k + 0.5) / 1000) for k in range(1000)]
square = [4047] * 500 + [47] * 500
triangle = [47 + 8 * k for k in range(500)] + [4047 - 8 * k for k in range(500)]
s, q, t = (fnlink.table_shape(x) for x in (sine, square, triangle))
check("a sine: RMS amplitude/sqrt 2 and rectified average 2 amplitude/pi, about the mean",
      abs(s["rms"] - 2000 / math.sqrt(2)) < 0.01 and abs(s["average"] - 4000 / math.pi) < 0.01 and abs(s["mean"] - 2047) < 1e-6)
check("a square: both equal half its swing, so a meter that averages shows pi / (2 sqrt 2) = 1.1107 of it",
      q["rms"] == q["average"] == 2000 and abs((q["average"] / s["average"]) / (q["rms"] / s["rms"]) - math.pi / (2 * math.sqrt(2))) < 1e-4)
check("a triangle: RMS swing / (2 sqrt 3), rectified average a quarter of the swing",
      abs(t["rms"] / 4000 - 1 / (2 * math.sqrt(3))) < 0.001 and abs(t["average"] / 4000 - 0.25) < 0.001)

SESSION = ROOT / "sessions" / "2026-12-01_rms"
WAVES = ("sine", "square", "sawtooth", "half_wave", "full_wave")
shape = {w: fnlink.table_shape(fnlink.read_table(SESSION / ("table_%s.txt" % w))) for w in WAVES}
check("session: the five tables have 100 samples; the sine, the square and the triangle go from 20 to 3741 or 3742, the rectified ones from 1880",
      all(len(fnlink.read_table(SESSION / ("table_%s.txt" % w))) == 100 for w in WAVES)
      and [(shape[w]["low"], shape[w]["high"]) for w in WAVES] == [(20, 3741), (20, 3742), (20, 3742), (1880, 3741), (1880, 3742)])
check("session: RMS over the sine's 1.4143, 0.8169, 0.5452, 0.4354; rectified average over the sine's 1.5713, 0.7857, 0.5511, 0.4211",
      [round(shape[w]["rms"] / shape["sine"]["rms"], 4) for w in WAVES[1:]] == [1.4143, 0.8169, 0.5452, 0.4354]
      and [round(shape[w]["average"] / shape["sine"]["average"], 4) for w in WAVES[1:]] == [1.5713, 0.7857, 0.5511, 0.4211])
shown = io.StringIO()
with redirect_stdout(shown):
    rc = fnlink.main(["shapes"] + [str(SESSION / ("table_%s.txt" % w)) for w in WAVES])
text = shown.getvalue().splitlines()
check("the command: a line per table, and what a meter that averages would show over one that measures the RMS: +11.1, -3.8, +1.1, -3.3 %",
      rc == 0 and len(text) == 7 and text[1].endswith("+0.0 %")
      and [l.split()[-2] for l in text[2:6]] == ["+11.1", "-3.8", "+1.1", "-3.3"], "\n".join(text))
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "flat.txt").write_text("7\n7\n7\n")
    (Path(tmp) / "words.txt").write_text("not numbers\n")
    errors = io.StringIO()
    old, sys.stderr = sys.stderr, errors
    try:
        codes = [fnlink.main(["shapes", str(Path(tmp) / n)]) for n in ("flat.txt", "words.txt")]
    finally:
        sys.stderr = old
    check("refused: a first table that does not move, and a file that is not numbers",
          codes == [2, 2] and "does not move" in errors.getvalue() and "is not a table of numbers" in errors.getvalue())

PACKET = re.compile(r"\s*([\d.]+) s  ((?:[0-9a-f]{2} ){23}[0-9a-f]{2})  (.*)")


def brymen(folder: str, wave: str) -> list:
    """[(volts, the other display's text)] of a file of `bu86x.py read`, each line checked against its bytes."""
    out = []
    for line in (SESSION / folder / ("brymen_%s.txt" % wave)).read_text().splitlines():
        m = PACKET.match(line)
        packet = bytes.fromhex(m.group(2))
        assert bu86x.reading_text(packet) == m.group(3), line
        out.append((bu86x.decode_packet(packet)["main"]["value"], m.group(3).split(" | ")[1]))
    return out


def mean(values) -> float:
    return sum(values) / len(values)


clips = {w: brymen("on_the_clips", w) for w in WAVES}
board = {w: brymen("on_the_board", w) for w in WAVES}
check("the Brymen on the clips: six packets a waveform, 1.0527, 1.4893-1.4894, 0.8598, 0.5735 and 0.4573 V, with 50.00 or 49.99 Hz",
      all(len(v) == 6 for v in clips.values())
      and [(min(x for x, _ in clips[w]), max(x for x, _ in clips[w])) for w in WAVES]
      == [(1.0527, 1.0527), (1.4893, 1.4894), (0.8598, 0.8598), (0.5735, 0.5735), (0.4573, 0.4573)]
      and {h for v in clips.values() for _, h in v} == {"50.00 Hz", "49.99 Hz"})
ratio = {w: mean([x for x, _ in clips[w]]) / mean([x for x, _ in clips["sine"]]) for w in WAVES}
against_rms = [round(100 * (ratio[w] / (shape[w]["rms"] / shape["sine"]["rms"]) - 1), 2) for w in WAVES[1:]]
against_average = [round(100 * (ratio[w] / (shape[w]["average"] / shape["sine"]["average"]) - 1), 2) for w in WAVES[1:]]
check("the Brymen follows the tables' RMS within 0.22 %, and is 10 % under and 4 % over what an averaging meter would show of the square and the triangle",
      against_rms == [0.04, -0.01, -0.08, -0.22] and against_average == [-9.96, 3.96, -1.14, 3.15], str((against_rms, against_average)))
check("a count of the table is 0.8000 mV at the output, by the Brymen's sine",
      round(1e3 * mean([x for x, _ in clips["sine"]]) / shape["sine"]["rms"], 4) == 0.8000)
stock = {}
for w in WAVES:
    readings, frames, packets, _ = fnlink.read_meter_log(SESSION / "on_the_board" / ("2c53t_%s.txt" % w))
    stock[w] = (readings, frames)
check("stock's meter on the board: 19 frames a waveform, all AC voltage, 1.0085, 1.4259, 0.8221, 0.5458 and 0.4357 V",
      all(frames == 19 and {r["kind"] for r in readings} == {"AC Voltage"} for readings, frames in stock.values())
      and [sorted({r["si"] for r in stock[w][0]}) for w in WAVES] == [[1.0085], [1.4259], [0.8221], [0.5458], [0.4357]])
between = [round(100 * (stock[w][0][0]["si"] / mean([x for x, _ in board[w]]) - 1), 2) for w in WAVES]
check("stock against the Brymen on the same loaded signal: -0.05, -0.37, -0.04, +0.03 and +0.14 %",
      between == [-0.05, -0.37, -0.04, 0.03, 0.14], str(between))
check("stock shows 50 Hz with the sine and the square and no frequency with the triangle, the half-wave and the full wave",
      [sorted({r["extra"] for r in stock[w][0]}) for w in WAVES] == [["50 Hz"], ["50 Hz"], ["0 Hz"], ["0 Hz"], ["0 Hz"]]
      and all(fnlink.METER_LOG_FRAME.match(l).group(3).endswith("00 00")
              for w in WAVES[2:] for l in (SESSION / "on_the_board" / ("2c53t_%s.txt" % w)).read_text().splitlines()))
check("the board loaded the generator: the Brymen's sine is 1.0090 to 1.0091 V there, 0.9585 of what it is on the clips",
      {x for x, _ in board["sine"]} == {1.009, 1.0091} and round(mean([x for x, _ in board["sine"]]) / 1.0527, 4) == 0.9585)

# What was on the board was not noted. A 1 kOhm resistor and the 1N4148 of that afternoon's curve across an
# output of 52 ohm would give these readings:
CURVE = ROOT / "sessions" / "2026-12-01_curve"
points, _, _ = fnlink.curve_points(CURVE / "1n4148", 995.9, fnlink.channel_match(CURVE / "diodes_same_signal"))
diode = sorted((i, v) for v, i, _ in fnlink.curve_smooth(points) if i > 20e-6)


def diode_volts(amperes: float) -> float:
    if amperes <= diode[0][0]:
        return max(0.0, diode[0][1] + 0.055 * math.log(max(amperes, 1e-12) / diode[0][0]))
    for (i0, v0), (i1, v1) in zip(diode, diode[1:]):
        if i0 <= amperes <= i1:
            return v0 + (v1 - v0) * (amperes - i0) / (i1 - i0)
    return diode[-1][1] + 0.055 * math.log(amperes / diode[-1][0])


def loaded(open_volts: float) -> float:
    lo, hi = 0.0, 5e-3
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if (52.0 + 995.9) * mid + diode_volts(mid) > open_volts else (mid, hi)
    return open_volts - 52.0 * lo


count = mean([x for x, _ in clips["sine"]]) / shape["sine"]["rms"]
model = []
for w in WAVES:
    volts = [loaded((x - 20) * count) for x in fnlink.read_table(SESSION / ("table_%s.txt" % w))]
    model.append(round(100 * (fnlink.table_shape(volts)["rms"] / mean([x for x, _ in board[w]]) - 1), 2))
check("a 1 kOhm resistor and the 1N4148 across a 52 ohm output give the Brymen's five readings on the board within 0.18 %",
      model == [0.03, -0.02, 0.11, 0.04, 0.18], str(model))

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
