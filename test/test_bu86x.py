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

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
