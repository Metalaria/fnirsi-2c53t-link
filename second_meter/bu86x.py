#!/usr/bin/env python3
"""
bu86x.py - read a Brymen BM869s through its BU-86X USB cable, and keep what it sends.

The second multimeter of this repository's comparisons is a Brymen BM869s. Until now its figures
were read off its display by the owner; this tool reads them from the cable instead and keeps the
raw packets, so that what the meter sends in each of its functions is on record.

It only reads. The one thing it sends is the request every program for this cable sends (three
bytes, below); nothing in the meter can be changed through the cable.

What was known of the cable and the packet when this was written, and from where. The first log
(sessions/2026-11-30_brymen, written up in docs/brymen_bm869s_packets.md) agrees with all of it:
  - libsigrok, src/serial_hid_bu86x.c: USB HID, 0820:0001, report 0 only; the host writes
    00 86 66 and the meter's 24-byte packet comes back as three 8-byte reports.
  - libsigrok, src/dmm/bm86x.c, and Brymen's "BM860/BM860s 500000 count dual display DMMs
    protocol": bytes 16..19 of a packet are 0x86; bytes 3..8 are the six cells of the main display
    and 10..13 the four of the secondary one; a cell has its segments in bits 7..1 in the order
    b g c d a f e, and bit 0 is the decimal point before that digit (or an annunciator in the first
    and last cells); bit 7 of byte 2 and bit 4 of byte 9 are the two minus signs.
  - electronica-app (github.com/Metalaria/electronica-app), which reads this meter with that
    exchange on Windows, macOS and Android, and falls back to a feature report where the system
    refuses the output report.

The text a guide's log has beside each packet (the characters of the two displays) is a convenience
for whoever is at the meter. The record is the 24 bytes.

    python bu86x.py info
    python bu86x.py read --count 10
    python bu86x.py guide bm869s_guide.txt --out brymen.txt

`fnlink.py meter --second-meter` uses this module to put this meter's readings in its own log.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

VID, PID = 0x0820, 0x0001
REQUEST = bytes((0x00, 0x86, 0x66))
PACKET_LEN = 24
REPORT_LEN = 8


class CableError(RuntimeError):
    pass


def packet_valid(data: bytes, at: int = 0) -> bool:
    """A packet as sigrok accepts it: 24 bytes with 0x86 in bytes 16..19."""
    return len(data) - at >= PACKET_LEN and all(data[at + k] == 0x86 for k in range(16, 20))


def find_packet(data: bytes):
    """The first valid packet in the bytes received (the reports may arrive shifted), or None."""
    for at in range(len(data) - PACKET_LEN + 1):
        if packet_valid(data, at):
            return bytes(data[at:at + PACKET_LEN])
    return None


# Seven segments to a character. Bits 7..1 of a cell are b g c d a f e.
SEGMENT_ORDER = "bgcdafe"
CHARACTERS = {"abcdef": "0", "bc": "1", "abdeg": "2", "abcdg": "3", "bcfg": "4", "acdfg": "5", "acdefg": "6",
              "abc": "7", "abcdefg": "8", "abcdfg": "9", "g": "-", "def": "L", "adef": "C", "aefg": "F",
              "bcdeg": "d", "cdeg": "o", "adefg": "E", "eg": "r", "c": "i", "ceg": "n", "": " "}


def cell_character(byte: int) -> str:
    """The character of a display cell, '?' for a pattern not in the table."""
    lit = "".join(sorted(SEGMENT_ORDER[k] for k in range(7) if byte & (0x80 >> k)))
    return CHARACTERS.get(lit, "?")


def display_text(packet: bytes, first: int, cells: int, minus: bool) -> str:
    """The characters of a display: its cells from byte `first`, with the points between them."""
    out = "-" if minus else ""
    for pos in range(cells):
        byte = packet[first + pos]
        if 0 < pos < 5 and byte & 0x01:        # bit 0 of the first cell and of the main display's sixth are annunciators
            out += "."
        out += cell_character(byte)
    return out.strip()


def packet_text(packet: bytes) -> str:
    """Both displays as text, for whoever is at the meter. Not the record: the bytes are."""
    main = display_text(packet, 3, 6, bool(packet[2] & 0x80))
    second = display_text(packet, 10, 4, bool(packet[9] & 0x10))
    return 'main "%s"  second "%s"' % (main, second)


# ---- what a packet says ------------------------------------------------------------------------
# The units, prefixes and marks are those of the published layout. The log of 2026-11-30 has every one
# used below except the k prefix of the main display (seen later that day, on a resistor), the k and M
# of the secondary one and the low battery, which are published and have not been seen; VFD, REC and
# CREST are from that log alone (docs/brymen_bm869s_packets.md).
SCALE = {"": 1.0, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6}


def _number(text: str):
    """The number a display shows, or None for an overload, a word, dashes or a blank."""
    body = text.replace(" ", "")
    digits = body.lstrip("-").replace(".", "", 1)
    return float(body) if digits.isdigit() and not body.endswith(".") else None


def _display(text: str, unit: str, prefix: str, ac: bool, dc: bool) -> dict:
    value = _number(text)
    return {"text": text, "value": None if value is None else value * SCALE[prefix], "unit": unit, "prefix": prefix,
            "ac": ac, "dc": dc, "overload": "0L" in text.replace(".", "").replace(" ", "")}


def decode_packet(p: bytes) -> dict:
    """The two displays of a valid packet and its marks. `second` is None when that display is blank."""
    if not packet_valid(p):
        raise ValueError("not a BM869s packet")
    temperature = bool(p[2] & 0x0E)
    degrees = cell_character(p[8]) if temperature and cell_character(p[8]) in "CF" else ""
    # (a blank cell inside a display is a space in the log's text; a reading has none)
    main_text = display_text(p, 3, 5 if degrees else 6, bool(p[2] & 0x80)).replace(" ", "")
    second_text = display_text(p, 10, 4, bool(p[9] & 0x10)).replace(" ", "")
    diode = second_text == "diod"

    unit = ("V" if p[8] & 0x01 else "A" if p[14] & 0x80 else "F" if p[14] & 0x20 else "S" if p[14] & 0x10
            else "dBm" if p[15] & 0x02 else "Hz" if p[15] & 0x01 else "Ohm" if p[15] & 0x10
            else "%" if p[15] & 0x80 else "deg" + degrees if degrees else "")
    prefix = ""
    if unit != "dBm":                                   # the m of dBm is not a prefix
        prefix = ("M" if p[15] & 0x20 else "k" if p[15] & 0x40 else "m" if p[15] & 0x04
                  else "u" if p[15] & 0x08 else "n" if p[14] & 0x40 else "")
    main = _display(main_text, unit, prefix, bool(p[2] & 0x01), bool(p[1] & 0x10))

    second = None
    if second_text and not diode:
        unit2 = ("V" if p[14] & 0x08 else "A" if p[9] & 0x04 else "%" if p[9] & 0x08 else "Hz" if p[14] & 0x04
                 else "deg" + degrees if p[9] & 0x40 and degrees else "")
        prefix2 = "M" if p[14] & 0x01 else "k" if p[14] & 0x02 else "m" if p[9] & 0x02 else "u" if p[9] & 0x01 else ""
        second = _display(second_text, unit2, prefix2, bool(p[9] & 0x20), False)

    marks = [name for name, on in (
        ("VFD", p[2] & 0x40), ("diode", diode), ("continuity", p[10] & 0x01), ("REL", p[3] & 0x01), ("HOLD", p[1] & 0x08),
        ("REC", p[1] & 0x02), ("CREST", p[1] & 0x04),
        ("MAX", p[1] & 0xE0 == 0x20), ("MIN", p[1] & 0xE0 == 0x40), ("AVG", p[1] & 0xE0 == 0x80),
        ("low battery", p[9] & 0x80)) if on]
    return {"main": main, "second": second, "auto": bool(p[1] & 0x01), "marks": marks}


def _display_reading(d: dict) -> str:
    kind = " AC+DC" if d["ac"] and d["dc"] else " AC" if d["ac"] else " DC" if d["dc"] else ""
    unit = d["prefix"] + d["unit"]
    # A display with a point and nothing else is not a reading: say so, not ". MOhm" (dashes stay dashes).
    text = d["text"] if d["text"].strip(". ") else "no digits"
    return text + (" " + unit if unit else "") + kind


def reading_text(packet: bytes) -> str:
    """A packet as a reading: "5.0466 V DC | 0.037 V AC", ".0L MOhm", "0.131 V DC [CREST MAX]", "no digits MOhm"."""
    d = decode_packet(packet)
    out = _display_reading(d["main"])
    if d["second"]:
        out += " | " + _display_reading(d["second"])
    if d["marks"]:
        out += " [%s]" % " ".join(d["marks"])
    return out


class Poller:
    """
    Keeps asking the meter for packets from a thread of its own, so that a program reading another
    instrument does not wait for this one (the meter answers between thirteen times and once a second).
    """

    def __init__(self, cable):
        import threading
        self.cable = cable
        self.error = None
        self._fresh = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="bu86x", daemon=True)

    def start(self) -> "Poller":
        self._thread.start()
        return self

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                packet = read_packet(self.cable)
                if packet is None:
                    self._stop.wait(0.05)               # a silent meter: do not spin
                    continue
                with self._lock:
                    self._fresh.append(packet)
        except CableError as e:
            self.error = str(e)

    def take(self) -> list:
        """The packets that have arrived since the last call, oldest first."""
        with self._lock:
            fresh, self._fresh = self._fresh, []
        return fresh

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(3)
        self.cable.close()


def second_meter_line(packet: bytes) -> str:
    """The line another tool's log gets for a packet of this meter: the reading, then the 24 bytes."""
    return "%12s second    %-36s bm869s %s" % ("", reading_text(packet), packet.hex(" "))


def packet_line(tick: float, packet: bytes) -> str:
    return "%9.3f s  %s  %s" % (tick, packet.hex(" "), packet_text(packet))


class HidCable:
    """The BU-86X over hidapi."""

    def __init__(self):
        try:
            import hid
        except ImportError as e:
            raise CableError("hidapi bindings missing: python -m pip install hidapi") from e
        found = hid.enumerate(VID, PID)
        if not found:
            raise CableError("no %04x:%04x device: is the BU-86X cable plugged in?" % (VID, PID))
        self.name = (found[0].get("product_string") or "BU-86X").strip()
        self.dev = hid.device()
        self.dev.open_path(found[0]["path"])
        self.feature = False

    def request(self) -> None:
        # hidapi wants the report id first; the cable has report 0 only.
        report = b"\x00" + REQUEST
        try:
            if not self.feature and self.dev.write(report) >= 0:
                return
            # A cable whose descriptor has no output report: the same bytes as a feature report.
            if self.dev.send_feature_report(report) < 0:
                raise CableError("the cable took the request neither as an output nor as a feature report: %s" % self.dev.error())
        except (OSError, ValueError) as e:
            raise CableError("the cable did not take the request (unplugged?): %s" % e) from e
        self.feature = True

    def read(self, timeout_ms: int) -> bytes:
        try:
            return bytes(self.dev.read(REPORT_LEN, timeout_ms))
        except (OSError, ValueError) as e:
            raise CableError("the cable stopped answering (unplugged?): %s" % e) from e

    def close(self) -> None:
        self.dev.close()


def drain(cable) -> None:
    """Throw away reports left from before, so that the next packet is the answer to the next request."""
    for _ in range(16):
        if not cable.read(1):
            return


def read_packet(cable, wait_ms: int = 400, tries: int = 3):
    """One request and the packet that answers it; None when the meter does not answer."""
    for _ in range(tries):
        drain(cable)
        cable.request()
        got = b""
        for _ in range(8):
            chunk = cable.read(wait_ms)
            if not chunk:
                break
            got += chunk
            packet = find_packet(got)
            if packet:
                return packet
    return None


def cmd_info(cable, args) -> int:
    print("cable     %s (%04x:%04x)" % (cable.name, VID, PID))
    packet = read_packet(cable)
    if packet is None:
        print("meter     no answer: is the meter on, and the cable's head on its back?")
        return 1
    print("meter     answers: %s" % packet.hex(" "))
    print("          %s" % packet_text(packet))
    print("cable     request sent as %s report" % ("a feature" if cable.feature else "an output"))
    return 0


def cmd_read(cable, args) -> int:
    start = time.monotonic()
    for _ in range(args.count):
        packet = read_packet(cable)
        tick = time.monotonic() - start
        print("%9.3f s  %s  %s" % (tick, packet.hex(" "), reading_text(packet)) if packet else "%9.3f s  no answer" % tick, flush=True)
        time.sleep(args.pause)
    return 0


def guide_steps(text: str) -> list:
    """The steps of a guide file: one a line; empty lines and lines beginning with # are not steps."""
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def cmd_guide(cable, args, ask=input, clock=time.monotonic) -> int:
    """
    Go through a list of steps: show each, wait for Enter, and keep the packets the meter sends
    then. What is typed before Enter is kept as a note; "s" skips the step and "q" ends the log.
    """
    steps = guide_steps(Path(args.guide).read_text(encoding="utf-8"))
    lines = []

    def say(line: str) -> None:
        print(line, flush=True)
        lines.append(line)

    start = clock()
    say("bu86x     %s  %s" % (time.strftime("%Y-%m-%dT%H:%M:%S"), args.label or Path(args.guide).name))
    say("          %d steps; at each, do what it says on the meter and press Enter when its display has settled" % len(steps))
    say('          (type a note before Enter to keep it; "s" skips the step; "q" ends the log)')
    done = 0
    try:
        for number, step in enumerate(steps, 1):
            say("step      %d/%d  %s" % (number, len(steps), step))
            typed = ask("> ").strip()
            if typed.lower() == "q":
                say("%9.3f s  ended by the owner" % (clock() - start))
                break
            if typed.lower() == "s":
                say("%9.3f s  skipped" % (clock() - start))
                continue
            if typed:
                say("%9.3f s  note      %s" % (clock() - start, typed))
            for _ in range(args.packets):
                packet = read_packet(cable)
                tick = clock() - start
                say(packet_line(tick, packet) if packet else "%9.3f s  no answer" % tick)
            done += 1
    except (KeyboardInterrupt, EOFError):
        say("%9.3f s  interrupted" % (clock() - start))
    say("end       %.1f s, %d of %d steps taken" % (clock() - start, done, len(steps)))
    if args.out:
        with open(args.out, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        print("log       appended to %s" % args.out)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Read a Brymen BM869s through its BU-86X cable (read-only).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="find the cable and ask the meter for one packet")
    p = sub.add_parser("read", help="print packets as they are read")
    p.add_argument("--count", type=int, default=10)
    p.add_argument("--pause", type=float, default=0.2, help="seconds between requests")
    p = sub.add_parser("guide", help="go through the steps of a file, keeping the packets of each")
    p.add_argument("guide", help="text file, one step a line")
    p.add_argument("--out", help="append the log to this file")
    p.add_argument("--label", help="a name for the log's first line")
    p.add_argument("--packets", type=int, default=6, help="packets kept at each step")
    args = ap.parse_args(argv)
    try:
        cable = HidCable()
    except CableError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    try:
        return {"info": cmd_info, "read": cmd_read, "guide": cmd_guide}[args.cmd](cable, args)
    except CableError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    finally:
        cable.close()


if __name__ == "__main__":
    sys.exit(main())
