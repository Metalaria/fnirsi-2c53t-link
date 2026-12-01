#!/usr/bin/env python3
"""Checks of `fnlink.py current-check` on scripted readings: no meter is needed."""
import sys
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


def r(base: str, value, nature: str = "", open_: bool = False) -> dict:
    return {"base": base, "nature": nature, "si": value, "open": open_}


OPEN = r("Ohm", None, open_=True)
OHMS = [OPEN] * 3 + [r("Ohm", 995.9)] * 5
AIR_V = [r("V", 0.0003, "DC")] * 4
SOURCE = [r("V", 5.066, "DC")] * 5
AIR_A = [r("A", 0.0, "DC")] * 4


def run(script, limit=0.020, max_volts=5.5, wait=100.0) -> tuple:
    """(exit code, the lines said) of the check on a script of readings, one tick of the clock per reading."""
    said, ticks = [], [0.0]

    def clock() -> float:
        ticks[0] += 0.2
        return ticks[0]

    rc = fnlink.current_check(iter(script), limit, max_volts, wait, clock=clock, say=said.append)
    return rc, said


good = OHMS + AIR_V + SOURCE + AIR_V + [r("V", 5.065, "DC")] * 5 + AIR_A + [r("A", 0.005050, "DC")] * 5
rc, said = run(good)
check("the circuit of 2026-11-30: 995.9 ohm, 5.066 V before and 5.065 V after, 5.050 mA: passes, 0.7 % under the expected",
      rc == 0 and said[-1].startswith("ok ") and "996ohm" in said[1] and "5.09mA" in "".join(said) and "-0.7 %" in said[-2], "\n".join(said))
check("four steps are announced, in order", [l[:12] for l in said if l.startswith("step")] == ["step %d of 4 " % n for n in (1, 2, 3, 4)])

rc, said = run(OHMS + AIR_V + SOURCE + AIR_V + [r("V", 5.065, "DC")] * 5 + AIR_A + [r("A", 0.2581, "DC")] * 5)
check("the ammeter across the source (258 mA, as on 2026-11-30) is told to take the leads off",
      rc == 1 and "MORE than the resistor allows: take the leads off" in said[-1], said[-1])
rc, said = run([OPEN] * 40, wait=5.0)
check("leads in the air in ohms pass nothing: open is not a reading", rc == 1 and "no steady resistance" in said[-1] and len(said) == 2)
rc, said = run([r("Ohm", 99.8)] * 5)
check("100 ohm with up to 5.5 V is 55 mA, over the limit of 20: stopped before any voltage is asked for",
      rc == 1 and "lets 55.1mA through with 5.5 V, over the limit of 20mA" in said[-1] and not any("step 2" in l for l in said), said[-1])
rc, said = run(OHMS + [r("A", 0.0, "DC")] * 30, wait=4.0)
check("a meter left in mA at step 2 is not asked to touch the source: the step waits for DC volts and gives up",
      rc == 1 and "did not go to DC volts" in said[-1] and not any("Now connect the source" in l for l in said), said[-1])
rc, said = run(OHMS + AIR_V + SOURCE + SOURCE * 6, wait=6.0)
check("a lead that never leaves the source's row does not pass step 3 on the same voltage",
      rc == 1 and "step 3" in said[-2] and "no steady DC voltage there" in said[-1], "\n".join(said))
rc, said = run(OHMS + AIR_V + SOURCE + AIR_V + [r("V", 3.482, "DC")] * 5)
check("a second path to ground shows as less voltage after the resistor, with its size: 3.482 of 5.066 V is 2.2 kOhm",
      rc == 1 and "only 69 % of the source's voltage arrives" in said[-1] and "about 2.19kohm" in said[-1], said[-1])
rc, said = run(OHMS + AIR_V + [r("V", 9.41, "DC")] * 5)
check("a source above --max-volts stops the check", rc == 1 and "more than the 5.5 V" in said[-1])
rc, said = run(OHMS + AIR_V + SOURCE + AIR_V + [r("V", 5.065, "DC")] * 5 + AIR_A + [r("A", 0.0031, "DC")] * 5)
check("much less current than expected is said too", rc == 1 and "less than expected" in said[-1])
rc, said = run(OHMS + AIR_V + SOURCE + AIR_V + [r("V", 5.065, "DC")] * 5 + [r("A", 0.00102, "AC")] * 30, wait=5.0)
check("AC current is not taken for DC", rc == 1 and "did not go to DC current" in said[-1])
jumpy = [r("Ohm", v) for v in (990.0, 1010.0, 985.0, 1020.0, 995.9, 995.9, 995.8, 995.9)]
rc, said = run(jumpy + AIR_V + SOURCE + AIR_V + [r("V", 5.065, "DC")] * 5 + AIR_A + [r("A", 0.005050, "DC")] * 5)
check("readings that jump are waited out: the resistance taken is the four that agree", rc == 0 and "996ohm" in said[1], said[1])


# The two sources of readings.
class Poller:
    def __init__(self, batches):
        self.batches, self.error = batches, None

    def take(self) -> list:
        if not self.batches:
            self.error = "the cable stopped answering (unplugged?)"
            return []
        return self.batches.pop(0)


resistor = bytes.fromhex("00 01 10 be fd fc e4 a0 00 00 00 00 00 00 00 50 86 86 86 86 00 00 00 00")       # 0.9941 kOhm
apart = bytes.fromhex("00 00 10 00 00 be 17 00 00 00 01 00 00 00 00 10 86 86 86 86 ff 00 00 00")          # 0.L, continuity
volts = bytes.fromhex("00 11 10 7c bf 7e 7e be 01 00 00 00 00 00 00 00 86 86 86 86 ef 00 00 00")          # 5.0660 V DC
held = bytearray(volts)
held[1] |= 0x08
got, lost = [], ""
try:
    for x in fnlink.second_readings(Poller([[resistor], [], [apart, volts], [bytes(held)]]), sleep=lambda s: None):
        got.append(x)
except fnlink.LinkError as e:
    lost = str(e)
check("the second meter's packets as readings: a resistance, nothing, an open, a DC voltage, and HOLD is not live",
      [None if x is None else (x["base"], x["nature"], x["open"], None if x["si"] is None else round(x["si"], 4)) for x in got]
      == [("Ohm", "", False, 994.1), None, ("Ohm", "", True, None), ("V", "DC", False, 5.066), ("V", "DC", False, None), None]
      and "second meter: the cable stopped answering" in lost, str(got))


class StockLink:
    """Meter events from lines of a real log."""

    def __init__(self, lines):
        self.lines, self.modes = lines, []

    def stream(self, mask: int) -> None:
        self.modes.append(mask)

    def events(self, timeout_ms: int):
        for line in self.lines:
            m = fnlink.METER_LOG_FRAME.match(line)
            word = next(w for w, n in fnlink.METER_FUNCTIONS.items() if m.group(2).endswith(n))
            yield bytes((fnlink.EVT_METER, 0, 1, 0)) + bytes(4) + bytes.fromhex(m.group(3)) + bytes((word, 0, 0, 0)) + bytes.fromhex(m.group(4))


two = ROOT / "sessions" / "2026-11-30_two_meters"
frames = [l for n in ("pair_dcv_5v.txt", "pair_dcma_5v_1k.txt", "pair_acma_gen_1k.txt") for l in (two / n).read_text().splitlines()
          if fnlink.METER_LOG_FRAME.match(l)][::40]
link = StockLink(frames)
seen = [(x["base"], x["nature"], round(x["si"], 6)) for x in fnlink.stock_readings(link)]
check("the 2C53T's own frames as readings: DC volts, DC current and AC current from the logs of 2026-11-30, and the stream is stopped",
      ("V", "DC", 5.054) in seen and ("A", "DC", 0.005037) in seen and ("A", "AC", 0.001) in seen
      and link.modes == [fnlink.STREAM_METER, 0], str(seen))

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
