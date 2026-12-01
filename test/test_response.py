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


def check(name: str, ok: bool, detail: str = "") -> None:
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "  (" + detail + ")" if detail and not ok else ""))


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

def refusal_orders(folder: Path, f0: float, orders) -> str:
    try:
        fnlink.response_ratios(folder, f0, orders)
    except fnlink.LinkError as e:
        return str(e)
    return ""


def refusal(folder: Path, f0: float) -> str:
    return refusal_orders(folder, f0, ORDERS)


check("a frequency that is not the one played is refused: 99 Hz for the session's 100 Hz is said to be too low, 100.4 Hz is found",
      "the fundamental is not within 0.5 % of 99Hz: it is higher" in refusal(SESSION / "same_signal", 99.0)
      and "it is lower" in refusal(SESSION / "same_signal", 103.0)
      and refusal(SESSION / "same_signal", 100.0) == "" and refusal(SESSION / "same_signal", 100.4) == "")
check("tones that are not the ones played are refused: the odd line's against the session's sums leave most of CH1 unexplained",
      "% of CH1 unexplained" in refusal_orders(SESSION / "same_signal", 100.0, [1, 3, 5, 7, 11, 15, 21]))
check("records shorter than one period are refused, with the time base it takes: 81.8 ms records and 1 Hz take 24.4 ms or slower",
      "is 81.8ms long and one period of 1Hz is 1s: it takes a time base of 24.4ms per division or slower" in refusal(SESSION / "same_signal", 1.0))


# ---------------------------------------------------------------- low frequencies, sessions/2026-12-01_low_frequency
LOW = ROOT / "sessions" / "2026-12-01_low_frequency"
SUM, ODD = [1, 2, 3, 5, 8, 13, 21], [1, 3, 5, 7, 11, 15, 21]
CAP = 104.95e-6                                         # between the Brymen's 104.9 and 105.0 uF


def low(folder: str, orders, base: str = None) -> tuple:
    """({order: (mean ratio, lowest gain, highest gain)}, the fundamentals found) of a folder of the session."""
    ratios, _, tuned = fnlink.response_ratios(LOW / folder, 2.2035, orders)
    by = None
    if base:
        b = fnlink.response_ratios(LOW / base, 2.2035, orders)[0]
        by = {k: sum(r[k] for r in b) / len(b) for k in orders}
    out = {}
    for k in orders:
        each = [r[k] / by[k] if by else r[k] for r in ratios]
        out[k] = (sum(each) / len(each), min(map(abs, each)), max(map(abs, each)))
    return out, tuned


def ideal(k: int, f0: float) -> complex:
    return 1 / (1 + 2j * math.pi * k * f0 * 995.9 * CAP)


def degrees(z: complex) -> float:
    return math.degrees(cmath.phase(z))


check("the tools' own line of tones: seven odd ones, each 0.172 of the table's span where the sums' line gives 0.105",
      fnlink.RESPONSE_ORDERS == ",".join(map(str, ODD))
      and [round(abs(sum(v * cmath.exp(-2j * math.pi * k * i / 100) for i, v in enumerate(t))) * 2 / 100 / (max(t) - min(t)), 3)
           for spec, orders in ((fnlink.RESPONSE_HARMONICS, ODD), ("1:1:0,2:1:-51,3:1:-154,5:1:-309,8:1:-154,13:1:-51,21:1:0", SUM))
           for t in [fnlink.wave_stored(fnlink.wave_shape("harmonics", 50.0, fnlink.parse_harmonics(spec)), 30)] for k in orders[:1] + orders[-1:]]
      == [0.172, 0.172, 0.105, 0.105]
      and fnlink.table_images(ODD, 2.2035, 0.8e-3) == [] and fnlink.table_images(ODD, 100.0, 80e-6) == [])
sum_same, t1 = low("sum_tones_same", SUM)
odd_same, t2 = low("odd_tones_same", ODD)
sum_rc, t3 = low("sum_tones_rc", SUM, "sum_tones_same")
odd_rc, t4 = low("odd_tones_rc", ODD, "odd_tones_same")
tuned = t1 + t2 + t3 + t4
check("the generator set to 1 Hz plays 2.2035 Hz: 2.2020 to 2.2045 Hz in the 24 CH1 records, and status said 1Hz",
      len(tuned) == 24 and round(min(tuned), 4) == 2.2020 and round(max(tuned), 4) == 2.2045 and round(sum(tuned) / 24, 4) == 2.2035
      and (LOW / "status.txt").read_text().count("USB Wave (index 17), 1Hz, duty 50 %, 3.0 V") == 2
      and (LOW / "status.txt").read_text().count("20ms/div, CH1 1V/div X1 DC, CH2 1V/div X1 DC, channels CH1+CH2") == 5)
found = []
for hz in (2, 3, 5):
    one = fnlink.record_pairs(LOW / ("generator_%dhz" % hz))[0][0]
    found.append(round(fnlink.tune_f0(one["volts"], one["settings"]["sample_period"], float(hz), SUM), 4))
check("set to 2, 3 and 5 Hz it plays 1.9999, 2.9998 and 5.0001 Hz", found == [1.9999, 2.9998, 5.0001])
check("the 1 Hz setting taken at its word is refused: a record is shorter than a second, and 2.19 Hz is said to be too low",
      "one period of 1Hz is 1s" in refusal(LOW / "sum_tones_same", 1.0)
      and "the fundamental is not within 0.5 % of 2.19Hz: it is higher" in refusal(LOW / "sum_tones_same", 2.19))
check("same signal, the sums' tones: 0.974 to 1.015 between the channels, the pattern of the 100 Hz capture tone for tone",
      [round(abs(sum_same[k][0]), 3) for k in SUM] == [0.985, 0.984, 0.974, 1.000, 0.999, 1.015, 0.995]
      and min(SUM, key=lambda k: abs(sum_same[k][0])) == 3 and max(SUM, key=lambda k: abs(sum_same[k][0])) == 13
      and max(abs(degrees(sum_same[k][0])) for k in SUM) < 1.31)
hundred = fnlink.response_ratios(SESSION / "same_signal", 100.0, SUM)[0]
hundred = {k: abs(sum(r[k] for r in hundred) / len(hundred)) for k in SUM}
check("same signal at 100 Hz, the sums' tones: lowest at the third (0.975) and highest at the sixth (1.018), as at 2.2 Hz",
      min(SUM, key=hundred.get) == 3 and max(SUM, key=hundred.get) == 13 and round(hundred[3], 3) == 0.975 and round(hundred[13], 3) == 1.018)
check("same signal, odd tones: 0.990 to 1.001 and within 0.33 degrees",
      [round(abs(odd_same[k][0]), 3) for k in ODD] == [0.990, 0.996, 0.993, 0.995, 0.992, 1.001, 0.999]
      and max(abs(degrees(odd_same[k][0])) for k in ODD) < 0.34)
f0 = sum(tuned) / 24
check("1 kOhm and 100 uF, odd tones: the gain within 0.014 of an ideal 104.95 uF at every tone, the phase within 9.3 degrees",
      [round(abs(odd_rc[k][0]), 3) for k in ODD] == [0.564, 0.220, 0.128, 0.105, 0.077, 0.045, 0.033]
      and [round(degrees(odd_rc[k][0]), 1) for k in ODD] == [-54.6, -70.0, -81.9, -76.7, -85.9, -89.6, -78.9]
      and max(abs(abs(odd_rc[k][0]) - abs(ideal(k, f0))) for k in ODD) < 0.0145
      and max(abs(degrees(odd_rc[k][0]) - degrees(ideal(k, f0))) for k in ODD) < 9.3
      and round(100 * (abs(odd_rc[11][0]) / abs(ideal(11, f0)) - 1)) == 23)
check("1 kOhm and 100 uF, the sums' tones: 0.041 low at 2.2 Hz, and 91.7 degrees behind at 11 Hz, which a resistor and a capacitor cannot do",
      [round(abs(sum_rc[k][0]), 3) for k in SUM] == [0.527, 0.337, 0.238, 0.121, 0.080, 0.052, 0.033]
      and [round(degrees(sum_rc[k][0]), 1) for k in SUM] == [-52.9, -69.2, -74.3, -91.7, -81.6, -77.8, -77.1]
      and round(abs(sum_rc[1][0]) - abs(ideal(1, f0)), 3) == -0.041)
across = {k: [] for k in ODD}
for one, two in fnlink.record_pairs(LOW / "odd_tones_rc"):
    for k, a in fnlink.harmonic_fit(two["volts"], 0.8e-3, f0, ODD)[0].items():
        across[k].append(abs(a))
check("odd tones across the capacitor: 275 mV at the first, 106 down to 15 mV at the others, on a channel of 40 mV a count",
      [round(sum(v) / 6 * 1e3) for v in across.values()] == [275, 106, 61, 50, 36, 21, 15],
      str([round(sum(v) / 6 * 1e3) for v in across.values()]))
check("odd tones: the phase within 1 degree of the ideal at three tones, 2.3 off at one, 7 to 9.2 off at three",
      [round(abs(degrees(odd_rc[k][0]) - degrees(ideal(k, f0))), 1) for k in ODD] == [0.7, 7.0, 0.3, 7.7, 0.5, 2.3, 9.2],
      str([round(abs(degrees(odd_rc[k][0]) - degrees(ideal(k, f0))), 1) for k in ODD]))
fit_odd = fnlink.lowpass_fit([k * f0 for k in ODD], [odd_rc[k][0] for k in ODD], 995.9)
fit_sum = fnlink.lowpass_fit([k * f0 for k in SUM], [sum_rc[k][0] for k in SUM], 995.9)
check("the capacitor fitted: 104.8 uF from the odd tones and 106.7 uF from the sums' (the Brymen: 104.9 to 105.0 uF)",
      round(fit_odd["ideal"]["farads"] * 1e6, 1) == 104.8 and round(fit_odd["ideal"]["rms"], 4) == 0.0141
      and round(fit_sum["ideal"]["farads"] * 1e6, 1) == 106.7 and round(fit_sum["ideal"]["rms"], 4) == 0.0225
      and round(fit_odd["lossy"]["tan_delta"], 3) == 0.040 and round(fit_odd["lossy"]["farads"] * 1e6, 1) == 104.7
      and round(fit_odd["lossy"]["rms"], 3) == 0.011 and round(fit_sum["lossy"]["tan_delta"], 3) == 0.058)
every = list(range(1, 26))
fourth = {1: [], 2: []}
for one, two in fnlink.record_pairs(LOW / "sum_tones_rc"):
    for ch, rec in ((1, one), (2, two)):
        fourth[ch].append(abs(fnlink.harmonic_fit(rec["volts"], 0.8e-3, f0, every)[0][4]))
check("the sums' tones: the fourth harmonic, which was not sent, is 7.5 to 10.1 mV across the capacitor and 1.6 to 4.4 mV at the input",
      [round(min(fourth[2]) * 1e3, 1), round(max(fourth[2]) * 1e3, 1), round(min(fourth[1]) * 1e3, 1), round(max(fourth[1]) * 1e3, 1)]
      == [7.5, 10.1, 1.6, 4.4])
brymen = [l.split("  ") for l in (LOW / "capacitor_brymen.txt").read_text().splitlines()]
check("the capacitor on the Brymen: 104.9 uF in six packets and 105.0 uF in two, each line what its bytes say",
      [l[-1] for l in brymen] == ["104.9 uF"] * 6 + ["105.0 uF"] * 2
      and all(bu86x.reading_text(bytes.fromhex(l[-2])) == l[-1] for l in brymen))
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    names = sorted((LOW / "generator_2hz").glob("*.hex"))
    for n in names:                                     # a second run in the same folder, later by the clock, numbered from 0 again
        (tmp / n.name).write_text(n.read_text())
        tick = int(n.stem.rsplit("_t", 1)[1])
        (tmp / n.name.replace("_t%d" % tick, "_t%d" % (tick - 93664))).write_text(n.read_text())
    ticks = [one["tick"] for one, _ in fnlink.record_pairs(tmp)]
    check("a folder written to twice: both runs are paired, in the order of the instrument's clock",
          len(ticks) == 2 and ticks == sorted(ticks) and ticks[1] - ticks[0] == 93664)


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
