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
            seen = ohms * 1e6 / (ohms + 1e6)                 # with CH2's megohm across it
            got = verdict("r%d" % ohms, base, part=lambda v, r=seen: v * r / (r + OHMS))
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
        got = verdict("r1m", base, part=lambda v: v * 5e5 / (5e5 + OHMS))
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

    # ---- what was added on 2026-12-11: the series' values, the junction's size, the best frequency, both ways round
    got = verdict("r2200")
    check("a resistor of 2.2 kohm: 2.2 kohm is the nearest of the E24 series, and the series' values it lists are the ones between "
          "the two ends it gives", got["e24"] == fnlink.e24_between(got["low"], got["high"]) and 2200.0 in got["e24"]
          and "2.2kohm is the nearest" in got["lines"][1] and 2 <= len(got["e24"]) <= 4, str(got["e24"]))
    check("the E24 series between two values: 4.7 and 5.1 kohm from 4.38 to 5.32 kohm, 330 ohm alone from 320 to 350, none from "
          "5.2 to 5.5 kohm", fnlink.e24_between(4380, 5320) == [4700.0, 5100.0] and fnlink.e24_between(320, 350) == [330.0]
          and fnlink.e24_between(5200, 5500) == [])
    got = verdict("r10000")
    check("10 kohm with CH2's megohm across it reads within 3 %: the megohm is taken off", abs(got["ohms"] / 10000 - 1) < 0.03,
          "%.0f" % got["ohms"])
    sizes = {name: (verdict(name).get("size"), verdict(name, False).get("size")) for name in ("silicon", "rectifier")}
    check("a silicon junction's size is told with --base only: small for the one of 0.62 V at 1 mA, and not small for the one of "
          "0.48 V", sizes["silicon"] == ("small", None) and sizes["rectifier"][0] in ("medium", "large") and sizes["rectifier"][1] is None,
          str(sizes))
    best = {name: verdict(name).get("best_hertz") for name in ("c1e-06", "c1e-07", "c2.2e-05", "c0.0001")}
    check("a capacitor read where its voltage is about 0.7 of the generator's has no other frequency proposed; 100 nF is sent up, "
          "to within a third of 1.6 kHz; 22 uF and the 100 uF it only bounds are sent down, to 10 Hz or less",
          best["c1e-06"] is None and 1000 <= best["c1e-07"] <= 2200 and best["c2.2e-05"] <= 10 and best["c0.0001"] == 10, str(best))
    check("the time base proposed puts about five divisions to a period: 2 ms at 100 Hz, 20 ms at 10 Hz, 200 us at 800 Hz",
          [fnlink.capacitor_advice(f) for f in (100, 10, 800, 0.2, 99999)] == [(100, 2e-3), (10, 2e-2), (800, 2e-4), (1, 0.2), (50000, 5e-6)],
          str([fnlink.capacitor_advice(f) for f in (100, 10, 800, 0.2, 99999)]))
    zener = junction(1e-22, 0.045)                               # a knee at about 2 V
    two = {"diode": ("silicon", "open"), "diode turned": ("open", "silicon"), "led": ("red", "open"), "zener": ("silicon", "zener"),
           "zener turned": ("zener", "silicon"), "back to back": ("red", "red"), "resistor": ("r2200", "r2200"), "nothing": ("open", "r1m"),
           "wire": ("short", "r10"), "capacitor": ("c1e-06", "c1e-06"), "polarised": ("c1e-06", "leaky"), "mixed": ("r2200", "silicon")}
    verdict("zener", part=zener)
    both = {name: fnlink.component_both(verdict(a), verdict(b)) for name, (a, b) in two.items()}
    check("both ways round: a junction one way and nothing the other is a diode, and it says which way it conducts; a silicon "
          "junction one way and a knee 0.3 V or more over it the other is a zener, whichever way it was placed first; the same "
          "knee both ways is two junctions back to back",
          [both[n]["kind"] for n in ("diode", "diode turned", "led", "zener", "zener turned", "back to back")]
          == ["diode", "diode", "diode", "zener", "zener", "knees"]
          and (both["diode"]["way"], both["diode turned"]["way"]) == ("as placed", "turned round")
          and both["led"]["family"] == 3 and both["diode"]["size"] == "small" and "its size" in both["diode"]["lines"][1]
          and (both["zener"]["way"], both["zener turned"]["way"]) == ("turned round", "as placed")
          and 1.8 < both["zener"]["volts"] < 2.2 and 0.55 < both["zener"]["forward"] < 0.7,
          str({n: (v["kind"], v.get("way"), v.get("volts")) for n, v in both.items()}))
    check("both ways round: a resistor is one resistor, nothing is nothing and no longer `or a diode the wrong way round`, a wire is "
          "a short, a capacitor is a capacitor, one that lets a steady current through one way only is said to have a polarity, "
          "and a part that is one kind of thing one way and another the other is left as its two verdicts",
          [both[n]["kind"] for n in ("resistor", "nothing", "wire", "capacitor", "polarised", "mixed")]
          == ["resistor", "open", "short", "capacitor", "capacitor", "two"]
          and abs(both["resistor"]["ohms"] / 2200 - 1) < 0.04 and "Not a diode" in both["nothing"]["lines"][0]
          and "leaks" not in both["capacitor"] and both["polarised"]["leaks"] == "turned round" and len(both["polarised"]["lines"]) == 2,
          str({n: (v["kind"], v["lines"]) for n, v in both.items() if n in ("polarised", "mixed")}))
    text = said(tmp / "silicon", "--ohms", OHMS, "--base", tmp / "same", "--reverse", tmp / "open")
    check("the command with --reverse: a line for the part as placed, one for it turned round, and the component's",
          text.count("\nas placed    a silicon junction") == 1 and text.count("\nturned round nothing flows") == 1
          and "\ncomponent    it conducts one way only, as placed: a silicon junction" in text, text)

    # ---- a part of three legs, from its six ways
    def three(prefix, **knees):
        """Six folders PREFIX_ab: a junction where `knees` has "ab", nothing elsewhere."""
        for way in fnlink.TRANSISTOR_WAYS:
            if not (tmp / ("%s_%s" % (prefix, way))).exists():
                write(tmp / ("%s_%s" % (prefix, way)), part=knees.get("w" + way, lambda v: v), seed=int(way))
        return fnlink.transistor_verdict({way: fnlink.component_verdict(tmp / ("%s_%s" % (prefix, way)), OHMS, match)
                                          for way in fnlink.TRANSISTOR_WAYS})

    be, bc, near = junction(1e-13, 0.0283), junction(1e-12, 0.0283), junction(1.3e-13, 0.0283)     # 0.652, 0.587 and 0.644 V at 1 mA
    npn = three("npn", w21=bc, w23=be)
    pnp = three("pnp", w12=bc, w32=be)
    check("three legs, an NPN with its base on leg 2: the two junctions from leg 2, nothing else; the lower junction's leg is the "
          "collector. A PNP: the two junctions to leg 2, and the same of its legs",
          (npn["kind"], npn["base"], npn["darlington"], npn["collector"], npn["emitter"]) == ("npn", "2", False, "1", "3")
          and (pnp["kind"], pnp["base"], pnp["collector"], pnp["emitter"]) == ("pnp", "2", "1", "3")
          and abs(npn["volts"]["3"] - 0.652) < 0.006 and abs(npn["volts"]["1"] - 0.587) < 0.006
          and "an NPN transistor, its base on leg 2" in npn["lines"][0] and "a PNP transistor, its base on leg 2" in pnp["lines"][0],
          str((npn, pnp)))
    close = three("close", w31=near, w32=be)
    check("three legs, the base on leg 3 and the two junctions 8 mV apart: an NPN, and which leg is the collector is not told",
          (close["kind"], close["base"], close["collector"], close["emitter"]) == ("npn", "3", None, None)
          and "is not told" in close["lines"][1], str(close))
    dar = three("dar", w13=junction(1e-12, 0.060), w12=bc)
    check("three legs, a Darlington with its base on leg 1: the leg behind two junctions is the emitter",
          (dar["kind"], dar["base"], dar["darlington"], dar["collector"], dar["emitter"]) == ("npn", "1", True, "2", "3")
          and "NPN Darlington" in dar["lines"][0], str(dar))
    lone, none, odd = three("lone", w31=be), three("none"), three("odd", w12=be, w23=be)
    res = fnlink.transistor_verdict(dict({way: verdict("open") for way in fnlink.TRANSISTOR_WAYS}, **{"12": verdict("r2200"), "21": verdict("r2200")}))
    check("three legs that are not a transistor: one junction alone is said to be one; nothing anywhere, two junctions with no "
          "leg in common and a resistor between two legs are not told as one",
          lone["kind"] == "junction" and "from leg 3 to leg 1" in lone["lines"][0] and "leg 2 makes no contact" in lone["lines"][0]
          and [v["kind"] for v in (none, odd, res)] == ["unknown"] * 3 and "no contact" in none["lines"][0]
          and "not two junctions with one leg in common" in odd["lines"][0] and "read as a resistor" in res["lines"][0],
          str([v["lines"] for v in (lone, none, odd, res)]))
    out = io.StringIO()
    with redirect_stdout(out), contextlib.redirect_stderr(out):
        rcs = (fnlink.main(["transistor", str(tmp / "npn"), "--ohms", str(OHMS), "--base", str(tmp / "same")]),
               fnlink.main(["transistor", str(tmp / "nowhere"), "--ohms", str(OHMS)]))
    text = out.getvalue()
    check("the command: a line for each of the six ways and the transistor's; with a folder missing it says which six it takes",
          rcs[0] == 0 and rcs[1] != 0 and text.count("\nleg ") == 6 and "leg 2 to 1   a knee, 0.58" in text and "leg 1 to 2   nothing flows" in text
          and "\ntransistor   an NPN transistor, its base on leg 2" in text and "it takes six captures" in text, text)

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

# ---- the bench of 2026-12-14: the same sine through a resistor of 330.62 ohm (a Brymen BM869s), then one of 9.9 kohm;
# LEDs of five colours, a 1N5819 and two zeners, the diodes both ways round
D = S / "2026-12-14_diodes"
diodes_base = fnlink.channel_match(D / "same_signal")
second_base = fnlink.channel_match(D / "second" / "same_signal")
large_base = fnlink.channel_match(D / "second" / "same_signal_10k")
diodes = {f.name: fnlink.component_verdict(f, 330.62, diodes_base) for f in D.iterdir()
          if f.is_dir() and f.name not in ("second", "third")}
diodes.update({f.name: fnlink.component_verdict(f, 9900.0 if f.name.endswith("_10k") else 330.62,
                                                large_base if f.name.endswith("_10k") else second_base)
               for f in (D / "second").iterdir() if f.is_dir() and f.name != "same_signal"})
seen = {name: (got["kind"], got.get("family"), round(got["volts"], 3) if "volts" in got else None, got.get("amperes"))
        for name, got in diodes.items()}
check("diodes: the red LED and the yellow one are of the row of red, orange and yellow by their 1.858 and 1.873 V at 1 mA, "
      "the green one of the row of blue, white and newer green by its 2.481 V, the 1N5819 a Schottky by its 0.215 V, the two "
      "zeners silicon junctions as placed by their 0.692 and 0.721 V",
      [seen[n] for n in ("led_red", "led_yellow", "led_green", "1n5819", "1n4729a", "1n4727a")]
      == [("knee", 3, 1.858, 1e-3), ("knee", 3, 1.873, 1e-3), ("knee", 4, 2.481, 1e-3), ("knee", 0, 0.215, 1e-3),
          ("knee", 1, 0.692, 1e-3), ("knee", 1, 0.721, 1e-3)], str(seen))
check("diodes: the white LED, whose current only begins in the last levels of the sweep (47 mV across the resistor over its "
      "top quarter, under what counts as a current), is a knee of that same row by its 2.817 V at 200 uA, not an open circuit",
      seen["led_white"] == ("knee", 4, 2.817, 200e-6) and "the sweep does not reach 1 mA" in diodes["led_white"]["lines"][0]
      and 0.04 < fnlink.component_top(diodes["led_white"]["points"], 330.62)[0] < fnlink.COMPONENT_OPEN_BASE,
      str(seen["led_white"]))
check("diodes: behind 9.9 kohm the blue, the white and the green LED reach 50 to 85 uA, and each is of the row of blue, white "
      "and newer green by its voltage at 50 uA: 2.430, 2.504 and 2.152 V",
      [seen[n] for n in ("led_blue_10k", "led_white_10k", "led_green_10k")]
      == [("knee", 4, 2.430, 50e-6), ("knee", 4, 2.504, 50e-6), ("knee", 4, 2.152, 50e-6)]
      and all(50e-6 < max(i for _, i, _ in diodes[n]["points"]) < 90e-6 for n in ("led_blue_10k", "led_white_10k", "led_green_10k")),
      str([seen[n] for n in ("led_blue_10k", "led_white_10k", "led_green_10k")]))
check("diodes: with no part behind 330 ohm and behind 9.9 kohm, with the 1N5819 turned round, and in the capture named for a "
      "blue LED behind 330 ohm, nothing flows",
      [seen[n][0] for n in ("same_signal", "same_signal_10k", "1n5819_reversed", "led_blue")] == ["open"] * 4
      and fnlink.component_verdict(D / "second" / "same_signal", 330.62)["kind"] == "open",
      str([seen[n] for n in ("same_signal", "same_signal_10k", "1n5819_reversed", "led_blue")]))
pairs = {name: fnlink.component_both(diodes[name], diodes[name + "_reversed"]) for name in ("1n4729a", "1n4727a", "1n5819")}
check("diodes, both ways round: the 1N4729A (3.6 V) and the 1N4727A (3 V) are zeners, a silicon junction one way and a knee "
      "the other, at 2.527 V at 500 uA and at 2.463 V at 1 mA; the 1N5819 conducts one way only and is a Schottky",
      pairs["1n4729a"]["kind"] == "zener" and pairs["1n4727a"]["kind"] == "zener"
      and seen["1n4729a_reversed"] == ("knee", 4, 2.527, 500e-6) and seen["1n4727a_reversed"] == ("knee", 4, 2.463, 1e-3)
      and pairs["1n5819"]["kind"] == "diode" and "a Schottky or a germanium diode" in pairs["1n5819"]["lines"][0],
      "%s %s %s" % ({n: p["kind"] for n, p in pairs.items()}, seen["1n4729a_reversed"], seen["1n4727a_reversed"]))
loops = [1e3 * got["measure"]["loop"] for got in diodes.values()]
check("diodes: the sixteen captures of the first two rounds leave 4.0 to 8.3 mV between the sweep going up and coming down",
      len(loops) == 16 and 3.9 < min(loops) and max(loops) < 8.3, "%d: %.2f to %.2f" % (len(loops), min(loops), max(loops)))
# the third round: the blue LED behind 330.62 ohm, and the three parts whose captures of the second round were not kept
third_base = fnlink.channel_match(D / "third" / "same_signal")
third = {f.name: fnlink.component_verdict(f, 330.62, third_base) for f in (D / "third").iterdir() if f.is_dir() and f.name != "same_signal"}
taken = {name: (got["kind"], got.get("family"), round(got["volts"], 3), got.get("amperes")) for name, got in third.items()}
check("third round: the 1N5817 and the BAT85 are Schottkys by their 0.232 and 0.281 V at 1 mA, the UF4007 a silicon junction "
      "by its 0.564 V, and the blue LED behind 330.62 ohm is of the row of blue, white and newer green by its 2.562 V at "
      "500 uA, with up to 828 uA through it",
      taken == {"1n5817": ("knee", 0, 0.232, 1e-3), "bat85": ("knee", 0, 0.281, 1e-3), "uf4007": ("knee", 1, 0.564, 1e-3),
                "led_blue": ("knee", 4, 2.562, 500e-6)}
      and 820e-6 < max(i for _, i, _ in third["led_blue"]["points"]) < 835e-6
      and fnlink.component_verdict(D / "third" / "same_signal", 330.62)["kind"] == "open", str(taken))
at = {name: [round(fnlink.curve_voltage_at(third[name]["points"], a), 3) for a in (50e-6, 100e-6, 200e-6, 500e-6)]
      for name in ("1n5817", "bat85", "uf4007", "led_blue")}
check("third round: the voltages of the write-up at 50, 100, 200 and 500 uA, and at 5 mA 0.324 V for the 1N5817 and 0.370 V "
      "for the BAT85",
      at == {"1n5817": [0.118, 0.144, 0.168, 0.203], "bat85": [0.180, 0.204, 0.232, 0.259],
             "uf4007": [0.406, 0.432, 0.469, 0.527], "led_blue": [2.443, 2.466, 2.489, 2.562]}
      and [round(fnlink.curve_voltage_at(third[n]["points"], 5e-3), 3) for n in ("1n5817", "bat85")] == [0.324, 0.370], str(at))
check("third round: the UF4007, a rectifier of 1 A, reads in the middle band of sizes, under the small diodes kept, and the "
      "line that says so names it beside the 1N5408; the two Schottkys and the LED get no size",
      third["uf4007"].get("size") == "medium" and "a UF4007 read 0.564 V" in third["uf4007"]["lines"][1]
      and "a 1N5408 read 0.569 V" in third["uf4007"]["lines"][1]
      and not any("size" in third[n] for n in ("1n5817", "bat85", "led_blue")), str(third["uf4007"]["lines"]))
loops = [1e3 * got["measure"]["loop"] for got in third.values()]
check("third round: the four captures leave 4.2 to 6.6 mV between the sweep going up and coming down",
      len(loops) == 4 and 4.1 < min(loops) and max(loops) < 6.6, "%d: %.2f to %.2f" % (len(loops), min(loops), max(loops)))
# the rows by the current the knee is read at
rows = {(amperes, volts): fnlink.component_family(volts, amperes) for amperes, volts in (
    (1e-3, 2.29), (1e-3, 2.30), (1e-3, 1.44), (1e-3, 1.45), (1e-3, 0.11), (1e-3, 0.12),
    (100e-6, 2.01), (100e-6, 2.03), (100e-6, 1.34), (100e-6, 1.36), (100e-6, 0.31), (100e-6, 0.33),
    (50e-6, 1.757), (50e-6, 2.125), (200e-6, 1.837), (200e-6, 2.208), (10e-6, 1.73), (10e-6, 1.75),
    (100e-6, 0.01), (100e-6, 0.03))}
check("rows: at 1 mA the bounds are the table's; a tenfold under it the first four are 0.1 V lower and the last 0.28 V lower, "
      "so that the yellow LED of 2026-12-14 is under it and the green one over it at 50 and at 200 uA as at 1 mA",
      list(rows.values()) == [3, 4, 2, 3, None, 0, 3, 4, 2, 3, 0, 1, 3, 4, 3, 4, 3, 4, None, 0], str(rows))
lowest = {ohms: min(fnlink.component_currents(ohms)) for ohms in (330.62, 995.9, 1999.0, 2000.0, 4999.0, 5000.0, 9900.0, 10000.0)}
check("rows: a current under 100 uA is read only where it is 0.1 V across the resistor: 50 uA from 2 kohm, 20 uA from 5 kohm, "
      "10 uA from 10 kohm, and none under 100 uA behind 330 ohm or 1 kohm",
      lowest == {330.62: 100e-6, 995.9: 100e-6, 1999.0: 100e-6, 2000.0: 50e-6, 4999.0: 50e-6, 5000.0: 20e-6, 9900.0: 20e-6,
                 10000.0: 10e-6} and seen["led_blue_10k"][3] == 50e-6, str(lowest))

# ---- the bench of 2026-12-11: a sine of 100 Hz through a resistor marked 2 kohm, its value not measured
B = S / "2026-12-11_component"
bench_base = fnlink.channel_match(B / "same_signal")
bench = {f.name: fnlink.component_verdict(f, 2000.0, bench_base) for f in B.iterdir() if f.is_dir() and f.name != "same_signal"}
bare = fnlink.component_verdict(B / "same_signal", 2000.0)
check("bench: with no part, nothing flows, in the reference alone and in a second capture against it; 1 Mohm is nothing to it",
      bare["kind"] == "open" and bench["nothing"]["kind"] == "open" and bench["r1m"]["kind"] == "open"
      and bench["nothing"]["at_least"] > 80e3, str((bare["kind"], bench["nothing"]["kind"], bench["r1m"]["kind"])))
check("bench: the resistors marked 330 ohm, 5K1 and 10 kohm are resistors of 326 ohm, 4.82 kohm and 9.32 kohm, each within 8 % of "
      "its marking and with its marking among the E24 values it lists",
      [bench[n]["kind"] for n in ("r330", "r5k1", "r10k")] == ["resistor"] * 3
      and [round(bench[n]["ohms"]) for n in ("r330", "r5k1", "r10k")] == [326, 4818, 9324]
      and all(abs(bench[n]["ohms"] / marked - 1) < 0.08 and float(marked) in bench[n]["e24"]
              for n, marked in (("r330", 330), ("r5k1", 5100), ("r10k", 10000))),
      str({n: (bench[n]["kind"], bench[n].get("ohms"), bench[n].get("e24")) for n in ("r330", "r5k1", "r10k")}))
check("bench: the ceramic marked 104 is a capacitor of 101 nF (99.5 to 105 over the pairs), and a higher frequency is proposed for it",
      bench["c104"]["kind"] == "capacitor" and abs(bench["c104"]["farads"] - 101e-9) < 1e-9 and 99e-9 < bench["c104"]["low"]
      and bench["c104"]["high"] < 106e-9 and 500 <= bench["c104"]["best_hertz"] <= 1000,
      str({k: v for k, v in bench["c104"].items() if k in ("kind", "farads", "low", "high", "best_hertz")}))
first, second = bench["c2u2_first"], bench["c2u2_second"]
check("bench: the electrolytic marked 2.2 uF, in the capture where the generator's end of the resistor only swings to 1.68 V: a "
      "capacitor of 2.09 uF; put back and captured again with the whole 3 V, 2.24 uF (2.23 to 2.24 over the pairs); no other "
      "frequency is proposed for either",
      first["kind"] == "capacitor" and abs(first["farads"] - 2.09e-6) < 0.01e-6 and first["measure"]["generator"][1] < 1.7
      and second["kind"] == "capacitor" and abs(second["farads"] - 2.24e-6) < 0.01e-6 and second["measure"]["generator"][1] > 2.9
      and 2.22e-6 < second["low"] <= second["high"] < 2.25e-6 and "best_hertz" not in first and "best_hertz" not in second,
      str({k: (first[k], second[k]) for k in ("kind", "farads", "low", "high")}))
check("bench: the 1N4148 is a small silicon junction of 0.629 V at 1 mA; turned round, nothing flows; the two together are a diode "
      "that conducts as placed; the red LED is of the LEDs' first row, read at 500 uA because the sweep stops at 0.6 mA",
      (bench["1n4148"]["kind"], bench["1n4148"]["family"], bench["1n4148"]["size"]) == ("knee", 1, "small")
      and abs(bench["1n4148"]["volts"] - 0.629) < 0.0006 and bench["1n4148_reversed"]["kind"] == "open"
      and fnlink.component_both(bench["1n4148"], bench["1n4148_reversed"])["kind"] == "diode"
      and fnlink.component_both(bench["1n4148_reversed"], bench["1n4148"])["way"] == "turned round"
      and (bench["led_red"]["kind"], bench["led_red"]["family"], bench["led_red"]["amperes"]) == ("knee", 3, 500e-6)
      and abs(bench["led_red"]["volts"] - 1.796) < 0.0006,
      str({n: (bench[n]["kind"], bench[n].get("family"), bench[n].get("volts")) for n in ("1n4148", "1n4148_reversed", "led_red")}))
loops = {n: 1e3 * v["measure"]["loop"] for n, v in bench.items()}
check("bench: the eight captures of parts with no memory leave 4.2 to 8.2 mV between the sweep going up and coming down, and the two "
      "capacitors 261, 389 and, in the second capture of the electrolytic, 611 mV",
      all(4.1 < loops[n] < 8.2 for n in ("nothing", "r1m", "r330", "r5k1", "r10k", "1n4148", "1n4148_reversed", "led_red"))
      and [round(loops[n]) for n in ("c104", "c2u2_first", "c2u2_second")] == [261, 389, 611], str({n: round(v, 1) for n, v in loops.items()}))
LOGS = {f.stem: f.read_text() for f in B.glob("*.txt")}
check("bench: the generator, started with its output off and switched on with the key, plays 2.99 V peak to peak on CH1 with "
      "the clip on the probe, before and after switching it off and on again; `display xy` and `display yt` each order five keys "
      "and end in what they were asked; and with the screen in X-Y `scope` gets no record in its ten seconds",
      LOGS["generator_direct"].count("Vpp 2.99V") + LOGS["generator_direct"].count("Vpp 3V") == 4
      and "byte0 0" in LOGS["generator_direct"] and LOGS["generator_direct"].count("byte0 1") == 3
      and all("keys         5 of the instrument's own: menu ok ok menu menu" in LOGS[n] for n in ("display_xy", "display_yt"))
      and LOGS["display_xy"].rstrip().endswith("ff0001000000") and LOGS["display_yt"].rstrip().endswith("ff0000000000")
      and "display      X-Y\n" in LOGS["display_xy"] and "display      Y-T\n" in LOGS["display_yt"]
      and "link         0 copied and 0 skipped while this ran" in LOGS["scope_in_xy"], LOGS["generator_direct"])

# ---- four transistors of the owner's, six ways each, 2026-12-11: the same sine through the same resistor marked 2 kohm
T = S / "2026-12-11_transistors"
t_base = fnlink.channel_match(T / "same_signal")
parts = {}
for name in ("bc547b", "bc557b", "bc517", "bc516", "bc547b_no_contact"):
    ways = {way: fnlink.component_verdict(T / ("%s_%s" % (name, way)), 2000.0, t_base) for way in fnlink.TRANSISTOR_WAYS}
    parts[name] = (fnlink.transistor_verdict(ways), ways)
told = {name: tuple(v[0].get(k) for k in ("kind", "base", "darlington", "collector", "emitter")) for name, v in parts.items()}
check("bench: a BC547B is an NPN and a BC557B a PNP, each with its base on leg 2 and its collector not told (their two junctions "
      "are 11 and 2 mV apart); a BC517 is an NPN Darlington and a BC516 a PNP one, base on leg 2, collector on leg 1 and emitter "
      "on leg 3",
      told["bc547b"] == ("npn", "2", False, None, None) and told["bc557b"] == ("pnp", "2", False, None, None)
      and told["bc517"] == ("npn", "2", True, "1", "3") and told["bc516"] == ("pnp", "2", True, "1", "3")
      and [round(1e3 * abs(parts[n][0]["volts"]["1"] - parts[n][0]["volts"]["3"])) for n in ("bc547b", "bc557b")] == [11, 2], str(told))
junctions = {name: {leg: round(v, 3) for leg, v in parts[name][0]["volts"].items()} for name in ("bc547b", "bc557b", "bc517", "bc516")}
check("bench: the junctions read 0.702 and 0.713 V at 1 mA in the BC547B, 0.715 and 0.717 V in the BC557B, 0.715 and 0.703 V on "
      "the collector's side of the two Darlingtons and 1.273 and 1.257 V at 500 uA on the emitter's; and in every one of the "
      "four the other four ways are nothing",
      junctions == {"bc547b": {"1": 0.702, "3": 0.713}, "bc557b": {"1": 0.715, "3": 0.717}, "bc517": {"1": 0.715, "3": 1.273},
                    "bc516": {"1": 0.703, "3": 1.257}}
      and all(sorted(v["kind"] for v in parts[n][1].values()) == ["knee"] * 2 + ["open"] * 4 for n in junctions)
      and all(parts[n][1][way]["amperes"] == 500e-6 for n, way in (("bc517", "23"), ("bc516", "32"))), str(junctions))
lost = parts["bc547b_no_contact"]
check("bench: the first try of the BC547B, whose third leg made no contact: one junction, from leg 2 to leg 1, and the tool says "
      "that leg 3 conducts to neither and may make no contact",
      lost[0]["kind"] == "junction" and lost[0]["third"] == "3" and "leg 3 makes no contact" in lost[0]["lines"][0]
      and sorted(v["kind"] for v in lost[1].values()) == ["knee"] + ["open"] * 5 and abs(lost[1]["21"]["volts"] - 0.699) < 0.0006,
      str(lost[0]["lines"]))

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
