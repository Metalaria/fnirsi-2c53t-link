#!/usr/bin/env python3
"""Checks of `fnlink.py response`: the fit on built records, then the records of sessions/2026-12-01_response."""
import cmath
import math
import io
import sys
import tempfile
from contextlib import redirect_stdout
from types import SimpleNamespace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "second_meter"))
import bu86x  # noqa: E402
import fnlink  # noqa: E402

checks = failures = 0


def check(name: str, ok: bool) -> None:
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
    print("%s  %s" % ("ok  " if ok else "FAIL", name))


SESSION = ROOT / "sessions" / "2026-12-01_response"
ORDERS = [1, 2, 3, 5, 8, 13, 21]
PERIOD = 80e-6

# A built record: seven tones of 0.3 V with known phases on 1.2 V, in steps of 40 mV as at 1 V per division.
PHASES = {1: 0, 2: -51, 3: -154, 5: -309, 8: -154, 13: -51, 21: 0}


def built(f0: float, transfer=lambda f: 1.0) -> list:
    out = []
    for i in range(1023):
        v = 1.2
        for k, deg in PHASES.items():
            h = transfer(k * f0)
            v += 0.3 * abs(h) * math.cos(2 * math.pi * k * f0 * PERIOD * i + math.radians(deg) + cmath.phase(h))
        out.append(round(v / 0.04) * 0.04)
    return out


amps, mean, left = fnlink.harmonic_fit(built(100.0), PERIOD, 100.0, ORDERS)
check("fit: seven tones of 0.3 V come back within 3 mV and 0.7 degrees from a record in 40 mV steps",
      all(abs(abs(amps[k]) - 0.3) < 0.003 and abs(math.degrees(cmath.phase(amps[k] / cmath.rect(1, math.radians(PHASES[k]))))) < 0.7
          for k in ORDERS) and abs(mean - 1.2) < 0.002 and left < 0.02)
check("fit: the fundamental is found when the generator is 0.02 % off",
      abs(fnlink.tune_f0(built(100.02), PERIOD, 100.0, ORDERS) - 100.02) < 0.003)
try:
    fnlink.harmonic_fit(built(100.0)[:10], PERIOD, 100.0, ORDERS)
    refused = False
except fnlink.LinkError:
    refused = True
check("fit: ten samples for fifteen unknowns are refused", refused)


def rc(ohms: float, farads: float, tan: float = 0.0):
    return lambda f: 1 / (1 + 2j * math.pi * f * ohms * farads * (1 - 1j * tan))


# Built files, with the state bytes of a real record in front: a 1 kOhm and 100 nF low-pass between the channels.
FIRST = sorted((SESSION / "same_signal").glob("*_ch1_*.hex"))[0]
STATE = bytes.fromhex("".join(l for l in FIRST.read_text().splitlines() if not l.startswith("#")))[:56]


def write_pairs(folder: Path, transfer, pairs: int = 3, second: bool = True, high: int = 0) -> None:
    for n in range(pairs):
        for ch, h in ((1, lambda f: 1.0), (2, transfer)):
            if ch == 2 and not second:
                continue
            volts = built(100.0, h)
            zero = 137 if ch == 1 else 82                # the positions of the session's records
            data = bytes([0] + [min(255, max(0, round(zero + v * 25) + high)) for v in volts])
            (folder / ("scope_%06d_ch%d_t%d.bin" % (2 * n + ch - 1, ch, 1000 + 100 * n + ch))).write_bytes(STATE + data)


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    (tmp / "rc").mkdir(), (tmp / "one").mkdir(), (tmp / "clip").mkdir()
    write_pairs(tmp / "rc", rc(1000.0, 100e-9))
    ratios, period, tuned = fnlink.response_ratios(tmp / "rc", 100.0, ORDERS)
    means = [sum(r[k] for r in ratios) / len(ratios) for k in ORDERS]
    want = [rc(1000.0, 100e-9)(100.0 * k) for k in ORDERS]
    check("built low-pass: three pairs, gain within 1 % and phase within 1 degree of the 1 kOhm and 100 nF it was built with",
          len(ratios) == 3 and abs(period - PERIOD) < 1e-12
          and all(abs(abs(m) - abs(w)) < 0.01 and abs(math.degrees(cmath.phase(m / w))) < 1.0 for m, w in zip(means, want)))
    fit = fnlink.lowpass_fit([100.0 * k for k in ORDERS], means, 1000.0)
    check("built low-pass: the capacitor comes back within 2 % and without a loss tangent to speak of",
          abs(fit["ideal"]["farads"] / 100e-9 - 1) < 0.02 and abs(fit["lossy"]["farads"] / 100e-9 - 1) < 0.02
          and fit["lossy"]["tan_delta"] < 0.01)
    lossy = fnlink.lowpass_fit([100.0 * k for k in ORDERS], [rc(1000.0, 60e-9, 0.1)(100.0 * k) for k in ORDERS], 1000.0)
    check("a capacitor with a loss tangent of 0.1 is told from an ideal one",
          abs(lossy["lossy"]["farads"] / 60e-9 - 1) < 0.01 and abs(lossy["lossy"]["tan_delta"] - 0.1) < 0.005
          and lossy["lossy"]["rms"] < 0.001 < lossy["ideal"]["rms"])
    write_pairs(tmp / "one", rc(1000.0, 100e-9), second=False)
    try:
        fnlink.response_ratios(tmp / "one", 100.0, ORDERS)
        refused = False
    except fnlink.LinkError as e:
        refused = "both channels" in str(e)
    check("records of one channel alone are refused, saying both must be on", refused)
    write_pairs(tmp / "clip", rc(1000.0, 100e-9), high=120)
    try:
        fnlink.response_ratios(tmp / "clip", 100.0, ORDERS)
        refused = False
    except fnlink.LinkError as e:
        refused = "clipped" in str(e)
    check("a clipped record is refused", refused)

check("the table's steps: none of their images falls on the seven tones at 80 us a sample, and one does with 12 and 13",
      fnlink.table_images(ORDERS, 100.0, PERIOD) == [] and (13, 12) in fnlink.table_images([12, 13], 100.0, PERIOD))

# The session: the same signal on both channels, then 1 kOhm and a ceramic capacitor marked 104.
same, period, tuned = fnlink.response_ratios(SESSION / "same_signal", 100.0, ORDERS)
check("session, same signal: six pairs at 80 us a sample, the fundamental within 0.04 Hz of 100 Hz",
      len(same) == 6 and abs(period - PERIOD) < 1e-12 and all(abs(f - 100.0) < 0.04 for f in tuned))
check("session, same signal: CH2 over CH1 between 0.970 and 1.026 and within 1.6 degrees, in every pair and tone",
      all(0.970 <= abs(r[k]) <= 1.026 and abs(math.degrees(cmath.phase(r[k]))) < 1.6 for r in same for k in ORDERS))
base = {k: sum(r[k] for r in same) / len(same) for k in ORDERS}
got, _, _ = fnlink.response_ratios(SESSION / "rc_1k_104", 100.0, ORDERS)
means = [sum(r[k] for r in got) / len(got) / base[k] for k in ORDERS]
check("session, low-pass: the gains and phases of the write-up",
      [round(abs(m), 3) for m in means] == [0.992, 0.986, 0.978, 0.960, 0.939, 0.876, 0.764]
      and [round(math.degrees(cmath.phase(m)), 1) for m in means] == [-2.7, -4.2, -6.8, -10.4, -15.9, -24.9, -34.7])
fit = fnlink.lowpass_fit([100.0 * k for k in ORDERS], means, 995.9)
check("session, low-pass: 58.3 nF as an ideal capacitor; 58.2 nF with a loss tangent of 0.095 fits three times closer",
      round(fit["ideal"]["farads"] * 1e9, 1) == 58.3 and round(fit["lossy"]["farads"] * 1e9, 1) == 58.2
      and round(fit["lossy"]["tan_delta"], 3) == 0.095 and round(fit["ideal"]["rms"], 4) == 0.0261
      and round(fit["lossy"]["rms"], 4) == 0.0091)
ideal = [rc(995.9, 63.6e-9)(100.0 * k) for k in ORDERS]
check("session, low-pass: against 63.6 nF, the second meter's figure, gain within 0.022 and phase up to 5.2 degrees short",
      max(abs(abs(m) - abs(w)) for m, w in zip(means, ideal)) < 0.022
      and round(max(math.degrees(cmath.phase(m / w)) for m, w in zip(means, ideal)), 1) == 5.2)
lines = [l.split("  ") for l in (SESSION / "capacitor_brymen.txt").read_text().splitlines()]
check("session: the capacitor on the second meter, 63.5 to 63.7 nF in eight packets",
      len(lines) == 8 and all(bu86x.reading_text(bytes.fromhex(l[-2])) == l[-1] for l in lines)
      and {l[-1] for l in lines} == {"063.5 nF", "063.6 nF", "063.7 nF"})
tables = [(SESSION / n).read_text() for n in ("same_signal_table.txt", "rc_1k_104_table.txt")]
sent = fnlink.wave_stored(fnlink.wave_shape("harmonics", 50.0, fnlink.parse_harmonics(
    "1:1:0,2:1:-51,3:1:-154,5:1:-309,8:1:-154,13:1:-51,21:1:0")), 30)
check("session: the table read back from the generator both days is the seven tones the command sends at 3.0 V",
      tables[0] == tables[1] and [int(x) for x in tables[0].split()] == sent)

first = fnlink.read_scope_record(FIRST)["volts"]
a, _, _ = fnlink.harmonic_fit(first, PERIOD, 100.0, ORDERS + [4, 12, 17])
span = max(first) - min(first)
table = [int(x) for x in tables[0].split()]
level = 0.105                                           # each tone over the table's span, as sent
check("session, same signal: the two highest tones are 4 % and 8 % lower than sent, the others within 1.5 %",
      abs(span - 2.96) < 0.001 and max(table) - min(table) == 3721
      and all(abs(abs(a[k]) / span / level - 1) < 0.015 for k in (1, 2, 3, 5, 8))
      and round(abs(a[13]) / span / level, 3) == 0.956 and round(abs(a[21]) / span / level, 3) == 0.921)
check("session, same signal: tones 4, 12 and 17, which were not sent, are there at 20 to 60 mV (images of 21, 13 and 8)",
      all(0.02 < abs(a[k]) < 0.06 for k in (4, 12, 17))
      and {(21, 4), (13, 12), (8, 17)} <= set(fnlink.table_images([4, 8, 12, 13, 17, 21], 100.0, PERIOD)))

# `status` names the entries an image added to the generator's list.
status = (SESSION / "rc_1k_104_status.txt").read_text().splitlines()
generator = bytes.fromhex(status[1].split(" raw ")[1])
blocks = (bytes(56), bytes(56), bytes(96))
named = fnlink.status_lines(2, *blocks, generator, None, {17: "USB Wave"})[1]
check("status: entry 17 is given the name the image has for it, and '?' without one, as that day's file has it",
      named.startswith("generator    USB Wave (index 17), 100Hz") and status[1].startswith("generator    ? (index 17), 100Hz")
      and fnlink.status_lines(2, *blocks, generator)[1].startswith("generator    ? (index 17)"))

class StatusLink:
    """A link in the generator's mode whose status stream carries the session's generator block."""

    def info(self) -> dict:
        return {"mode": 3, "patch": 6, "features": fnlink.FEATURE_STATUS}

    def menu_names(self, info: dict) -> dict:
        return {17: "USB Wave"}

    def stream(self, mask: int) -> None:
        pass

    def events(self, timeout_ms: int):
        yield bytes((fnlink.EVT_STATUS, 0, fnlink.STATUS_GENERATOR, len(generator), 0, 0, 0, 0)) + generator + bytes(46)


out = io.StringIO()
with redirect_stdout(out):
    fnlink.cmd_status(StatusLink(), SimpleNamespace(events=True, watch=0))
check("status --events: the same name for entry 17",
      "generator    USB Wave (index 17), 100Hz, duty 50 %, 3.0 V" in out.getvalue().splitlines())

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    raw = bytes.fromhex("".join(l for l in FIRST.read_text().splitlines() if not l.startswith("#")))
    (tmp / FIRST.with_suffix(".bin").name).write_bytes(raw)
    (tmp / "scope_000001_ch2_t5.hex").write_text("# not a record\nzz\n")
    try:
        fnlink.read_scope_record(tmp / "scope_000001_ch2_t5.hex")
        refused = False
    except fnlink.LinkError:
        refused = True
    check("a record kept as hex text reads as the file `scope` wrote, and text that is not hex is refused",
          len(raw) == 1080 and fnlink.read_scope_record(tmp / FIRST.with_suffix(".bin").name) == fnlink.read_scope_record(FIRST) and refused)

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
