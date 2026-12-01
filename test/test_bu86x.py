#!/usr/bin/env python3
"""
Checks of second_meter/bu86x.py without a meter: the packets here are built from the layout the tool
documents, not captured. The first logs taken with the tool are what will say whether the layout holds.
"""
import io
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "second_meter"))
import bu86x

failures = checks = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures, checks
    checks += 1
    if not ok:
        failures += 1
        print("FAIL  %s%s" % (name, "  (" + detail + ")" if detail else ""))


SEGMENTS = {ch: lit for lit, ch in bu86x.CHARACTERS.items()}


def cell(ch: str, point: bool = False) -> int:
    """A display cell showing `ch`, with the bit that is the point before it."""
    byte = sum(0x80 >> bu86x.SEGMENT_ORDER.index(seg) for seg in SEGMENTS[ch])
    return byte | (1 if point else 0)


def packet(main: str = "", second: str = "", main_minus: bool = False, second_minus: bool = False, **bits) -> bytes:
    """A packet showing those characters; a '.' is the point before the character that follows it."""
    p = bytearray(bu86x.PACKET_LEN)
    for k in range(16, 20):
        p[k] = 0x86
    for first, cells, text in ((3, 6, main), (10, 4, second)):
        pos, point = 0, False
        for ch in text:
            if ch == ".":
                point = True
                continue
            p[first + pos] = cell(ch, point)
            pos, point = pos + 1, False
    if main_minus:
        p[2] |= 0x80
    if second_minus:
        p[9] |= 0x10
    for index, value in bits.items():
        p[int(index[1:])] |= value
    return bytes(p)


# The packet: found where it is, however the reports came.
good = packet("4.8712")
check("a packet is 24 bytes with 0x86 in bytes 16 to 19", bu86x.packet_valid(good) and not bu86x.packet_valid(good[:23])
      and not bu86x.packet_valid(good[:17] + b"\x00" + good[18:]))
check("a packet is found after stray bytes, and not found when cut short",
      bu86x.find_packet(b"\x11\x22\x33" + good + b"\x44") == good and bu86x.find_packet(good[:20]) is None)

# The displays as text.
check("the main display: six cells with the point before a digit, and the minus sign of byte 2",
      bu86x.packet_text(packet("4.8712")) == 'main "4.8712"  second ""'
      and bu86x.packet_text(packet("04.8712", main_minus=True)).startswith('main "-04.8712"'))
check("the secondary display: four cells, its own minus sign in byte 9",
      bu86x.packet_text(packet("230.15", "50.00")) == 'main "230.15"  second "50.00"'
      and bu86x.packet_text(packet("1.234", "0.99", second_minus=True)).endswith('second "-0.99"'))
check("bit 0 of the first cell of each display and of the main display's sixth is not a point",
      bu86x.packet_text(packet("12345", "1234", b3=0x01, b8=0x01, b10=0x01)) == 'main "12345"  second "1234"')
check("words and overload: 0L, diod, and a pattern outside the table as ?",
      bu86x.packet_text(packet("0.L", "diod")) == 'main "0.L"  second "diod"' and bu86x.cell_character(0x30) == "?")


class FakeCable:
    """A cable that answers each request with the next reply of a list, in 8-byte reports."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.queue = []
        self.requests = 0
        self.feature = False
        self.name = "fake"

    def request(self) -> None:
        self.requests += 1
        reply = self.replies.pop(0) if self.replies else b""
        self.queue += [reply[k:k + 8] for k in range(0, len(reply), 8)]

    def read(self, timeout_ms: int) -> bytes:
        return self.queue.pop(0) if self.queue else b""


# Reading: a request, then reports until a packet is whole.
cable = FakeCable([good])
check("one request, three reports, one packet", bu86x.read_packet(cable) == good and cable.requests == 1)
cable = FakeCable([b"", b"", b""])
check("a meter that does not answer: three requests, then nothing", bu86x.read_packet(cable) is None and cable.requests == 3)
cable = FakeCable([good[:16], good])
check("a reply cut short is not a packet: the next request's is", bu86x.read_packet(cable) == good and cable.requests == 2)
cable = FakeCable([good])
cable.queue = [b"\xaa" * 8, b"\xbb" * 8]
check("reports left from before are thrown away first", bu86x.read_packet(cable) == good)


class FakeDevice:
    """hidapi's device, refusing output reports when told to."""

    def __init__(self, output_ok: bool, feature_ok: bool = True):
        self.output_ok, self.feature_ok = output_ok, feature_ok
        self.sent = []

    def write(self, data) -> int:
        self.sent.append(("output", bytes(data)))
        return len(data) if self.output_ok else -1

    def send_feature_report(self, data) -> int:
        self.sent.append(("feature", bytes(data)))
        return len(data) if self.feature_ok else -1

    def error(self) -> str:
        return "refused"


def hid_cable(device) -> "bu86x.HidCable":
    c = object.__new__(bu86x.HidCable)
    c.dev, c.feature, c.name = device, False, "BU-86X"
    return c


c = hid_cable(FakeDevice(True))
c.request()
check("the request is 00 86 66 after the report id, as an output report", c.dev.sent == [("output", bytes((0, 0x00, 0x86, 0x66)))] and not c.feature)
c = hid_cable(FakeDevice(False))
c.request()
c.request()
check("a cable that refuses the output report gets a feature report, and then only that",
      [kind for kind, _ in c.dev.sent] == ["output", "feature", "feature"] and c.feature
      and all(data == bytes((0, 0x00, 0x86, 0x66)) for _, data in c.dev.sent))
c = hid_cable(FakeDevice(False, False))
try:
    c.request()
    refused = False
except bu86x.CableError:
    refused = True
check("a cable that refuses both is an error, not silence", refused)

# The guide: steps from a file, Enter to keep the packets, notes, skipping and ending.
check("a guide's steps are its lines, less the empty ones and the comments",
      bu86x.guide_steps("# title\n\nA01 one\n  # indented comment\nA02 two\n") == ["A01 one", "A02 two"])
steps = bu86x.guide_steps((Path(__file__).resolve().parent.parent / "second_meter" / "bm869s_guide.txt").read_text(encoding="utf-8"))
check("the BM869s guide: 75 steps in three blocks, each with its own number",
      len(steps) == 75 and len({s.split()[0] for s in steps}) == 75
      and [sum(1 for s in steps if s[0] == block) for block in "ABC"] == [44, 24, 7], str(len(steps)))

with tempfile.TemporaryDirectory() as tmp:
    guide = Path(tmp) / "guide.txt"
    guide.write_text("# three steps and one more\nS1 first\nS2 second\nS3 third\nS4 fourth\nS5 never reached\n")
    out = Path(tmp) / "log.txt"
    answers = iter(["", "the display blinks", "s", "q"])
    ticks = iter(range(1000))
    cable = FakeCable([packet("1.0000"), packet("1.0001"), packet("2.0000"), packet("2.0001")])
    args = SimpleNamespace(guide=str(guide), out=str(out), label="test", packets=2)
    with redirect_stdout(io.StringIO()):
        rc = bu86x.cmd_guide(cable, args, ask=lambda prompt: next(answers), clock=lambda: float(next(ticks)))
    log = out.read_text().splitlines()
    kept = [line for line in log if " 86 86 86 86 " in line]
    check("guide: Enter keeps that step's packets, with the displays as text beside the bytes",
          rc == 0 and len(kept) == 4 and kept[0].endswith('main "1.0000"  second ""') and packet("1.0000").hex(" ") in kept[0])
    check("guide: each step is in the log before its packets, and what was typed is a note",
          [line.split(None, 2)[1] for line in log if line.startswith("step")] == ["1/5", "2/5", "3/5", "4/5"]
          and any(line.endswith("note      the display blinks") for line in log)
          and log.index(next(l for l in log if "note" in l)) < log.index(kept[2]))
    check("guide: s skips a step and q ends the log, and the last line counts the steps taken",
          any(line.endswith("skipped") for line in log) and any(line.endswith("ended by the owner") for line in log)
          and log[-1].endswith("2 of 5 steps taken") and not any("never reached" in line for line in log))
    check("guide: nothing is sent to the cable but requests", cable.requests == 4)

# The first log of the meter itself (sessions/2026-11-30_brymen): what the write-up says, held against it.
import re

LOG = Path(__file__).resolve().parent.parent / "sessions" / "2026-11-30_brymen" / "bm869s_functions.txt"
PACKET_LINE = re.compile(r"\s*([\d.]+) s  ((?:[0-9a-f]{2} ){23}[0-9a-f]{2})  (.*)")


def log_runs(log: Path = None) -> list:
    """Each run of a log: a list of (step id, [(tick, packet, text printed then), ...])."""
    runs = []
    for run in re.split(r"(?m)^bu86x     ", (log or LOG).read_text(encoding="utf-8")):
        steps = []
        for line in run.split("\n"):
            m = re.match(r"step\s+\d+/\d+\s+(\S+)", line)
            if m:
                steps.append((m.group(1), []))
                continue
            m = PACKET_LINE.match(line)
            if m:
                steps[-1][1].append((float(m.group(1)), bytes.fromhex(m.group(2)), m.group(3)))
        if steps:
            runs.append(steps)
    return runs


runs = log_runs()
everything = [p for run in runs for _, packets in run for p in packets]
check("Brymen log: three runs, the last with all 75 steps and six packets at each",
      [sum(1 for _, packets in run if packets) for run in runs] == [3, 4, 75] and all(len(packets) == 6 for _, packets in runs[2])
      and len(everything) == 492)
check("Brymen log: every packet has the published layout, and no cell is outside the table of characters",
      all(bu86x.packet_valid(p) and "?" not in bu86x.packet_text(p) and bu86x.packet_text(p) == text for _, p, text in everything)
      and all(p[0] == 0 and p[21:] == b"\x00\x00\x00" for _, p, _ in everything))
step = {name: [p for _, p, _ in packets] for name, packets in runs[2]}


def steps_with(test) -> list:
    return [name for name, packets in step.items() if any(test(p) for p in packets)]


def steps_all(test) -> list:
    return [name for name, packets in step.items() if all(test(p) for p in packets)]


def function(p: bytes) -> tuple:
    """The bits that name what a packet measures: DC and AC, the units and prefixes of both displays, the marks."""
    return (p[1] & 0x10, p[2] & 0x4F, p[8] & 0x01, p[9] & 0x6F, p[10] & 0x01, p[14], p[15],
            "".join(bu86x.cell_character(b) for b in p[10:14]) == "diod", bu86x.cell_character(p[8]))


check("Brymen log: bit 0x40 of byte 2 in every packet at the VFD position and nowhere else",
      steps_with(lambda p: p[2] & 0x40) == ["A01", "A02", "A03"] == steps_all(lambda p: p[2] & 0x40))
check("Brymen log: bit 0x02 of byte 1 after REC, bit 0x04 after CREST, and nowhere else",
      steps_with(lambda p: p[1] & 0x02) == ["B14", "B15", "B16", "B17"] == steps_all(lambda p: p[1] & 0x02)
      and steps_with(lambda p: p[1] & 0x04) == ["B19", "B20", "B21"] == steps_all(lambda p: p[1] & 0x04))
check("Brymen log: MAX, MIN and AVG together after REC, then MAX, then MIN; MAX, MIN, MAX after CREST",
      [sorted({p[1] & 0xE0 for p in step[name]}) for name in ("B14", "B15", "B16", "B17", "B19", "B20", "B21")]
      == [[0xE0], [0xE0], [0x20], [0x40], [0x20], [0x40], [0x20]])
check("Brymen log: HOLD and the triangle each set their bit for one step, and HOLD's six packets are one",
      steps_with(lambda p: p[1] & 0x08) == ["B12"] and steps_with(lambda p: p[3] & 0x01) == ["B08"] and len(set(step["B12"])) == 1)
check("Brymen log: RANGE clears AUTO and goes through four ranges and round; held, AUTO is back",
      [sorted({p[1] & 0x01 for p in step[name]}) for name in ("B01", "B02", "B03", "B04", "B05", "B06", "B07")]
      == [[1], [0], [0], [0], [0], [0], [1]]
      and [re.sub(r"\d", "0", bu86x.display_text(step[name][-1], 3, 6, False)) for name in ("B02", "B03", "B04", "B05", "B06")]
      == ["0.0000", "00.000", "000.00", "0000.0", "0.0000"])
check("Brymen log: SELECT comes round after 2, 3, 3, 5, 3, 2, 3, 2, 4 and 4 presses, through functions that differ",
      all(function(step[first][-1]) == function(step[last][-1])
          and len({function(step["A%02d" % k][-1]) for k in range(int(first[1:]), int(last[1:]))}) == int(last[1:]) - int(first[1:])
          for first, last in (("A01", "A03"), ("A04", "A07"), ("A08", "A11"), ("A12", "A17"), ("A18", "A21"), ("A22", "A24"),
                              ("A28", "A31"), ("A32", "A34"), ("A35", "A39"), ("A40", "A44"))))
check("Brymen log: temperature shows C, F and C with SELECT, and RANGE takes byte 2 through 0x08, 0x02 and 0x0e",
      [bu86x.cell_character(step[name][-1][8]) for name in ("A22", "A23", "A24")] == ["C", "F", "C"]
      and [step[name][-1][2] & 0x0E for name in ("A22", "A25", "A26", "A27")] == [0x02, 0x08, 0x02, 0x0E]
      and [bu86x.display_text(step[name][-1], 10, 4, False) for name in ("A25", "A26", "A27")] == ["", "----", "----"])
check("Brymen log: bit 0x10 of byte 2 in every packet of sixteen steps, and 0x20 only with it, in four of them",
      steps_with(lambda p: p[2] & 0x10) == steps_all(lambda p: p[2] & 0x10)
      == ["A02", "A05", "A10", "A13", "A20", "A28", "A29", "A31", "A36", "A37", "A41", "A42", "C01", "C02", "C03", "C04"]
      and steps_with(lambda p: p[2] & 0x20) == ["A10", "A13", "A37", "A42"] and all(p[2] & 0x10 for _, p, _ in everything if p[2] & 0x20))
check("Brymen log: byte 20 is 0xFF in resistance and continuity with the leads apart, and zero in every other packet",
      steps_all(lambda p: p[20] == 0xFF) == ["A28", "A29", "A31", "C01", "C04"] == steps_with(lambda p: p[20] != 0))
check("Brymen log: the leads touching, apart, and on 5 V",
      bu86x.packet_text(step["C02"][-1]) == 'main "000.07"  second ""' and bu86x.packet_text(step["C05"][-1]) == 'main "0.0000"  second "diod"'
      and bu86x.packet_text(step["C01"][-1]).startswith('main ".0L"') and bu86x.packet_text(step["C04"][-1]).startswith('main "0.L"')
      and all(bu86x.packet_text(p).startswith('main "5.0466"') for p in step["C07"]))
paces = {name: sorted(b - a for (a, _, _), (b, _, _) in zip(packets, packets[1:]))[2] for name, packets in runs[2]}
check("Brymen log: a packet every 0.2 s, about one a second with DC and AC together, about thirteen a second after CREST",
      0.18 < paces["A05"] < 0.22 and 0.9 < paces["A08"] < 1.05 and 1.15 < paces["A12"] < 1.3 and 0.06 < paces["B19"] < 0.09
      and all(0.9 < paces[name] < 1.05 for name in ("A09", "A14", "A26", "A38", "A43", "C07")))

# The readings: units, prefixes and marks by the published layout, held against the same log.
READINGS = {
    "A01": "00.000 Hz | 000.4 V AC [VFD]", "A02": "000.89 V AC | 0.000 Hz [VFD]", "A05": "0.0221 V AC | 0.000 Hz",
    "A06": "-003.47 dBm | 0.000 Hz", "A08": "0.0003 V DC | 0.033 V AC", "A09": "0.0253 V AC+DC | 0.026 V AC",
    "A10": "0.0000 V DC", "A12": "00.00 %", "A13": "-000.02 mV DC", "A14": "-000.02 mV DC | 017.8 mV AC",
    "A16": "00.000 Hz", "A19": "00.000 Hz | 022.3 mV AC", "A22": "----- degC", "A23": "----- degF",
    "A26": "----- degC | ---- degC", "A28": ".0L MOhm", "A29": "0.L Ohm [continuity]", "A30": "00.10 nS",
    "A32": "00.00 nF", "A33": ".0L V [diode]", "A36": "00.151 mA AC | 0.000 Hz", "A37": "-00.001 mA DC | -25.00 %",
    "A40": "000.30 uA AC+DC | 000.3 uA AC", "A42": "-000.02 uA DC", "B08": "0.0000 V DC | 0.034 V AC [REL]",
    "B12": "0.0003 V DC | 0.037 V AC [HOLD]", "B14": "0.0001 V DC | 0.040 V AC [REC]", "B16": "0.0019 V DC | 0.029 V AC [REC MAX]",
    "B17": "-0.0001 V DC | 0.166 V AC [REC MIN]", "B19": "0.131 V DC [CREST MAX]", "B20": "-0.285 V DC [CREST MIN]",
    "C02": "000.07 Ohm", "C05": "0.0000 V [diode]", "C07": "5.0466 V DC | 0.026 V AC",
}
got = {name: bu86x.reading_text(step[name][-1]) for name in READINGS}
check("readings: the last packet of 34 steps, as unit, prefix, AC and DC, and marks",
      got == READINGS, str({k: v for k, v in got.items() if v != READINGS[k]}))
decoded = [bu86x.decode_packet(p) for _, p, _ in everything]
check("readings: every packet of the log decodes, and only the VFD steps have the VFD mark",
      len(decoded) == 492 and ["VFD" in bu86x.decode_packet(p)["marks"] for p in (step["A01"][0], step["A04"][0])] == [True, False])
d = bu86x.decode_packet(step["C07"][0])
check("readings: values in volts, amperes and so on, the prefix applied",
      d["main"]["value"] == 5.0466 and abs(d["second"]["value"] - 0.217) < 1e-9 and d["auto"]
      and abs(bu86x.decode_packet(step["A39"][-1])["main"]["value"] - 42e-6) < 1e-12
      and abs(bu86x.decode_packet(step["A30"][-1])["main"]["value"] - 0.10e-9) < 1e-15
      and bu86x.decode_packet(step["A37"][-1])["second"]["value"] == -25.0)
check("readings: an overload, a word and dashes have no value; 0L on either display is an overload",
      all(bu86x.decode_packet(step[name][-1])["main"]["value"] is None for name in ("A22", "A28", "A29", "A33"))
      and all(bu86x.decode_packet(step[name][-1])["main"]["overload"] for name in ("A28", "A29", "A33"))
      and not bu86x.decode_packet(step["A22"][-1])["main"]["overload"]
      and bu86x.reading_text(step["A35"][0]) == "no digits mA AC+DC | 0.L mA AC" and bu86x.decode_packet(step["A35"][0])["second"]["overload"])
made = bu86x.decode_packet(packet("12.345", "1.234", b1=0x10, b8=0x01, b14=0x08 | 0x02, b15=0x40, b9=0x20 | 0x80))
check("readings: the prefixes and the mark the log does not have (k on both displays, low battery), from the published layout",
      (made["main"]["prefix"], made["second"]["prefix"], made["marks"]) == ("k", "k", ["low battery"])
      and abs(made["main"]["value"] - 12345.0) < 1e-6 and abs(made["second"]["value"] - 1234.0) < 1e-6)

# The poller: packets in the order they came, taken once.
import time


class EndlessCable(FakeCable):
    """Answers every request: the replies given, then the last one again."""

    def __init__(self, replies):
        super().__init__(replies)
        self.last = self.replies[-1]
        self.closed = False

    def request(self) -> None:
        self.requests += 1
        reply = self.replies.pop(0) if self.replies else self.last
        self.queue = [reply[k:k + 8] for k in range(0, len(reply), 8)]
        time.sleep(0.002)

    def close(self) -> None:
        self.closed = True


first, second_packet = packet("1.0000", b8=0x01, b1=0x10), packet("2.0000", b8=0x01, b1=0x10)
cable = EndlessCable([first, second_packet])
poller = bu86x.Poller(cable).start()
deadline = time.monotonic() + 2
taken = []
while len(taken) < 3 and time.monotonic() < deadline:
    taken += poller.take()
    time.sleep(0.005)
poller.stop()
check("poller: packets in the order they came, each handed over once, and the cable closed at the end",
      taken[:3] == [first, second_packet, second_packet] and cable.closed and not poller.error, str(len(taken)))
line = bu86x.second_meter_line(step["C07"][-1])
check("second meter: a line with the reading and the 24 bytes, and nothing a frame's line is recognised by",
      line.split() [:7] == ["second", "5.0466", "V", "DC", "|", "0.026", "V"] and line.endswith("bm869s " + step["C07"][-1].hex(" "))
      and " raw " not in line and " state " not in line and line.startswith(" "))

# fnlink.py meter --second-meter: the second meter's packets go between the frames, on lines of their own.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import fnlink

FRAME_LINE = re.compile(r"^\s*([\d.]+) s\s+(.*?)\s+raw ((?:[0-9a-f]{2} ?){12})\s+state ([0-9a-f]{80})\s*$")
sample = next(m for m in map(FRAME_LINE.match, (Path(__file__).resolve().parent / "data" / "meter_dc_current.txt").read_text().splitlines()) if m)


def meter_event(tick_ms: int) -> bytes:
    rs = bytearray(64)
    rs[0], rs[2] = fnlink.EVT_METER, 1
    rs[4:8] = tick_ms.to_bytes(4, "little")
    rs[8:20] = bytes.fromhex(sample.group(3))
    rs[20] = {v: k for k, v in fnlink.METER_FUNCTIONS.items()}["DC mA"]
    rs[24:64] = bytes.fromhex(sample.group(4))
    return bytes(rs)


class FakeLink:
    def __init__(self):
        self.modes = []

    def stream(self, mode: int) -> None:
        self.modes.append(mode)

    def events(self, timeout_ms: int):
        yield from (meter_event(1000), meter_event(1170), meter_event(1340))


class FakeSecond:
    """A poller with one packet before the first frame, none before the second, two before the third."""

    def __init__(self):
        self.batches = [[step["C07"][0]], [], [step["C07"][1], step["C07"][2]]]
        self.error = None
        self.stopped = False

    def take(self) -> list:
        return self.batches.pop(0) if self.batches else []

    def stop(self) -> None:
        self.stopped = True


fake_link, fake_second = FakeLink(), FakeSecond()
shown = io.StringIO()
with redirect_stdout(shown):
    rc = fnlink.cmd_meter(fake_link, SimpleNamespace(timeout=100, count=0, second_meter=True), second=fake_second)
lines = shown.getvalue().splitlines()
kinds = ["frame" if FRAME_LINE.match(l) else "second" if l.split()[:1] == ["second"] else "?" for l in lines]
check("meter --second-meter: each packet of the second meter before the frame that came after it",
      rc == 0 and kinds == ["second", "frame", "frame", "second", "second", "frame"], str(kinds))
check("meter --second-meter: the frames' lines are as without it, the stream is stopped and the second meter too",
      [FRAME_LINE.match(l).group(3) for l in lines if FRAME_LINE.match(l)] == [sample.group(3)] * 3
      and fake_link.modes == [fnlink.STREAM_METER, 0] and fake_second.stopped)
fake_link, fake_second = FakeLink(), FakeSecond()
fake_second.batches, fake_second.error = [[]], "the cable stopped answering (unplugged?)"
shown = io.StringIO()
with redirect_stdout(shown):
    fnlink.cmd_meter(fake_link, SimpleNamespace(timeout=100, count=0, second_meter=True), second=fake_second)
lines = shown.getvalue().splitlines()
check("meter --second-meter: a second meter that is lost is said once, and the frames go on",
      sum("second    lost: the cable stopped answering" in l for l in lines) == 1 and sum(1 for l in lines if FRAME_LINE.match(l)) == 3)
shown = io.StringIO()
with redirect_stdout(shown):
    fnlink.cmd_meter(FakeLink(), SimpleNamespace(timeout=100, count=0))
check("meter without the option: frames only", all(FRAME_LINE.match(l) for l in shown.getvalue().splitlines()) and len(shown.getvalue().splitlines()) == 3)

# The two meters logged together, 2026-11-30 (sessions/2026-11-30_two_meters): what the option wrote on the
# owner's Mac with both instruments in one circuit.
PAIRS = Path(__file__).resolve().parent.parent / "sessions" / "2026-11-30_two_meters"


def pair(name: str) -> tuple:
    """(frames, packets, kinds) of a log: (text shown, function, frame, state) per frame, the second meter's packets."""
    frames, packets, kinds = [], [], []
    for l in (PAIRS / name).read_text().splitlines():
        m = FRAME_LINE.match(l)
        if m:
            head = m.group(2).split()
            function = " ".join(head[-2:]) if head[-2] in ("DC", "AC", "func") else head[-1]
            frames.append((" ".join(head)[: -len(function)].strip(), function, bytes.fromhex(m.group(3)), bytes.fromhex(m.group(4))))
            kinds.append("frame")
        else:
            packets.append((l, bytes.fromhex(l.split(" bm869s ")[1])))
            kinds.append("second")
    return frames, packets, kinds


def count(values) -> dict:
    out = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return out


def mains(packets) -> list:
    return [bu86x.reading_text(p).split(" | ")[0] for _, p in packets]


def seconds(packets) -> list:
    return [bu86x.reading_text(p).split(" | ")[1] for _, p in packets]


logs = {n: pair(n) for n in ("first_run.txt", "pair_dcv_5v.txt", "pair_dcma_5v_1k.txt", "pair_acma_gen_1k.txt", "pair_aca_gen_1k.txt")}
check("two meters: every line of the second meter comes out again from its own 24 bytes, in all five logs",
      all(bu86x.packet_valid(p) and bu86x.second_meter_line(p) == l for _, packets, _ in logs.values() for l, p in packets)
      and sum(len(packets) for _, packets, _ in logs.values()) == 244)
check("two meters: every frame's text is what fnlink reads in its bytes, with the second meter's lines among them",
      all(fnlink.meter_text(fnlink.decode_meter_event(frame, state, 0)).split()[0] == text.split()[0]
          for frames, _, _ in logs.values() for text, _, frame, state in frames))
check("two meters: never two packets of the second meter between two frames in these logs",
      all("second second" not in " ".join(kinds) for _, _, kinds in logs.values()))
frames, packets, _ = logs["first_run.txt"]
check("two meters, first run: 40 frames with the 2C53T in Auto and nothing connected, six packets about a second apart",
      len(frames) == 40 and {t for t, _, _, _ in frames} == {"Auto"} and len(packets) == 6
      and all(m.endswith("V DC") for m in mains(packets)) and all(x.endswith("V AC") for x in seconds(packets)))
frames, packets, _ = logs["pair_dcv_5v.txt"]
check("two meters, 5 V in parallel: 5.054 V in 56 frames and 5.053 V in 4; the second meter 5.0552 to 5.0554 V in ten packets",
      count(t for t, _, _, _ in frames) == {"5.054 V": 56, "5.053 V": 4} and {f for _, f, _, _ in frames} == {"DC V"}
      and count(mains(packets)) == {"5.0553 V DC": 6, "5.0552 V DC": 3, "5.0554 V DC": 1})
frames, packets, _ = logs["pair_dcma_5v_1k.txt"]
check("two meters, 5 V through 1 kOhm: 5.036 to 5.038 mA in 120 frames; the second meter 5.050 and 5.051 mA in 21 packets",
      count(t for t, _, _, _ in frames) == {"5.037 mA": 60, "5.038 mA": 49, "5.036 mA": 11} and {f for _, f, _, _ in frames} == {"DC mA"}
      and count(mains(packets)) == {"05.050 mA DC": 15, "05.051 mA DC": 6} and all(x.endswith("mA AC") for x in seconds(packets)))
frames, packets, _ = logs["pair_acma_gen_1k.txt"]
acma = [bu86x.decode_packet(p)["main"]["value"] for _, p in packets]
check("two meters, the generator through 1 kOhm, mA input: 1.000 mA in all 120 frames; the second meter from 0.974 mA up to 0.990 mA",
      count(t for t, _, _, _ in frames) == {"1.000 mA": 120} and {f for _, f, _, _ in frames} == {"AC mA"} and len(packets) == 104
      and round(acma[0] * 1e6) == 974 and round(acma[-1] * 1e6) == 990 and acma == sorted(acma)
      and all(m.endswith("mA AC") for m in mains(packets)))
frames, packets, _ = logs["pair_aca_gen_1k.txt"]
aca = [bu86x.decode_packet(p)["main"]["value"] for _, p in packets]
check("two meters, the same current, 10 A input: 0.0011 A in all 120 frames; the second meter from 0.977 mA up to 0.992 mA",
      count(t for t, _, _, _ in frames) == {"0.0011 A": 120} and {f for _, f, _, _ in frames} == {"AC A"} and len(packets) == 103
      and round(aca[0] * 1e6) == 977 and round(max(aca) * 1e6) == 992 and round(aca[-1] * 1e6) == 991)
both = logs["pair_acma_gen_1k.txt"], logs["pair_aca_gen_1k.txt"]
check("two meters, AC current: no frequency in the 2C53T's frames or state, and 0.000 Hz on the second meter's other display",
      all(frame[10:12] == b"\0\0" and state[18:20] == b"\0\0" for frames, _, _ in both for _, _, frame, state in frames)
      and {x for _, packets, _ in both for x in seconds(packets)} == {"0.000 Hz"})
check("two meters: the second meter's packets come about one a second with DC and AC together and five a second in AC current",
      [round(len(logs[n][0]) / len(logs[n][1])) for n in ("pair_dcv_5v.txt", "pair_dcma_5v_1k.txt", "pair_acma_gen_1k.txt", "pair_aca_gen_1k.txt")] == [6, 6, 1, 1])

# The resistor on the second meter alone, and a display with a point and no digit.
resistor = [l.split("  ") for l in (PAIRS / "resistor_alone.txt").read_text().splitlines()]
check("second meter alone: the resistor of the current pairs reads 0.9959 kOhm in 40 packets",
      len(resistor) == 40 and all(bu86x.reading_text(bytes.fromhex(l[-2])) == l[-1] == "0.9959 kOhm" for l in resistor))
pointed = bytes.fromhex("00 01 10 00 01 00 00 00 00 00 00 00 00 00 00 30 86 86 86 86 ff 00 00 00")
d = bu86x.decode_packet(pointed)["main"]
check("a display with a point and no digit is not printed as a reading",
      bu86x.reading_text(pointed) == "no digits MOhm" and d["text"] == "." and d["value"] is None and not d["overload"]
      and bu86x.reading_text(step["C01"][0]) == ".0L MOhm")

# The second log of the Brymen, 2026-11-30 (sessions/2026-11-30_brymen/bm869s_doubts.txt).
doubt_runs = log_runs(LOG.parent / "bm869s_doubts.txt")
doubt = {name: [p for _, p, _ in packets] for name, packets in doubt_runs[0]}
doubt_ticks = {name: [t for t, _, _ in packets] for name, packets in doubt_runs[0]}


def shown(name: str) -> dict:
    return count(bu86x.reading_text(p) for p in doubt[name])


check("second Brymen log: one run of sixteen steps, six packets at each, all with the published layout and printed as now",
      len(doubt_runs) == 1 and len(doubt) == 16 and all(len(v) == 6 for v in doubt.values())
      and all(bu86x.packet_valid(p) and bu86x.packet_text(p) == text for _, packets in doubt_runs[0] for _, p, text in packets))
check("second Brymen log: DC volts alone on 0 V, 3.3259 V and 5.0672 to 5.0673 V",
      all(abs(bu86x.decode_packet(p)["main"]["value"]) <= 0.00031 for p in doubt["D01"]) and shown("D02") == {"3.3259 V DC": 6}
      and shown("D03") == {"5.0672 V DC": 1, "5.0673 V DC": 5})
six = [bu86x.decode_packet(p)["main"] for p in doubt["D04"]]
check("second Brymen log: the triangle held gives six digits, the sixth in byte 8 beside the V, and nothing else changes",
      [d["text"] for d in six] == ["5.06888", "5.06921", "5.06921", "5.06921", "5.06920", "5.06919"]
      and all(d["unit"] == "V" and d["dc"] for d in six) and all(p[8] & 0x01 and p[8] & 0xFE for p in doubt["D04"])
      and all(p[8] == 0x01 for n in ("D01", "D02", "D03", "D05", "D07") for p in doubt[n])
      and {p[:3] + p[9:] for p in doubt["D04"]} == {p[:3] + p[9:] for p in doubt["D03"]}
      and round((doubt_ticks["D04"][-1] - doubt_ticks["D04"][0]) / 5, 2) == 0.19)
check("second Brymen log: held again, five digits; in the first log the other display had AC volts and the button changed nothing",
      all(len(bu86x.decode_packet(p)["main"]["text"]) == 6 for p in doubt["D05"])
      and all(bu86x.reading_text(p).endswith("V AC") and len(bu86x.decode_packet(p)["main"]["text"]) == 6 for n in ("B10", "B11") for p in step[n]))
check("second Brymen log: RANGE in temperature goes round four states, the same four as the first log beginning at the second",
      [({p[2] for p in doubt[n]}, {bu86x.packet_text(p).endswith('second "----"') for p in doubt[n]}) for n in ("F01", "F02", "F03", "F04", "F05")]
      == [({0x0E}, {True}), ({0x02}, {False}), ({0x08}, {False}), ({0x02}, {True}), ({0x0E}, {True})]
      and len({bu86x.reading_text(p) for n in ("F01", "F05") for p in doubt[n]}) == 1)
check("second Brymen log: byte 20 is zero at 0 V and 3.3 V, 0xEF on 5 V in DC volts alone, zero with AC on the other display",
      {p[20] for n in ("D01", "D02", "D06") for p in doubt[n]} == {0} and {p[20] for n in ("D03", "D04", "D05", "D07") for p in doubt[n]} == {0xEF}
      and min(bu86x.decode_packet(p)["main"]["value"] for n in ("D03", "D04", "D05", "D07") for p in doubt[n]) == 5.054
      and max(bu86x.decode_packet(p)["main"]["value"] for n in ("D03", "D04", "D05", "D07") for p in doubt[n]) == 5.0694
      and all(q.endswith("V AC") for p in doubt["D06"] for q in [bu86x.reading_text(p)]))
check("second Brymen log: bit 0x20 of byte 2 in three of the six packets at 0 V and in no other of DC volts alone",
      sum(1 for p in doubt["D01"] if p[2] & 0x20) == 3 and not any(p[2] & 0x20 for n in ("D02", "D03", "D04", "D05", "D07") for p in doubt[n]))
check("second Brymen log: the steps written for resistance were taken in continuity: 0.L apart with byte 20 at 0xFF, 0.08 to 0.10 Ohm touching",
      all(shown(n) == {"0.L Ohm [continuity]": 6} and {p[20] for p in doubt[n]} == {0xFF} and {p[1] for p in doubt[n]} == {0} for n in ("E01", "E02", "E03"))
      and set(shown("E04")) == {"000.08 Ohm [continuity]", "000.09 Ohm [continuity]", "000.10 Ohm [continuity]"} and {p[20] for p in doubt["E04"]} == {0})

# AC voltage on the two meters at once, 2026-11-30 (sessions/2026-11-30_acv_pairs).
PAIRS = PAIRS.parent / "2026-11-30_acv_pairs"
acv = {n: pair("pair_acv_%s.txt" % n) for n in ("20hz", "50hz", "400hz", "1khz")}


def volts(frames) -> list:
    return [float(t.split()[0]) for t, _, _, _ in frames]


def hertz(frames) -> dict:
    return count(int(t.split()[2][:-2]) for t, _, _, _ in frames)


check("AC V pairs: 120 frames in AC V and 104 or 105 packets in each, every line as the tools read its bytes now",
      [(len(f), len(p)) for f, p, _ in acv.values()] == [(120, 105), (120, 105), (120, 104), (120, 104)]
      and all(fn == "AC V" and state[5:7] == b"\x01\x02" and fnlink.meter_text(fnlink.decode_meter_event(frame, state, 0x0D)) == text
              for frames, _, _ in acv.values() for text, fn, frame, state in frames)
      and all(bu86x.second_meter_line(p) == l for _, packets, _ in acv.values() for l, p in packets))
check("AC V pairs: the 2C53T reads 1.0373-1.0375, 1.0513-1.0517, 1.0531 and 1.0468-1.0470 V, with 20 (19 twice), 50, 400 and 1000 Hz",
      [(min(volts(f)), max(volts(f))) for f, _, _ in acv.values()] == [(1.0373, 1.0375), (1.0513, 1.0517), (1.0531, 1.0531), (1.0468, 1.047)]
      and [hertz(f) for f, _, _ in acv.values()] == [{20: 118, 19: 2}, {50: 120}, {400: 120}, {1000: 120}])
check("AC V pairs: the Brymen reads 1.0486-1.0487, 1.0517-1.0521, 1.0526-1.0527 and 1.0522-1.0523 V, its other display the frequency",
      [sorted(set(mains(p)))[::len(set(mains(p))) - 1] for _, p, _ in acv.values()]
      == [["1.0486 V AC", "1.0487 V AC"], ["1.0517 V AC", "1.0521 V AC"], ["1.0526 V AC", "1.0527 V AC"], ["1.0522 V AC", "1.0523 V AC"]]
      and [set(seconds(p)) for _, p, _ in acv.values()] == [{"20.00 Hz"}, {"50.00 Hz"}, {"400.0 Hz"}, {"1.000 kHz"}])


def against(name: str) -> tuple:
    """Stock's reading against the Brymen's, in percent: the lowest and the highest any frame and packet of a log give."""
    frames, packets, _ = acv[name]
    brymen = [bu86x.decode_packet(p)["main"]["value"] for _, p in packets]
    return round((min(volts(frames)) / max(brymen) - 1) * 100, 2), round((max(volts(frames)) / min(brymen) - 1) * 100, 2)


check("AC V pairs: stock is 1.06 to 1.09 % lower at 20 Hz, 0 to 0.08 % lower at 50 Hz, 0.04 to 0.05 % higher at 400 Hz, 0.49 to 0.52 % lower at 1 kHz",
      [against(n) for n in acv] == [(-1.09, -1.06), (-0.08, 0.0), (0.04, 0.05), (-0.52, -0.49)], str([against(n) for n in acv]))
brymen = {n: [bu86x.decode_packet(p)["main"]["value"] for _, p in acv[n][1]] for n in acv}
upper = [v for n in ("50hz", "400hz", "1khz") for v in brymen[n]]
check("AC V pairs: the Brymen's readings from 50 Hz to 1 kHz are within 1 mV, at 20 Hz 3 to 4 mV lower; stock's move by 16 mV",
      round((max(upper) - min(upper)) * 1e4) == 10 and round((min(upper) - max(brymen["20hz"])) * 1e4) == 30
      and round((max(upper) - min(brymen["20hz"])) * 1e4) == 41
      and round((max(v for f, _, _ in acv.values() for v in volts(f)) - min(v for f, _, _ in acv.values() for v in volts(f))) * 1e4) == 158)
check("AC V pairs: status at 20 Hz and at 1 kHz says Sine Wave, 3.0 V and AC voltage",
      all("generator    Sine Wave (index 0), %s, duty 50 %%, 3.0 V" % hz in (PAIRS / ("status_%s.txt" % n)).read_text()
          and "meter        menu 1 (voltage), measuring 2 (AC Voltage)" in (PAIRS / ("status_%s.txt" % n)).read_text()
          for n, hz in (("20hz", "20Hz"), ("1khz", "1kHz"))))
frames, packets, _ = pair("automatic_400hz.txt")
check("Automatic at 400 Hz: 120 frames of 1.5050 to 1.5052 V with the menu on Automatic, DC being measured and the word of AC V in the log",
      len(frames) == 120 and {state[5:7] for _, _, _, state in frames} == {b"\x00\x01"} and {fn for _, fn, _, _ in frames} == {"AC V"}
      and {t.split()[2] for t, _, _, _ in frames} == {"3243Hz"} and (min(volts(frames)), max(volts(frames))) == (1.505, 1.5052)
      and {frame[10:12] for _, _, frame, _ in frames} == {b"\x01\x27"} and {state[18:20] for _, _, _, state in frames} == {b"\xab\x0c"}
      and "menu 0 (Automatic), measuring 1 (DC Voltage)" in (PAIRS / "automatic_400hz_status.txt").read_text()
      and set(mains(packets)) == {"1.0525 V AC", "1.0526 V AC", "1.0527 V AC"} and set(seconds(packets)) == {"400.0 Hz"})
text, _, frame, state = frames[0]
d = fnlink.decode_meter_event(frame, state, 0x0D)
check("Automatic at 400 Hz: from the same bytes, no frequency and the name Auto; AC V keeps its frequency and its name",
      d["frequency_hz"] is None and fnlink.meter_text(d) == "1.5051 V" and fnlink.meter_function_name(0x0D, state) == "Auto"
      and fnlink.meter_function_name(0x0D, acv["400hz"][0][0][3]) == "AC V" and fnlink.meter_function_name(0x0D) == "AC V"
      and fnlink.meter_function_name(0x55, acv["400hz"][0][0][3]) == "func 0x55"
      and fnlink.decode_meter_event(acv["400hz"][0][0][2], acv["400hz"][0][0][3], 0x0D)["frequency_hz"] == 400)

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
