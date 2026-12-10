#!/usr/bin/env python3
"""`fnlink.py frequency`: the frequency of a record counted on its samples, against records built here
with a known frequency and against the records kept in sessions/. No device is needed."""
import io
import math
import sys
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


def sine(hz: float, period: float, phase: float = 0.3, n: int = 1023, noise=()) -> bytes:
    """A record's levels: a sine of 80 levels about 128, with a level of noise added from a fixed list."""
    return bytes(int(round(128 + 80 * math.sin(2 * math.pi * hz * i * period + phase))) + (noise[i % len(noise)] if noise else 0)
                 for i in range(n))


# 20 ms per division is 0.8 ms a sample: stock shows one of 1250 / n Hz there (2026-12-04)
got = {hz: fnlink.record_frequency(sine(hz, 0.0008), 0.0008) for hz in (96, 100, 104, 109, 114, 120)}
check("a sine at 0.8 ms a sample, at the six frequencies of 2026-12-04: each is read within 0.05 Hz, where a period of "
      "whole samples can only be 96.2, 104.2, 113.6 or 125 Hz; the periods counted are the record's whole ones",
      all(abs(f[0] - hz) < 0.05 and f[2] < 0.05 for hz, f in got.items()) and got[100][1] == 80,
      str({hz: (round(f[0], 3), f[1]) for hz, f in got.items()}))
noisy = fnlink.record_frequency(sine(100, 0.0008, noise=(0, 1, -1, 2, 0, -2, 1)), 0.0008)
check("the same 100 Hz with up to two levels of noise on every sample: the same 80 periods, within 0.05 Hz",
      noisy[1] == 80 and abs(noisy[0] - 100) < 0.05, str(noisy))
flat = bytes(128 + (i % 3) for i in range(1023))
slow = sine(1.5, 0.0008)
two = bytes(int(round(128 + 50 * math.sin(2 * math.pi * 100 * i * 0.0008) + 45 * math.sin(2 * math.pi * 370 * i * 0.0008))) for i in range(1023))
uneven = fnlink.record_frequency(two, 0.0008)
check("no frequency from a record of three levels, nor from one with a period and a quarter in it; and two tones "
      "that are not multiples give periods that differ by more than the tool allows",
      fnlink.record_frequency(flat, 0.0008) is None and fnlink.record_frequency(slow, 0.0008) is None
      and uneven is not None and uneven[2] > fnlink.FREQUENCY_SPREAD_MAX, str(uneven))


def said(folder: str) -> tuple:
    out = io.StringIO()
    with redirect_stdout(out):
        rc = fnlink.main(["frequency", str(ROOT / "sessions" / folder)])
    return rc, out.getvalue()


def hertz(text: str, channel: int):
    for line in text.splitlines():
        if line.startswith("CH%d " % channel) and " Hz: the mean of " in line:
            return float(line.split()[1])
    return None


rc, text = said("2026-12-09_charge_pump/pump")
check("the charge pump's records, 2026-12-09, the generator at 5 kHz and 2 us a sample: CH1 within 2 Hz of 5000 on all "
      "seven of its records, nine periods in each, where one sample in a period is 50 Hz; CH2, the steady output, "
      "gives no frequency",
      rc == 0 and abs(hertz(text, 1) - 5000) < 2 and "the mean of 7 records of 7" in text and "9 to 9 periods" in text
      and "one sample more or less in a period is 50 Hz" in text and "CH2          no frequency" in text, text)
rc, text = said("2026-12-01_curve/led")
check("the LED's curve, 2026-12-01, the generator at 100 Hz and 80 us a sample: both channels within 0.1 Hz of 100, "
      "on six records each",
      rc == 0 and abs(hertz(text, 1) - 100) < 0.1 and abs(hertz(text, 2) - 100) < 0.1 and text.count("the mean of 6 records of 6") == 2, text)
rc, text = said("2026-12-01_response/rc_1k_104")
check("the seven tones of the response, 2026-12-01: no frequency on either channel, the periods being uneven, and the "
      "command returns 1",
      rc == 1 and text.count("no frequency") == 2 and "6 have periods that differ by more than 20 %" in text, text)

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
