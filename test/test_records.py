#!/usr/bin/env python3
"""Checks of the oscilloscope records on the host's side: what the assembler keeps of a record it cannot
complete, what `fnlink.py scope` says at its end, and `fnlink.py levels` on built ramps and on the unit's
capture of 2026-12-09."""
import io
import math
import random
import struct
import sys
import tempfile
import threading
import time
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "test"))
import fnlink  # noqa: E402
from meterbuild import Bench  # noqa: E402

failures = checks = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures, checks
    checks += 1
    if not ok:
        failures += 1
        print("FAIL  %s%s" % (name, "  (" + detail + ")" if detail else ""))


UNIT = ROOT / "sessions" / "2026-12-09_levels" / "triangle"
FIRST = sorted(UNIT.glob("*_ch1_*.hex"))[0]
STATE = bytes.fromhex("".join(l for l in FIRST.read_text().splitlines() if not l.startswith("#")))[:56]     # 20 ms, 1 V and 1 V
CHUNKS = list(range(0, fnlink.SCOPE_RECORD_LEN, fnlink.PAYLOAD_MAX))


def reports(ch: int, seq: int, data: bytes = bytes(1024), tick: int = 0, drop=()) -> list:
    """The 20 reports of one record as the link sends them: its header, then 19 of data. drop: which not to give."""
    out = [bytes([fnlink.EVT_SCOPE_HEADER, seq & 0xFF, ch, 56]) + struct.pack("<I", tick) + STATE]
    for off in CHUNKS:
        part = data[off:off + fnlink.PAYLOAD_MAX]
        out.append((bytes([fnlink.EVT_SCOPE_DATA, seq & 0xFF, ch, len(part)]) + struct.pack("<I", off) + part).ljust(64, b"\0"))
    return [r for k, r in enumerate(out) if k not in drop]


# ---------------------------------------------------------------- the assembler
asm, given = fnlink.ScopeAssembler(), []
drops = {252: range(0, 10), 254: (11,), 256: range(0, 20), 258: (0,)}      # of CH1's records; CH2's all arrive
stream = []
for n in range(250, 262):
    stream += reports(0, n, bytes([n & 0xFF]) * 1024, drop=drops.get(n, ())) + reports(1, n, bytes([n & 0xFF]) * 1024)
stream += reports(0, 262)[:7]                                                # the capture ends in the middle of a record
for r in stream:
    rec = asm.feed(r)
    if rec:
        given.append((rec["channel"], rec["seq"], rec["data"]))
check("assembler: every record whose 20 reports arrive is given, with its bytes, through the numbers' turn at 255",
      [(c, s) for c, s, _ in given] == [(c, n & 0xFF) for n in range(250, 262) for c in (0, 1) if not (c == 0 and n in drops)]
      and all(d == bytes([s]) * 1024 for _, s, d in given), str([(c, s) for c, s, _ in given]))
check("assembler: what it says of the four that did not: the header and nine reports lost, one report lost, all lost, the header lost",
      asm.lost() == ["CH1 252: 520 of its 1024 bytes arrived, from byte 504 on, without its header",
                     "CH1 254: its header and 968 of its 1024 bytes arrived; the report at byte 560 did not",
                     "CH1 0: none of its reports arrived",
                     "CH1 2: 1024 of its 1024 bytes arrived, from byte 0 on, without its header"], str(asm.lost()))
check("assembler: the record the capture ends in the middle of is not among the lost", not any("CH1 6" in l for l in asm.lost()))
asm = fnlink.ScopeAssembler()
got = [r for r in (asm.feed(x) for x in reports(0, 9)[5:] + reports(1, 9) + reports(0, 10) + reports(1, 10)) if r]
check("assembler: a capture that starts in the middle of a record gives the ones after it and calls none lost",
      [(r["channel"], r["seq"]) for r in got] == [(1, 9), (0, 10), (1, 10)] and asm.lost() == [], str(asm.lost()))
asm = fnlink.ScopeAssembler()
got = [r for r in (asm.feed(x) for x in reports(0, 1) + reports(0, 2)[:9] + reports(0, 3) + reports(0, 4)) if r]
check("assembler: a record cut short by the next one's header is lost with what arrived of it",
      [r["seq"] for r in got] == [1, 3, 4] and asm.lost() == ["CH1 2: its header and 448 of its 1024 bytes arrived"], str(asm.lost()))


# ---------------------------------------------------------------- `scope`, with the instrument stood in for
class ScopeBench(Bench):
    """The instrument with its oscilloscope's stream: on STREAM it sends these reports, and INFO gives the
    link's count of records copied and skipped, which grow by `copied` and `skipped` over the capture."""

    def __init__(self, sending: list, copied: int, skipped: int = 0):
        super().__init__(mode=2)
        self.sending, self.count, self.grow = sending, [1000, 3], (copied, skipped)

    def write(self, rq) -> None:
        super().write(rq)
        if rq[0] == fnlink.CMD_INFO:
            rs = bytearray(self.queue.pop())
            struct.pack_into("<III", rs, 32, 77, self.count[0], self.count[1])
            self.queue.append(bytes(rs))
        elif rq[0] == fnlink.CMD_STREAM and rq[2] & fnlink.STREAM_SCOPE:
            self.queue += self.sending
            self.count = [self.count[0] + self.grow[0], self.count[1] + self.grow[1]]


def scope(sending: list, count: int, copied: int, skipped: int = 0) -> tuple:
    with tempfile.TemporaryDirectory() as tmp:
        out = io.StringIO()
        with redirect_stdout(out):
            code = fnlink.main(["scope", tmp, "--count", str(count), "--timeout", "50"], transport=ScopeBench(sending, copied, skipped))
        return code, out.getvalue().splitlines(), sorted(p.name for p in Path(tmp).iterdir())


sending = []
for n in range(41, 46):
    sending += reports(0, n, tick=5000 + 100 * n, drop=(4,) if n == 43 else ()) + reports(1, n, tick=5002 + 100 * n)
code, lines, files = scope(sending, 9, 10)
check("scope: nine records saved of ten sent, one of CH1's with a report missing", code == 0 and len(files) == 9
      and sum(1 for l in lines if " seq " in l) == 9, str(len(files)))
check("scope: its closing lines are the files, the link's own count, how the host kept up and the record that did not arrive",
      lines[-4:-2] == ["saved        9 records: 4 of CH1, 5 of CH2",
                       "link         10 copied and 0 skipped while this ran (1010 and 3 in the link's count); it can copy one or two after the last saved"]
      and lines[-2].startswith("host         saving and printing a record took ") and lines[-2].endswith(" reports waited at most for the main loop")
      and lines[-1] == "lost         CH1 43: its header and 968 of its 1024 bytes arrived; the report at byte 168 did not", str(lines[-4:]))
code, lines, files = scope([r for n in range(1, 4) for c in (0, 1) for r in reports(c, n)], 6, 7, 1)
check("scope: with every record whole it says none was lost, and gives the link's skipped",
      code == 0 and len(files) == 6 and lines[-4:-2] == [
          "saved        6 records: 3 of CH1, 3 of CH2",
          "link         7 copied and 1 skipped while this ran (1007 and 4 in the link's count); it can copy one or two after the last saved"]
      and lines[-1] == "lost         none between the first and the last record of each channel", str(lines[-4:]))
code, lines, files = scope([r for n in range(7, 12) for c in (0, 1) for r in reports(c, n) if not (c == 0 and n == 10)], 9, 10)
check("scope: a record of which nothing arrives is named by the number missing between its neighbours'",
      lines[-1] == "lost         CH1 10: none of its reports arrived", lines[-1])




class SmallQueue:
    """A transport that, as hidapi does, keeps only the last 30 reports nobody has read. The instrument's
    clock is the reader's own: a report arrives for each one read, and `away(ms)` is the reader not reading
    for that long while a report arrives every millisecond. So what is lost does not depend on how long a
    sleep takes on the machine that runs this."""

    def __init__(self, sending: list, keep: int = 30):
        self.pending, self.kept, self.keep, self.lock, self.dropped = list(sending), [], keep, threading.Lock(), 0

    def read(self, timeout_ms):
        with self.lock:
            if self.kept:
                return self.kept.pop(0)
            if self.pending:
                return self.pending.pop(0)
        time.sleep(0.0002)
        return None

    def away(self, ms: int, someone_reads: bool = False) -> None:
        for _ in range(ms):
            with self.lock:
                if not self.pending:
                    return
                self.kept.append(self.pending.pop(0))
                if len(self.kept) > self.keep:
                    self.kept.pop(0)
                    self.dropped += 1
            if someone_reads:
                time.sleep(0.001)                       # the thread that reads has this long to take it

    def write(self, report) -> None:
        pass


def slow_reader(transport, queue: SmallQueue, records: int) -> tuple:
    """Assemble records from a transport, not reading for 40 ms after each from the third on, as a slow save would."""
    asm, got = fnlink.ScopeAssembler(), 0
    while got < records:
        rs = transport.read(300)
        if rs is None:
            break
        if asm.feed(rs) is not None:
            got += 1
            if got >= 3:
                queue.away(40, someone_reads=transport is not queue)
    return got, asm.lost()


burst = [r for n in range(1, 9) for c in (0, 1) for r in reports(c, n)]
bare = SmallQueue(burst)
got, lost = slow_reader(bare, bare, 16)
check("drain: without it, a reader away for 40 ms after each record gets 10 of 16 from a queue of 30, which drops 60 reports: "
      "the header and nine reports of six records, the kind of loss seen on the unit",
      (got, bare.dropped) == (10, 60) and len(lost) == 6 and all("from byte 504 on, without its header" in l for l in lost),
      "%d %d %s" % (got, bare.dropped, lost[:2]))
small = SmallQueue(burst)
drain = fnlink.Drain(small)
got, lost = slow_reader(drain, small, 16)
back = drain.close()
check("drain: with it, the same reader gets all sixteen, the queue of 30 never dropped one, and the transport comes back",
      got == 16 and lost == [] and small.dropped == 0 and back is small and drain.most >= 1, "%d %d %s" % (got, small.dropped, lost[:2]))


class Broken:
    def read(self, timeout_ms):
        raise fnlink.LinkError("the device went away")

    def write(self, report) -> None:
        pass


drain = fnlink.Drain(Broken())
try:
    drain.read(200)
    raised = False
except fnlink.LinkError as e:
    raised = "went away" in str(e)
drain.close()
check("drain: an error of the transport in its thread reaches whoever reads", raised)

# ---------------------------------------------------------------- `levels` on built ramps
def ramp_records(folder: Path, edges: dict, pairs: int = 40, noise: float = 0.45, low: float = 96.0, high: float = 176.0) -> None:
    """Records of a slow triangle seen by two channels whose levels begin at edges[channel][level] (in even
    levels): each sample is the ramp plus a little noise, put on the last level that begins at or below it."""
    rng = random.Random(7)
    for k in range(pairs):
        phase = rng.random()
        for ch in (0, 1):
            data = bytearray([6])
            for i in range(1023):
                x = (phase + i / 1250.0) % 1.0                                 # 1250 samples to a period: 0.82 of it in a record
                v = low + (high - low) * (2 * x if x < 0.5 else 2 - 2 * x) + rng.gauss(0.0, noise)
                level = max(l for l, e in edges[ch].items() if e <= v)
                data.append(level)
            (folder / ("scope_%06d_ch%d_t%d.bin" % (2 * k + ch, ch + 1, 1000 * k + 2 * ch))).write_bytes(STATE + bytes(data))


def uneven(period: int, narrow: float, shift: int) -> dict:
    """Levels 60 to 200 of which every period-th is `narrow` wide and the one after it takes up the rest."""
    edges, at = {}, 60.0
    for level in range(60, 201):
        edges[level] = at
        kind = (level + shift) % period
        at += narrow if kind == 0 else (2.0 - narrow if kind == 1 else 1.0)
    scale = 140.0 / (at - 60.0)
    return {l: 60.0 + (e - 60.0) * scale for l, e in edges.items()}


def drifting(period: int, shift: int, by: float = 0.2) -> dict:
    """Levels 60 to 200 that are `by` wider than the mean for half of every period and as much narrower for
    the other half: no level is far from the mean's width, and their centres wander from an even scale."""
    edges, at = {}, 60.0
    for level in range(60, 201):
        edges[level] = at
        at += 1.0 + by if (level + shift) % period < period // 2 else 1.0 - by
    scale = 140.0 / (at - 60.0)
    return {l: 60.0 + (e - 60.0) * scale for l, e in edges.items()}


def run(*argv) -> tuple:
    out = io.StringIO()
    try:
        with redirect_stdout(out):
            code = fnlink.main(list(argv))
    except SystemExit as e:
        code = e.code
    return code, out.getvalue().splitlines()


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    even = {l: float(l) for l in range(60, 201)}
    (tmp / "even").mkdir()
    ramp_records(tmp / "even", {0: even, 1: even})
    recs = [fnlink.read_scope_record(n) for n in sorted((tmp / "even").glob("*_ch1_*"))]
    table = fnlink.level_table(recs)
    check("levels: an even scale comes out even: every width within 0.18 of 1 and every centre within 0.15 of a level of its place",
          len(table) > 40 and all(abs(w - 1) < 0.18 and abs(off) < 0.15 for _, w, off in table.values()),
          "%.3f %.3f" % (max(abs(w - 1) for _, w, _ in table.values()), max(abs(o) for _, _, o in table.values())))
    (tmp / "uneven").mkdir()
    edges = {0: uneven(4, 0.5, 0), 1: uneven(15, 0.4, 3)}
    ramp_records(tmp / "uneven", edges)
    for ch in (0, 1):
        recs = [fnlink.read_scope_record(n) for n in sorted((tmp / "uneven").glob("*_ch%d_*" % (ch + 1)))]
        table = fnlink.level_table(recs)
        true = {l: (edges[ch][l + 1] - edges[ch][l]) for l in table}
        mean = sum(true.values()) / len(true)
        worst = max(abs(table[l][1] - true[l] / mean) for l in table)
        check("levels: CH%d built with a narrow level every %d: each width found within 0.15 of the one it was built with"
              % (ch + 1, (4, 15)[ch]), worst < 0.15 and min(w for _, w, _ in table.values()) < 0.65, "%.3f" % worst)
    (tmp / "quiet").mkdir()
    ramp_records(tmp / "quiet", {0: drifting(20, 0), 1: drifting(14, 5)}, noise=0.15)      # centres that wander, and a third of the noise
    code, lines = run("levels", str(tmp / "quiet"), "--csv", str(tmp / "levels.csv"))
    together = [l for l in lines if l.startswith("together")]
    left = [float(x) for x in together[0].split("): ")[1].replace(" levels rms", "").replace(",", "").split() if x[0].isdigit()] if together else []
    check("levels: with little noise and centres that wander, moving each level to its centre brings CH2 a fifth nearer to one "
          "line through CH1 or more",
          code == 0 and len(left) >= 2 and left[1] < 0.8 * left[0], str(together))
    noisy = [l for l in run("levels", str(tmp / "uneven"))[1] if l.startswith("together")]
    left = [float(x) for x in noisy[0].split("): ")[1].replace(" levels rms", "").replace(",", "").split() if x[0].isdigit()]
    check("levels: with a narrow level beside a wide one and the noise the unit has, it brings it nearer by less than a tenth",
          0.9 * left[0] < left[1] < left[0], str(noisy))
    rows = (tmp / "levels.csv").read_text().splitlines()
    check("levels: --csv has a row for each level of each channel", rows[0] == "channel,level,samples,width,off_levels"
          and {r.split(",")[0] for r in rows[1:]} == {"1", "2"} and lines[-1].startswith("csv          %d levels" % (len(rows) - 1)), lines[-1])
    (tmp / "short").mkdir()
    ramp_records(tmp / "short", {0: even, 1: even}, pairs=4, low=120.0, high=150.0)
    code, lines = run("levels", str(tmp / "short"))
    check("levels: a ramp over too little of the screen is refused, with how many levels it takes",
          code == 2 and not any(l.startswith("  widths") for l in lines), str(lines[-1:]))

for folder, why in ((ROOT / "sessions" / "2026-12-01_curve" / "same_signal", "the generator's sine at 100 Hz, with its steps"),
                    (ROOT / "sessions" / "2026-12-01_low_frequency" / "odd_tones_rc", "seven tones at once")):
    code, lines = run("levels", str(folder))
    check("levels: refuses %s (%s): not a slow ramp" % (folder.name, why), code == 2 and not any(l.startswith("  widths") for l in lines))

# ---------------------------------------------------------------- the unit's capture of 2026-12-09
code, lines = run("levels", str(UNIT))
check("the unit's triangle: 80 records of each channel, and the figures of the write-up for CH1",
      code == 0 and lines[0].startswith("records      80 of CH1 and 80 of CH2") and lines[0].endswith("800us a sample")
      and lines[1] == "CH1          81840 samples at 1V per division; levels 190 to 230 measured, the 14 at each end of what the ramp covers left out"
      and lines[2] == "  widths     0.33 to 2.53 of the levels around; 12 of the 41 under 0.70 and 2 over 1.50"
      and lines[3] == "  centres    as far as 0.72 levels (28.9mV) from an even scale, 0.32 rms (12.9mV)"
      and lines[4] == "  repeat     every other record against the rest: the centres differ by 0.12 levels rms, 0.20 at most", str(lines[:5]))
check("... and for CH2",
      lines[5] == "CH2          81840 samples at 1V per division; levels 99 to 141 measured, the 14 at each end of what the ramp covers left out"
      and lines[6] == "  widths     0.28 to 2.03 of the levels around; 5 of the 43 under 0.70 and 3 over 1.50"
      and lines[7] == "  centres    as far as 0.87 levels (34.8mV) from an even scale, 0.32 rms (12.7mV)"
      and lines[8] == "  repeat     every other record against the rest: the centres differ by 0.08 levels rms, 0.18 at most", str(lines[5:9]))
check("... CH2 against one line through CH1: 0.874 levels rms as recorded and 0.771 with the levels moved to their centres",
      lines[9].startswith("together     CH2 against one line through CH1, sample by sample in every other pair (22281 samples): "
                          "0.874 levels rms (34.9mV) as recorded, 0.771 (30.8mV) with each level moved"), lines[9])
records = [fnlink.read_scope_record(n) for n in sorted(UNIT.glob("*.hex"))]
tables = [fnlink.level_table([r for r in records if r["channel"] == ch]) for ch in (0, 1)]
check("... the narrow levels of CH1 come every 3 to 5 levels and its two wide ones are 21 apart; CH2's three wide ones are 15 apart",
      [k for k in sorted(tables[0]) if tables[0][k][1] < 0.7] == [191, 194, 198, 203, 206, 210, 214, 217, 221, 224, 225, 229]
      and [k for k in sorted(tables[0]) if tables[0][k][1] > 1.5] == [195, 216]
      and [k for k in sorted(tables[1]) if tables[1][k][1] > 1.5] == [99, 114, 129]
      and [k for k in sorted(tables[1]) if tables[1][k][1] < 0.7] == [101, 117, 118, 131, 141])
jumps = [100.0 * sum(1 for r in records if r["channel"] == ch for a, b in zip(r["levels"], r["levels"][1:]) if abs(a - b) > 3)
         / sum(len(r["levels"]) for r in records if r["channel"] == ch) for ch in (0, 1)]
check("... a sample is more than three levels from the one before in 0.03 %% of CH1's and 0.07 %% of CH2's",
      ["%.2f" % j for j in jumps] == ["0.03", "0.07"], str(jumps))
check("... seven of CH1's records reach 244 and none of CH2's does",
      [sum(1 for r in records if r["channel"] == ch and r["clipped"]) for ch in (0, 1)] == [7, 0])
check("... two even scales on one signal would differ by 0.408 levels rms: what is left with the tables, 0.771, is mostly not the levels",
      abs(math.sqrt(2 / 12.0) - 0.408) < 0.0005)

# ---------------------------------------------------------------- the charge pump and the 600 records, 2026-12-09
sys.path.insert(0, str(ROOT / "second_meter"))
import bu86x  # noqa: E402
PUMP = ROOT / "sessions" / "2026-12-09_charge_pump"


def brymen(name: str) -> dict:
    """The Brymen's volts in a kept log, by the label line above each group ("" when the file has none)."""
    out, label = {}, ""
    for text in (PUMP / name).read_text().splitlines():
        if " s  " not in text:
            label = text.strip()
            continue
        out.setdefault(label, []).append(bu86x.decode_packet(bytes.fromhex(text.split(" s  ", 1)[1][:71]))["main"]["value"])
    return out


nodes = brymen("nodes.txt")
check("the pump's nodes with the Brymen: 1.5035 V on rows 1 and 6, the rail 2.7094 to 2.7564 V in six packets",
      set(nodes["row 1"] + nodes["row 6"]) == {1.5035} and len(nodes["row 9"]) == 6
      and (min(nodes["row 9"]), max(nodes["row 9"])) == (2.7094, 2.7564), str(nodes["row 9"]))
check("... not yet working: the node 2.5057 to 2.5691 V and the output 3.1400 to 3.1421 V; put right, 3.8652 to 3.8670 V and 4.8033 V rising",
      (min(nodes["row 12"]), max(nodes["row 12"])) == (2.5057, 2.5691) and (min(nodes["row 15"]), max(nodes["row 15"])) == (3.14, 3.1421)
      and (min(nodes["row 12, again"]), max(nodes["row 12, again"])) == (3.8652, 3.867) and nodes["row 15, again"] == sorted(nodes["row 15, again"])
      and nodes["row 15, again"][0] == 4.8033, str(nodes["row 12, again"]))
free, loaded, rail = brymen("out_no_probes.txt")[""], brymen("out_probes.txt")[""], brymen("rail_probes.txt")[""]
check("... the output 5.0268 to 5.0308 V with no probe, 4.6791 to 4.6803 V with both on, and the rail then 2.5591 V six times",
      (min(free), max(free), len(free)) == (5.0268, 5.0308, 6) and (min(loaded), max(loaded), len(loaded)) == (4.6791, 4.6803, 6)
      and rail == [2.5591] * 6, "%s %s" % (free, loaded))
check("... twice 3.0 V less 5.03 V is 0.32 V for each of three diodes", "%.2f" % ((6.0 - sum(free) / 6) / 3) == "0.32")
pump = [fnlink.read_scope_record(n) for n in sorted((PUMP / "pump").glob("*.hex"))]
one = [sorted(r["volts"]) for r in pump if r["channel"] == 0]
two = [r["volts"] for r in pump if r["channel"] == 1]
lows, highs = [v[len(v) // 8] for v in one], [v[-len(v) // 8] for v in one]
check("... by CH1 the node goes from 2.12 V to 5.08 V in each of its seven records: 0.44 V under the rail and a swing of 2.96 V",
      len(one) == 7 and {"%.2f" % v for v in lows} == {"2.12"} and {"%.2f" % v for v in highs} <= {"5.08", "5.12"}
      and "%.2f %.2f" % (rail[0] - 2.12, 5.08 - 2.12) == "0.44 2.96", "%s %s" % (lows, highs))
mean2 = sum(sum(v) / len(v) for v in two) / len(two)
check("... by CH2 the output is 4.545 V, the mean of its five records: 2.9 %% under the Brymen's 4.680 V",
      len(two) == 5 and "%.3f" % mean2 == "4.545" and "%.1f" % (100 * (1 - mean2 / (sum(loaded) / 6))) == "2.9", "%.4f" % mean2)


def listing(path: Path) -> tuple:
    """(by channel, the (milliseconds, number) of each record; the closing lines) of a kept output of `scope`."""
    rows, closing = {1: [], 2: []}, []
    for text in path.read_text().splitlines():
        if " seq " in text:
            head = text.split()
            rows[int(head[2][2])].append((round(float(head[0]) * 1000), int(head[4])))
        else:
            closing.append(text)
    return rows, closing


rows, closing = listing(PUMP / "records_600.txt")
check("the unit's 600 records at 50 us per division: 382 of CH1 and 218 of CH2, the link having copied 602 and skipped 218, none lost",
      closing == ["saved        600 records: 382 of CH1, 218 of CH2",
                  "link         602 copied and 218 skipped while this ran (1037 and 223 since power-on); it can copy one or two after the last saved",
                  "lost         none between the first and the last record of each channel"], str(closing))
steps = {ch: {(b[1] - a[1]) % 256 for a, b in zip(rows[ch], rows[ch][1:])} for ch in (1, 2)}
gap = {ch: sorted(b[0] - a[0] for a, b in zip(rows[ch], rows[ch][1:])) for ch in (1, 2)}
check("... each channel's numbers follow one another through the turn at 255; CH1's records are 28 to 60 ms apart, 30 the median, "
      "and CH2's 60 the median, over 12.2 s",
      steps == {1: {1}, 2: {1}} and (gap[1][0], gap[1][-1], gap[1][len(gap[1]) // 2], gap[2][len(gap[2]) // 2]) == (28, 60, 30, 60)
      and "%.1f" % ((max(rows[1][-1][0], rows[2][-1][0]) - rows[1][0][0]) / 1000.0) == "12.2", str(gap[1][:2]))
first, closing = listing(PUMP / "records_12.txt")
morning, _ = listing(ROOT / "sessions" / "2026-12-09_one_hertz_usb_records" / "records_160.txt")
check("... the instrument had been restarted since the morning (ticks of 8688 s after 9556 s) and the link's numbers went on: "
      "CH1's 212 after 211, and 435 records in its count after thirteen",
      first[1][0] == (8688683, 212) and morning[1][-1][1] == 211 and morning[1][-1][0] > 9556000
      and closing[1].startswith("link         13 copied and 5 skipped while this ran (435 and 5 since power-on)"), str(first[1][0]))

# ---------------------------------------------------------------- the 1000 records of 2026-12-09 and their twelve losses
rows, closing = listing(ROOT / "sessions" / "2026-12-09_lost_records" / "records_1000.txt")
lost = [l[13:] for l in closing if l.startswith("lost")]
check("the unit's 1000 records at 2 ms per division: 497 of CH1 and 503 of CH2 over 43.5 s, the link having copied 1012 and skipped none, twelve lost",
      closing[:2] == ["saved        1000 records: 497 of CH1, 503 of CH2",
                      "link         1012 copied and 0 skipped while this ran (2049 and 223 in the link's count); it can copy one or two after the last saved"]
      and len(lost) == 12 and len(closing) == 14
      and "%.1f" % ((max(rows[1][-1][0], rows[2][-1][0]) - min(rows[1][0][0], rows[2][0][0])) / 1000.0) == "43.5", str(closing[:2]))
begins = sorted(int(l.split("from byte ")[1].split()[0]) for l in lost if l.startswith("CH1") and "without its header" in l)
check("... six of CH1's lost their header and the 6 to 10 reports after it: what arrived begins at byte 336, at 392 four times and at 560",
      begins == [336, 392, 392, 392, 392, 560], str(begins))
check("... two of CH1's did not arrive at all, each with the CH2 record sent after it cut to its last 72 and 16 bytes",
      [l for l in lost if "none of its reports" in l] == ["CH1 23: none of its reports arrived", "CH1 68: none of its reports arrived"]
      and "CH2 114: 72 of its 1024 bytes arrived, from byte 952 on, without its header" in lost
      and "CH2 159: 16 of its 1024 bytes arrived, from byte 1008 on, without its header" in lost)
check("... one lost a single report and one its end, with the start of the next record sent",
      "CH1 203: its header and 968 of its 1024 bytes arrived; the report at byte 336 did not" in lost
      and "CH2 60: its header and 280 of its 1024 bytes arrived" in lost
      and "CH1 226: 632 of its 1024 bytes arrived, from byte 392 on, without its header" in lost)


def moment(ch: int, number: int) -> float:
    """Seconds into the capture of a record that is not there: midway between its neighbours of the channel."""
    r = rows[ch]
    k = next(k for k in range(len(r) - 1) if (r[k][1] + 1) % 256 == number and (r[k + 1][1] - 1) % 256 == number)
    return ((r[k][0] + r[k + 1][0]) / 2 - min(rows[1][0][0], rows[2][0][0])) / 1000.0


at = sorted(moment(int(l[2]), int(l.split(":")[0].split()[1])) for l in lost)
moments = [at[0]]
for x in at[1:]:
    if x - moments[-1] > 0.12:
        moments.append(x)
check("... at nine moments: 9.7, 11.6, 15.7, 16.3, 20.2, 20.8, 20.9, 21.2 and 33.7 s into the capture",
      len(moments) == 9 and all(abs(x - y) < 0.06 for x, y in zip(moments, (9.7, 11.6, 15.7, 16.3, 20.2, 20.8, 20.9, 21.2, 33.7))),
      str(["%.2f" % x for x in at]))
gap1 = sorted(b[0] - a[0] for a, b in zip(rows[1], rows[1][1:]))
check("... a pair of records every 86 ms, the median", gap1[len(gap1) // 2] == 86)

rows, closing = listing(ROOT / "sessions" / "2026-12-09_lost_records" / "records_1000_thread.txt")
check("the same on the unit with the reports read in a thread: 500 records of each channel, the link having copied 1000, none lost; "
      "4 ms the slowest record to save and print, and 29 reports the most that waited",
      closing == ["saved        1000 records: 500 of CH1, 500 of CH2",
                  "link         1000 copied and 0 skipped while this ran (3049 and 223 in the link's count); it can copy one or two after the last saved",
                  "host         saving and printing a record took 4 ms at most; 29 reports waited at most for the main loop",
                  "lost         none between the first and the last record of each channel"]
      and all({(b[1] - a[1]) % 256 for a, b in zip(rows[ch], rows[ch][1:])} == {1} for ch in (1, 2)), str(closing))

print("%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
