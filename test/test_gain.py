#!/usr/bin/env python3
"""Checks of `fnlink.py gain` on built records of transistors of known gain: a sine on CH1, and on CH2 the base
in one folder and the collector in another, the two channels made to differ as the instrument's do."""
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
RB, RC, PROBE = 100e3, 330.62, 1e6
HERTZ, PERIOD, SWING = 100.0, 80e-6, 1.48
GAIN, OFFSET = 0.9928, -0.0171                              # CH2 against CH1, as a capture of 2026-12-01 had them
NVT = 0.026


def solve(f, lo: float, hi: float) -> float:
    """Where the rising f crosses zero between lo and hi."""
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if f(mid) > 0 else (mid, hi)
    return (lo + hi) / 2


class Transistor:
    """A transistor behind RB and RC: its base takes `leak` (exp(Vbe / (junctions NVT)) - 1) amperes, its collector
    `beta` times that (beta may be a function of the base current) until `floor` volts are left on it."""

    def __init__(self, beta, leak: float = 2e-17, junctions: int = 1, floor: float = 0.1, rb: float = RB, rc: float = RC):
        self.beta = beta if callable(beta) else (lambda ib: beta)
        self.leak, self.nvt, self.floor, self.rb, self.rc = leak, junctions * NVT, floor, rb, rc

    def base(self, vbe: float) -> float:
        return self.leak * (math.exp(min(vbe / self.nvt, 200.0)) - 1)

    def vbe(self, drive: float, probe: bool) -> float:
        """Base to emitter with `drive` volts across the resistor and the junction in series; with CH2's megohm
        across the junction (an NPN's base capture) when `probe`."""
        if drive <= 0:
            return 0.0
        return solve(lambda v: v + self.rb * (self.base(v) + (v / PROBE if probe else 0.0)) - drive, 0.0, drive)

    def vce(self, drive: float, vbe: float, probe: bool) -> float:
        """Collector to emitter with `drive` volts across the collector's resistor and the transistor."""
        ib = self.base(vbe)
        left = (drive - self.rc * self.beta(ib) * ib) / (1 + (self.rc / PROBE if probe else 0.0))
        return min(drive, max(self.floor if drive > self.floor else drive, left))

    # what CH2 reads in each capture, from the generator's voltage
    def npn_base(self, vg: float) -> float:
        return self.vbe(vg, True)

    def npn_collector(self, vg: float) -> float:
        return self.vce(vg, self.vbe(vg, False), True)

    def pnp_base(self, vg: float) -> float:
        # the base's resistor to ground, CH2's megohm across the resistor
        beside = self.rb * PROBE / (self.rb + PROBE)
        veb = solve(lambda v: v + beside * self.base(v) - vg, 0.0, vg) if vg > 0 else 0.0
        return vg - veb

    def pnp_collector(self, vg: float) -> float:
        veb = solve(lambda v: v + self.rb * self.base(v) - vg, 0.0, vg) if vg > 0 else 0.0
        ib = self.base(veb)
        beside = self.rc * PROBE / (self.rc + PROBE)
        return min(max(0.0, vg - self.floor), beside * self.beta(ib) * ib)


def write(folder: Path, part, pairs: int = 6, seed: int = 2, swing: float = SWING) -> None:
    """Records of a sine of HERTZ on CH1 and, on CH2, what `part` gives from the generator's voltage."""
    folder.mkdir()
    rng = random.Random(seed)
    for n in range(pairs):
        phase = rng.random() * 2 * math.pi
        v1 = [swing + 0.02 + swing * math.sin(2 * math.pi * HERTZ * PERIOD * i + phase) for i in range(1023)]
        v2 = [part(v) for v in v1]
        d1 = bytes([0] + [min(255, max(0, round(137 + v * 25 + rng.gauss(0, 0.4)))) for v in v1])
        d2 = bytes([0] + [min(255, max(0, round(82 + (GAIN * v + OFFSET) * 25 + rng.gauss(0, 0.4)))) for v in v2])
        (folder / ("scope_%06d_ch1_t%d.bin" % (2 * n, 1000 + 100 * n))).write_bytes(STATE + d1)
        (folder / ("scope_%06d_ch2_t%d.bin" % (2 * n + 1, 1001 + 100 * n))).write_bytes(STATE + d2)


def said(*words) -> str:
    out = io.StringIO()
    with redirect_stdout(out):
        rc = fnlink.main(["gain"] + [str(w) for w in words])
    return out.getvalue() if rc == 0 else "rc=%d\n%s" % (rc, out.getvalue())


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    write(tmp / "same", lambda v: v, seed=9)
    match = fnlink.channel_match(tmp / "same")

    def built(name: str, part: Transistor, pnp: bool = False, seed: int = 2):
        write(tmp / (name + "_b"), part.pnp_base if pnp else part.npn_base, seed=seed)
        write(tmp / (name + "_c"), part.pnp_collector if pnp else part.npn_collector, seed=seed + 1)
        points, _ = fnlink.gain_points(tmp / (name + "_b"), tmp / (name + "_c"), part.rb, part.rc, match, pnp)
        return fnlink.gain_verdict(points, part.rb, part.rc), points

    # ---- an NPN of gain 100: it does not saturate, and the gain is its own at each current reached
    got, points = built("n100", Transistor(100))
    gains = {a: g for a, g, _, _ in got.get("at", [])}
    check("an NPN of gain 100 behind 100 kohm and 330.62 ohm: a gain within 4 % of 100 at 500 uA, 1 mA and 2 mA, the sweep "
          "ending not saturated near 2.3 mA",
          got["kind"] == "gain" and sorted(gains) == [100e-6, 200e-6, 500e-6, 1e-3, 2e-3][-len(gains):] and 2e-3 in gains
          and all(abs(gains[a] / 100 - 1) < 0.04 for a in (500e-6, 1e-3, 2e-3)) and not got["saturates"]
          and 2.1e-3 < got["active"][1] < 2.5e-3 and "not saturated" in got["lines"][-1], str(got.get("at")) + str(got["lines"][-1:]))
    check("the same: its top's gain is within 4 % too, and the base current at 1 mA is 10 uA within 4 %",
          got["kind"] == "gain" and abs(got["top"] / 100 - 1) < 0.04
          and abs([b for a, _, b, _ in got["at"] if a == 1e-3][0] / 10e-6 - 1) < 0.04, str(got.get("top")))
    # ---- an NPN of gain 450: over the resistors' ratio of 302 it is saturated all along; behind 100 ohm it is read
    got, points = built("n450", Transistor(450))
    check("an NPN of gain 450 with the same resistors, whose ratio is 302: saturated wherever it conducts, its gain said to be "
          "over a number between 302 and 450, and the ratio named as what it must be under",
          got["kind"] == "saturated" and 302 < got["over"] < 450 and "saturated wherever" in got["lines"][0]
          and "302 here" in got["lines"][-1], "%s %s %s" % (got["kind"], got.get("over"), got["lines"][-1:]))
    least = {a: (ratio, under) for a, ratio, _, under in got.get("at least", [])}
    check("the same: at 2 and 5 mA through the collector it gives what the gain is over there, between 302 and 450, with the "
          "collector under the base at both, and a line for each",
          sorted(least)[-2:] == [2e-3, 5e-3] and all(302 < least[a][0] < 450 and least[a][1] > 0 for a in (2e-3, 5e-3))
          and sum(line.startswith("over ") for line in got["lines"]) == len(least), str(least))
    got, points = built("n450_100", Transistor(450, rc=100.0), seed=11)
    gains = {a: g for a, g, _, _ in got.get("at", [])}
    check("the same transistor behind 100 kohm and 100 ohm, a ratio of 1000: within 6 % of 450 at 2, 5 and 10 mA, not saturated",
          got["kind"] == "gain" and all(abs(gains.get(a, 0) / 450 - 1) < 0.06 for a in (2e-3, 5e-3, 10e-3)) and not got["saturates"],
          str(got.get("at")) + str(got["lines"][-1:]))
    # ---- a gain that grows with the current is read as it is at each, and up to where it passes the ratio
    grows = Transistor(lambda ib: 150 * (1 + ib / 20e-6))
    got, points = built("grows", grows)
    wanted = {}
    for a in (1e-3, 2e-3, 5e-3):
        ib = solve(lambda b: grows.beta(b) * b - a, 0.0, 50e-6)
        wanted[a] = a / ib
    gains = {a: g for a, g, _, _ in got.get("at", [])}
    check("a gain that grows from 150 with the base current: %s at 1, 2 and 5 mA, each read within 5 %%; at 500 uA the base's "
          "resistor drops under 0.25 V and nothing is given" % ", ".join("%.0f" % wanted[a] for a in sorted(wanted)),
        got["kind"] == "gain" and all(a in gains and abs(gains[a] / wanted[a] - 1) < 0.05 for a in wanted) and 500e-6 not in gains,
        "%s against %s" % (gains, wanted))
    check("the same passes the ratio of 302 near 6 mA, 20 uA into the base: read up to there, saturated over it, and said so "
          "with the ratio",
          got["kind"] == "gain" and got["saturates"] and 5.3e-3 < got["active"][1] < 6.6e-3 and "302, and it is saturated" in got["lines"][-1]
          and 270 < got["top"] < 310, "%s %s %s" % (got.get("active"), got.get("top"), got["lines"][-1:]))
    # ---- a PNP, wired as one
    got, points = built("p250", Transistor(250), pnp=True)
    gains = {a: g for a, g, _, _ in got.get("at", [])}
    check("a PNP of gain 250, its emitter on the generator and each resistor to ground, read with --pnp: within 5 % of 250 at "
          "1, 2 and 5 mA", got["kind"] == "gain" and all(abs(gains.get(a, 0) / 250 - 1) < 0.05 for a in (1e-3, 2e-3, 5e-3)),
          str(got.get("at")) + str(got["lines"][:1]))
    # ---- the wrong kind either way, and no transistor
    wrong = fnlink.gain_verdict(fnlink.gain_points(tmp / "p250_b", tmp / "p250_c", RB, RC, match, False)[0], RB, RC)
    other = fnlink.gain_verdict(fnlink.gain_points(tmp / "n100_b", tmp / "n100_c", RB, RC, match, True)[0], RB, RC)
    check("a PNP's captures read as an NPN's, and an NPN's read with --pnp: no gain is given, and it says that CH2 was not on "
          "a base that conducts and names --pnp",
          wrong["kind"] == other["kind"] == "not a base" and "--pnp" in wrong["lines"][0] and "--pnp" in other["lines"][0],
          "%s %s" % (wrong["kind"], other["kind"]))
    write(tmp / "none_b", lambda v: v * PROBE / (PROBE + RB))
    write(tmp / "none_c", lambda v: v * PROBE / (PROBE + RC), seed=4)
    none = fnlink.gain_verdict(fnlink.gain_points(tmp / "none_b", tmp / "none_c", RB, RC, match)[0], RB, RC)
    check("no transistor between the resistors: CH2's megohm drops 0.27 V across the 100 kohm at the sweep's top, and that is "
          "not taken for a base current: no base current, no gain",
          none["kind"] == "no base" and "no base current" in none["lines"][0], "%s %s" % (none["kind"], none["lines"]))
    # ---- a collector that takes nothing: bounded
    open_c = fnlink.gain_verdict(fnlink.gain_points(tmp / "n100_b", tmp / "none_c", RB, RC, match)[0], RB, RC)
    check("a base that conducts and a collector through which nothing flows: a gain under 14 (0.1 V across 330.62 ohm for "
          "23 uA into the base), or the leg is not the collector",
          open_c["kind"] == "no collector" and 12 < open_c["under"] < 14 and "not the collector" in open_c["lines"][0],
          "%s %s" % (open_c["kind"], open_c.get("under")))
    # ---- a Darlington saturates at once behind these resistors: a bound, and what to change
    got, points = built("darlington", Transistor(20000, leak=2e-17, junctions=2, floor=0.75))
    check("a Darlington of gain 20000 behind the same resistors is saturated wherever it conducts: no gain is given, it is said "
          "to be over what the collector's resistor lets through (some hundreds), and a change of resistor is proposed",
          got["kind"] == "saturated" and 150 < got["over"] < 20000 and "saturated wherever" in got["lines"][0]
          and "larger one to the base" in got["lines"][-1], "%s %s" % (got["kind"], got.get("over")))
    got, points = built("darlington_1m", Transistor(20000, leak=2e-17, junctions=2, floor=0.75, rb=10e6, rc=100.0), seed=6)
    check("the same Darlington behind 10 Mohm and 100 ohm conducts with CH2's megohm on its base taking most of the resistor's "
          "current: it is not read as a gain of the transistor's (no base current, or not a base)",
          got["kind"] in ("no base", "not a base"), "%s %s" % (got["kind"], got["lines"][:1]))
    # ---- CH2's megohm on the collector, where the collector's resistor is large enough for it to count
    for name, pnp in (("an NPN", False), ("a PNP", True)):
        got, points = built("small_%d" % pnp, Transistor(5, rb=1e6, rc=100e3), pnp=pnp, seed=20)
        check("%s of gain 5 behind 1 Mohm and 100 kohm, where CH2's megohm on the collector carries a sixth of the collector's "
              "resistor's current: its gain at the sweep's top within 4 %% of 5, no round current being reached" % name,
              got["kind"] == "gain" and not got["at"] and abs(got["top"] / 5 - 1) < 0.04 and "none of the round" in got["lines"][0],
              "%s %s" % (got.get("top"), got["lines"][:1]))
    # ---- levels of CH1 that only one of the two captures has are left out
    write(tmp / "low_b", Transistor(100).npn_base, seed=30, swing=1.2)
    points, _ = fnlink.gain_points(tmp / "low_b", tmp / "n100_c", RB, RC, match)
    got = fnlink.gain_verdict(points, RB, RC)
    gains = {a: g for a, g, _, _ in got.get("at", [])}
    check("the base captured with a sine of 2.4 V and the collector with one of 3 V: only the levels both have are read, up to "
          "2.45 V on the generator, and the gain of 100 is within 4 % at 1 mA",
          2.3 < max(p["generator"] for p in points) < 2.5 and got["kind"] == "gain" and abs(gains.get(1e-3, 0) / 100 - 1) < 0.04,
          "%s %s" % (max(p["generator"] for p in points), gains))
    # ---- a resistance in the emitter's own path: the gain is the same, and the resistance is said
    def with_path(beta: float, ohms: float):
        """What CH2 reads on the base and on the collector of an NPN with `ohms` between its emitter and ground."""
        nvt, leak = NVT, 2e-17

        def base_current(vg: float, probe: bool) -> float:
            def left(ib: float) -> float:
                vb = nvt * math.log(ib / leak + 1) + ohms * (beta + 1) * ib
                return vb + RB * (ib + (vb / PROBE if probe else 0.0)) - vg
            return solve(left, 0.0, max(vg, 0.0) / RB) if vg > 0 else 0.0

        def on_base(vg: float) -> float:
            ib = base_current(vg, True)
            return nvt * math.log(ib / leak + 1) + ohms * (beta + 1) * ib

        def on_collector(vg: float) -> float:
            return (vg - RC * beta * base_current(vg, False)) / (1 + RC / PROBE)
        return on_base, on_collector

    paths = {}
    for ohms in (0.0, 5.0, 47.0):
        on_base, on_collector = with_path(100, ohms)
        write(tmp / ("path%d_b" % ohms), on_base, seed=40)
        write(tmp / ("path%d_c" % ohms), on_collector, seed=41)
        points, _ = fnlink.gain_points(tmp / ("path%d_b" % ohms), tmp / ("path%d_c" % ohms), RB, RC, match)
        got = fnlink.gain_verdict(points, RB, RC)
        paths[ohms] = (got["kind"], {a: g for a, g, _, _ in got.get("at", [])}.get(1e-3, 0), fnlink.gain_path(points))
    check("47 ohm between the emitter and ground: the gain of 100 at 1 mA is within 4 % as with none, and the resistance is "
          "given as 38 to 56 ohm; with none and with 5 ohm no resistance is given",
          all(kind == "gain" and abs(g / 100 - 1) < 0.04 for kind, g, _ in paths.values())
          and paths[0.0][2] is None and paths[5.0][2] is None and paths[47.0][2] is not None and 38 < paths[47.0][2] < 56, str(paths))
    text = said(tmp / "path47_b", tmp / "path47_c", "--rb", RB, "--rc", RC, "--base", tmp / "same")
    plain = said(tmp / "n100_b", tmp / "n100_c", "--rb", RB, "--rc", RC, "--base", tmp / "same")
    check("the command says it in a line of its own, `emitter`, and that the gain does not go by it; with none it has no such line",
          "\nemitter      " in text and "The gain does not go by it" in text and "emitter      " not in plain, text[-260:])
    # ---- the two folders exchanged
    text = said(tmp / "n100_c", tmp / "n100_b", "--rb", RB, "--rc", RC, "--base", tmp / "same")
    check("an NPN's two folders exchanged are refused: with the transistor off CH2 reads 0.91 of the generator behind the "
          "base's resistor and all of it behind the collector's, and here it is the other way about",
          text.startswith("rc=") or "look exchanged" in text, text[:200])
    # ---- 1 Mohm and 2 kohm, a ratio of 500: small currents, CH2's megohm as large as the base's resistor
    for name, pnp in (("an NPN", False), ("a PNP", True)):
        got, points = built("large_%d" % pnp, Transistor(290, rb=1e6, rc=2000.0), pnp=pnp, seed=50)
        gains = {a: g for a, g, _, _ in got.get("at", [])}
        check("%s of gain 290 behind 1 Mohm and 2 kohm: within 5 %% of 290 at 500 uA through the collector, not saturated, "
              "the sweep's top under 1 mA" % name,
              got["kind"] == "gain" and abs(gains.get(500e-6, 0) / 290 - 1) < 0.05 and not got["saturates"] and got["active"][1] < 1e-3,
              "%s %s" % (gains, got["lines"][-1:]))
    # ---- with no --base the two channels' difference is in the gain
    bare = fnlink.gain_verdict(fnlink.gain_points(tmp / "n100_b", tmp / "n100_c", RB, RC, None)[0], RB, RC)
    worse = {a: g for a, g, _, _ in bare.get("at", [])}
    check("with no --base the gain of 100 reads 16 % high at 1 mA and 7 % high at 2 mA: the two channels' difference is a "
          "larger part of a small drop", bare["kind"] == "gain" and 1.10 < worse.get(1e-3, 0) / 100 < 1.20
          and 1.03 < worse.get(2e-3, 0) / 100 < 1.11, str(worse))
    # ---- the command
    text = said(tmp / "n100_b", tmp / "n100_c", "--rb", RB, "--rc", RC, "--base", tmp / "same", "--csv", tmp / "out.csv")
    check("the command prints the circuit, the sweep's top and a line for each current, the first under `gain`",
          "an NPN, its emitter on ground: 100kohm to the base, 331ohm to the collector" in text
          and "\ngain         " in text and "at 1mA through the collector" in text and "csv          " in text, text)
    rows = (tmp / "out.csv").read_text().splitlines()
    check("--csv writes a header and a row for each level", rows[0] == "generator,vbe,ib,vce,ic,samples" and len(rows) > 40
          and all(len(r.split(",")) == 6 for r in rows), rows[0])
    text = said(tmp / "n100_b", tmp / "n100_c", "--rb", 0, "--rc", RC)
    check("a resistor of zero is refused", text.startswith("rc=") or "--rb and --rc" in text, text[:80])
    write(tmp / "still", lambda v: 0.65)
    for name in sorted((tmp / "still").glob("*_ch1_*")):
        name.write_bytes(STATE + bytes([0] + [140] * 1023))
    text = said(tmp / "still", tmp / "n100_c", "--rb", RB, "--rc", RC)
    check("a capture in which CH1 does not sweep is refused", text.startswith("rc=") or "does not sweep" in text, text[:120])

# ---- the bench of 2026-12-14: one BC547B behind 99.77 kohm and 330.62 ohm (a Brymen BM869s), as placed and turned
B = ROOT / "sessions" / "2026-12-14_gain"
bench = fnlink.channel_match(B / "same_signal")
RB_BENCH = 99770.0
points, _ = fnlink.gain_points(B / "bc547b_b", B / "bc547b_c", RB_BENCH, RC, bench)
got = fnlink.gain_verdict(points, RB_BENCH, RC)
least = {a: (ratio, under) for a, ratio, _, under in got.get("at least", [])}
check("bench: the BC547B as placed is saturated wherever its currents are read, with resistors whose ratio is 302: its gain is "
      "over 312, and over 314 and 313 at 2 and 5 mA with the collector 0.03 and 0.06 V under the base",
      got["kind"] == "saturated" and abs(got["over"] - 312.1) < 0.6 and sorted(least) == [2e-3, 5e-3]
      and abs(least[2e-3][0] - 313.6) < 0.6 and abs(least[5e-3][0] - 313.1) < 0.6
      and abs(least[2e-3][1] - 0.025) < 0.004 and abs(least[5e-3][1] - 0.060) < 0.004 and "302 here" in got["lines"][-1],
      "%s %s" % (got.get("over"), least))
ratios = [p["ic"] / p["ib"] for p in points if 1.4e-3 < p["ic"] < 5.4e-3]
check("bench: from 1.4 to 5.4 mA through the collector, the collector's current over the base's is between 308 and 321 at "
      "each of the 38 levels, 313.5 on average", len(ratios) == 38 and 308 < min(ratios) and max(ratios) < 321
      and abs(sum(ratios) / len(ratios) - 313.5) < 0.3, "%d: %.1f to %.1f, %.1f" % (len(ratios), min(ratios), max(ratios), sum(ratios) / len(ratios)))
path = fnlink.gain_path(points)
check("bench: the voltage from base to emitter, 0.886 V at the sweep's top, grows with the current as with 43 ohm in the "
      "emitter's path", path is not None and abs(path - 42.9) < 0.6 and abs(points[-1]["vbe"] - 0.886) < 0.003, str(path))
turned, _ = fnlink.gain_points(B / "bc547b_turned_b", B / "bc547b_turned_c", RB_BENCH, RC, bench)
got = fnlink.gain_verdict(turned, RB_BENCH, RC)
check("bench: the same transistor turned half a turn takes 24 uA into its base at the top, 0.605 V on it, and no collector "
      "current that is read: a gain under 13",
      got["kind"] == "no collector" and abs(got["under"] - 12.6) < 0.2 and abs(turned[-1]["ib"] - 24.1e-6) < 0.3e-6
      and abs(turned[-1]["vbe"] - 0.605) < 0.003, "%s %s" % (got["kind"], got.get("under")))
for name in ("bc547b", "bc547b_turned"):
    as_pnp = fnlink.gain_verdict(fnlink.gain_points(B / (name + "_b"), B / (name + "_c"), RB_BENCH, RC, bench, True)[0], RB_BENCH, RC)
    check("bench: %s read with --pnp: CH2 was not on a base that conducts" % name, as_pnp["kind"] == "not a base", as_pnp["kind"])
text = said(B / "bc547b_b", B / "bc547b_c", "--rb", RB_BENCH, "--rc", RC, "--base", B / "same_signal")
wrong = said(B / "bc547b_b", B / "bc547b_c", "--rb", RB_BENCH, "--rc", RC, "--base", B / "same_signal", "--pnp")
check("bench: the command gives the bound's lines and the line `emitter` with 42.9ohm for the transistor as placed, and no "
      "such line where it gives no gain, as with --pnp",
      "over 314 at 2mA through the collector" in text and "\nemitter      " in text and "42.9ohm" in text
      and "not on a base that conducts" in wrong and "emitter      " not in wrong, text[-200:] + wrong[-120:])
try:
    fnlink.gain_points(B / "bc547b_c", B / "bc547b_b", RB_BENCH, RC, bench)
    exchanged = "read"
except fnlink.LinkError as error:
    exchanged = str(error)
check("bench: the two folders exchanged are refused: with the transistor off CH2 reads 0.98 of the generator in the one given "
      "as the base's and 0.90 in the other", "look exchanged" in exchanged and "0.981" in exchanged and "0.901" in exchanged, exchanged[:120])
bare = fnlink.gain_verdict(fnlink.gain_points(B / "bc547b_b", B / "bc547b_c", RB_BENCH, RC, None)[0], RB_BENCH, RC)
check("bench: with no --base the same bound, over 312", bare["kind"] == "saturated" and abs(bare["over"] - 311.6) < 0.6, str(bare.get("over")))

# ---- the bench of 2026-12-16: the same BC547B and a BC557B behind 1.0001 Mohm and 1993 ohm (a Brymen BM869s)
B2 = ROOT / "sessions" / "2026-12-16_gain"
second = fnlink.channel_match(B2 / "same_signal")
RB2, RC2 = 1000100.0, 1993.0


def bench2(name: str, pnp: bool):
    points, _ = fnlink.gain_points(B2 / (name + "_b"), B2 / (name + "_c"), RB2, RC2, second, pnp)
    return points, fnlink.gain_verdict(points, RB2, RC2)


def spread(points: list) -> tuple:
    """(levels, least, most, mean) of collector over base current where a gain is read."""
    ratios = [p["ic"] / p["ib"] for p in points
              if p["base_drop"] >= fnlink.GAIN_BASE_DROP and p["collector_drop"] >= fnlink.GAIN_COLLECTOR_DROP and p["vce"] >= p["vbe"]]
    return len(ratios), min(ratios), max(ratios), sum(ratios) / len(ratios)


points, got = bench2("bc547b", False)
gains = {a: g for a, g, _, _ in got.get("at", [])}
check("bench 2: the BC547B behind a ratio of 502 is read: 307 at 500 uA through the collector, from 272 to 749 uA, not saturated",
      got["kind"] == "gain" and sorted(gains) == [500e-6] and abs(gains[500e-6] - 307.0) < 0.6 and not got["saturates"]
      and abs(got["active"][0] - 272e-6) < 2e-6 and abs(got["active"][1] - 749e-6) < 2e-6, "%s %s" % (gains, got.get("active")))
levels, least, most, mean = spread(points)
check("bench 2: its collector's current over its base's is between 300 and 327 at each of 36 levels, 314.5 on average, and no "
      "resistance is read in its emitter's path",
      levels == 36 and 300 < least and most < 327.5 and abs(mean - 314.5) < 0.3 and fnlink.gain_path(points) is None,
      "%d: %.1f to %.1f, %.1f" % (levels, least, most, mean))
points, got = bench2("bc557b", True)
gains = {a: g for a, g, _, _ in got.get("at", [])}
check("bench 2: the BC557B, read with --pnp: 330 at 100 uA, 318 at 200 uA and 320 at 500 uA, from 95 to 708 uA, not saturated",
      got["kind"] == "gain" and sorted(gains) == [100e-6, 200e-6, 500e-6] and abs(gains[100e-6] - 330.4) < 0.6
      and abs(gains[200e-6] - 318.3) < 0.6 and abs(gains[500e-6] - 319.6) < 0.6 and not got["saturates"]
      and abs(got["active"][0] - 94.9e-6) < 2e-6 and abs(got["active"][1] - 708e-6) < 2e-6, "%s %s" % (gains, got.get("active")))
levels, least, most, mean = spread(points)
check("bench 2: its collector's current over its base's is between 305 and 350 at each of 49 levels, 322.6 on average",
      levels == 49 and 304.5 < least and most < 350 and abs(mean - 322.6) < 0.3, "%d: %.1f to %.1f, %.1f" % (levels, least, most, mean))
check("bench 2: the fit makes 143 ohm of a PNP's voltage from emitter to base, and for a PNP no resistance is given",
      abs(fnlink.gain_path(points) - 142.7) < 0.6 and fnlink.gain_path(points, True) is None, str(fnlink.gain_path(points)))
working = {x: before - across for x, before, across, _ in fnlink.curve_levels(B2 / "bc557b_b", second)[0]}
open_c = {x: before - across for x, before, across, _ in fnlink.curve_levels(B2 / "bc557b_first_b", second)[0]}
apart = [abs(working[x] - open_c[x]) for x in working if x in open_c]
check("bench 2: that voltage differs by 36 mV at most and 5 mV on average over the 70 levels the two captures share, with "
      "0.7 mA through the emitter and with the collector taking nothing: no 0.10 V at the top",
      len(apart) == 70 and max(apart) < 0.036 and abs(sum(working[x] - open_c[x] for x in working if x in open_c) / 70 + 0.0055) < 0.001
      and abs(working[max(working)] - open_c[max(working)]) < 0.01, "%d levels, %.1f mV" % (len(apart), 1e3 * max(apart)))
text = said(B2 / "bc557b_b", B2 / "bc557b_c", "--rb", RB2, "--rc", RC2, "--pnp", "--base", B2 / "same_signal")
check("bench 2: the command gives the BC557B's three lines of gain and no line `emitter`",
      "a PNP, its emitter on the generator: 1Mohm to the base, 1.99kohm to the collector" in text
      and "320 at 500uA through the collector" in text and "emitter      " not in text, text[-300:])
first_points, first = bench2("bc557b_first", True)
turned_points, turned_got = bench2("bc557b_turned", True)
check("bench 2: as first placed and turned, the BC557B takes 2.22 and 2.46 uA into its base and no collector current that is "
      "read: a gain under 23 and under 20",
      first["kind"] == turned_got["kind"] == "no collector" and abs(first["under"] - 22.7) < 0.2 and abs(turned_got["under"] - 20.4) < 0.2
      and abs(first_points[-1]["ib"] - 2.22e-6) < 0.02e-6 and abs(turned_points[-1]["ib"] - 2.46e-6) < 0.02e-6,
      "%s %s" % (first.get("under"), turned_got.get("under")))


def row(folder: str) -> tuple:
    """Millivolts CH2 reads on the collector's row with the generator under 0.4 V and over 1.5 V."""
    levels = fnlink.curve_levels(B2 / folder, second)[0]
    low = [across for _, before, across, _ in levels if before < 0.4]
    high = [across for _, before, across, _ in levels if before > 1.5]
    return 1e3 * sum(low) / len(low), 1e3 * sum(high) / len(high)


was, now = row("bc557b_first_c"), row("bc557b_turned_c")
check("bench 2: the collector's row reads 25.6 and 24.3 mV as first placed, with the generator under 0.4 V and over 1.5 V, and "
      "32.6 and 51.5 mV turned", abs(was[0] - 25.6) < 0.6 and abs(was[1] - 24.3) < 0.6 and abs(now[0] - 32.6) < 0.6 and abs(now[1] - 51.5) < 0.6,
      "%s %s" % (was, now))
for name in ("bc557b", "bc557b_first", "bc557b_turned"):
    as_npn = fnlink.gain_verdict(fnlink.gain_points(B2 / (name + "_b"), B2 / (name + "_c"), RB2, RC2, second, False)[0], RB2, RC2)
    check("bench 2: %s read without --pnp: CH2 was not on a base that conducts" % name, as_npn["kind"] == "not a base", as_npn["kind"])
text = said(B2 / "bc557b_b", B2 / "bc557b_c", "--rb", RB2, "--rc", RC2, "--base", B2 / "same_signal")
check("bench 2: the command without --pnp says so for the BC557B and gives no line `emitter`, though the fit finds ohms in "
      "what is not a base", "not on a base that conducts" in text and "emitter      " not in text
      and fnlink.gain_path(fnlink.gain_points(B2 / "bc557b_b", B2 / "bc557b_c", RB2, RC2, second, False)[0]) is not None, text[-200:])
try:
    fnlink.gain_points(B2 / "bc547b_c", B2 / "bc547b_b", RB2, RC2, second)
    exchanged = "read"
except fnlink.LinkError as error:
    exchanged = str(error)
check("bench 2: the BC547B's two folders exchanged are refused behind 1 Mohm too, where CH2's megohm leaves it half of the "
      "generator", "look exchanged" in exchanged and "0.500 behind the base's resistor" in exchanged, exchanged[:160])

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
