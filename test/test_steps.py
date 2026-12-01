#!/usr/bin/env python3
"""Checks of `fnlink.py steps`: a log built as bench/staircase would give it, frames and packets made from
real ones of the logs of 2026-11-30 with their digits changed."""
import io
import math
import struct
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


TWO = ROOT / "sessions" / "2026-11-30_two_meters"
REAL = next(l for l in (TWO / "pair_dcv_5v.txt").read_text().splitlines() if fnlink.METER_LOG_FRAME.match(l))
M = fnlink.METER_LOG_FRAME.match(REAL)
FRAME, STATE = bytes.fromhex(M.group(3)), bytes.fromhex(M.group(4))
GLYPH = {ch: mask for mask, ch in fnlink.SEGMENT_FONT.items()}


def frame(volts: float) -> tuple:
    """(frame, state) of a DC voltage as stock displays it: x.xxxx below 2 V, x.xxx above."""
    f, st = bytearray(FRAME), bytearray(STATE)
    f[2] &= 0x07                                            # the digits' nibbles and the leading 1 out,
    f[3] = f[4] = f[5] = 0                                  # the annunciators kept
    f[6] &= 0xF0
    low = abs(volts) < 1.99995
    text = "%.4f" % volts if low else "%.3f" % volts
    digits = text.replace(".", "")[1:] if low else text.replace(".", "")
    masks = [GLYPH[d] for d in digits]
    if low:
        f[8] |= 0x80
        if text[0] == "1":
            f[2] |= 0x08
    else:
        f[8] &= 0x7F
        masks[1] |= fnlink.SEG_EXTRA                        # the point before the second digit
    for k, mask in enumerate(masks):
        f[2 + k] |= mask & 0xF0
        f[3 + k] |= mask & 0x0F
    st[8:12] = struct.pack("<f", float(text))
    st[12] = 4 if low else 3
    return bytes(f), bytes(st)


CELL = {ch: sum(0x80 >> bu86x.SEGMENT_ORDER.index(seg) for seg in lit) for lit, ch in bu86x.CHARACTERS.items()}
BRYMEN = bytes.fromhex("00 11 10 7c bf 7e a8 f8 01 00 00 00 00 00 00 00 86 86 86 86 00 00 00 00")      # 5.0673 V DC, alone


def packet(volts: float) -> bytes:
    p = bytearray(BRYMEN)
    for k, ch in enumerate(("%.4f" % volts).replace(".", "")):
        p[3 + k] = CELL[ch] | (1 if k == 1 else 0)
    return bytes(p)


f, st = frame(5.054)
check("the frame builder gives back the real frame it starts from, and the packet builder a Brymen reading",
      f == FRAME and fnlink.decode_meter_event(f, st, 0x0C)["text"].strip() == "5.054"
      and fnlink.meter_text(fnlink.decode_meter_event(*frame(1.2549), 0x0C)) == "1.2549 V"
      and fnlink.meter_text(fnlink.decode_meter_event(*frame(0.3137), 0x0C)) == "0.3137 V"
      and bu86x.reading_text(packet(3.1373)) == "3.1373 V DC",
      "%s %s %s" % (f.hex(), FRAME.hex(), fnlink.meter_text(fnlink.decode_meter_event(*frame(1.2549), 0x0C))))

SUPPLY = 5.02
LEVELS = [SUPPLY * (255 if k == 16 else 16 * k) / 255 for k in list(range(17)) + list(range(15, -1, -1))]


def staircase(low_by: float = 0.0004, hold: float = 8.0, tau: float = 0.1) -> str:
    """The log of one round: the 2C53T reads LOW_BY of the reading less than the second meter."""
    lines, tick, last = [], 100.0, 0.0
    for level in LEVELS:
        t = volts = 0.0
        while t < hold:
            volts = level + (last - level) * math.exp(-t / tau)                 # the filter settling
            if int(tick / 0.98) != int((tick - 0.165) / 0.98):                   # a packet about every second, as in the real logs
                lines.append("%12s %s" % ("", bu86x.second_meter_line(packet(max(volts, 0.0)))))
            f, st = frame(max(volts * (1 - low_by), 0.0))
            d = fnlink.decode_meter_event(f, st, 0x0C)
            lines.append("%9.3f s  %-14s %-10s raw %s  state %s" % (tick, fnlink.meter_text(d), "DC V", f.hex(" "), st.hex()))
            tick += 0.165
            t += 0.165
        last = volts
    return "\n".join(lines) + "\n"


with tempfile.TemporaryDirectory() as tmp:
    log = Path(tmp) / "staircase.txt"
    log.write_text(staircase())
    readings, frames, packets, seconds = fnlink.read_meter_log(log)
    steps = fnlink.log_steps(readings)
    check("a built round is read back: 1617 frames and a packet a second, and every line of both meters is a live reading",
          frames == 1617 and 260 < packets < 280 and all(r["value"] is not None for r in readings), "%d %d" % (frames, packets))
    means = [sum(s["stock"]) / len(s["stock"]) for s in steps]
    check("the 33 levels are found, each 7 to 8 s long once the filter has settled, in the order they were played",
          len(steps) == 33 and all(6.8 < s["to"] - s["from"] < 8.2 for s in steps)
          and all(abs(m - level * (1 - 0.0004)) < 0.0012 for m, level in zip(means, LEVELS)), "%d %s" % (len(steps), [round(m, 3) for m in means]))
    check("the first two seconds of each level are left out: no reading in a level is one still settling, and five packets or more are",
          all(max(s["stock"]) - min(s["stock"]) <= 0.0011 for s in steps) and all(len(s["second"]) >= 5 for s in steps)
          and all(max(s["second"]) - min(s["second"]) <= 0.00011 for s in steps))
    offs = [100 * (sum(s["stock"]) / len(s["stock"]) / (sum(s["second"]) / len(s["second"])) - 1) for s in steps if sum(s["second"]) > 0.1]
    check("the 2C53T against the second meter comes out at the 0.04 % it was built with, within a count of the display",
          len(offs) == 31 and all(-0.09 < o < 0.0 for o in offs), "%d %.3f to %.3f" % (len(offs), min(offs), max(offs)))
    check("the unit follows the 2C53T's range: four decimals below 2 V, three above",
          [s["decimals"] for s in steps[:8]] == [4, 4, 4, 4, 4, 4, 4, 3] and steps[16]["decimals"] == 3 and steps[-1]["decimals"] == 4)
    shown = io.StringIO()
    with redirect_stdout(shown):
        rc = fnlink.main(["steps", str(log), "--csv", str(Path(tmp) / "steps.csv")])
    text = shown.getvalue().splitlines()
    rows = (Path(tmp) / "steps.csv").read_text().splitlines()
    check("the command: a line per level, the span of the differences, and a row per level in the csv",
          rc == 0 and len(text) == 2 + 33 + 2 and "33 levels" in text[0] and text[-2].startswith("difference   -0.0")
          and "over the 31 levels" in text[-2] and rows[0] == "from_s,to_s,unit,stock,stock_frames,second,second_packets"
          and len(rows) == 34 and rows[17].split(",")[2] == "V DC", "\n".join(text[:4] + text[-2:]))
    quick = Path(tmp) / "quick.txt"
    quick.write_text(staircase(hold=3.0))
    errors = io.StringIO()
    old, sys.stderr = sys.stderr, errors
    try:
        rc = fnlink.main(["steps", str(quick)])
        rc2 = fnlink.main(["steps", str(Path(tmp) / "steps.csv")])
    finally:
        sys.stderr = old
    check("levels held for less than 4 s are not levels, and a file that is not a log is refused",
          rc == 2 and "does not stay 4 s on any level" in errors.getvalue() and rc2 == 2 and "has no line written by `meter`" in errors.getvalue())

real, _, _, _ = fnlink.read_meter_log(TWO / "pair_dcv_5v.txt")
one = fnlink.log_steps(real)
check("a real log with one level, 5 V on both meters on 2026-11-30: one step, 5.054 V against 5.0553 V",
      len(one) == 1 and round(sum(one[0]["stock"]) / len(one[0]["stock"]), 3) == 5.054
      and round(sum(one[0]["second"]) / len(one[0]["second"]), 4) == 5.0553)
sketch = (ROOT / "bench" / "staircase" / "staircase.ino").read_text()
check("the sketch holds the levels the checks assume: 16 steps up, 8 s each, 20 s of rest, on pin 5",
      "const int LEVELS = 16;" in sketch and "HOLD_MS = 8000" in sketch and "REST_MS = 20000" in sketch and "OUT_PIN = 5;" in sketch)

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
