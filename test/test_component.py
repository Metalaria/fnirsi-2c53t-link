#!/usr/bin/env python3
"""Checks of `fnlink.py component`: on built records of parts of known value behind a resistor, with the two
channels made to differ as the instrument's do, and on the captures of real parts this repository keeps."""
import contextlib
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
OHMS, HERTZ, PERIOD, SWING = 995.9, 100.0, 80e-6, 1.48
GAIN, OFFSET = 0.9928, -0.0171                              # CH2 against CH1, as a capture of 2026-12-01 had them


def junction(saturation: float, nvt: float, series: float = 0.0):
    """The voltage across a junction I = saturation (exp(V / nvt) - 1), with a resistance in series, behind OHMS."""
    def across(v1: float) -> float:
        lo, hi = 0.0, max(v1, 0.0)
        for _ in range(60):
            mid = (lo + hi) / 2
            i = saturation * (math.exp(min(mid / nvt, 200.0)) - 1)
            lo, hi = (lo, mid) if mid + (OHMS + series) * i > v1 else (mid, hi)
        return lo + series * saturation * (math.exp(min(lo / nvt, 200.0)) - 1)
    return across


def write(folder: Path, part=None, farads: float = 0.0, beside: float = 0.0, pairs: int = 6, seed: int = 2) -> None:
    """Records of a sine of HERTZ on CH1 and, on CH2, a part behind OHMS: `part` gives a part with no memory's
    voltage from the generator's; `farads` is a capacitor, in its steady state, with `beside` ohms across it."""
    folder.mkdir()
    rng = random.Random(seed)
    for n in range(pairs):
        phase = rng.random() * 2 * math.pi
        w = 2 * math.pi * HERTZ
        v1 = [1.5 + SWING * math.sin(w * PERIOD * i + phase) for i in range(1023)]
        if part is not None:
            v2 = [part(v) for v in v1]
        else:
            g = OHMS / beside if beside else 0.0                 # 1 / H = 1 + g + j w R C
            h = 1 / complex(1 + g, w * OHMS * farads)
            v2 = [1.5 / (1 + g) + SWING * abs(h) * math.sin(w * PERIOD * i + phase + math.atan2(h.imag, h.real)) for i in range(1023)]
        d1 = bytes([0] + [min(255, max(0, round(137 + v * 25 + rng.gauss(0, 0.4)))) for v in v1])
        d2 = bytes([0] + [min(255, max(0, round(82 + (GAIN * v + OFFSET) * 25 + rng.gauss(0, 0.4)))) for v in v2])
        (folder / ("scope_%06d_ch1_t%d.bin" % (2 * n, 1000 + 100 * n))).write_bytes(STATE + d1)
        (folder / ("scope_%06d_ch2_t%d.bin" % (2 * n + 1, 1001 + 100 * n))).write_bytes(STATE + d2)


def said(*words) -> str:
    out = io.StringIO()
    with redirect_stdout(out):
        rc = fnlink.main(["component"] + [str(w) for w in words])
    return out.getvalue() if rc == 0 else "rc=%d\n%s" % (rc, out.getvalue())


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    write(tmp / "same", lambda v: v)
    match = fnlink.channel_match(tmp / "same")

    def verdict(name, base=True, **built):
        if not (tmp / name).exists():
            write(tmp / name, **built)
        return fnlink.component_verdict(tmp / name, OHMS, match if base else None)

    # ---- parts with no memory
    for ohms, within in ((47.0, 0.25), (100.0, 0.12), (330.0, 0.06), (1000.0, 0.04), (2200.0, 0.04), (10000.0, 0.10), (22000.0, 0.25)):
        for base in (True, False):
            got = verdict("r%d" % ohms, base, part=lambda v, r=ohms: v * r / (r + OHMS))
            loose = within if base else 2.5 * within + 0.05
            if ohms == 47.0 and not base:
                check("a resistor of 47 ohm, with no --base: under what it tells from a short", got["kind"] == "short", got["kind"])
                continue
            check("a resistor of %d ohm%s: a resistor, its value within %d %%, and inside the two it gives" % (
                ohms, "" if base else ", with no --base", round(100 * loose)),
                got["kind"] == "resistor" and abs(got["ohms"] / ohms - 1) < loose and got["low"] < ohms < got["high"],
                "%s %s" % (got["kind"], {k: round(v) for k, v in got.items() if k in ("ohms", "low", "high")}))
    for base in (True, False):
        got = verdict("open", base, part=lambda v: v)
        check("nothing in the part's place%s: open, and it says more than how many ohms" % ("" if base else ", with no --base"),
              got["kind"] == "open" and got["at_least"] > (40e3 if base else 15e3), "%s %s" % (got["kind"], got.get("at_least")))
        got = verdict("r1m", base, part=lambda v: v * 1e6 / (1e6 + OHMS))
        check("1 Mohm%s is open to it" % ("" if base else ", with no --base"), got["kind"] == "open")
        got = verdict("short", base, part=lambda v: 0.0)
        check("a wire in the part's place%s: a short, and it says less than how many ohms" % ("" if base else ", with no --base"),
              got["kind"] == "short" and got["at_most"] < 50, "%s %s" % (got["kind"], got.get("at_most")))
        got = verdict("r10", base, part=lambda v: v * 10.0 / (10.0 + OHMS))
        check("10 ohm%s is a short to it" % ("" if base else ", with no --base"), got["kind"] == "short")
        got = verdict("backwards", base, part=lambda v: v - OHMS * 1e-8)      # a reverse current of 10 nA
        check("a diode the wrong way round%s is open to it, and it says to turn it round" % ("" if base else ", with no --base"),
              got["kind"] == "open" and "turn the part round" in got["lines"][0])
    KNEES = (("schottky", junction(2e-7, 0.028), 0), ("germanium", junction(2e-6, 0.050, 20.0), 0),
             ("silicon", junction(1e-12, 0.030), 1), ("rectifier", junction(3e-11, 0.028), 1),
             ("two", junction(1e-12, 0.060), 2), ("red", junction(1e-18, 0.045), 3), ("green", junction(1e-21, 0.045), 3),
             ("blue", junction(1e-27, 0.047, 30.0), 4))
    for name, part, family in KNEES:
        for base in (True, False):
            got = verdict(name, base, part=part)
            check("a junction, %s%s: a knee of family %d (%s)" % (name, "" if base else ", with no --base", family,
                                                                   fnlink.COMPONENT_KNEES[family][2].split(":")[0].split(",")[0]),
                  got["kind"] == "knee" and got["family"] == family, "%s %s %s" % (got["kind"], got.get("family"), got.get("volts")))
    got = verdict("silicon")
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if 1e-12 * (math.exp(mid / 0.030) - 1) > 1e-3 else (mid, hi)
    check("... and the silicon one's voltage at 1 mA within 5 mV of its own", got["amperes"] == 1e-3 and abs(got["volts"] - lo) < 0.005,
          "%.4f %.4f" % (got["volts"], lo))
    got = verdict("blue")
    check("... and the blue LED, which the sweep does not take to 1 mA, is read at the highest of 100, 200 and 500 uA it reaches",
          got["amperes"] in (100e-6, 200e-6, 500e-6) and "does not reach 1 mA" in got["lines"][0], str(got.get("amperes")))

    # ---- capacitors, in their steady state under the sine
    for farads, within in ((22e-9, 0.35), (63.6e-9, 0.15), (100e-9, 0.10), (470e-9, 0.05), (1e-6, 0.05), (4.7e-6, 0.05), (10e-6, 0.08), (22e-6, 0.20)):
        for base in (True, False):
            got = verdict("c%g" % farads, base, farads=farads)
            check("a capacitor of %s%s: a capacitor, its value within %d %%" % (fnlink._eng(farads, "F"), "" if base else ", with no --base",
                                                                              round(100 * within)),
                  got["kind"] == "capacitor" and abs(got["farads"] / farads - 1) < within,
                  "%s %s loop %.1f mV" % (got["kind"], got.get("farads"), 1e3 * got["measure"]["loop"]))
    for farads in (100e-6, 1000e-6):
        got = verdict("c%g" % farads, farads=farads)
        check("a capacitor of %s: too large for 100 Hz and this resistor; it holds its voltage, and the tool says more than a "
              "value that is under it and over 20 uF" % fnlink._eng(farads, "F"),
              got["kind"] == "holds" and 20e-6 < got["at_least"] < farads, "%s %s" % (got["kind"], got.get("at_least")))
    got = verdict("c4n7", farads=4.7e-9)
    check("a capacitor of 4.7 nF moves the part's voltage by less than this can tell from none: open, not a wrong value",
          got["kind"] == "open", "%s loop %.1f mV" % (got["kind"], 1e3 * got["measure"]["loop"]))
    got = verdict("leaky", farads=1e-6, beside=2200.0)
    check("1 uF with 2.2 kohm across it: a capacitor within 10 %, and a second line with the resistance within 15 %",
          got["kind"] == "capacitor" and abs(got["farads"] / 1e-6 - 1) < 0.10 and len(got["lines"]) == 2
          and "across it would" in got["lines"][1], "%s %s" % (got.get("farads"), got["lines"][1:]))
    loops = [verdict(name)["measure"]["loop"] for name in ("r1000", "open", "silicon", "red", "r330")]
    check("parts with no memory leave under 10 mV between the sweep going up and coming down, and a capacitor of 63.6 nF over 50 mV",
          max(loops) < 0.010 and verdict("c6.36e-08")["measure"]["loop"] > 0.050,
          "%s %.1f" % ([round(1e3 * x, 1) for x in loops], 1e3 * verdict("c6.36e-08")["measure"]["loop"]))

    # ---- the command
    text = said(tmp / "c1e-06", "--ohms", OHMS, "--base", tmp / "same")
    check("the command on 1 uF: the records, one tone of 100 Hz, the up and down over the limit and a capacitor's line",
          "records      6 pairs" in text and "one tone of 100" in text and "it remembers" in text
          and "component    a capacitor of 1" in text and "CH2 against itself" in text, text)
    text = said(tmp / "r2200", "--ohms", OHMS)
    check("the command on 2.2 kohm with no --base: it says the channels are taken to agree, and a resistor's line",
          "the two channels taken to agree (no --base)" in text and "component    a resistor of 2." in text, text)
    out = io.StringIO()
    with redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = fnlink.main(["component", str(tmp / "silicon"), "--ohms", str(OHMS), "--base", str(tmp / "silicon")])
    check("a --base that is not one signal on both channels is refused, as `curve` refuses it",
          rc != 0 and "not the same signal on both channels" in out.getvalue() and "component  " not in out.getvalue(),
          "%s %s" % (rc, out.getvalue()[:200]))

# ---- the captures of real parts that this repository keeps (2026-12-01 and 2026-12-02, one unit)
S = ROOT / "sessions"
REAL = (("2026-12-01_curve/led", "2026-12-01_curve/same_signal", "knee", 3),
        ("2026-12-01_curve/1n4148", "2026-12-01_curve/diodes_same_signal", "knee", 1),
        ("2026-12-01_curve/1n4007", "2026-12-01_curve/diodes_same_signal", "knee", 1),
        ("2026-12-02_junctions/scope/1n4148_first", "2026-12-02_junctions/scope/same_signal", "knee", 1),
        ("2026-12-02_junctions/scope/1n4148_last", "2026-12-02_junctions/scope/same_signal", "knee", 1),
        ("2026-12-02_junctions/scope/1n5408", "2026-12-02_junctions/scope/same_signal", "knee", 1),
        ("2026-12-02_junctions/scope/6a6", "2026-12-02_junctions/scope/same_signal", "knee", 1),
        ("2026-12-02_junctions/scope/bc547b", "2026-12-02_junctions/scope/same_signal", "knee", 1),
        ("2026-12-02_junctions/scope/bc517", "2026-12-02_junctions/scope/same_signal", "knee", 2),
        ("2026-12-01_curve/same_signal", "2026-12-01_curve/diodes_same_signal", "open", None),
        ("2026-12-02_junctions/scope/same_signal", "2026-12-01_curve/same_signal", "open", None))
real = {}
for folder, base, kind, family in REAL:
    for with_base in (True, False):
        got = fnlink.component_verdict(S / folder, 995.9, fnlink.channel_match(S / base) if with_base else None)
        real[(folder, with_base)] = got
        check("kept: %s%s is %s%s" % (folder, "" if with_base else ", with no --base", kind, "" if family is None else " of family %d" % family),
              got["kind"] == kind and got.get("family") == family, "%s %s %s" % (got["kind"], got.get("family"), got.get("volts")))
loops = [1e3 * got["measure"]["loop"] for got in real.values()]
check("kept: those eleven captures, parts with no memory, leave 3.9 to 8.9 mV between the sweep going up and coming down",
      3.8 < min(loops) and max(loops) < 9.0, "%.1f to %.1f" % (min(loops), max(loops)))
check("kept: the LED's 1.821 V and the 1N4148's 0.622 V at 1 mA, as `curve` gives them",
      abs(real[("2026-12-01_curve/led", True)]["volts"] - 1.821) < 0.0006 and abs(real[("2026-12-01_curve/1n4148", True)]["volts"] - 0.622) < 0.0006)
# the electrolytic of 2026-12-01, 104.9 to 105.0 uF on a Brymen BM869s, behind the same resistor, with tables of several tones
for folder, base, low, high in (("odd_tones_rc", None, 104e-6, 108e-6), ("odd_tones_rc", "odd_tones_same", 103e-6, 107e-6),
                                ("sum_tones_rc", "sum_tones_same", 104e-6, 112e-6)):
    got = fnlink.component_verdict(S / "2026-12-01_low_frequency" / folder, 995.9,
                                   fnlink.channel_match(S / "2026-12-01_low_frequency" / base) if base else None)
    check("kept: the capacitor that a Brymen read as 105 uF, in %s%s: a capacitor between %s and %s, with no tone to go by" % (
        folder, " against %s" % base if base else "", fnlink._eng(low, "F"), fnlink._eng(high, "F")),
        got["kind"] == "capacitor" and low < got["farads"] < high and got["measure"]["tone"] is None, "%s %s" % (got["kind"], got.get("farads")))
got = fnlink.component_verdict(S / "2026-12-01_response" / "rc_1k_104", 995.9)
check("kept: the 63.6 nF capacitor under seven tones at 80 us a sample: it remembers, and no value is given for it",
      got["kind"] == "memory" and "farads" not in got and got["measure"]["loop"] > 0.1, "%s %s" % (got["kind"], got["lines"]))
for folder in ("2026-12-01_response/same_signal", "2026-12-01_low_frequency/odd_tones_same"):
    got = fnlink.component_verdict(S / folder, 995.9)
    check("kept: both probes on one point under several tones (%s): open" % folder, got["kind"] == "open",
          "%s loop %.1f mV" % (got["kind"], 1e3 * got["measure"]["loop"]))

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
