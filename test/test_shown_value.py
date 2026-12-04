#!/usr/bin/env python3
"""What docs/stock_v120_notes.md says of the float stock keeps for the multimeter's screen
(`ms[0xF30]`, bytes 8 to 11 of the state that travels with each meter event) against the logs
of sessions/: how often it is the count before its decimal point, and how many frames a
reading stays. The key orders' rule for the multimeter (link.c, volts_watch) is built on
both. No device is needed."""
import collections
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

failures = checks = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures, checks
    checks += 1
    if not ok:
        failures += 1
        print("FAIL  %s%s" % (name, "  (" + detail + ")" if detail else ""))


LINE = re.compile(r"\s*([\d.]+) s\s+(-?[\d.]+) (\S+).*?raw ((?:[0-9a-f]{2} ){11}[0-9a-f]{2})\s+state ([0-9a-f]+)")
kinds = collections.Counter()
for path in sorted((ROOT / "sessions").glob("**/*.txt")):
    before = None                               # the reading of the frame before, and its decimals
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = LINE.match(line)
        if not m:
            continue
        shown, state = m.group(2), bytes.fromhex(m.group(5))
        if len(state) < 21 or state[13] != 0 or state[20] != 0:     # not a number on the screen, or HOLD
            before = None
            continue
        reading = float(shown)
        decimals = len(shown.split(".")[1]) if "." in shown else 0
        count = round(abs(reading) * 10 ** decimals)
        value = struct.unpack_from("<f", state, 8)[0]
        now = (reading, decimals)
        if count and decimals:                  # only then can the count be told from the reading
            is_count = abs(abs(value) - count) < 0.5
            is_reading = abs(value - reading) < 0.5 * 10 ** -decimals
            if before == now:
                kinds["same: the count" if is_count else "same: the reading" if is_reading else "same: neither"] += 1
            elif is_count:
                kinds["new: the count"] += 1
            elif is_reading:
                kinds["new: the new reading"] += 1
            elif before is not None and abs(value - before[0]) < 0.5 * 10 ** -before[1]:
                kinds["new: the reading before"] += 1
            else:
                kinds["new: neither"] += 1
        before = now
total = sum(kinds.values())
as_count = kinds["same: the count"] + kinds["new: the count"]
new = sum(n for kind, n in kinds.items() if kind.startswith("new"))
check("in the %d meter events of sessions/ that show a number of one count or more with decimals and no HOLD, the float is the "
      "count before its decimal point in %d" % (total, as_count), (total, as_count) == (32413, 18444), str(dict(kinds)))
check("in the %d of them whose reading is not that of the frame before, it is the count in %d, the reading before in %d, the new "
      "reading in %d and something else in %d" % (new, kinds["new: the count"], kinds["new: the reading before"],
                                                   kinds["new: the new reading"], kinds["new: neither"]),
      (new, kinds["new: the count"], kinds["new: the reading before"], kinds["new: the new reading"], kinds["new: neither"])
      == (9128, 5187, 1502, 2434, 5), str(dict(kinds)))

FRAME = re.compile(r"\s*([\d.]+) s\s+\S+ \S+\s+(?:\S+Hz\s+)?(AC V|DC V)\s+raw ((?:[0-9a-f]{2} ){11}[0-9a-f]{2})")
stays = {"DC V": collections.Counter(), "AC V": collections.Counter()}
periods = []
for name in ("amplitude_20s.txt", "amplitude_8s.txt", "dc.txt", "dc_range.txt", "tones_1khz.txt", "crest.txt"):
    last, run, at = None, 0, None
    for line in (ROOT / "sessions" / "2026-12-02_sweep" / name).read_text(encoding="utf-8", errors="replace").splitlines():
        m = FRAME.match(line)
        if not m:
            continue
        if at is not None:
            periods.append(float(m.group(1)) - at)
        at = float(m.group(1))
        key = (m.group(2), m.group(3)[:23])     # the function and the frame's digits
        if key == last:
            run += 1
        else:
            if last:
                stays[last[0]][run] += 1
            last, run = key, 1
periods.sort()
most = {fn: [n for n, _ in c.most_common(2)] for fn, c in stays.items()}
check("in six sweeps of 2026-12-02 a frame comes every 166 ms (the median), and a reading stays for two frames most often, in DC "
      "(%d of %d readings) and in AC (%d of %d); next most often for four in DC and for three in AC"
      % (stays["DC V"][2], sum(stays["DC V"].values()), stays["AC V"][2], sum(stays["AC V"].values())),
      round(periods[len(periods) // 2], 3) == 0.166 and most == {"DC V": [2, 4], "AC V": [2, 3]}, "%s %.4f" % (most, periods[len(periods) // 2]))

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
