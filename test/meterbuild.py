"""Frames of the 2C53T's multimeter, packets of a Brymen BM869s and a stand-in for the instrument on its
link, for the checks that need a log nobody has taken yet. Every frame and packet starts from a real one
of the logs of 2026-11-30 and only its digits are changed."""
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "second_meter"))
import bu86x  # noqa: E402
import fnlink  # noqa: E402


def _real(path: Path) -> tuple:
    m = next(m for m in map(fnlink.METER_LOG_FRAME.match, path.read_text().splitlines()) if m)
    return bytes.fromhex(m.group(3)), bytes.fromhex(m.group(4))


DC_FRAME, DC_STATE = _real(ROOT / "sessions" / "2026-11-30_two_meters" / "pair_dcv_5v.txt")        # 5.054 V
AC_FRAME, AC_STATE = _real(ROOT / "sessions" / "2026-11-30_acv_pairs" / "pair_acv_50hz.txt")       # 1.0515 V 50 Hz
GLYPH = {ch: mask for mask, ch in fnlink.SEGMENT_FONT.items()}


def frame(volts: float, low: bool = None, ac: bool = False, hz: int = 50) -> tuple:
    """(frame, state) of a voltage as stock displays it: x.xxxx when LOW (by default below 2 V), x.xxx if not."""
    f, st = bytearray(AC_FRAME if ac else DC_FRAME), bytearray(AC_STATE if ac else DC_STATE)
    f[2] &= 0x07                                            # the digits' nibbles and the leading 1 out,
    f[3] = f[4] = f[5] = 0                                  # the annunciators kept
    f[6] &= 0xF0
    low = abs(volts) < 1.99995 if low is None else low
    text = "%.4f" % volts if low else "%.3f" % volts
    digits = text.replace(".", "")[1:] if low else text.replace(".", "")
    masks = [GLYPH[d] for d in digits]
    if low:
        f[8] |= 0x80
        if text[0] == "1":
            f[2] |= 0x08
    else:
        f[8] &= 0x7F
        masks[1] |= fnlink.SEG_EXTRA                        # the point before the second digit
    for k, mask in enumerate(masks):
        f[2 + k] |= mask & 0xF0
        f[3 + k] |= mask & 0x0F
    st[8:12] = struct.pack("<f", float(text))
    st[12] = 4 if low else 3
    if ac:
        f[10], f[11] = hz >> 8, hz & 0xFF
        st[18], st[19] = hz & 0xFF, hz >> 8
    return bytes(f), bytes(st)


CELL = {ch: sum(0x80 >> bu86x.SEGMENT_ORDER.index(seg) for seg in lit) for lit, ch in bu86x.CHARACTERS.items()}
BRYMEN_DC = bytes.fromhex("00 11 10 7c bf 7e a8 f8 01 00 00 00 00 00 00 00 86 86 86 86 00 00 00 00")       # 5.0673 V DC, alone
BRYMEN_AC = bytes.fromhex("00 01 11 a0 bf 7c a0 fc 01 00 7c be bf be 04 00 86 86 86 86 00 00 00 00")       # 1.0519 V AC | 50.00 Hz


def packet(volts: float, ac: bool = False) -> bytes:
    p = bytearray(BRYMEN_AC if ac else BRYMEN_DC)
    for k, ch in enumerate(("%.4f" % volts).replace(".", "")):
        p[3 + k] = CELL[ch] | (1 if k == 1 else 0)
    return bytes(p)


class Bench:
    """A transport that is the instrument on its multimeter with the generator's clips on its own leads and
    on a second meter's: it answers INFO, READ, STREAM, WAVE and FREQ as patch 7 does and, while the stream is on,
    gives a frame for every read, 165 ms of its clock apart, of what the table then in it puts out.

    The output is SWEEP_COUNT_VOLTS a count and OFFSET volts more. Stock reads STOCK_LOW of the reading over
    it on the range of four decimals and STOCK_HIGH on that of three, goes to three decimals above 1.95 V and
    back to four below 1.75 V; in AC it loses STOCK_CREST of the reading for each unit of crest factor over a
    sine's and shows no frequency for a pulse narrower than five samples. Both meters arrive at a new level
    with a time constant of 0.4 s. At the frames in LOST stock's lead has no contact and it reads zero.
    With STOCK_CORNER, stock's AC reading falls with the generator's frequency as one pole at that many hertz does.
    OUTPUT_ON is the byte FREQ answers with: the generator's output."""
    NAMES = ("Sinc", "Gauss", "Burst 10", "AM 80%", "USB Wave")
    NAMES_ADDR, TEXT_ADDR = 0x08030000, 0x08030100

    def __init__(self, measuring: int = 1, amplitude: int = 30, waveform: int = 17, mode: int = 1, features: int = 15,
                 offset: float = 0.0004, stock_low: float = 0.0006, stock_high: float = -0.0003, stock_crest: float = 0.004,
                 frames_stop_after: int = 0, lost=(), stock_corner: float = 0.0, output_on: int = 1, patch: int = 7):
        self.measuring, self.amplitude, self.waveform, self.mode, self.features = measuring, amplitude, waveform, mode, features
        self.offset, self.stock_low, self.stock_high, self.stock_crest = offset, stock_low, stock_high, stock_crest
        self.table = fnlink.wave_stored([2047] * 100, amplitude)
        self.queue, self.streaming, self.tick, self.sent, self.low = [], False, 500000, [], True
        self.shown = None                                   # what the meters have arrived at: (dc volts, ac volts)
        self.frames, self.frames_stop_after = 0, frames_stop_after
        self.writes = 0
        self.lost = set(lost)                               # frames at which stock's lead is in the air: it reads nothing
        self.hertz, self.asked = 50, []                     # the generator's frequency, and every one FREQ set
        self.stock_corner, self.output_on, self.patch = stock_corner, output_on, patch

    def output(self) -> tuple:
        s = fnlink.table_shape(self.table)
        return s["mean"] * fnlink.SWEEP_COUNT_VOLTS + self.offset, s["rms"] * fnlink.SWEEP_COUNT_VOLTS

    def memory(self, addr: int, n: int) -> bytes:
        if fnlink.WAVE_ADDR <= addr < fnlink.WAVE_ADDR + 200:
            return struct.pack("<100H", *self.table)[addr - fnlink.WAVE_ADDR:][:n]
        if fnlink.GENERATOR_ADDR <= addr < fnlink.GENERATOR_ADDR + 10:
            block = bytes([self.output_on, self.waveform, 0, 0]) + struct.pack("<I", self.hertz) + bytes([50, self.amplitude])
            return (block + bytes(64))[addr - fnlink.GENERATOR_ADDR:][:n]
        if addr == self.NAMES_ADDR:
            return struct.pack("<5I", *(self.TEXT_ADDR + 32 * k for k in range(5)))[:n]
        if self.TEXT_ADDR <= addr < self.TEXT_ADDR + 160:
            return (self.NAMES[(addr - self.TEXT_ADDR) // 32].encode() + bytes(32))[:n]
        return bytes(n)

    def write(self, rq) -> None:
        self.sent.append(bytes(rq))
        cmd, seq, n = rq[0], rq[1], rq[2]
        addr = struct.unpack_from("<I", rq, 4)[0]
        rs = bytearray(64)
        rs[0], rs[1] = cmd | 0x80, seq
        rs[4:8] = rq[4:8]
        if cmd == fnlink.CMD_INFO:
            rs[8:16] = b"2C53LINK"
            rs[16], rs[17], rs[18], rs[3] = 1, self.patch, self.mode, 44
            rs[44], rs[45], rs[46] = self.features, 5, 17
            struct.pack_into("<I", rs, 48, self.NAMES_ADDR)
        elif cmd == fnlink.CMD_STREAM:
            self.streaming = bool(n & fnlink.STREAM_METER)
            rs[8], rs[3] = n, 1
        elif cmd == fnlink.CMD_WAVE:
            vals = struct.unpack_from("<%dH" % n, rq, 8)
            if self.waveform == 17:                         # patch 6: the playing table is only written on that entry
                self.table[addr:addr + n] = fnlink.wave_stored(vals, self.amplitude)
            rs[8], rs[9], rs[3] = self.amplitude, self.waveform, 2
            if addr == 0:
                self.writes += 1
                if self.streaming:
                    self.queue.append(self.event())         # a frame may arrive ahead of the answer
        elif cmd == fnlink.CMD_FREQ:
            if not self.features & fnlink.FEATURE_FREQ:
                rs[2] = 1                                   # an older patch: unknown command
            elif not 1 <= addr <= 50000:
                rs[2] = 2
            else:
                self.hertz = addr
                self.asked.append(addr)
                per, period = (2000 * addr, 19) if 200 * addr < 4000 else (200 * addr, 1)
                div = 240_000_000 // per
                while div > 65536:
                    div, period = div >> 1, 2 * (period + 1) - 1
                struct.pack_into("<I", rs, 8, div - 1)
                rs[12], rs[13], rs[3] = period, self.output_on, 6
        elif cmd == fnlink.CMD_READ:
            rs[8:8 + n], rs[3] = self.memory(addr, n), n
        self.queue.append(bytes(rs))

    def readings(self) -> tuple:
        """(stock's volts, the second meter's volts, stock shows a frequency) 165 ms later."""
        dc, ac = self.output()
        if self.shown is None:
            self.shown = (dc, ac)
        self.shown = tuple(now + (goal - now) * 0.34 for now, goal in zip(self.shown, (dc, ac)))      # 1 - exp(-0.165 / 0.4)
        if self.measuring == 1:
            self.low = self.shown[0] < (1.95 if self.low else 1.75)
            return self.shown[0] * (1 + (self.stock_low if self.low else self.stock_high)), self.shown[0], True
        s = fnlink.table_shape(self.table)
        crest = max(s["high"] - s["mean"], s["mean"] - s["low"]) / s["rms"] if s["rms"] else 0.0
        narrow = sum(1 for v in self.table if v > s["mean"]) < 5
        pole = 1.0 / math.sqrt(1.0 + (self.hertz / self.stock_corner) ** 2) if self.stock_corner else 1.0
        return self.shown[1] * (1 - self.stock_crest * max(crest - 1.42, 0.0)) * pole, self.shown[1], not narrow

    def event(self) -> bytes:
        self.tick += 165
        self.frames += 1
        stock, self.second_volts, hz = self.readings()
        ac = self.measuring == 2
        if self.frames in self.lost:
            stock = 0.0
        f, st = frame(max(stock, 0.0), low=self.low if not ac else True, ac=ac, hz=self.hertz if hz else 0)
        st = bytearray(st)
        st[6] = self.measuring
        rs = bytearray(64)
        rs[0], rs[2] = fnlink.EVT_METER, 1
        struct.pack_into("<I", rs, 4, self.tick)
        rs[8:20], rs[20], rs[24:64] = f, fnlink.FUNCTION_AC_V if ac else 0x0C, st
        return bytes(rs)

    def read(self, timeout_ms):
        if self.queue:
            return self.queue.pop(0)
        if self.streaming and not (self.frames_stop_after and self.frames >= self.frames_stop_after):
            return self.event()
        return None


class Second:
    """The second meter on the same clips as a Bench: a packet for about every 197 ms of the bench's clock."""

    def __init__(self, bench: Bench, ac: bool = False):
        self.bench, self.ac, self.error, self.last, self.stopped = bench, ac, None, bench.tick, False

    def take(self) -> list:
        out = []
        while self.bench.tick - self.last >= 197 and self.bench.shown is not None:
            self.last += 197
            out.append(packet(max(self.bench.second_volts, 0.0), self.ac))
        return out

    def stop(self) -> None:
        self.stopped = True
