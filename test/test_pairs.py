#!/usr/bin/env python3
"""Checks of `fnlink.py pairs` and of `meter --seconds`: the logs of sessions/2026-11-30_two_meters and
sessions/2026-11-30_acv_pairs summed up again, then logs put together from their lines."""
import io
import struct
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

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


TWO, ACV = ROOT / "sessions" / "2026-11-30_two_meters", ROOT / "sessions" / "2026-11-30_acv_pairs"


def lines(path: Path) -> list:
    return fnlink.pair_lines(path)


def has(path: Path, *parts) -> bool:
    text = "\n".join(lines(path))
    return all(p in text for p in parts)


# The write-ups' figures (docs/hardware_results_2026-11-25.md), from the logs' bytes.
check("AC V at 20 Hz: both meters' ranges, the two frames at 19 Hz and stock 1.09 to 1.06 % lower",
      has(ACV / "pair_acv_20hz.txt", "120 frames in 20.4 s, 105 packets", "AC Voltage: 120 readings, 1.0373 to 1.0375 V",
          "frequency 20 Hz in 118, 19 Hz in 2", "V AC: 105 readings, 1.0486 to 1.0487 V", "other display 20.00 Hz",
          "AC V: -1.09 % to -1.06 %, between the means -1.07 %"))
check("AC V at 50 Hz, 400 Hz and 1 kHz: the differences of the write-up",
      has(ACV / "pair_acv_50hz.txt", "1.0513 to 1.0517 V", "1.0517 to 1.0521 V", "; frequency 50 Hz\n", "AC V: -0.08 % to +0.00 %")
      and has(ACV / "pair_acv_400hz.txt", "1.0531 to 1.0531 V", "1.0526 to 1.0527 V", "other display 400.0 Hz", "AC V: +0.04 % to +0.05 %")
      and has(ACV / "pair_acv_1khz.txt", "1.0468 to 1.0470 V", "1.0522 to 1.0523 V", "other display 1.000 kHz", "AC V: -0.52 % to -0.49 %"))
out = lines(ACV / "automatic_400hz.txt")
check("Automatic at 400 Hz: stock's readings are DC, the second meter's AC, and no difference is given between the two",
      "DC Voltage (menu on Automatic): 120 readings, 1.5050 to 1.5052 V" in out[1] and "Hz" not in out[1]
      and "V AC: 100 readings, 1.0525 to 1.0527 V" in out[2] and len(out) == 3)
check("5 V on both: 5.053 to 5.054 V against 5.0552 to 5.0554 V, 0.02 to 0.05 % lower",
      has(TWO / "pair_dcv_5v.txt", "DC Voltage: 60 readings, 5.053 to 5.054 V", "V DC: 10 readings, 5.0552 to 5.0554 V", "DC V: -0.05 % to -0.02 %"))
check("5 mA through both: 5.036 to 5.038 mA against 5.050 to 5.051 mA, the second meter's other display changing",
      has(TWO / "pair_dcma_5v_1k.txt", "Small DC current: 120 readings, 5.036 to 5.038 mA", "mA DC: 21 readings, 5.050 to 5.051 mA",
          "other display 00.28 mA AC first, 00.07 mA AC last, 12 different", "DC A: -0.30 % to -0.24 %"))
check("AC current: the second meter's first and last reading show it rising; the 10 A input's one digit is 11 to 13 % high",
      has(TWO / "pair_acma_gen_1k.txt", "Small AC current: 120 readings, 1.000 to 1.000 mA", "0.974 to 0.990 mA (first 0.974, last 0.990",
          "other display 0.000 Hz", "AC A: +1.01 % to +2.67 %")
      and has(TWO / "pair_aca_gen_1k.txt", "Large AC current: 120 readings, 0.0011 to 0.0011 A", "0.977 to 0.992 mA (first 0.977, last 0.991",
          "AC A: +10.89 % to +12.59 %"))
out = lines(TWO / "first_run.txt")
check("nothing connected: 40 frames of 'Auto' are no reading, and no difference is given",
      "nothing yet (menu on Automatic): no live reading in 40 frames" in out[1] and "V DC: 6 readings" in out[2] and len(out) == 3)

# A log of the 2C53T alone, with HOLD in it.
readings, frames, packets, seconds = fnlink.read_meter_log(ROOT / "test" / "data" / "meter_hold.txt")
states = [bytes.fromhex(m.group(4)) for m in map(fnlink.METER_LOG_FRAME.match, (ROOT / "test" / "data" / "meter_hold.txt").read_text().splitlines()) if m]
held = sum(1 for s in states if s[20] == 1)
check("a log without a second meter: its frames, and those taken with HOLD on are not readings",
      frames == len(states) == len(readings) and packets == 0 and held > 0
      and sum(1 for r in readings if r["value"] is None) >= held
      and all(r["value"] is None for r, s in zip(readings, states) if s[20] == 1))

# Logs put together from real lines.
real = (ACV / "pair_acv_50hz.txt").read_text().splitlines()
frame_lines = [l for l in real if fnlink.METER_LOG_FRAME.match(l)]
second_lines = [l for l in real if fnlink.METER_LOG_SECOND.match(l)]
held_packet = bytearray(bytes.fromhex(second_lines[0].split(" bm869s ")[1]))
held_packet[1] |= 0x08                                      # the second meter's HOLD
held_line = "%12s second    held                      bm869s %s" % ("", held_packet.hex(" "))
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    log = tmp / "built.txt"
    log.write_text("\n".join([second_lines[0], frame_lines[0], frame_lines[1], held_line, second_lines[1], frame_lines[2],
                              "             second    lost: the cable stopped answering (unplugged?)", second_lines[2]]) + "\n")
    readings, frames, packets, seconds = fnlink.read_meter_log(log)
    ticks = [float(fnlink.METER_LOG_FRAME.match(l).group(1)) for l in frame_lines[:3]]
    check("a packet takes the time of the frame after it; before the first frame that is zero, after the last frame the last",
          frames == 3 and packets == 4 and [r["meter"] for r in readings] == ["second", "2C53T", "2C53T", "second", "second", "2C53T", "second"]
          and [round(r["seconds"], 3) for r in readings] == [0.0, 0.0, round(ticks[1] - ticks[0], 3)] + [round(ticks[2] - ticks[0], 3)] * 4
          and round(seconds, 3) == round(ticks[2] - ticks[0], 3))
    check("a packet with HOLD on the second meter is not a reading, and a line saying the cable was lost is not a packet",
          [r["value"] is None for r in readings] == [False, False, False, True, False, False, False]
          and any("V AC [HOLD]: no live reading in 1 packets" in l for l in fnlink.pair_lines(log)))
    shown = io.StringIO()
    with redirect_stdout(shown):
        rc = fnlink.main(["pairs", str(log), "--csv", str(tmp / "out.csv")])
    rows = (tmp / "out.csv").read_text().splitlines()
    check("--csv: a header and one row per live reading, with the time, the meter, the value as displayed and in SI",
          rc == 0 and rows[0] == "seconds,meter,kind,value,unit,si" and len(rows) == 7
          and rows[1].startswith("0.000,second,V AC,1.05") and rows[2].startswith("0.000,2C53T,AC Voltage,1.05") and rows[2].split(",")[4] == "V"
          and float(rows[2].split(",")[5]) == float(rows[2].split(",")[3]) and "csv          6 readings written" in shown.getvalue())
    (tmp / "empty.txt").write_text("nothing of the kind\n")
    errors = io.StringIO()
    old, sys.stderr = sys.stderr, errors
    try:
        rc = fnlink.main(["pairs", str(tmp / "empty.txt")])
        rc2 = fnlink.main(["pairs", str(log), str(log), "--csv", str(tmp / "two.csv")])
    finally:
        sys.stderr = old
    check("a file with no line of `meter` is refused, and so is --csv with two logs",
          rc == 2 and rc2 == 2 and "has no line written by `meter`" in errors.getvalue() and "--csv takes one log" in errors.getvalue())


# meter --seconds, by the instrument's own ticks.
m = fnlink.METER_LOG_FRAME.match(frame_lines[0])
FRAME, STATE = bytes.fromhex(m.group(3)), bytes.fromhex(m.group(4))


class TickingLink:
    """Meter events 165 ms apart by the tick they carry, without end."""

    def __init__(self, first: int = 5000):
        self.first, self.modes = first, []

    def stream(self, mask: int) -> None:
        self.modes.append(mask)

    def events(self, timeout_ms: int):
        n = 0
        while True:
            tick = (self.first + 165 * n) % 2 ** 32
            yield bytes((fnlink.EVT_METER, 0, 1, 0)) + struct.pack("<I", tick) + FRAME + bytes((0x0D, 0, 0, 0)) + STATE
            n += 1


def run(seconds: float, count: int = 0, first: int = 5000) -> tuple:
    link, shown = TickingLink(first), io.StringIO()
    with redirect_stdout(shown):
        rc = fnlink.cmd_meter(link, SimpleNamespace(timeout=100, count=count, seconds=seconds))
    return rc, len(shown.getvalue().splitlines()), link.modes


check("meter --seconds 1: stops at the first frame a second or more after the first one, and stops the stream",
      run(1.0) == (0, 8, [fnlink.STREAM_METER, 0]))
check("meter --seconds: --count still stops it first when it is the lower, and the tick wrapping round does not stop it early",
      run(10.0, count=3)[1] == 3 and run(1.0, first=2 ** 32 - 400)[1] == 8)
shown = io.StringIO()
with redirect_stdout(shown):
    fnlink.cmd_meter(TickingLink(), SimpleNamespace(timeout=100, count=1, seconds=0))
check("the line `meter` writes is one `pairs` reads back",
      fnlink.METER_LOG_FRAME.match(shown.getvalue().splitlines()[0]) is not None)

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
