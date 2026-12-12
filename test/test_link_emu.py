#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Emulated end-to-end test of a stock-link image.

    python3 test/test_link_emu.py --stock APP_2C53T_V1.2.0_251015.bin --image APP_2C53T_V1.2.0_link.bin

Runs the patched image's real code -- the hooked SysTick handler, stock's USB interrupt
handler and usbd core, and the cave -- in Unicorn against a register-level model of the USB
device peripheral and a minimal host (usbemu.py). It first enumerates the UNPATCHED image as
a control: if the model were wrong, stock's own mass-storage device would not enumerate.

Needs: pip install unicorn. Exit status 0 only if every check passes.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import threading
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_link_image as builder  # noqa: E402
import fnlink  # noqa: E402
import usbemu  # noqa: E402
from usbemu import UsbEmu, Nak, Stall, UDEV, SYSTEM_MODE, X_TICK_COUNT  # noqa: E402

LINK_RAM = 0x20037000
LINK_RAM_LIMIT = 0x20037FE0
LINK_MAGIC = 0x4B4E4C33
STATE_BASE = 0x200000F8
CH1_BUF, CH2_BUF = 0x200006A8, 0x20000AA8
METER_TX_BUF = 0x20000005
TASK_STACK_TOP = 0x20035F00
EVENTS = (0x90, 0xA0, 0xA1, 0xB0)
STOCK_CLASS, STOCK_DESC = 0x20000030, 0x20000058
CAVE_ADDR = 0x080BE700
BOOT_HOLDOFF, SETTLE = 3000, 1000

STREAM_METER, STREAM_SCOPE, STREAM_STATUS = 1, 2, 4
REPORT_DESC = bytes.fromhex("0600ff0901a101150026ff00750895400901810295400901910 2c0".replace(" ", ""))

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print("%s  %s%s" % ("ok  " if cond else "FAIL", name, (" -- " + detail) if detail and not cond else ""))


def make(image, ram):
    e = UsbEmu(image, ram)
    e.stock_usb_init()
    # A stand-in "factory" pattern below the application, so reads of 0x08006000 are testable.
    e.mu.mem_protect(0x08000000, 0x100000, 7)
    e.mu.mem_write(0x08006000, bytes((i * 7 + 3) & 0xFF for i in range(0x1000)))
    e.mu.mem_protect(0x08000000, 0x100000, 5)
    return e


def stock_disconnect(e):
    """The two writes stock does on every mode change and before saving settings."""
    e.cntr |= 2
    e.cfg |= 2


def stock_connect(e):
    """The two writes stock does when the USB Sharing screen is up."""
    e.cntr &= ~2
    e.cfg &= ~2


def poll_in(e):
    """One millisecond on the bus: a start of frame, then the host polls the IN endpoint."""
    e.sof()
    try:
        return e.host_in(1)
    except Nak:
        return None


def request(e, cmd, seq=0, length=0, addr=0, events=None, data=b""):
    """Send a request and return its response. Events queued ahead of it are appended to
    `events` if given, otherwise dropped."""
    rq = bytes([cmd, seq, length, 0]) + struct.pack("<I", addr) + data + bytes(56 - len(data))
    e.host_out(1, rq)
    for _ in range(100):
        try:
            rs = e.host_in(1)
        except Nak:
            e.sof()
            continue
        if rs[0] not in EVENTS:
            return rs
        if events is not None:
            events.append(rs)
    raise RuntimeError("no response")


def io_capture(fn) -> tuple:
    """(what fn returned, what it printed)."""
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn()
    return rc, buf.getvalue()


def drain(e, limit=200):
    """Collect event reports until the device has nothing more to send."""
    out, idle = [], 0
    while idle < 3 and len(out) < limit:
        rs = poll_in(e)
        if rs is None:
            idle += 1
        else:
            idle = 0
            out.append(rs)
    return out


def feed_meter(e, frame, sof_every=1):
    """Deliver a frame from the meter chip one byte per millisecond, as on the wire."""
    for i, b in enumerate(frame):
        e.uart_byte(b)
        if (i + 1) % sof_every == 0:
            e.sof()


def task_view(e, snaps):
    """What must be identical between stock and the patched image after running the fpga
    task: its registers at every command boundary, all SRAM below the test stacks, the
    task's own live frame, and every peripheral write."""
    ram = bytes(e.mu.mem_read(0x20000000, 0x35000))
    frame = bytes(e.mu.mem_read(TASK_STACK_TOP - 0x38, 0x38))
    return snaps, ram, frame, dict(e.regs), e.spi_count


def read_mem(e, addr, n, seq=0):
    out = b""
    while len(out) < n:
        k = min(56, n - len(out))
        rs = request(e, 0x02, seq, k, addr + len(out))
        if rs[2] != 0 or rs[3] != k:
            raise RuntimeError("read failed at %08X: status %d n %d" % (addr + len(out), rs[2], rs[3]))
        out += rs[8:8 + k]
    return out


def language_ok(image, ram, cursor, language):
    """Run stock's Settings OK handler (0x0800BD60) on the Language row with the cursor on
    `cursor` and the language byte at `language`, up to the instruction after the one that
    stores the language. Calls into stock are skipped (there is no scheduler here); a call
    into the cave is followed. Returns the language stored, the registers stock still uses
    and every SRAM write."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
    from unicorn import arm_const as A
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    mu.mem_map(0x08000000, 0x100000)
    mu.mem_write(0x08007000, image)
    mu.mem_map(0x20000000, 0x40000)
    mu.mem_write(0x20000000, ram)
    for off, v in ((0xF68, 4), (0xF69, 1), (0xF6A, 0), (0xF6B, cursor), (0xF60, language)):
        mu.mem_write(STATE_BASE + off, bytes([v]))
    mu.reg_write(A.UC_ARM_REG_SP, 0x20036F00)
    mu.reg_write(A.UC_ARM_REG_LR, usbemu.RET_MAGIC | 1)
    writes, steps = [], [0]

    def code(mu, addr, size, _):
        steps[0] += 1
        if addr == 0x0800BEE0 or steps[0] > 5000:
            mu.emu_stop()
        elif size == 4 and addr < CAVE_ADDR:
            h1, h2 = struct.unpack("<HH", mu.mem_read(addr, 4))
            if (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000:      # bl
                off = ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
                sgn = (h1 >> 10) & 1
                i1 = (~(((h2 >> 13) & 1) ^ sgn)) & 1
                i2 = (~(((h2 >> 11) & 1) ^ sgn)) & 1
                off |= (sgn << 24) | (i1 << 23) | (i2 << 22)
                if sgn:
                    off -= 1 << 25
                if addr + 4 + off < CAVE_ADDR:                           # a call into stock: skipped
                    mu.reg_write(A.UC_ARM_REG_R0, 1)
                    mu.reg_write(A.UC_ARM_REG_PC, (addr + 4) | 1)

    mu.hook_add(UC_HOOK_CODE, code)
    mu.hook_add(UC_HOOK_MEM_WRITE, lambda mu, acc, addr, size, value, _: (usbemu.drop_stale_it(mu), writes.append((addr, size))),
                begin=0x20000000, end=0x20035FFF)
    mu.emu_start(0x0800BD60 | 1, usbemu.RET_MAGIC, count=20000)
    at = mu.reg_read(A.UC_ARM_REG_PC)
    regs = tuple(mu.reg_read(r) for r in (A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3, A.UC_ARM_REG_R4,
                                          A.UC_ARM_REG_R5, A.UC_ARM_REG_R6, A.UC_ARM_REG_R7, A.UC_ARM_REG_R8,
                                          A.UC_ARM_REG_R9, A.UC_ARM_REG_R10, A.UC_ARM_REG_R11, A.UC_ARM_REG_R12,
                                          A.UC_ARM_REG_SP))
    return at, mu.mem_read(STATE_BASE + 0xF60, 1)[0], regs, writes


def run_code(image, ram, entry, stops, state=(), regs=(), follow=(), limit=200000, skip=None, setup=None):
    """Run code of an image from `entry` until one of `stops` (or the return to the caller) on a
    copy of `ram`, with the bytes of stock's state structure in `state` ({offset: value}) and
    the registers in `regs` ({name: value}). A bl into stock is skipped, r0 untouched, unless
    its target is in `follow`; a bl into the cave is always followed. `stops` may map an
    address to a function called with the emulator before stopping there. `skip` maps the
    entry of a routine to a function called with the emulator when it is reached, from stock
    or from the cave, after which the routine returns at once. `setup` is called with the
    emulator before it starts. Returns the emulator, the address it stopped at and the list of
    SRAM writes below the test stack."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
    from unicorn import arm_const as A
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    mu.mem_map(0x08000000, 0x100000)
    mu.mem_write(0x08007000, image)
    mu.mem_map(0x20000000, 0x40000)
    mu.mem_write(0x20000000, ram)
    for off, v in dict(state).items():
        mu.mem_write(STATE_BASE + off, bytes([v & 0xFF]))
    mu.reg_write(A.UC_ARM_REG_SP, 0x20036F00)
    mu.reg_write(A.UC_ARM_REG_LR, usbemu.RET_MAGIC | 1)
    for name, v in dict(regs).items():
        mu.reg_write(getattr(A, "UC_ARM_REG_" + name.upper()), v)
    writes, steps, at = [], [0], [None]
    stops = stops if isinstance(stops, dict) else {a: None for a in stops}
    skip = skip or {}
    if setup:
        setup(mu)

    def code(mu, addr, size, _):
        steps[0] += 1
        if addr in skip:                                                 # seen with its arguments, not run
            skip[addr](mu)
            mu.reg_write(A.UC_ARM_REG_PC, mu.reg_read(A.UC_ARM_REG_LR) | 1)
        elif addr in stops or steps[0] > limit:
            at[0] = addr
            if stops.get(addr):
                stops[addr](mu)
            mu.emu_stop()
        elif size == 4 and addr < CAVE_ADDR:
            h1, h2 = struct.unpack("<HH", mu.mem_read(addr, 4))
            if (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000:      # bl
                off = ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
                sgn = (h1 >> 10) & 1
                off |= (sgn << 24) | (((~(((h2 >> 13) & 1) ^ sgn)) & 1) << 23) | (((~(((h2 >> 11) & 1) ^ sgn)) & 1) << 22)
                if sgn:
                    off -= 1 << 25
                target = addr + 4 + off
                if target in stops:                                      # a call to a stop: seen with its arguments
                    at[0] = target
                    if stops[target]:
                        stops[target](mu)
                    mu.emu_stop()
                elif target < CAVE_ADDR and target not in follow and target not in skip:   # a call into stock: skipped
                    mu.reg_write(A.UC_ARM_REG_PC, (addr + 4) | 1)

    mu.hook_add(UC_HOOK_CODE, code)
    mu.hook_add(UC_HOOK_MEM_WRITE, lambda mu, acc, addr, size, value, _: (usbemu.drop_stale_it(mu), writes.append((addr, size, value))),
                begin=0x20000000, end=0x20035FFF)
    mu.emu_start(entry | 1, usbemu.RET_MAGIC, count=limit * 2)
    return mu, at[0] if at[0] is not None else mu.reg_read(A.UC_ARM_REG_PC), writes


REGS = ("r0", "r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11", "r12", "sp")


def regs_of(mu, names=REGS):
    from unicorn import arm_const as A
    return tuple(mu.reg_read(getattr(A, "UC_ARM_REG_" + n.upper())) for n in names)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stock", required=True, type=Path)
    ap.add_argument("--image", required=True, type=Path)
    args = ap.parse_args()
    stock = args.stock.read_bytes()
    image = args.image.read_bytes()
    manifest = json.loads(args.image.with_suffix(".json").read_text(encoding="utf-8"))
    # --key-watch and --generator-off-at-start: INFO's byte 52, and with either the flash size register after it
    FEATURES3 = ((1 if manifest.get("key_watch") else 0) | (2 if manifest.get("generator_off_at_start") else 0)
                 | (4 if manifest.get("reset_twice") else 0) | (0x18 if manifest.get("meter_trend") else 0))
    INFO_LEN = 48 if FEATURES3 else 44
    sym = {k: int(v, 16) for k, v in manifest["symbols"].items()}
    vid, pid = (int(x, 16) for x in manifest["usb_vid_pid"].split(":"))
    has_scope = "0x0803e49a" in manifest["hooks"]
    has_languages = "0x0800beca" in manifest.get("calls", [])
    # INFO's feature byte: bits 0, 1, 3 and 4 always, bit 2 with a menu, bit 5 and bit 6 with the two screens
    FEATURES = ((31 if manifest.get("menu") else 27) | (0x20 if manifest.get("generator_real_frequency") else 0)
                | (0x40 if manifest.get("meter_ac_note") else 0) | (0x80 if manifest.get("key_orders") else 0))
    menu = manifest.get("menu", [])
    # The waveform under which WAVE stores into the playing table: any, unless the image has a
    # "USB" entry in the menu, in which case only that one (patch 6).
    usb_index = next((m["index"] for m in menu if m["source"] == "usb"), 0)
    PLAYS = usb_index or 1
    print("image: %s, hooks %s" % (args.image.name, ", ".join(manifest["hooks"])))
    ram = usbemu.initial_ram(stock)
    check("patched image leaves stock's initial RAM unchanged", usbemu.initial_ram(image) == ram)

    # ---- the emulator itself: a store inside an IT block that a memory hook sees --------------
    def it_block_runs(guard, far):
        """cmp r0, #1; itte hs; movhs r3, #0xff; strbhs r3, [r4]; strhlo r2, [r4, #2]; b to
        movs r2, #7; movs r1, #2; bx lr, the branch going over one nop in the same 1 KB page
        or over eight into the next, run with r0 = 0, 0, 1, 1: (r2, r1) after each."""
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_WRITE
        from unicorn import arm_const as A
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        mu.mem_map(0x08000000, 0x1000)
        mu.mem_map(0x20000000, 0x1000)
        at = 0x080003E8 if far else 0x08000200
        mu.mem_write(at, bytes.fromhex("012826bfff2323706280") + bytes.fromhex("07e0" if far else "00e0")
                     + bytes.fromhex("c046") * (8 if far else 1) + bytes.fromhex("072202217047"))
        mu.hook_add(UC_HOOK_MEM_WRITE, lambda mu, *_: usbemu.drop_stale_it(mu) if guard else None)
        out = []
        for r0 in (0, 0, 1, 1):
            for name, v in (("R0", r0), ("R1", 0x11), ("R2", 0x22), ("R4", 0x20000100), ("LR", usbemu.RET_MAGIC | 1), ("XPSR", 0x01000000)):
                mu.reg_write(getattr(A, "UC_ARM_REG_" + name), v)
            mu.emu_start(at | 1, usbemu.RET_MAGIC, count=100)
            out.append((mu.reg_read(A.UC_ARM_REG_R2), mu.reg_read(A.UC_ARM_REG_R1)))
        return out

    right = [(7, 2)] * 4
    guarded = (it_block_runs(True, False), it_block_runs(True, True))
    bare = (it_block_runs(False, False), it_block_runs(False, True))
    check("emulator: after a store inside an IT block that a memory hook saw, both instructions the branch goes to run, in the same "
          "page and in the next (with the harness's guard; without it this unicorn %s)"
          % ("runs them too" if bare == (right, right) else "gives %s in the same page and %s in the next" % bare),
          guarded == (right, right), str(guarded))

    # ---- control: the unpatched image, as stock's USB Sharing would run it ----------------
    e = make(stock, ram)
    check("stock: disconnected after init", not e.connected())
    e.w8(SYSTEM_MODE, 7)
    e.w32(X_TICK_COUNT, 10000)
    e.tick(50)
    stock_connect(e)
    info = e.enumerate()
    d = info["device"]
    check("stock: enumerates as 2e3c:5720 rev 0200",
          struct.unpack_from("<HHH", d, 8) == (0x2E3C, 0x5720, 0x0200), d.hex())
    check("stock: product string 'AT32 Mass Storage'", info["strings"].get(2) == "AT32 Mass Storage")
    check("stock: mass-storage interface", info["config"][14:17] == bytes([0x08, 0x06, 0x50]))
    check("stock: GET_MAX_LUN = 0", e.control(0xA1, 0xFE, 0, 0, 1) == b"\x00")

    # ---- the patched image -----------------------------------------------------------------
    e = make(image, ram)
    e.audit = True
    e.w8(SYSTEM_MODE, 2)

    e.tick(BOOT_HOLDOFF - 1)
    check("boot hold-off: still disconnected, stock tables", not e.connected()
          and e.r32(UDEV + 4) == STOCK_CLASS and e.r32(UDEV + 8) == STOCK_DESC)
    e.tick(SETTLE - 1)
    check("settle: still disconnected one tick before", not e.connected())
    e.tick(5)
    check("link connects in a measurement mode", e.connected())
    check("core points at the link tables",
          e.r32(UDEV + 4) == sym["link_class_table"] and e.r32(UDEV + 8) == sym["link_desc_table"])
    check("state block initialised", e.r32(LINK_RAM) == LINK_MAGIC and e.r32(LINK_RAM + 8) == 1)

    info = e.enumerate()
    d = info["device"]
    check("link: device descriptor vid:pid", struct.unpack_from("<HH", d, 8) == (vid, pid), d.hex())
    check("link: one configuration, class per interface", d[4] == 0 and d[17] == 1 and d[7] == 64)
    c = info["config"]
    check("link: configuration is 41 bytes, HID interface, 2 endpoints",
          len(c) == 41 and c[9 + 4] == 2 and c[9 + 5] == 3, c.hex())
    check("link: interrupt IN 0x81 / OUT 0x01, 64 bytes, 1 ms",
          c[27:34] == bytes([7, 5, 0x81, 3, 64, 0, 1]) and c[34:41] == bytes([7, 5, 0x01, 3, 64, 0, 1]))
    check("link: strings", info["strings"].get(1) == "FNIRSI" and info["strings"].get(2) == "2C53T stock-link",
          repr(info["strings"]))
    check("link: serial string comes from stock's function", 3 in info["strings"])
    check("link: configured", e.r8(UDEV + 0x224) == 3)

    # What a HID host does next.
    e.control(0x21, 0x0A, 0, 0, 0)                                   # SET_IDLE
    rd = e.control(0x81, 6, 0x2200, 0, 255)
    check("link: report descriptor", rd == REPORT_DESC, rd.hex())
    check("link: report descriptor length matches HID descriptor", c[25] == len(rd))
    check("link: HID descriptor via GET_DESCRIPTOR", e.control(0x81, 6, 0x2100, 0, 9) == c[18:27])
    check("link: GET_PROTOCOL = report", e.control(0xA1, 0x03, 0, 0, 1) == b"\x01")
    try:
        e.control(0xA1, 0x01, 0x0100, 0, 64)                         # GET_REPORT: not offered
        check("link: GET_REPORT stalls", False)
    except Stall:
        check("link: GET_REPORT stalls", True)
    info2 = e.enumerate()                                            # recovers from the stall
    check("link: re-enumerates after a stalled request", info2["device"] == d)

    # INFO
    rs = request(e, 0x01, seq=0x5A)
    check("INFO: header", rs[0] == 0x81 and rs[1] == 0x5A and rs[2] == 0 and rs[3] == INFO_LEN, rs[:8].hex())
    check("INFO: tag 2C53LINK, proto 1, patch 9", rs[8:16] == b"2C53LINK" and rs[16] == 1 and rs[17] == 9)

    # ---- --generator-off-at-start: the instruction of stock's start-up code that stores the output's byte
    def gen_restore(img, word):
        """Stock's start-up code from 0x0802CE26 to 0x0802CE40, which stores the generator's settings out of the
        page's word in r2 and its frequency in r3: (ms[0xE58], [0xE59], [0xE60], [0xE61], the frequency stored,
        r0 to r7, the stack pointer and the flags after it)."""
        from unicorn import arm_const as AC
        g = make(img, ram)
        mu = g.mu
        regs = (AC.UC_ARM_REG_R0, AC.UC_ARM_REG_R1, AC.UC_ARM_REG_R2, AC.UC_ARM_REG_R3, AC.UC_ARM_REG_R4, AC.UC_ARM_REG_R5,
                AC.UC_ARM_REG_R6, AC.UC_ARM_REG_R7, AC.UC_ARM_REG_SP)
        for reg, val in zip(regs, (0x11111111, 0x22222222, word, 4321, 0x44444444, 0x55555555, 0x66666666, 0x77777777, usbemu.STACK_TOP)):
            mu.reg_write(reg, val)
        mu.reg_write(AC.UC_ARM_REG_R10, STATE_BASE)
        for off in (0xE58, 0xE59, 0xE60, 0xE61):
            g.w8(STATE_BASE + off, 0xEE)
        below = bytes(mu.mem_read(usbemu.STACK_TOP - 16, 16))
        mu.emu_start(0x0802CE26 | 1, 0x0802CE40, count=100)
        return (tuple(g.r8(STATE_BASE + off) for off in (0xE58, 0xE59, 0xE60, 0xE61)), g.r32(STATE_BASE + 0xE5C),
                tuple(mu.reg_read(reg) for reg in regs), mu.reg_read(AC.UC_ARM_REG_CPSR) >> 28,
                mu.reg_read(AC.UC_ARM_REG_PC), below == bytes(mu.mem_read(usbemu.STACK_TOP - 16, 16)))

    WORDS = (0x1E320701, 0x1E320700, 0x0A6411FF, 0x00000001)
    by_stock_gen = [gen_restore(stock, w) for w in WORDS]
    by_image_gen = [gen_restore(image, w) for w in WORDS]
    if manifest.get("generator_off_at_start"):
        check("generator off at start: through stock's start-up instructions with the hook in them, the output's byte is stored "
              "as 0 whatever the page's word has, and the waveform, the duty, the amplitude and the frequency as stock stores "
              "them; r0 to r7, the stack pointer and the flags come out as from stock's own instructions, at the same address",
              all(i[0] == (0,) + s[0][1:] and i[1:5] == s[1:5] for i, s in zip(by_image_gen, by_stock_gen))
              and [s[0][0] for s in by_stock_gen] == [w & 0xFF for w in WORDS] and by_image_gen[0][4] == 0x0802CE40,
              "%s %s" % (by_image_gen[0], by_stock_gen[0]))
    else:
        check("generator off at start: an image without the option has stock's start-up instructions there, and they store "
              "the output's byte that the page has",
              by_image_gen == by_stock_gen and image[0x0802CE2C - 0x08007000:0x0802CE30 - 0x08007000] == bytes.fromhex("8af8582e"),
              str(by_image_gen[0]))
    check("INFO: reports system mode, not subscribed", rs[18] == 2 and rs[19] == 0)
    check("INFO: reports tick count", struct.unpack_from("<I", rs, 20)[0] == e.r32(X_TICK_COUNT))

    # READ
    a = 0x0802A990
    check("READ: flash matches the image", read_mem(e, a, 200) == image[a - 0x08007000:a - 0x08007000 + 200])
    check("READ: the hook itself reads back as patched", read_mem(e, 0x0802A994, 6) != stock[0x23994:0x2399A])
    page = read_mem(e, 0x08006000, 4096)
    want = bytes((i * 7 + 3) & 0xFF for i in range(0x1000))
    check("READ: whole 4 KB settings page, byte exact", page == want, "crc %08X" % zlib.crc32(page))
    pattern = bytes((i * 5 + 1) & 0xFF for i in range(242))
    e.audit = False
    e.mu.mem_write(0x20000358, pattern)
    e.audit = True
    check("READ: SRAM", read_mem(e, 0x20000358, 242) == pattern)
    check("READ: last bytes of flash and SRAM",
          len(read_mem(e, 0x08100000 - 56, 56)) == 56 and len(read_mem(e, 0x20038000 - 56, 56)) == 56)
    for name, ln, ad, st in (("peripheral address", 4, 0x40005C40, 2), ("below flash", 4, 0x07FFFFFE, 2),
                             ("past end of flash", 8, 0x080FFFFC, 2), ("past end of SRAM", 2, 0x20037FFF, 2),
                             ("address wrap", 56, 0xFFFFFFF0, 2), ("system memory", 4, 0x1FFFF7E8, 2),
                             ("length 0", 0, 0x20000000, 3), ("length 57", 57, 0x20000000, 3)):
        rs = request(e, 0x02, 1, ln, ad)
        check("READ refused: " + name, rs[2] == st and rs[3] == 0 and rs[8:] == bytes(56), rs[:12].hex())
    rs = request(e, 0x7F, 9)
    check("unknown command answered with an error", rs[0] == 0xFF and rs[1] == 9 and rs[2] == 1)

    # strict request/response pairing
    e.host_out(1, bytes([1, 1]) + bytes(62))
    try:
        e.host_out(1, bytes([1, 2]) + bytes(62))
        check("second request is NAKed until the response is read", False)
    except Nak:
        check("second request is NAKed until the response is read", True)
    check("...and the pending response is intact", e.host_in(1)[1] == 1)
    check("...and the channel carries on", request(e, 0x01, 3)[1] == 3)
    e.host_out(1, bytes([1, 4]))                                     # short report
    check("short report answered with a length error", e.host_in(1)[2] == 3)

    # events with the link class installed
    for _ in range(20):
        e.sof()
    e.istr_flags |= 0x0800
    e.irq()                                                          # suspend
    e.istr_flags |= 0x1000
    e.irq()                                                          # wake-up
    check("SOF / suspend / wake-up handled", e.r8(UDEV + 0x224) == 3 and request(e, 0x01, 7)[1] == 7)

    # bus reset with a response pending
    e.host_out(1, bytes([1, 8]) + bytes(62))
    info3 = e.enumerate()
    check("bus reset with a response pending: clean re-enumeration",
          info3["device"] == d and request(e, 0x01, 0x11)[1] == 0x11)

    # ---- WAVE (patch 4): the generator's table, and no other byte ----------------------------
    GEN, TABLE, POINTS = 0x20000F50, 0x20000F5A, 100
    SENTINEL = 0x0ABC

    def table():
        return list(struct.unpack("<%dH" % POINTS, e.mu.mem_read(TABLE, 2 * POINTS)))

    def set_generator(waveform, amplitude, fill=True):
        e.audit = False
        e.mu.mem_write(GEN, bytes([1, waveform, 0, 0]) + struct.pack("<I", 1000) + bytes([50, amplitude]))
        if fill:
            e.mu.mem_write(TABLE, struct.pack("<%dH" % POINTS, *([SENTINEL] * POINTS)))
        e.audit = True

    def wave(first, samples, seq=0x70, count=None):
        return request(e, 0x04, seq, len(samples) if count is None else count, first,
                       data=struct.pack("<%dH" % len(samples), *samples))

    set_generator(PLAYS, 30)
    around = (bytes(e.mu.mem_read(GEN - 64, 64 + 10)), bytes(e.mu.mem_read(TABLE + 2 * POINTS, 64)))
    n_writes = len(e.writes)
    part = [0, 1, 33, 2047, 4094, 4095, 0xFFFF] + [100 * k for k in range(21)]
    rs = wave(0, part, seq=0x71)
    check("WAVE: answer header, the amplitude used and stock's waveform",
          rs[0] == 0x84 and rs[1] == 0x71 and rs[2] == 0 and rs[3] == 2 and rs[8] == 30 and rs[9] == PLAYS
          and struct.unpack_from("<I", rs, 4)[0] == 0, rs[:12].hex())
    check("WAVE: 28 samples stored with stock's scaling, values above 4094 held at 4094",
          table()[:28] == fnlink.wave_stored(part, 30) and table()[4:7] == [3741, 3741, 3741] and table()[0] == 20,
          str(table()[:8]))
    check("WAVE: the rest of the table is untouched", table()[28:] == [SENTINEL] * 72)
    ramp = [k * 4094 // 99 for k in range(POINTS)]
    answers = [wave(first, ramp[first:first + 28], seq=0x72 + first // 28) for first in range(0, POINTS, 28)]
    check("WAVE: the whole table in four requests", all(r[2] == 0 and r[3] == 2 for r in answers)
          and table() == fnlink.wave_stored(ramp, 30) and min(table()) == 20 and max(table()) == 3741)
    check("WAVE: the last sample is the last two bytes of the table", wave(99, [4094], seq=0x76)[2] == 0
          and e.r16(TABLE + 198) == 3741)
    done = table()
    for name, first, samples, count, st in (
            ("position 100", 100, [1], None, 2), ("two samples from position 99", 99, [1, 2], None, 2),
            ("28 samples from position 73", 73, [7] * 28, None, 2), ("position 0xFFFFFFFF", 0xFFFFFFFF, [1], None, 2),
            ("an address instead of a position", TABLE, [1], None, 2), ("position 0x80000000", 0x80000000, [1] * 28, None, 2),
            ("no samples", 0, [], None, 3), ("29 samples", 0, [1] * 28, 29, 3), ("255 samples", 0, [1] * 28, 255, 3)):
        rs = wave(first, samples, seq=0x77, count=count)
        check("WAVE refused: " + name, rs[0] == 0x84 and rs[2] == st and rs[3] == 0 and rs[8:] == bytes(56), rs[:12].hex())
    e.host_out(1, bytes([4, 0x78, 5, 0]) + struct.pack("<I", 0) + struct.pack("<H", 4094))
    check("WAVE refused: a report shorter than the samples it announces", e.host_in(1)[2] == 3)
    check("WAVE: nothing was stored by any refused request", table() == done)
    check("WAVE: the generator's settings and the bytes after the table are as they were",
          around == (bytes(e.mu.mem_read(GEN - 64, 64 + 10)), bytes(e.mu.mem_read(TABLE + 2 * POINTS, 64))))
    stray = ["%08X (pc %08X)" % (a, pc) for a, size, _, pc in e.writes[n_writes:]
             if pc >= CAVE_ADDR and 0x20000000 <= a < 0x20035000 and not (TABLE <= a and a + size <= TABLE + 2 * POINTS)
             and a not in (UDEV + 4, UDEV + 8, UDEV + 0x17, UDEV + 0x117, UDEV + 0x26, UDEV + 0x28, UDEV + 0x220,
                           UDEV + 0x13A, UDEV + 0x13C, UDEV + 0x140)]
    stored = [a for a, size, _, pc in e.writes[n_writes:] if pc >= CAVE_ADDR and TABLE <= a < TABLE + 2 * POINTS]
    check("WAVE: every store into stock's SRAM is 16 bits inside the table (%d stores)" % len(stored),
          not stray and len(stored) == 28 + POINTS + 1 and all(a % 2 == 0 for a in stored), ", ".join(stray[:6]))
    for ampl, used in ((10, 10), (1, 1), (0, 0), (31, 30), (200, 30)):
        set_generator(PLAYS, ampl)
        rs = wave(0, ramp[:28], seq=0x79)
        check("WAVE: amplitude %d on the instrument -> scaled by %d" % (ampl, used),
              rs[8] == used and rs[9] == PLAYS and table()[:28] == fnlink.wave_stored(ramp[:28], used)
              and max(table()[:28]) <= 20 + 4094 * 30 // 33)
    if usb_index:
        set_generator(2, 30)
        answers = [wave(first, ramp[first:first + 28]) for first in range(0, POINTS, 28)]
        check("WAVE: with a USB entry in the menu and another waveform selected, the playing table is left alone",
              all(r[2] == 0 and r[3] == 2 and r[9] == 2 for r in answers) and table() == [SENTINEL] * POINTS)
    set_generator(PLAYS, 30, fill=False)
    for first in range(0, POINTS, 28):
        wave(first, ramp[first:first + 28])
    check("WAVE: ...and written at once while the entry that plays it is selected", table() == fnlink.wave_stored(ramp, 30))
    set_generator(1, 30, fill=False)
    e.audit = False
    try:
        e.call(0x08029E14)                              # stock's own table builder, as after a key
        rebuilt = table()
    except Exception as ex:
        rebuilt = str(ex)
    e.audit = True
    check("WAVE: stock's builder rewrites the table when a setting changes (square: 20 and 3742)",
          isinstance(rebuilt, list) and set(rebuilt) == {20, 3742} and rebuilt != fnlink.wave_stored(ramp, 30), str(rebuilt)[:80])

    # ---- FREQ (patch 7): the generator's frequency, as stock's own routine programs it --------
    FREQ_AT, TMR7 = 0x20000F54, 0x40001400
    TMR7_REGS = {TMR7, TMR7 + 0x14, TMR7 + 0x28, TMR7 + 0x2C}
    CRM_CFG = 0x40021004
    PLL_240MHZ = (2 << 2) | (1 << 16) | (13 << 18) | (1 << 29)       # the 8 MHz crystal times 30, as the system clock
    TIMER_ROUTINE = 0x08029D40

    def stock_timer(img, hertz, on=1):
        """What stock's routine, in this image, writes to TMR7 for a frequency: (divider, period, the registers)."""
        s = make(img, ram)
        s.regs[CRM_CFG] = PLL_240MHZ
        s.mu.mem_write(0xE000ED88, struct.pack("<I", 0xF << 20))     # CPACR: the routine works in single precision
        s.w32(FREQ_AT, hertz)
        s.w8(GEN, on)
        s.call(TIMER_ROUTINE)
        return s.regs.get(TMR7 + 0x28), s.regs.get(TMR7 + 0x2C), dict(s.regs)

    def single(x):
        return struct.unpack("<f", struct.pack("<f", x))[0]

    def stock_numbers(hertz, clock=240_000_000):
        """The routine's arithmetic, in single precision as it does it: the divider it stores and the period."""
        per, period = single(200 * hertz), 1
        if 200 * hertz < 4000:
            per, period = single(per * 10.0), 19
        return int(single(single(single(clock) / per) - 1.0)), period

    def link_numbers(hertz, clock=240_000_000):
        """generator_timer() of link.c."""
        per, period = 200 * hertz, 1
        if per < 4000:
            per, period = per * 10, 19
        div = clock // per
        while div > 65536:
            div, period = div >> 1, 2 * (period + 1) - 1
        return div - 1, period

    def freq(hertz, seq=0x90):
        return request(e, 0x05, seq, 0, hertz)

    e.regs[CRM_CFG] = PLL_240MHZ
    seen = {f: stock_timer(stock, f)[:2] for f in (1, 2, 3, 5, 19, 20, 21, 50, 999, 1000, 12345, 35000, 49999, 50000)}
    check("stock's timer routine: 1199 and period 1 at 1 kHz, 59999 and period 19 at 2 Hz, and at 1 Hz a divider of 119999, "
          "of which the 16 bits of the register keep 54463: 2.2033 Hz",
          seen[1000] == (1199, 1) and seen[2] == (59999, 19) and seen[20] == (59999, 1) and seen[1] == (119999, 19)
          and abs(240e6 / ((119999 & 0xFFFF) + 1) / 20 / 100 - 2.2033) < 0.00005, str(seen))
    check("... and that routine's arithmetic written out in single precision gives what it wrote, at every one of those",
          all(stock_numbers(f) == seen[f] for f in seen), str([(f, stock_numbers(f), seen[f]) for f in seen if stock_numbers(f) != seen[f]]))
    apart = [f for f in range(2, 50001) if stock_numbers(f) != link_numbers(f)]
    check("the link's integers give stock's divider and period at every frequency from 2 to 50000 Hz, and all of them fit 16 bits",
          not apart and all(link_numbers(f)[0] <= 0xFFFF for f in range(1, 50001)), str(apart[:8]))
    check("... and at 1 Hz a divider of 59999 with a period of 39: a hundred updates a second",
          link_numbers(1) == (59999, 39) and 240_000_000 // (60000 * 40) == 100)

    e.audit = False
    e.mu.mem_write(GEN, bytes([1, PLAYS, 0, 0]) + struct.pack("<I", 1000) + bytes([50, 30]))
    e.audit = True
    around = (bytes(e.mu.mem_read(GEN - 64, 64 + 4)), bytes(e.mu.mem_read(GEN + 8, 2 + 2 * POINTS + 64)))
    n_writes, regs_before = len(e.writes), dict(e.regs)
    rs = freq(2000, seq=0x91)
    check("FREQ: answer header, the divider, the period and that the output is on",
          rs[0] == 0x85 and rs[1] == 0x91 and rs[2] == 0 and rs[3] == 6 and struct.unpack_from("<I", rs, 4)[0] == 2000
          and struct.unpack_from("<I", rs, 8)[0] == 599 and rs[12] == 1 and rs[13] == 1, rs[:16].hex())
    check("FREQ: the frequency is in stock's word and the timer has stock's numbers, enabled",
          e.r32(FREQ_AT) == 2000 and (e.regs.get(TMR7 + 0x28), e.regs.get(TMR7 + 0x2C)) == stock_timer(stock, 2000)[:2]
          and e.regs.get(TMR7) & 1 and e.regs.get(TMR7 + 0x14) & 1)
    same = []
    for f in seen:
        if f == 1:
            continue
        rs = freq(f)
        same.append(rs[2] == 0 and (e.regs.get(TMR7 + 0x28), e.regs.get(TMR7 + 0x2C)) == seen[f] and e.r32(FREQ_AT) == f
                    and (struct.unpack_from("<I", rs, 8)[0], rs[12]) == seen[f])
    check("FREQ: the same divider and period as stock's routine at 2, 3, 5, 19, 20, 21, 50, 999, 1000, 12345, 35000, 49999 and 50000 Hz",
          len(same) == 13 and all(same), str(same))
    rs = freq(1)
    check("FREQ: 1 Hz is 59999 and a period of 39", rs[2] == 0 and e.regs.get(TMR7 + 0x28) == 59999 and e.regs.get(TMR7 + 0x2C) == 39
          and e.r32(FREQ_AT) == 1 and rs[12] == 39)
    freq(1000)
    held = (e.r32(FREQ_AT), {a: e.regs.get(a) for a in TMR7_REGS})
    for name, hertz in (("0 Hz", 0), ("50001 Hz", 50001), ("0xFFFFFFFF", 0xFFFFFFFF), ("0x80000000", 0x80000000), ("an address", FREQ_AT)):
        rs = freq(hertz, seq=0x92)
        check("FREQ refused: " + name, rs[0] == 0x85 and rs[2] == 2 and rs[3] == 0 and rs[8:] == bytes(56), rs[:12].hex())
    check("FREQ: nothing was stored by any refused request", held == (e.r32(FREQ_AT), {a: e.regs.get(a) for a in TMR7_REGS}))
    e.audit = False
    e.w8(GEN, 0)
    e.audit = True
    held = {a: e.regs.get(a) for a in TMR7_REGS}
    rs = freq(440, seq=0x93)
    check("FREQ with the output off: the word is stored, the timer is not touched, and the answer says off",
          rs[2] == 0 and rs[13] == 0 and e.r32(FREQ_AT) == 440 and held == {a: e.regs.get(a) for a in TMR7_REGS}
          and (struct.unpack_from("<I", rs, 8)[0], rs[12]) == stock_numbers(440))
    check("... and stock's routine, switched on with that word, programs what the answer said",
          stock_timer(stock, 440)[:2] == (struct.unpack_from("<I", rs, 8)[0], rs[12]))
    e.audit = False
    e.w8(GEN, 1)
    e.audit = True
    check("FREQ: the bytes before the frequency and from the duty to past the table are as they were",
          around == (bytes(e.mu.mem_read(GEN - 64, 64 + 4)), bytes(e.mu.mem_read(GEN + 8, 2 + 2 * POINTS + 64))))
    stray = ["%08X (pc %08X)" % (a, pc) for a, size, _, pc in e.writes[n_writes:]
             if pc >= CAVE_ADDR and 0x20000000 <= a < 0x20035000 and not (a == FREQ_AT and size == 4)
             and a not in (UDEV + 4, UDEV + 8, UDEV + 0x17, UDEV + 0x117, UDEV + 0x26, UDEV + 0x28, UDEV + 0x220,
                           UDEV + 0x13A, UDEV + 0x13C, UDEV + 0x140)]
    stored = [a for a, size, _, pc in e.writes[n_writes:] if pc >= CAVE_ADDR and FREQ_AT <= a < FREQ_AT + 4]
    touched = {a for a in e.regs if e.regs[a] != regs_before.get(a)} | (set(e.regs) - set(regs_before))
    check("FREQ: every store into stock's SRAM is the frequency's 32 bits (%d stores), and no register but four of TMR7 changed"
          % len(stored), not stray and len(stored) == 1 + 13 + 1 + 1 + 1 and touched <= TMR7_REGS, ", ".join(stray[:6]) + str(sorted(touched - TMR7_REGS)))
    e.audit = False
    e.mu.mem_write(GEN, bytes([1, PLAYS, 0, 0]) + struct.pack("<I", 1000) + bytes([50, 30]))
    e.audit = True

    # ---- --generator-1hz: stock's own routine with the stub at its end ---------------------------
    if manifest.get("generator_1hz"):
        fixed = {f: stock_timer(image, f) for f in seen}
        check("--generator-1hz: stock's routine now stores 59999 and a period of 39 at 1 Hz",
              fixed[1][:2] == (59999, 39), str(fixed[1][:2]))
        check("--generator-1hz: at every other frequency tried it stores what it stored, in every register it writes",
              all(fixed[f][2] == stock_timer(stock, f)[2] for f in seen if f != 1),
              str([f for f in seen if f != 1 and fixed[f][2] != stock_timer(stock, f)[2]]))
        check("--generator-1hz: at 1 Hz the registers differ from stock's in the divider and the period alone",
              {a for a in set(fixed[1][2]) | set(stock_timer(stock, 1)[2]) if fixed[1][2].get(a) != stock_timer(stock, 1)[2].get(a)}
              == {TMR7 + 0x28, TMR7 + 0x2C})
        off = stock_timer(image, 1000, on=0)[2]
        check("--generator-1hz: with the output off the routine stops the timer as stock does", off == stock_timer(stock, 1000, on=0)[2])
        check("--generator-1hz: the six bytes at 0x08029DB6 are the only ones of that routine that changed",
              [a for a in range(TIMER_ROUTINE, 0x08029E14) if image[a - 0x08007000] != stock[a - 0x08007000]]
              == list(range(0x08029DB6, 0x08029DBC)))
    else:
        check("without --generator-1hz stock's routine is untouched and still stores 119999 at 1 Hz",
              image[TIMER_ROUTINE - 0x08007000:0x08029E14 - 0x08007000] == stock[TIMER_ROUTINE - 0x08007000:0x08029E14 - 0x08007000]
              and stock_timer(image, 1)[:2] == (119999, 19))

    # ---- multimeter stream: stock's real USART2 handler, fed real frames ----------------------
    f_5v = bytes.fromhex("5AA5C6F7EBEB0F000200014E")          # 5.008 V
    f_mains = bytes.fromhex("5AA5A5ADED9F0F0002000031")       # 228.3 V
    f_low = bytes.fromhex("5AA54ECE8FEA0F008200017F")         # 1.4978 V
    e.audit = False
    e.mu.mem_write(METER_TX_BUF, bytes.fromhex("AA55050C000000000011"))   # last command: DC volts
    e.audit = True
    feed_meter(e, f_5v)
    check("meter: nothing is sent before the host subscribes", drain(e) == [])
    check("meter: frames are counted even when not subscribed", struct.unpack_from("<I", request(e, 1), 32)[0] == 1)
    rs = request(e, 0x03, 7, STREAM_METER)
    check("STREAM: subscribe to the meter", rs[0] == 0x83 and rs[2] == 0 and rs[8] == STREAM_METER)
    check("STREAM: unknown bits refused", request(e, 0x03, 8, 0x80)[2] == 3)
    feed_meter(e, f_5v)
    ev = drain(e)
    check("meter: one event per frame", len(ev) == 1 and ev[0][0] == 0x90 and ev[0][2] == 1, str([x[:4].hex() for x in ev]))
    check("meter: the 12 bytes are the frame", ev and ev[0][8:20] == f_5v)
    check("meter: function word and mode ride along", ev and ev[0][20] == 0x0C and ev[0][21] == 2)
    check("meter: stock's meter state rides along", ev and ev[0][24:64] == bytes(e.mu.mem_read(0x20001020, 40)))
    feed_meter(e, f_mains, sof_every=2)                       # the poll misses every other index
    ev = drain(e)
    check("meter: frame caught when the poll skips indices", len(ev) == 1 and ev[0][8:20] == f_mains)
    seq0 = ev[0][1] if ev else 0
    for b in f_low[:11]:
        e.uart_byte(b)
        e.sof()
        e.sof()                                               # polls faster than bytes arrive
    check("meter: no event until the last byte", drain(e) == [])
    e.uart_byte(f_low[11])
    ev = drain(e)
    check("meter: event right after the last byte", len(ev) == 1 and ev[0][8:20] == f_low and ev[0][1] == (seq0 + 1) & 0xFF)
    echo = bytes.fromhex("AA55050C000000AA0011")              # the chip's acknowledgement
    feed_meter(e, echo)
    ev = drain(e)
    check("meter: a 10-byte echo is reported as such", len(ev) == 1 and ev[0][2] == 2 and ev[0][8:18] == echo)
    feed_meter(e, bytes.fromhex("00FF5A00AA00"))              # noise and broken headers
    check("meter: noise produces no event", drain(e) == [])
    feed_meter(e, f_5v)
    ev = drain(e)
    check("meter: recovers after noise", len(ev) == 1 and ev[0][8:20] == f_5v)
    for fr in (f_5v, f_mains, f_low):                         # host not reading: keep the newest
        for b in fr:
            e.uart_byte(b)
            e.istr_flags |= 0x0200
            e.irq()
    ev = drain(e)
    check("meter: an unread event is replaced by the newest frame", [x[8:20] for x in ev][-1:] == [f_low] and len(ev) <= 2)
    feed_meter(e, f_mains)
    ahead = []
    rs = request(e, 0x02, 0x33, 16, 0x08007000, events=ahead)
    check("meter: a request is answered while streaming", rs[0] == 0x82 and rs[1] == 0x33 and rs[8:24] == image[:16])
    check("meter: and the event is delivered too, ahead of the response",
          [x[8:20] for x in ahead + drain(e)] == [f_mains])
    request(e, 0x03, 9, 0)
    feed_meter(e, f_5v)
    check("meter: silent again after unsubscribing", drain(e) == [])

    # ---- status stream: blocks of stock's SRAM that are in neither stream -------------------
    GENERATOR, MEASURED, RUN_FLAG, METER_EXT = 0x20000F50, 0x20000208, 0x20000126, 0x20001048
    gen_block = bytes.fromhex("0102000050c300003214")          # entry 2, 50 kHz, 50 %, 2.0 V
    meas_ch1 = struct.pack("<6I6i", 50176, 19929, 5050, 4950, 10065, 9864, 210000, -10000, 220000, 218000, 118000, 100000)
    meas_ch2 = struct.pack("<12I", 76, 13157894, *([0] * 10))
    meter_ext = bytes.fromhex("662616c4040402010100010100000000")
    e.audit = False
    e.mu.mem_write(GENERATOR, gen_block)
    e.mu.mem_write(MEASURED, meas_ch1 + meas_ch2)
    e.mu.mem_write(METER_EXT, meter_ext)
    e.w8(RUN_FLAG, 1)
    e.audit = True

    def status_events(ms):
        """Run the bus for `ms` milliseconds with the tick counter moving; the status events seen."""
        out = []
        for _ in range(ms):
            e.audit = False
            e.w32(X_TICK_COUNT, e.r32(X_TICK_COUNT) + 1)
            e.audit = True
            rs = poll_in(e)
            if rs is not None and rs[0] == 0xB0:
                out.append(rs)
        return out

    check("INFO: 44 bytes, feature bits 0, 1, 3 and 4 say the status stream, WAVE, FREQ and the hold bit exist, bit 2 only with a menu, "
          "bits 5 and 6 only with the generator's played frequency and the AC note, bit 7 only with the key orders (%#04x here)" % FEATURES,
          (lambda r: r[3] == INFO_LEN and r[44] == FEATURES and r[45] == len(menu) and r[16] == 1 and r[17] == 9)(request(e, 1, 0x60)))
    check("status: nothing is sent before the host subscribes", status_events(350) == [])
    rs = request(e, 0x03, 0x61, STREAM_STATUS)
    check("STREAM: subscribe to the status blocks", rs[2] == 0 and rs[8] == STREAM_STATUS)
    check("STREAM: all three streams accepted, the hold bit with them or alone (patch 7), a fifth bit refused",
          request(e, 0x03, 0x62, 7)[8] == 7 and request(e, 0x03, 0x63, 15)[8] == 15 and request(e, 0x03, 0x63, 8)[8] == 8
          and request(e, 0x03, 0x63, 0x10)[2] == 3 and request(e, 0x01, 0x63)[19] == 8)
    request(e, 0x03, 0x64, STREAM_STATUS)
    ev = status_events(650)                                    # system mode 2: generator, CH1, CH2 in turn
    kinds = [x[2] for x in ev]
    check("status, scope mode: one block every 100 ms, generator / CH1 / CH2 in turn",
          6 <= len(ev) <= 7 and kinds[:6] in ([1, 2, 3, 1, 2, 3], [2, 3, 1, 2, 3, 1], [3, 1, 2, 3, 1, 2]), str(kinds))
    by_kind = {x[2]: x for x in ev}
    check("status: the generator block is stock's ten bytes", by_kind[1][3] == 10 and by_kind[1][8:18] == gen_block and by_kind[1][18:] == bytes(46))
    check("status: CH1's measurements with the run flag after them", by_kind[2][3] == 49 and by_kind[2][8:56] == meas_ch1 and by_kind[2][56] == 1)
    check("status: CH2's measurements with the run flag after them", by_kind[3][3] == 49 and by_kind[3][8:56] == meas_ch2 and by_kind[3][56] == 1)
    check("status: sequence numbers count up, ticks ride along",
          [x[1] for x in ev] == [(ev[0][1] + i) & 0xFF for i in range(len(ev))]
          and all(0 < struct.unpack_from("<I", b, 4)[0] - struct.unpack_from("<I", a, 4)[0] <= 110 for a, b in zip(ev, ev[1:])))
    e.audit = False
    e.w8(RUN_FLAG, 0)                                          # the user presses STOP
    e.audit = True
    ev = status_events(350)
    check("status: a stopped scope is reported as stopped", [x[56] for x in ev if x[2] in (2, 3)] and all(x[56] == 0 for x in ev if x[2] in (2, 3)))
    e.audit = False
    e.w8(SYSTEM_MODE, 3)                                       # (the mode byte alone: the link stays up)
    e.audit = True
    ev = status_events(350)
    check("status, generator mode: only the generator block", len(ev) >= 3 and {x[2] for x in ev} == {1}, str([x[2] for x in ev]))
    e.audit = False
    e.w8(SYSTEM_MODE, 1)
    e.audit = True
    ev = status_events(350)
    check("status, meter mode: only the rest of the meter's state", len(ev) >= 3 and {x[2] for x in ev} == {4}
          and ev[0][3] == 16 and ev[0][8:24] == meter_ext, str([x[2] for x in ev]))
    e.audit = False
    e.w8(SYSTEM_MODE, 2)
    e.audit = True
    request(e, 0x03, 0x65, STREAM_METER | STREAM_STATUS)       # both small streams together
    seen = []
    for i, b in enumerate(f_5v * 3):
        e.uart_byte(b)
        e.audit = False
        e.w32(X_TICK_COUNT, e.r32(X_TICK_COUNT) + 10)
        e.audit = True
        rs = poll_in(e)
        if rs is not None:
            seen.append(rs[0])
    seen += [x[0] for x in drain(e)]
    check("status and meter together: three meter events and status blocks between them",
          seen.count(0x90) == 3 and seen.count(0xB0) >= 3, str([hex(x) for x in seen]))
    ahead = []
    rs = request(e, 0x02, 0x66, 10, GENERATOR, events=ahead)
    check("status: a READ is still answered while it streams", rs[1] == 0x66 and rs[8:18] == gen_block)
    e.audit = False
    e.w32(X_TICK_COUNT, 0xFFFFFFC0)                            # the tick counter about to wrap (49.7 days)
    e.audit = True
    request(e, 0x03, 0x67, STREAM_STATUS)
    ev = status_events(400)
    check("status: keeps its pace across the tick counter's wrap", 3 <= len(ev) <= 5, str(len(ev)))
    request(e, 0x03, 0x68, 0)
    check("status: silent again after unsubscribing", status_events(350) == [])
    e.audit = False
    e.w32(X_TICK_COUNT, 20000)
    e.audit = True

    # ---- oscilloscope stream: stock's real fpga task, fed by a model of the FPGA ---------------
    def run_task(emu, ops, key):
        emu.spi_count = 0
        emu.spi_miso = lambda n: (n * key + 3) & 0xFF
        return emu.run_fpga_task(ops, TASK_STACK_TOP)

    ops = [1, 2, 4, 5, 3, 6, 7, 8, 9, 4, 5]
    ref = make(stock, ram)
    ref_view = task_view(ref, run_task(ref, ops, 7))
    check("scope model: stock reads 1024 samples per channel",
          bytes(ref.mu.mem_read(CH1_BUF, 4)) != bytes(4) and bytes(ref.mu.mem_read(CH2_BUF, 4)) != bytes(4))
    quiet = make(image, ram)
    check("fpga task: patched image behaves exactly like stock (link idle)",
          task_view(quiet, run_task(quiet, ops, 7)) == ref_view)
    check("fpga task: nothing captured while not subscribed", quiet.r32(LINK_RAM) != LINK_MAGIC)

    if has_scope:
        e.audit = False
        e.mu.mem_write(STATE_BASE, bytes((i * 3 + 1) & 0xFF for i in range(56)))
        e.audit = True
        run_task(e, [4, 5], 5)
        check("scope: nothing captured before the host subscribes", struct.unpack_from("<I", request(e, 1), 36)[0] == 0)
        request(e, 0x03, 1, STREAM_SCOPE)
        before = bytes(e.mu.mem_read(0x20000000, 0x35000))
        snaps = run_task(e, [1, 4, 5, 8], 11)
        after = bytes(e.mu.mem_read(0x20000000, 0x35000))
        ref2 = make(stock, ram)
        ref2.mu.mem_write(0x20000000, before)
        snaps_ref = run_task(ref2, [1, 4, 5, 8], 11)
        check("fpga task: registers identical to stock while capturing", snaps == snaps_ref)
        check("fpga task: stock's SRAM identical to stock while capturing",
              after == bytes(ref2.mu.mem_read(0x20000000, 0x35000)))
        ch1, ch2 = bytes(e.mu.mem_read(CH1_BUF, 1024)), bytes(e.mu.mem_read(CH2_BUF, 1024))
        state56 = bytes(e.mu.mem_read(STATE_BASE, 56))
        asm = fnlink.ScopeAssembler()
        reports = drain(e)
        recs = [r for r in (asm.feed(x) for x in reports) if r]
        check("scope: two records, 20 reports each", len(reports) == 40 and len(recs) == 2, "%d reports" % len(reports))
        by_ch = {r["channel"]: r for r in recs}
        check("scope: CH1 record is stock's buffer, byte exact", 0 in by_ch and by_ch[0]["data"] == ch1)
        check("scope: CH2 record is stock's buffer, byte exact", 1 in by_ch and by_ch[1]["data"] == ch2)
        check("scope: each record carries the scope state", all(r["state"] == state56 for r in recs))
        check("scope: a record is sent once", drain(e) == [])

        run_task(e, [4], 13)
        old = bytes(e.mu.mem_read(CH1_BUF, 1024))
        first = [poll_in(e) for _ in range(5)]                    # header + 4 chunks on their way
        run_task(e, [4], 17)                                      # a newer acquisition lands meanwhile
        newer = bytes(e.mu.mem_read(CH1_BUF, 1024))
        rest = drain(e)
        recs = [r for r in (asm.feed(x) for x in first + rest) if r]
        check("scope: a record being sent is never overwritten", len(recs) == 1 and recs[0]["data"] == old and old != newer)
        check("scope: the skipped acquisition is counted", struct.unpack_from("<I", request(e, 1), 40)[0] == 1)
        run_task(e, [4], 19)
        recs = [r for r in (asm.feed(x) for x in drain(e)) if r]
        check("scope: the next acquisition flows again", len(recs) == 1 and recs[0]["data"] == bytes(e.mu.mem_read(CH1_BUF, 1024)))

        request(e, 0x03, 2, STREAM_METER | STREAM_SCOPE)
        run_task(e, [4, 5], 23)
        sent = 0
        got_meter = []
        pending_bytes = list(f_5v + f_mains)
        while True:
            if pending_bytes:
                e.uart_byte(pending_bytes.pop(0))
            rs = poll_in(e)
            if rs is None and not pending_bytes:
                break
            if rs is not None and rs[0] == 0x90:
                got_meter.append(rs[8:20])
            elif rs is not None:
                sent += 1
        check("both streams together: meter frames are interleaved, nothing lost",
              got_meter == [f_5v, f_mains] and sent == 40, "%d scope reports, %d meter" % (sent, len(got_meter)))
        run_task(e, [4], 29)
        [poll_in(e) for _ in range(3)]
        info4 = e.enumerate()                                     # host resets mid-record
        check("re-enumeration mid-record: session starts unsubscribed", request(e, 1)[19] == 0 and drain(e) == [])
        request(e, 0x03, 3, STREAM_SCOPE)
        run_task(e, [5], 31)
        recs = [r for r in (asm.feed(x) for x in drain(e)) if r]
        check("...and streams again after subscribing", len(recs) == 1 and recs[0]["channel"] == 1)

    else:
        request(e, 0x03, 1, STREAM_SCOPE)
        run_task(e, [4, 5], 11)
        check("no scope hook: subscribing captures nothing", drain(e) == [] and struct.unpack_from("<I", request(e, 1), 36)[0] == 0)

    # stock drops the bus (mode change, or before it saves settings) while we are linked
    check("subscription is active before the mode change", e.r8(LINK_RAM + 32) == STREAM_SCOPE)

    e.w8(SYSTEM_MODE, 1)
    stock_disconnect(e)
    e.tick(SETTLE - 1)
    check("after stock disconnects: stays off the bus for the whole settle time", not e.connected())
    check("after stock disconnects: subscription dropped, no more copying", e.r8(LINK_RAM + 32) == 0)
    e.tick(5)
    check("...then reconnects", e.connected() and e.r32(LINK_RAM + 8) == 2)
    e.enumerate()
    check("...and answers", request(e, 0x01, 0x21)[18] == 1)

    # USB Sharing: stock sets mode 7, draws the screen, then connects. A request that arrived
    # but was not yet serviced must not reach stock's mass-storage class.
    e.host_out(1, bytes([1, 0x22]) + bytes(62), run_irq=False)
    check("a transfer is pending when the mode changes", e._istr() & 0x8000)
    e.w8(SYSTEM_MODE, 7)
    e.tick(1)
    check("mode 7: bus released within one tick", not e.connected())
    check("mode 7: pending transfer discarded", e._istr() == 0, "ISTR %04X" % e._istr())
    e.irq()                                                          # the latched interrupt
    check("mode 7: stock tables restored", e.r32(UDEV + 4) == STOCK_CLASS and e.r32(UDEV + 8) == STOCK_DESC)
    e.tick(3 * SETTLE)
    check("mode 7: the link never connects on its own", not e.connected())
    stock_connect(e)
    e.tick(3 * SETTLE)
    check("mode 7: stock's connection is left alone", e.connected() and e.r32(UDEV + 4) == STOCK_CLASS)
    ms = e.enumerate()
    check("mode 7: enumerates as stock mass storage",
          struct.unpack_from("<HH", ms["device"], 8) == (0x2E3C, 0x5720) and ms["strings"].get(2) == "AT32 Mass Storage")
    check("mode 7: GET_MAX_LUN = 0", e.control(0xA1, 0xFE, 0, 0, 1) == b"\x00")

    # leaving USB Sharing for the scope: stock disconnects on the way
    e.w8(SYSTEM_MODE, 2)
    stock_disconnect(e)
    e.tick(SETTLE + 5)
    check("back to a measurement mode: link returns", e.connected() and e.r32(UDEV + 4) == sym["link_class_table"])
    e.enumerate()
    check("...and answers", request(e, 0x01, 0x31)[18] == 2)

    # other modes (settings, and the rest for a host that has not asked for more): hands off
    for mode in (0, 4, 5, 6, 8, 9, 10, 11, 12, 0x80, 0x81, 0x82, 0x85, 0x89, 0xFF):
        e.w8(SYSTEM_MODE, 2)
        stock_disconnect(e)
        e.tick(SETTLE + 5)
        e.w8(SYSTEM_MODE, mode)
        e.tick(1)
        ok = not e.connected() and e.r32(UDEV + 4) == STOCK_CLASS
        e.tick(2 * SETTLE)
        check("mode %d: released and left alone" % mode, ok and not e.connected())

    # patch 7: a host that asks keeps the link on the screen of the modes (0) and in the mode one key handler
    # stores over mode 2 (5); patch 8: also with one of the oscilloscope's panels or its menu up (9)
    HOLD = 8
    e.w8(SYSTEM_MODE, 2)
    stock_disconnect(e)
    e.tick(SETTLE + 5)
    e.enumerate()
    links = e.r32(LINK_RAM + 8)
    request(e, 0x03, 0x32, STREAM_METER | HOLD)
    walk = []
    for mode in (5, 2, 0, 1, 0, 3, 5, 0, 2, 9, 2, 9, 5, 9, 0, 2):
        e.w8(SYSTEM_MODE, mode)
        e.tick(2 * SETTLE)
        rs = request(e, 0x01, 0x33)
        walk.append(e.connected() and e.r32(UDEV + 4) == sym["link_class_table"] and rs[18] == mode and rs[19] == STREAM_METER | HOLD)
    check("hold: modes 5, 2, 0, 1, 0, 3, 5, 0, 2, 9, 2, 9, 5, 9, 0, 2 in a row: the link stays, answers with each mode and keeps its subscription",
          all(walk) and e.r32(LINK_RAM + 8) == links, str(walk))
    # a panel as stock's key handlers put it up: one word, 0x000N0109, over the mode and the three bytes after it
    # (on the unit: N 3 after CH1, 4 after CH2, 5 after TRIGGER, 2 after PRM; MENU alone stores the byte, 09 00 00 00)
    panels = []
    for n in (2, 3, 4, 5):
        e.mu.mem_write(SYSTEM_MODE, struct.pack("<I", 0x00000109 | n << 16))
        e.tick(2 * SETTLE)
        rs = request(e, 0x01, 0x33)
        panels.append(e.connected() and rs[18] == 9 and rs[19] == STREAM_METER | HOLD)
        e.mu.mem_write(SYSTEM_MODE, struct.pack("<I", 2))
        e.tick(50)
        panels.append(e.connected() and request(e, 0x01, 0x33)[18] == 2)
    check("hold: the four panels of the oscilloscope (the word 0x000N0109 at the mode, N 2 to 5) and back to 2: one session throughout",
          all(panels) and e.r32(LINK_RAM + 8) == links, str(panels))
    for mode in (4, 6, 10, 0x85, 0x89):
        e.w8(SYSTEM_MODE, 2)
        e.tick(1)
        if not e.connected():                                        # (released by the mode before: come back and ask again)
            e.tick(SETTLE + 5)
            e.enumerate()
            request(e, 0x03, 0x32, STREAM_METER | HOLD)
        e.w8(SYSTEM_MODE, 0)
        e.tick(5)
        still = e.connected()
        e.w8(SYSTEM_MODE, mode)
        e.tick(1)
        check("hold: from the screen of the modes to mode %d: released within one tick, stock's tables back" % mode,
              still and not e.connected() and e.r32(UDEV + 4) == STOCK_CLASS and e.r32(UDEV + 8) == STOCK_DESC)
    e.w8(SYSTEM_MODE, 4)
    stock_disconnect(e)                                              # what stock does on entering mode 4
    e.w8(SYSTEM_MODE, 7)
    e.tick(3 * SETTLE)
    stock_connect(e)
    ms = e.enumerate()
    check("hold: ... and USB Sharing from there enumerates as stock's mass storage",
          struct.unpack_from("<HH", ms["device"], 8) == (0x2E3C, 0x5720) and e.r32(UDEV + 4) == STOCK_CLASS)
    e.w8(SYSTEM_MODE, 4)
    stock_disconnect(e)
    e.w8(SYSTEM_MODE, 0)                                             # back on the screen of the modes: nobody is asking now
    e.tick(3 * SETTLE)
    off = not e.connected() and e.r32(UDEV + 4) == STOCK_CLASS
    e.w8(SYSTEM_MODE, 1)
    e.tick(SETTLE + 5)
    e.enumerate()
    rs = request(e, 0x01, 0x34)
    check("hold ends with the session: off the bus on the screen of the modes, and a new link in mode 1 with nothing subscribed",
          off and e.connected() and e.r32(LINK_RAM + 8) > links and rs[18] == 1 and rs[19] == 0)
    request(e, 0x03, 0x35, HOLD)
    e.w8(SYSTEM_MODE, 0)
    e.tick(2 * SETTLE)
    stays = e.connected() and request(e, 0x01, 0x36)[19] == HOLD
    request(e, 0x03, 0x37, 0)                                        # the host lets go on the screen of the modes
    e.tick(1)
    check("hold alone keeps the link in mode 0, and unsubscribing there releases it within one tick",
          stays and not e.connected() and e.r32(UDEV + 4) == STOCK_CLASS)
    e.w8(SYSTEM_MODE, 2)
    e.tick(SETTLE + 5)
    e.enumerate()
    request(e, 0x03, 0x38, STREAM_SCOPE | HOLD)
    e.w8(SYSTEM_MODE, 5)
    e.tick(5)
    stock_disconnect(e)                                              # stock drops the bus under a panel (it does at power-off)
    e.tick(3 * SETTLE)
    check("hold: stock disconnecting in mode 5 ends it: the bus is left alone, stock's tables back",
          not e.connected() and e.r32(UDEV + 4) == STOCK_CLASS and e.r8(LINK_RAM + 32) == 0)
    e.w8(SYSTEM_MODE, 2)
    e.tick(SETTLE + 5)
    e.enumerate()
    request(e, 0x03, 0x39, STREAM_SCOPE | HOLD)
    e.w8(SYSTEM_MODE, 9)
    e.tick(5)
    up = e.connected()
    stock_disconnect(e)                                              # the same with a panel up
    e.tick(3 * SETTLE)
    check("hold: stock disconnecting in mode 9 ends it: the bus is left alone, stock's tables back",
          up and not e.connected() and e.r32(UDEV + 4) == STOCK_CLASS and e.r8(LINK_RAM + 32) == 0)
    e.w8(SYSTEM_MODE, 2)
    e.tick(SETTLE + 5)
    e.enumerate()
    request(e, 0x03, 0x3A, STREAM_SCOPE)                             # a host that does not ask: a panel takes the link away, as before
    e.w8(SYSTEM_MODE, 9)
    e.tick(1)
    gone = not e.connected() and e.r32(UDEV + 4) == STOCK_CLASS
    e.w8(SYSTEM_MODE, 2)
    e.tick(SETTLE + 5)
    check("no hold: a panel (mode 9) releases the link within one tick and it comes back in mode 2, as up to patch 7",
          gone and e.connected() and e.r32(UDEV + 4) == sym["link_class_table"])
    e.w8(SYSTEM_MODE, 4)
    e.tick(1)                                                        # released, for what follows

    # stock using the bus in a measurement mode (not expected): never touched
    e.w8(SYSTEM_MODE, 3)
    stock_connect(e)
    e.tick(3 * SETTLE)
    check("bus already in use in a measurement mode: tables untouched", e.r32(UDEV + 4) == STOCK_CLASS)

    # stale state block after a warm reset
    e2 = make(image, ram)
    e2.mu.mem_write(LINK_RAM, bytes(e.mu.mem_read(LINK_RAM, 0x100)))
    e2.mu.mem_write(LINK_RAM + 4, struct.pack("<H", 999))            # settle nearly expired
    e2.w8(SYSTEM_MODE, 1)
    e2.tick(BOOT_HOLDOFF - 1)
    check("warm reset with stale state: boot hold-off still applies", not e2.connected())
    e2.tick(SETTLE + 5)
    e2.enumerate()
    check("...then links normally", request(e2, 0x01, 0x41)[1] == 0x41)
    e3 = make(image, ram)
    e3.mu.mem_write(LINK_RAM, bytes((i * 31 + 7) & 0xFF for i in range(0x100)))   # garbage
    e3.w8(SYSTEM_MODE, 2)
    e3.tick(BOOT_HOLDOFF + SETTLE + 5)
    e3.enumerate()
    check("garbage in the state block at power-on: reinitialised", request(e3, 0x01, 0x51)[1] == 0x51)

    # ---- the host tool, driven through the emulated device ----------------------------------
    import tempfile

    class EmuTransport:
        """fnlink transport backed by the emulated device. `script` is called once per
        millisecond of bus time and may feed the instrument (meter bytes, acquisitions).

        One thread at a time is in the emulator. `fnlink scope` reads the reports in a thread of
        its own while its main loop writes the requests, which a HID device takes and an
        emulator does not: without the lock the two ran the same unicorn at once, and the
        run ended in an unmapped read or a segmentation fault."""

        def __init__(self, emu, script=None):
            self.emu = emu
            self.script = script
            self.lock = threading.RLock()

        def write(self, report):
            with self.lock:
                self.emu.host_out(1, report)

        def read(self, timeout_ms):
            with self.lock:
                for _ in range(timeout_ms):
                    if self.script:
                        self.script(self.emu)
                    rs = poll_in(self.emu)
                    if rs is not None:
                        return rs
                return None

    e.w8(SYSTEM_MODE, 2)
    stock_disconnect(e)
    e.tick(SETTLE + 5)
    e.enumerate()
    tr = EmuTransport(e)
    with tempfile.TemporaryDirectory() as tmp:
        cal = Path(tmp) / "cal.bin"
        rc = fnlink.main(["dump-cal", str(cal)], transport=tr)
        check("fnlink dump-cal: saves the exact page", rc == 0 and cal.read_bytes() == want)
        check("fnlink dump-cal: refuses to overwrite a backup", fnlink.main(["dump-cal", str(cal)], transport=tr) == 2)
        rc, said = io_capture(lambda: fnlink.main(["info"], transport=tr))
        print(said, end="")
        check("fnlink info, with a line for each of the two screens the image changes and none for the others",
              rc == 0 and ("screen       the generator's" in said) == bool(manifest.get("generator_real_frequency"))
              and ("screen       AC volts" in said) == bool(manifest.get("meter_ac_note")), said)
        e.audit = False
        generator_before = bytes(e.mu.mem_read(0x20000F50, 10))
        e.mu.mem_write(0x20000F50, bytes([1, PLAYS, 0, 0]) + struct.pack("<I", 2000) + bytes([50, 25]))
        e.audit = True
        tab = lambda: list(struct.unpack("<100H", e.mu.mem_read(0x20000F5A, 200)))
        check("fnlink wave: a built-in shape is stored and read back",
              fnlink.main(["wave", "sinc"], transport=tr) == 0 and tab() == fnlink.wave_stored(fnlink.wave_shape("sinc"), 25))
        check("fnlink wave: --invert", fnlink.main(["wave", "ramp", "--invert"], transport=tr) == 0
              and tab() == fnlink.wave_stored(fnlink.wave_shape("ramp-down"), 25))
        pts = Path(tmp) / "points.csv"
        pts.write_text("# one period\nvolts\n0\n1\n0\n-1\n")
        four = fnlink.wave_normalise(fnlink.wave_resample([0, 1, 0, -1]))
        check("fnlink wave: a file with four points, resampled and stretched",
              fnlink.main(["wave", "--file", str(pts)], transport=tr) == 0 and tab() == fnlink.wave_stored(four, 25)
              and four[0] == 2047 and four[25] == 4094 and four[75] == 0)
        shown = Path(tmp) / "table.txt"
        check("fnlink wave --show: reads the table and writes nothing",
              fnlink.main(["wave", "--show", "--out", str(shown)], transport=tr) == 0
              and [int(x) for x in shown.read_text().split()] == tab() == fnlink.wave_stored(four, 25))
        check("fnlink wave: a shape and a file together, or neither, is refused before anything is sent",
              fnlink.main(["wave"], transport=tr) == 2 and fnlink.main(["wave", "sine", "--file", str(pts)], transport=tr) == 2
              and tab() == fnlink.wave_stored(four, 25))
        e.audit = False
        e.mu.mem_write(0x20000F50, generator_before)
        e.audit = True
        check("fnlink read: refused range reported", fnlink.main(["read", "0x40005C40", "4"], transport=tr) == 2)
        check("fnlink verify: flash equals the image", fnlink.main(["verify", str(args.image)], transport=tr) == 0)
        other = Path(tmp) / "stock.bin"
        other.write_bytes(stock)
        check("fnlink verify: a different image is reported", fnlink.main(["verify", str(other)], transport=tr) == 1)

        def moving_clock(emu):
            emu.audit = False
            emu.w32(X_TICK_COUNT, emu.r32(X_TICK_COUNT) + 1)
            emu.audit = True

        tr_status = EmuTransport(e, moving_clock)
        check("fnlink status: the four blocks by READ", fnlink.main(["status"], transport=tr_status) == 0)

        # snapshot: labelled blocks into a text file, a pointer followed, the calibration refused
        notes = Path(tmp) / "session.txt"
        pointer_at, target = 0x20030000, 0x20030100
        e.audit = False
        e.w32(pointer_at, target)
        e.w32(pointer_at + 4, 0)
        for k in range(24):
            e.w8(target - 8 + k, 0xA0 + k)
        e.audit = True
        rc = fnlink.main(["snapshot", "step one", "0x200000F8:56", "0x20000EA8:96", "--follow", "0x%X:8:16" % pointer_at,
                          "--follow", "0x%X:8:16" % (pointer_at + 4), "--out", str(notes)], transport=tr)
        text = notes.read_text() if notes.exists() else ""
        rows = dict((x[:8], x.split()[2]) for x in text.splitlines() if len(x) > 9 and x[8] == " " and x[:2] in ("20", "08"))
        check("fnlink snapshot: every block as it is in the instrument", rc == 0 and text.startswith("snapshot  step one")
              and rows.get("200000F8") == bytes(e.r8(0x200000F8 + k) for k in range(56)).hex()
              and rows.get("20000EA8") == bytes(e.r8(0x20000EA8 + k) for k in range(96)).hex(), text[:300])
        check("fnlink snapshot: a pointer followed with the bytes before its target, a null one left alone",
              rows.get("%08X" % (target - 8)) == bytes(0xA0 + k for k in range(24)).hex()
              and "follow    %08X -> %08X" % (pointer_at, target) in text and "-> 00000000, not a RAM address: nothing read" in text, text[-400:])
        check("fnlink snapshot: a second one is added to the same file",
              fnlink.main(["snapshot", "step two", "0x200000F8:56", "--out", str(notes)], transport=tr) == 0
              and notes.read_text().count("snapshot  ") == 2)
        before = notes.read_text()
        check("fnlink snapshot: the calibration is refused, in RAM and in flash, and nothing is written",
              fnlink.main(["snapshot", "no", "0x20000350:64", "--out", str(notes)], transport=tr) == 2
              and fnlink.main(["snapshot", "no", "0x08006000:16", "--out", str(notes)], transport=tr) == 2
              and fnlink.main(["watch", "0x20000400:4", "--reads", "3"], transport=tr) == 2 and notes.read_text() == before)
        check("fnlink snapshot: the display arrays right after the tables are not refused",
              fnlink.main(["snapshot", "arrays", "0x2000044E:602", "--out", str(notes)], transport=tr) == 0)
        seen = Path(tmp) / "watch.txt"
        rc = fnlink.main(["watch", "0x%X:4" % X_TICK_COUNT, "--reads", "40", "--label", "the tick", "--out", str(seen)], transport=tr_status)
        text = seen.read_text() if seen.exists() else ""
        check("fnlink watch: a value that moves is reported change by change", rc == 0 and "the tick" in text
              and text.count(" ms  ") >= 20 and "changes   " in text, text[:300])
        check("fnlink watch: more than one report is refused", fnlink.main(["watch", "0x20000100:57", "--reads", "2"], transport=tr) == 2)
        check("fnlink status --events: the same from the status stream", fnlink.main(["status", "--events"], transport=tr_status) == 0)
        got = fnlink.status_from_events(fnlink.Link(tr_status), 2, 2000)
        check("fnlink status_from_events: generator and both channels in scope mode",
              set(got) == {1, 2, 3} and got[1] == gen_block and got[2][:48] == meas_ch1 and got[2][48] == e.r8(RUN_FLAG), str(sorted(got)))
        check("fnlink: the link is left unsubscribed afterwards", request(e, 0x01, 0x70)[19] == 0)
        held = fnlink.Link(tr)
        steps = [held.hold(), request(e, 0x01, 0x70)[19]]
        held.stream(fnlink.STREAM_STATUS)
        steps.append(request(e, 0x01, 0x70)[19])
        mode_was = e.r8(SYSTEM_MODE)
        e.w8(SYSTEM_MODE, 0)
        e.tick(50)
        steps += [held.info()["mode"], e.connected()]
        e.w8(SYSTEM_MODE, mode_was)
        held.stream(0)
        steps += [request(e, 0x01, 0x70)[19], held.held]
        check("fnlink hold: asks with bit 3, keeps it under a stream, answers on the screen of the modes, and ends with stream(0)",
              steps == [True, 8, 12, 0, True, 0, 0], str(steps))
        script = {"reads": 0}

        def panel(emu):                                              # mode 5, then a panel, while `watch` is reading; and back
            script["reads"] += 1
            if script["reads"] == 40:
                emu.w8(SYSTEM_MODE, 5)
            elif script["reads"] == 90:
                emu.w8(SYSTEM_MODE, 9)
            elif script["reads"] == 400:
                emu.w8(SYSTEM_MODE, mode_was)
        watched = io_capture(lambda: fnlink.main(["watch", "0x20001060:1", "--reads", "200"], transport=EmuTransport(e, panel)))
        e.w8(SYSTEM_MODE, mode_was)
        e.tick(5)
        check("fnlink watch: holds the link, so it reads the mode byte go to 5 and to 9 and stays up, and lets go at the end",
              watched[0] == 0 and "  05  = 5" in watched[1] and "  09  = 9" in watched[1] and e.connected()
              and request(e, 0x01, 0x70)[19] == 0, watched[1][:400])

        wire = list(f_5v + f_mains + f_low)
        # the first 26 bytes of the meter's state in DC volts, from a frame of sessions/2026-12-02_junctions/bc547b_held.txt
        e.mu.mem_write(0x20001020, bytes.fromhex("990e0000000101ff0000b642040001010100000000000000000000"))
        tr_meter = EmuTransport(e, lambda emu: emu.uart_byte(wire.pop(0)) if wire else None)
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = fnlink.main(["meter", "--count", "3", "--timeout", "50"], transport=tr_meter)
        lines = buf.getvalue().splitlines()
        check("fnlink meter: prints the three readings",
              rc == 0 and [ln.split()[2] for ln in lines] == ["5.008", "228.3", "1.4978"], buf.getvalue())
        check("fnlink meter: names the function", all("DC V" in ln for ln in lines), buf.getvalue())
        check("fnlink meter: unsubscribes when done", request(e, 1)[19] == 0)

        if has_scope:
            outdir = Path(tmp) / "captures"
            todo = [[4, 5], [4, 5]]

            def acquire(emu):
                # One acquisition of both channels once subscribed, the next when both are saved.
                saved = len(list(outdir.glob("*.bin"))) if outdir.exists() else 0
                if todo and emu.r8(LINK_RAM + 32) & STREAM_SCOPE and saved == 2 * (2 - len(todo)):
                    run_task(emu, todo.pop(0), 37 + len(todo))

            # the time-out is of the host's clock since the reports are read in a thread: long enough for
            # the emulated task to get through an acquisition on a busy machine
            with contextlib.redirect_stdout(io.StringIO()):
                rc = fnlink.main(["scope", str(outdir), "--count", "4", "--timeout", "20000"], transport=EmuTransport(e, acquire))
            files = sorted(outdir.glob("*.bin"))
            check("fnlink scope: saves four records of 56 + 1024 bytes",
                  rc == 0 and len(files) == 4 and all(f.stat().st_size == 1080 for f in files))
            check("fnlink scope: last CH2 file is stock's buffer",
                  files and files[-1].read_bytes()[56:] == bytes(e.mu.mem_read(CH2_BUF, 1024)))

    for h, want in (("5AA5C6F7EBEB0F000200014E", "5.008"), ("5AA546DECF4F0E0002000182", "4.994"),
                    ("5AA54ECE8FEA0F008200017F", "1.4978"), ("5AA5A5ADED9F0F0002000031", "228.3"),
                    ("5AA5E42E6325070000000000", "Auto")):
        got = fnlink.decode_meter_frame(bytes.fromhex(h))["text"]
        check("decoder: documented frame reads %s" % want, got == want, got)

    # ---- fpga task, many states: the patched task must match stock step for step ------------
    import random

    def fuzzed(img, seed, subscribe):
        emu = make(img, ram)
        rnd = random.Random(seed)
        # Mostly small values, as real indices and flags are; wild ones crash stock itself.
        emu.mu.mem_write(STATE_BASE, bytes(rnd.randrange(256) if rnd.random() < 0.15 else rnd.randrange(21)
                                           for _ in range(0x60)))
        emu.mu.mem_write(STATE_BASE + 0x352, bytes(rnd.choice((0, 1, 2, 0xFF)) for _ in range(4)))
        emu.mu.mem_write(STATE_BASE + 0xDB0, bytes(rnd.randrange(256) for _ in range(16)))
        if subscribe:                                   # as if a host had subscribed to the scope
            emu.mu.mem_write(LINK_RAM, struct.pack("<I", LINK_MAGIC) + bytes(28) + bytes([STREAM_SCOPE, 0, 0, 0, 0, 0xFF]))
        todo = [rnd.choice((1, 2, 3, 4, 4, 5, 5, 6, 7, 8, 9)) for _ in range(8)]
        try:
            view = task_view(emu, run_task(emu, todo, 2 * seed + 1))
        except Exception as ex:                         # a state stock itself cannot survive
            view = "stopped: %s" % str(ex)[:40]
        return view, emu, todo

    differing, captured, survived = [], 0, 0
    for seed in range(80):
        ref_v, _, todo = fuzzed(stock, seed, False)
        for sub in (False, True):
            v, emu, _ = fuzzed(image, seed, sub)
            if v != ref_v:
                differing.append((seed, sub))
            if sub and not isinstance(v, str):
                captured += emu.r32(LINK_RAM + 20)
        survived += not isinstance(ref_v, str)
    check("fpga task: identical to stock over 80 random scope states (%d ran to the end)" % survived,
          not differing and survived >= 30, str(differing[:5]))
    check("fpga task: records were captured during those runs" if has_scope else "no scope hook: nothing captured",
          (captured > 0) == has_scope, str(captured))

    # ---- languages: the tables and fonts of the stock image itself ----------------------------
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import language_tables
    lines, tables_ok = language_tables.report(language_tables.Image(stock))
    check("language tables: eight valid rows in every table, 70 strings a language",
          tables_ok and sum(" 70 strings" in x and "0 bad pointers" in x for x in lines) == 8, "; ".join(lines[1:]))
    check("language tables: every character has a glyph (Spanish in all six fonts from 15 to 28 px)",
          any(x.startswith("Spanish") and x.endswith("every font has them all") for x in lines), "; ".join(lines))

    # ---- --languages: stock's Settings OK handler with and without the call ------------------
    stops, outcome, regs_differ, writes_differ = set(), {}, [], []
    for cursor in (0, 1):
        for language in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 255):
            ref = language_ok(stock, ram, cursor, language)
            got = language_ok(image, ram, cursor, language)
            stops |= {ref[0], got[0]}
            outcome[cursor, language] = (ref[1], got[1])
            if ref[2] != got[2]:
                regs_differ.append((cursor, language))
            if ref[3] != got[3]:
                writes_differ.append((cursor, language))
    check("language: the handler reaches the store in both images", stops == {0x0800BEE0}, str(sorted(stops)))
    check("language: stock stores the row plus one", all(v[0] == c + 1 for (c, _), v in outcome.items()))
    if has_languages:
        cycle = {1: 2, 2: 3, 3: 4, 4: 5, 5: 6, 6: 7, 7: 8, 8: 2, 0: 2, 9: 2, 255: 2}
        check("language: the first row still gives Chinese", all(outcome[0, lang][1] == 1 for lang in cycle))
        check("language: the second row steps English ... Korean and back to English",
              all(outcome[1, lang][1] == nxt for lang, nxt in cycle.items()), str({k: v[1] for k, v in outcome.items() if k[0] == 1}))
        check("language: never a value outside 1..8", all(1 <= v[1] <= 8 for v in outcome.values()))
    else:
        check("no language call in this image: the handler stores what stock stores", all(v[0] == v[1] for v in outcome.values()))
    check("language: r1-r12 and sp after the store are stock's, in all 22 cases", not regs_differ, str(regs_differ[:5]))
    check("language: the same SRAM writes as stock, in all 22 cases", not writes_differ, str(writes_differ[:5]))

    # ---- the generator's menu (patch 5): stock's own code with and without the added entries ----
    BUILDER, LIST, TABLE_AT, GEN_AT = 0x08029E14, 0x0801579C, 0x20000F5A, 0x20000F50
    E_BYTES = len(menu)
    LAST = 12 + E_BYTES
    callee = ("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11", "sp")
    seed = {"r4": 0x44444444, "r5": 0x55555555, "r6": 0x66666666, "r7": 0x77777777, "r8": 0x88888888,
            "r9": 0x99999999, "r10": 0xAAAAAAAA, "r11": 0xBBBBBBBB}

    def table_of(mu):
        return list(struct.unpack("<100H", mu.mem_read(TABLE_AT, 200)))

    def build(img, index, duty, ampl, ram_now=ram):
        mu, at, writes = run_code(img, ram_now, BUILDER, (), {0xE58: 1, 0xE59: index, 0xE60: duty, 0xE61: ampl}, seed)
        return table_of(mu), at, regs_of(mu, callee), [w for w in writes if not 0x20035000 <= w[0]]

    same, unbalanced, strays = [], [], []
    for index in list(range(0, 13)) + [13 + E_BYTES, 40, 255]:
        for duty, ampl in ((50, 30), (20, 10), (80, 1), (50, 0)):
            ref, got = build(stock, index, duty, ampl), build(image, index, duty, ampl)
            if ref != got:
                same.append((index, duty, ampl))
            if got[1] != usbemu.RET_MAGIC or got[2] != tuple(seed[r] for r in callee[:-1]) + (0x20036F00,):
                unbalanced.append((index, duty, ampl))
    check("menu: stock's builder gives the same table, registers and writes for every stock waveform and for an index past the list (%d cases)" % (16 * 4),
          not same and not unbalanced, "%s %s" % (same[:4], unbalanced[:4]))
    if menu:
        import build_link_image as builder_module
        entries = builder_module.parse_menu(["%s=%s@%d" % (m["label"], m["source"], m["icon"]) for m in menu if m["source"] != "usb"],
                                            next(("%s@%d" % (m["label"], m["icon"]) for m in menu if m["source"] == "usb"), None))
        sine = list(struct.unpack("<100H", stock[0x0804D848 - 0x08007000:0x0804D848 - 0x08007000 + 200]))
        check("menu: the manifest describes %d added entries, indexes 13 to %d" % (len(menu), LAST),
              [m["index"] for m in menu] == list(range(13, 13 + len(menu))) == [x["index"] for x in entries])
        wrong = []
        for x in entries:
            for ampl in (30, 17, 1, 0, 200):
                want = fnlink.wave_stored(x["samples"] if x["samples"] else sine, ampl)
                tab, at, kept, writes = build(image, x["index"], 50, ampl)
                outside = [w for w in writes if not (TABLE_AT <= w[0] and w[0] + w[1] <= TABLE_AT + 200) and w[0] < 0x20035000]
                if tab != want or at != usbemu.RET_MAGIC or kept != tuple(seed[r] for r in callee[:-1]) + (0x20036F00,) or outside:
                    wrong.append((x["index"], ampl, at, len(outside)))
        check("menu: each added entry builds its own table with stock's scaling, writes only the table and returns with stock's registers",
              not wrong, str(wrong[:4]))
        check("menu: an added entry never stores above stock's own top",
              max(max(build(image, x["index"], 50, 255)[0]) for x in entries) <= 3742)
        garbage = bytearray(ram)
        garbage[LINK_RAM - 0x20000000:LINK_RAM - 0x20000000 + 0xA00] = bytes((i * 37 + 11) & 0xFF for i in range(0xA00))
        usb_entry = next((x for x in entries if x["samples"] is None), None)
        if usb_entry:
            check("menu: at start-up, with the link's SRAM not yet initialised, the USB entry plays stock's sine",
                  build(image, usb_entry["index"], 50, 30, bytes(garbage))[0] == fnlink.wave_stored(sine, 30))

        # the list: stock's own drawing routine, its text and picture calls recorded
        def names(img, language, first, index):
            """The six name pointers stock's list passes to its text routine, in order."""
            got = []
            from unicorn import arm_const as A

            def grab(mu):
                got.append(struct.unpack("<I", mu.mem_read(mu.reg_read(A.UC_ARM_REG_SP), 4))[0])
            # the text routine is not run: its call is observed at the bl and skipped
            mu = run_names(img, language, first, index, grab)
            return got, mu

        def run_names(img, language, first, index, grab):
            from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
            from unicorn import arm_const as A
            mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
            mu.mem_map(0x08000000, 0x100000)
            mu.mem_write(0x08007000, img)
            mu.mem_map(0x20000000, 0x40000)
            mu.mem_write(0x20000000, ram)
            for off, v in ((0xF60, language), (0xF6A, first), (0xE59, index)):
                mu.mem_write(STATE_BASE + off, bytes([v]))
            mu.reg_write(A.UC_ARM_REG_SP, 0x20036F00)
            mu.reg_write(A.UC_ARM_REG_LR, usbemu.RET_MAGIC | 1)
            steps = [0]

            def code(mu, addr, size, _):
                steps[0] += 1
                if steps[0] > 20000:
                    mu.emu_stop()
                elif size == 4 and addr < CAVE_ADDR:
                    h1, h2 = struct.unpack("<HH", mu.mem_read(addr, 4))
                    if (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000:
                        off = ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
                        sgn = (h1 >> 10) & 1
                        off |= (sgn << 24) | (((~(((h2 >> 13) & 1) ^ sgn)) & 1) << 23) | (((~(((h2 >> 11) & 1) ^ sgn)) & 1) << 22)
                        if sgn:
                            off -= 1 << 25
                        target = addr + 4 + off
                        if target < CAVE_ADDR:
                            if target == 0x0800F154:
                                grab(mu)
                            mu.reg_write(A.UC_ARM_REG_PC, (addr + 4) | 1)
            mu.hook_add(UC_HOOK_CODE, code)
            mu.emu_start(LIST | 1, usbemu.RET_MAGIC, count=40000)
            return mu

        def cstring(at):
            raw = image[at - 0x08007000:at - 0x08007000 + 100]
            return raw.split(b"\0", 1)[0].decode("utf-8", "replace")

        CODES = ("zh", "en", "ru", "ja", "es", "pt", "de", "ko")         # --menu-names: a name of its own in a language

        differ, rows_wrong, not_returned = [], [], []
        renamed = {int(t["slot"], 16): int(t["at"], 16) for t in manifest.get("texts", [])}     # --texts, below
        for language in range(1, 9):
            for first in range(0, 8 + E_BYTES):
                ref, mu_ref = names(stock, language, first, first)
                got, mu_got = names(image, language, first, first)
                from unicorn import arm_const as A
                if mu_got.reg_read(A.UC_ARM_REG_PC) != usbemu.RET_MAGIC or len(got) != 6:
                    not_returned.append((language, first))
                    continue
                for k in range(6):
                    row = first + k
                    if row < 13:
                        if got[k] != renamed.get(0x0804C61C + 52 * (language - 1) + 4 * row, ref[k]):
                            differ.append((language, row))
                    elif cstring(got[k]) != menu[row - 13].get("names", {}).get(CODES[language - 1], menu[row - 13]["label"]):
                        rows_wrong.append((language, row, cstring(got[k])))
        check("menu: stock's list returns and asks for six names in every language and at every scroll position", not not_returned, str(not_returned[:4]))
        check("menu: rows 1 to 13 get exactly the name stock gives them (or the one --texts puts in its slot), in all eight languages",
              not differ, str(differ[:4]))
        check("menu: rows 14 to %d get the added names (%s)" % (LAST + 1, ", ".join(m["label"] for m in menu)), not rows_wrong, str(rows_wrong[:4]))

        # the pictures: the three places that turn the index into a file number
        def picture(img, entry, base_reg, index, on):
            seen = []
            from unicorn import arm_const as A
            mu, at, _ = run_code(img, ram, entry, {0x080073B4: lambda mu: seen.append(mu.reg_read(A.UC_ARM_REG_R2))},
                                 {0xE58: on, 0xE59: index}, {base_reg: STATE_BASE}, limit=3000)
            return seen[0] if seen else None

        sites = ((0x080108E6, "r0", lambda i, on: (0x5A if on else 0x67) + i), (0x080127B8, "r4", lambda i, on: 0x17 + i - 13 * on),
                 (0x0801F8E0, "r0", lambda i, on: 0x17 + i - 13 * on))
        pics_same, pics_wrong = [], []
        for entry, reg, number in sites:
            for on in (0, 1):
                for index in range(0, 13):
                    if picture(image, entry, reg, index, on) != picture(stock, entry, reg, index, on) or picture(image, entry, reg, index, on) != number(index, on):
                        pics_same.append((hex(entry), index, on))
                for m in menu:
                    if picture(image, entry, reg, m["index"], on) != number(m["icon"], on):
                        pics_wrong.append((hex(entry), m["index"], on, picture(image, entry, reg, m["index"], on)))
        check("menu: the three picture sites ask for stock's file for every stock waveform", not pics_same, str(pics_same[:4]))
        check("menu: for an added entry they ask for the picture of the waveform it borrows, never a file past stock's thirteen",
              not pics_wrong, str(pics_wrong[:4]))

        # the keys: next / previous waveform, as stock's handlers do it, the builder included
        def key(img, handler, index, first):
            mu, at, _ = run_code(img, ram, handler, (), {0xF68: 3, 0xF69: 0, 0xF6A: first, 0xF6B: 0, 0xE58: 1, 0xE59: index, 0xE60: 50, 0xE61: 30},
                                 limit=60000)
            return mu.mem_read(STATE_BASE + 0xE59, 1)[0], mu.mem_read(STATE_BASE + 0xF6A, 1)[0], table_of(mu), at

        walk, index, first, lost = [], 0, 0, []
        for _ in range(LAST + 4):
            before = index
            index, first, tab, at = key(image, 0x0800A900, index, first)
            walk.append(index)
            if not first <= index <= first + 5 or at != usbemu.RET_MAGIC:
                lost.append((index, first, hex(at)))
            x = next((x for x in entries if x["index"] == index), None)
            # (a key that does not move the cursor does not rebuild the table, in stock either)
            if x and index != before and tab != fnlink.wave_stored(x["samples"] if x["samples"] else sine, 30):
                lost.append(("table", index))
        check("menu: the next-waveform key walks 1 ... %d and stops there, the cursor always among the six rows shown, each added entry built on arrival" % LAST,
              walk == list(range(1, LAST + 1)) + [LAST] * 4 and not lost, "%s %s" % (walk, lost[:4]))
        back = []
        for _ in range(LAST + 3):
            index, first, tab, at = key(image, 0x0800A148, index, first)
            back.append(index)
            if not first <= index <= first + 5 or at != usbemu.RET_MAGIC:
                lost.append((index, first, hex(at)))
        check("menu: the previous-waveform key walks back to 0", back == list(range(LAST - 1, -1, -1)) + [0] * 3 and not lost, "%s %s" % (back, lost[:4]))
        ref_walk, index, first = [], 0, 0
        for _ in range(15):
            index, first, _, _ = key(stock, 0x0800A900, index, first)
            ref_walk.append(index)
        check("menu: (stock, for reference: the same key stops at 12)", ref_walk == list(range(1, 13)) + [12] * 3, str(ref_walk))

        # the first row shown when the list opens: four places, each min(index, first row of the last page)
        opens = ((0x0800C2A6, 0x0800C2B4, "r5"), (0x0800D90E, 0x0800D91C, "r4"), (0x0800E5E6, 0x0800E602, "r4"), (0x0802DFFC, 0x0802E00A, "r10"))
        bad_open = []
        for start, stop, reg in opens:
            for index in range(0, LAST + 1):
                for img, top in ((image, 7 + E_BYTES), (stock, 7)):
                    mu, at, _ = run_code(img, ram, start, (stop,), {0xE59: index, 0xF6A: 99}, {reg: STATE_BASE, "r0": 0}, limit=50)
                    if at != stop or mu.mem_read(STATE_BASE + 0xF6A, 1)[0] != min(index, top):
                        bad_open.append((hex(start), index, img is image))
        check("menu: opening the list shows min(index, %d) as its first row (stock: 7), at the four places that set it" % (7 + E_BYTES),
              not bad_open, str(bad_open[:4]))

        # WAVE and the USB entry, through the emulated link
        if usb_entry:
            e.audit = False
            e.w8(SYSTEM_MODE, 3)
            stock_disconnect(e)
            e.tick(SETTLE + 5)
            e.enumerate()
            e.mu.mem_write(GEN_AT, bytes([1, 1, 0, 0]) + struct.pack("<I", 1000) + bytes([50, 30]))
            e.audit = True
            rs = request(e, 0x01, 0x30)
            names_at = struct.unpack_from("<I", rs, 48)[0]
            labels = []
            for k in range(rs[45]):
                at = struct.unpack("<I", read_mem(e, names_at + 4 * k, 4))[0]
                labels.append(read_mem(e, at, 24).split(b"\0", 1)[0].decode())
            check("menu: INFO gives the count, the USB entry and where the names are; READ returns them",
                  rs[44] == FEATURES and rs[45] == len(menu) and rs[46] == usb_entry["index"] and labels == [m["label"] for m in menu], str(labels))

            def gen_set(index, ampl):
                e.audit = False
                e.mu.mem_write(GEN_AT, bytes([1, index, 0, 0]) + struct.pack("<I", 1000) + bytes([50, ampl]))
                e.audit = True

            def tab_now():
                return list(struct.unpack("<100H", e.mu.mem_read(TABLE_AT, 200)))

            def send(samples, order=(0, 28, 56, 84)):
                for first in order:
                    part = samples[first:first + 28]
                    request(e, 0x04, 0x31, len(part), first, data=struct.pack("<%dH" % len(part), *part))

            gen_set(usb_entry["index"], 30)
            e.call(BUILDER)
            earlier = fnlink.wave_normalise(fnlink.wave_resample([0, 1, 0, -1]))
            check("menu: the USB entry plays the last waveform fnlink sent earlier in this run, at today's amplitude",
                  tab_now() == fnlink.wave_stored(earlier, 30))
            sent = fnlink.wave_shape("sinc")
            gen_set(1, 30)
            e.call(BUILDER)
            send(sent)
            check("menu: with Square Wave selected, WAVE leaves the square that is playing as it is", set(tab_now()) == {20, 3742})
            gen_set(usb_entry["index"], 30)
            e.call(BUILDER)
            check("menu: selecting the USB entry plays what was sent", tab_now() == fnlink.wave_stored(sent, 30))
            gen_set(usb_entry["index"], 12)
            e.call(BUILDER)
            check("menu: ...and a change of amplitude rescales it instead of losing it", tab_now() == fnlink.wave_stored(sent, 12))
            other = fnlink.wave_shape("stairs")
            gen_set(usb_entry["index"], 30)
            request(e, 0x04, 0x32, 28, 0, data=struct.pack("<28H", *other[:28]))
            e.call(BUILDER)
            check("menu: a waveform only partly received does not count: stock's sine until it is whole",
                  tab_now() == fnlink.wave_stored(sine, 30))
            send(other, order=(0, 56, 28, 84))
            e.call(BUILDER)
            check("menu: nor does one received out of order", tab_now() == fnlink.wave_stored(sine, 30))
            send(other)
            e.call(BUILDER)
            check("menu: received whole and in order, it is the USB entry's waveform", tab_now() == fnlink.wave_stored(other, 30))
            for x in entries:
                gen_set(x["index"], 30)
                e.call(BUILDER)
                if x["samples"] and tab_now() != fnlink.wave_stored(x["samples"], 30):
                    check("menu: entry %d through the emulated instrument" % x["index"], False)
            tr5 = type("T", (), {"write": lambda self, r: e.host_out(1, r), "read": lambda self, t: next((x for x in (poll_in(e) for _ in range(t)) if x is not None), None)})()
            gen_set(1, 30)
            e.call(BUILDER)
            check("menu: fnlink info and wave name the entries; a waveform sent under Square Wave is stored, not played",
                  fnlink.main(["info"], transport=tr5) == 0 and fnlink.main(["wave", "gauss"], transport=tr5) == 0
                  and set(tab_now()) == {20, 3742} and fnlink.main(["wave", "--show"], transport=tr5) == 0)
            gen_set(usb_entry["index"], 30)
            e.call(BUILDER)
            check("menu: what fnlink sent is what the USB entry plays", tab_now() == fnlink.wave_stored(fnlink.wave_shape("gauss"), 30))
            check("menu: sent while the USB entry is selected, a waveform plays at once and fnlink reads it back",
                  fnlink.main(["wave", "stairs"], transport=tr5) == 0 and tab_now() == fnlink.wave_stored(fnlink.wave_shape("stairs"), 30))
    else:
        check("no menu in this image: the builder, the list, the keys and the pictures are stock's bytes",
              all(image[a - 0x08007000:a - 0x08007000 + 4] == stock[a - 0x08007000:a - 0x08007000 + 4]
                  for a in (0x08029E14, 0x080157E6, 0x080108EA, 0x080127BC, 0x0801F8EE, 0x0800A9C0, 0x0800C2AA, 0x0802E000)))

    # ---- --language-menu: Settings > Language with one entry per language ---------------------
    # Stock's own key handlers and its routine for the options of a setting, run on the menu's
    # state bytes. The pictures and the text are not drawn here (no file system, no fonts set
    # up): the two routines are recorded with their arguments. What a row off the cursor is
    # filled with is painted for real, into a band of pixels placed outside stock's SRAM.
    langmenu = manifest.get("language_menu", [])
    OPTIONS, PICTURE, TEXT = 0x0801CF50, 0x08039F6C, 0x0800F154
    BAND_AT, BAND_PIXELS, BAND_ROOM = 0x20008350, 0x60000000, 0x40000
    key_handlers = [h & ~1 for h in struct.unpack_from("<16I", stock, 0x08046548 - 0x08007000)]
    KEY_PREVIOUS, KEY_NEXT, KEY_OK = key_handlers[10], key_handlers[11], key_handlers[14]

    def menu_bytes(mu):
        return tuple(mu.mem_read(STATE_BASE + o, 1)[0] for o in (0xF68, 0xF69, 0xF6A, 0xF6B, 0xF60))

    def press(img, handler, row, cursor, language=2, inside=1):
        """One key handler on the settings menu: (where it ended, the menu's bytes, SRAM written).
        A handler that goes on to a peripheral ends there, in both images alike."""
        from unicorn import UcError
        seen = {}

        def keep(mu):
            seen["mu"] = mu

        try:
            mu, at, writes = run_code(img, ram, handler, (), {0xF68: 4, 0xF69: inside, 0xF6A: row, 0xF6B: cursor, 0xF60: language},
                                      limit=30000, setup=keep)
        except UcError as ex:
            return "stopped: %s" % ex, menu_bytes(seen["mu"]), []
        return at, menu_bytes(mu), sorted({w[0] for w in writes})

    def cstring(mu, at):
        return bytes(mu.mem_read(at, 64)).split(b"\0")[0]

    def paint(img, state, band=(118, 58, 60, 150)):
        """Stock's options routine over one band: (where it ended, the calls, the pixels, the
        callee-saved registers, SRAM writes, (lowest sp at a call of the two routines, deepest
        stack byte written), bytes past the band)."""
        from unicorn import UC_HOOK_MEM_WRITE
        from unicorn import arm_const as A
        calls, deepest, at_calls = [], [0x20036F00], [0x20036F00]

        def picture(mu):
            at_calls[0] = min(at_calls[0], mu.reg_read(A.UC_ARM_REG_SP))
            calls.append(("picture", cstring(mu, mu.reg_read(A.UC_ARM_REG_R0)).decode("latin1"),
                          mu.reg_read(A.UC_ARM_REG_R1), mu.reg_read(A.UC_ARM_REG_R2)))

        def text(mu):
            at_calls[0] = min(at_calls[0], mu.reg_read(A.UC_ARM_REG_SP))
            a = struct.unpack("<4I", mu.mem_read(mu.reg_read(A.UC_ARM_REG_SP), 16))
            calls.append(("text",) + tuple(mu.reg_read(getattr(A, "UC_ARM_REG_R%d" % i)) for i in range(4))
                         + (cstring(mu, a[0]).decode("utf-8"),) + a[1:])

        def setup(mu):
            mu.mem_map(BAND_PIXELS, BAND_ROOM)
            mu.mem_write(BAND_AT, struct.pack("<HHHHI", *band, BAND_PIXELS))
            mu.hook_add(UC_HOOK_MEM_WRITE, lambda mu, acc, addr, size, value, _: (usbemu.drop_stale_it(mu), deepest.__setitem__(0, min(deepest[0], addr))),
                        begin=0x20036000, end=0x20036F00)

        mu, at, writes = run_code(img, ram, OPTIONS, (), state, seed, skip={PICTURE: picture, TEXT: text},
                                  setup=setup, limit=3000000)
        used = 2 * band[2] * band[3]
        return (at, calls, bytes(mu.mem_read(BAND_PIXELS, used)), regs_of(mu, callee), writes, (at_calls[0], deepest[0]),
                any(mu.mem_read(BAND_PIXELS + used, BAND_ROOM - used)))

    # the keys: every handler over every setting and every cursor position, against stock. Where
    # the list goes on, the key must do what stock's does on its one step, from the first row
    # to the second: the same end, the same writes, the cursor one further.
    odd = []
    step = press(stock, KEY_NEXT, 0, 0)
    for handler in key_handlers:
        for row in range(7):
            for cursor in range(8):
                ref, got = press(stock, handler, row, cursor), press(image, handler, row, cursor)
                if langmenu and handler == KEY_NEXT and row == 0 and 1 <= cursor <= 6:
                    if ref[1][3] != cursor or ref[2]:
                        odd.append(("stock moved", row, cursor))
                    ref = (step[0], step[1][:3] + (cursor + 1,) + step[1][4:], step[2])
                if has_languages and handler == KEY_OK and row == 0:
                    continue                                 # --languages: its own section above
                if got != ref:
                    odd.append(("%08X" % handler, row, cursor, got[1]))
    check("stock: the next-option key steps from the first language to the second and writes the cursor",
          step[1] == (4, 1, 0, 1, 2) and STATE_BASE + 0xF6B in step[2], str(step))
    check("language menu: the next-option key goes on to the eighth entry, every other key and setting as stock"
          if langmenu else "no language menu: all sixteen key handlers as stock over the settings menu", not odd, str(odd[:6]))
    walk, cursor = [], 0
    for _ in range(9):
        cursor = press(image, KEY_NEXT, 0, cursor)[1][3]
        walk.append(cursor)
    for _ in range(9):
        cursor = press(image, KEY_PREVIOUS, 0, cursor)[1][3]
        walk.append(cursor)
    last = 7 if langmenu else 1
    check("language menu: the cursor walks down to entry %d, stays, and back up to 0" % last,
          walk == [min(i, last) for i in range(1, 10)] + [max(last - i, 0) for i in range(1, 10)], str(walk))
    if not has_languages:
        stored = [press(image, KEY_OK, 0, cursor, language)[1][4] for cursor in range(last + 1) for language in (1, 2, 5, 8)]
        check("language menu: OK stores the entry under the cursor plus one, whatever the language was",
              stored == [cursor + 1 for cursor in range(last + 1) for _ in range(4)], str(stored))
    opened = [press(image, KEY_OK, 0, 0, language, inside=0)[1] for language in (1, 5, 8)]
    check("language menu: opening the options puts the cursor on the first entry and keeps the language",
          opened == [(4, 1, 0, 0, language) for language in (1, 5, 8)], str(opened))

    # the other six settings: the routine paints what stock paints
    differ = []
    for row in range(1, 7):
        for inside in (0, 1):
            for cursor in range(4):
                state = {0xF68: 4, 0xF69: inside, 0xF6A: row, 0xF6B: cursor, 0xF60: 5, 0xF64: 1, 0xF65: 2}
                ref, got = paint(stock, state), paint(image, state)
                if ref != got or got[0] != usbemu.RET_MAGIC:
                    differ.append((row, inside, cursor))
    check("options routine: the six other settings painted exactly as stock (calls, pixels, registers, writes)",
          not differ, str(differ[:6]))

    if langmenu:
        NAMES = ("中文", "English", "Русский", "にほんご", "Español", "Português", "Deutsch", "한국어")
        check("language menu: the manifest lists the eight names", tuple(langmenu) == NAMES, str(langmenu))
        glyphs = language_tables.font_characters(language_tables.Image(stock), language_tables.FONT_CMAPS[18])
        check("language menu: the 18 px font has a glyph for every character of every name",
              all(ord(c) in glyphs for n in NAMES for c in n))
        P = "3:/System file/%d.jpg"
        wrong, unlike, frames, strays = [], [], set(), []
        cases = [(1, cursor, language) for cursor in range(8) for language in range(1, 9)]
        cases += [(0, 0, language) for language in range(1, 9)]
        cases += [(1, 3, 0), (1, 4, 9), (0, 0, 0), (0, 0, 9), (0, 0, 255), (1, 8, 2), (1, 200, 6)]
        for inside, cursor, language in cases:
            shown = cursor if inside else language - 1
            first = 4 if 4 <= shown < 8 else 0
            want = []
            for slot in range(4):
                entry, y = first + slot, 61 + 36 * slot
                chosen = language == entry + 1
                if inside and cursor == entry:
                    want += [("picture", P % 72, 121, y), ("picture", P % (75 if chosen else 78), 166 if chosen else 165, y + 8)]
                    colour = 0x055F
                else:
                    want += [("picture", P % (74 if chosen else 77), 166, y + 10)]
                    colour = 0xFFFF
                want += [("text", 182, y, 92, 34, NAMES[entry], 0x20001114, colour, 1)]
            got = paint(image, {0xF68: 4, 0xF69: inside, 0xF6A: 0, 0xF6B: cursor, 0xF60: language})
            if got[1] != want:
                wrong.append((inside, cursor, language))
            if got[0] != usbemu.RET_MAGIC or got[3] != tuple(seed[r] for r in callee[:-1]) + (0x20036F00,) or got[4] or got[6]:
                strays.append((inside, cursor, language))
            # stock's own four rows (Auto Shutdown) with the cursor and the mark in the same slots
            slot_chosen = language - 1 - first
            ref = paint(stock, {0xF68: 4, 0xF69: inside, 0xF6A: 3, 0xF6B: (cursor - first) & 0xFF if inside else 0,
                                0xF60: 2, 0xF65: slot_chosen if 0 <= slot_chosen < 4 else 9})
            same_calls = [c[:5] + c[6:] if c[0] == "text" else c for c in ref[1]] == [c[:5] + c[6:] if c[0] == "text" else c for c in got[1]]
            if not same_calls or ref[2] != got[2]:
                unlike.append((inside, cursor, language))
            frames.add((ref[5][0] - got[5][0], ref[5][1] - got[5][1]))
        check("language menu: four entries of the right page, with stock's pictures, places, font and colours, in all %d states" % len(cases),
              not wrong, str(wrong[:6]))
        check("language menu: the same pictures, text boxes and pixels as stock's own four-row panel in the same state",
              not unlike, str(unlike[:6]))
        check("language menu: leaves through stock's exit with r4-r11 and sp intact, no SRAM write, nothing past the band",
              not strays, str(strays[:6]))
        # stock's text routine alone takes 112 bytes below its caller, the picture routine 48 and more
        check("language menu: at the calls of stock's routines, %d bytes more stack than stock's own panel; %d in its own leaf"
              % (max(f[0] for f in frames), max(f[1] for f in frames)),
              max(f[0] for f in frames) <= 64 and max(f[1] for f in frames) <= 96, str(sorted(frames)))
        bands = []
        for band in ((0, 0, 320, 240), (150, 80, 100, 70), (0, 0, 320, 61), (300, 100, 20, 140), (130, 93, 3, 5)):
            got = paint(image, {0xF68: 4, 0xF69: 1, 0xF6A: 0, 0xF6B: 5, 0xF60: 5}, band)
            ref = paint(stock, {0xF68: 4, 0xF69: 1, 0xF6A: 3, 0xF6B: 1, 0xF60: 2, 0xF65: 0}, band)
            if got[2] != ref[2] or got[6] or got[4] or got[0] != usbemu.RET_MAGIC:
                bands.append(band)
        check("language menu: clipped to the band as stock clips its own rows (whole screen, partial, none)", not bands, str(bands))
        changed = {int(a, 16) for a in manifest["changed_stock_bytes"]}
        check("language menu: its five stock bytes are the Language case's first instruction and the limit of that setting",
              {0x0801CF7E, 0x0801CF7F, 0x0801CF80, 0x0801CF81, 0x0800B1D8} <= changed
              and image[0x0800B1D8 - 0x08007000:0x0800B1DF - 0x08007000] == bytes([7, 1, 3, 3, 0, 0, 1]))
    else:
        got = paint(image, {0xF68: 4, 0xF69: 1, 0xF6A: 0, 0xF6B: 0, 0xF60: 2})
        check("no language menu: the Language options are stock's two rows",
              got == paint(stock, {0xF68: 4, 0xF69: 1, 0xF6A: 0, 0xF6B: 0, 0xF60: 2})
              and [c[5] for c in got[1] if c[0] == "text"] == ["中文", "English"], str(got[1]))

    # ---- --texts: texts of stock replaced by pointing their slots at the cave ------------------
    # The multimeter's title is the one routine that reads its table (0x0804C43C, twelve
    # functions for each of eight languages): run for every language and function, with the
    # text routine recorded, it must ask for stock's text everywhere but in the slots replaced.
    texts = manifest.get("texts", [])
    TITLE, TITLES = 0x08015C08, 0x0804C43C

    def title(img, language, function):
        from unicorn import arm_const as A
        calls = []

        def text(mu):
            a = struct.unpack("<4I", mu.mem_read(mu.reg_read(A.UC_ARM_REG_SP), 16))
            calls.append(tuple(mu.reg_read(getattr(A, "UC_ARM_REG_R%d" % i)) for i in range(4))
                         + (cstring(mu, a[0]).decode("utf-8"),) + a[1:])

        mu, at, writes = run_code(img, ram, TITLE, (), {0xF60: language, 0xF2E: function}, seed,
                                  skip={PICTURE: lambda mu: None, TEXT: text})
        return at, calls, regs_of(mu, callee), writes

    replaced = {int(t["slot"], 16): t["text"] for t in texts}
    wrong = []
    for language in range(1, 9):
        for function in range(12):
            ref, got = title(stock, language, function), title(image, language, function)
            slot = TITLES + 48 * (language - 1) + 4 * function
            want = replaced.get(slot, ref[1][0][4])
            if (got[0], got[2], got[3]) != (ref[0], ref[2], ref[3]) or len(got[1]) != 1 \
                    or got[1][0] != ref[1][0][:4] + (want,) + ref[1][0][5:] or got[1][0][:4] != (52, 0, 216, 29):
                wrong.append((language, function, got[1]))
    check("multimeter title: %s in its 216 px box, every other language and function as stock"
          % ("the %d texts replaced" % len([a for a in replaced if TITLES <= a < TITLES + 384]) if texts else "stock's texts"),
          not wrong, str(wrong[:4]))
    # Stock's text routine itself, run to the end with its fonts (their descriptors are in the
    # image's initialised data): what it paints on a whole-screen band, as the set of pixels.
    FONT_AT = {15: 0x200010B4, 16: 0x200010E4, 18: 0x20001114, 20: 0x20001144, 25: 0x20001174, 28: 0x200011A4}
    TEXT_X, TEXT_Y, SCRATCH = 40, 60, BAND_PIXELS + 0x30000

    class Everything:
        def __contains__(self, _):
            return True

    def draw(text, px, width, height):
        from unicorn import arm_const as A

        def setup(mu):
            mu.mem_map(BAND_PIXELS, BAND_ROOM)
            mu.mem_write(BAND_AT, struct.pack("<HHHHI", 0, 0, 320, 240, BAND_PIXELS))
            mu.mem_write(SCRATCH, text.encode("utf-8") + b"\0")
            mu.mem_write(mu.reg_read(A.UC_ARM_REG_SP), struct.pack("<4I", SCRATCH, FONT_AT[px], 0xFFFF, 1))

        mu, at, writes = run_code(image, ram, TEXT, (), (), {"r0": TEXT_X, "r1": TEXT_Y, "r2": width, "r3": height},
                                  follow=Everything(), setup=setup, limit=3000000)
        pixels = mu.mem_read(BAND_PIXELS, 2 * 320 * 240)
        return at, {(i % 320, i // 320) for i in range(320 * 240) if pixels[2 * i] or pixels[2 * i + 1]}

    def whole(text, px, width, height):
        """Is the text drawn whole and inside its box? Every line the builder expects, drawn
        alone, must be a line of what the routine draws for the text, and nothing may be
        painted outside the box."""
        at, ink = draw(text, px, width, height)
        lines = builder.text_lines(stock, px, width, text)
        inside = all(TEXT_X <= x < TEXT_X + width and TEXT_Y <= y < TEXT_Y + height for x, y in ink)
        rows = sorted({y for _, y in ink})
        alone = [draw(line.strip(), px, width, px)[1] for line in lines]
        # the lines are stacked a line height apart: split what was painted by those bands
        top = TEXT_Y + (height - len(lines) * px) // 2
        split = [{(x, y - top - k * px) for x, y in ink if top + k * px <= y < top + (k + 1) * px} for k in range(len(lines))]
        ref = [{(x, y - TEXT_Y) for x, y in a} for a in alone]
        return at == usbemu.RET_MAGIC and bool(ink) and inside and split == ref, (inside, len(ink), [len(a) for a in alone], rows[:1], rows[-1:])

    ok_one, why_one = whole("Corriente alterna mA", 28, 216, 29)
    cut = draw("Corriente continua mA", 28, 216, 29)[1]
    full = draw("Corriente continua mA", 28, 320 - TEXT_X, 29)[1]
    check("stock's text routine, really run: 215 px is drawn whole in the title's 216 x 29 box; 232 px is not, and what it loses is the end",
          ok_one and builder.text_width(stock, 28, "Corriente alterna mA") == 215 and builder.text_width(stock, 28, "Corriente continua mA") == 232
          and len({(x, y) for x, y in cut if TEXT_Y <= y < TEXT_Y + 29}) < len(full), str(why_one))
    ok_two, why_two = whole("Subida exponencial", 18, 100, 36)
    check("stock's text routine: a text of two words too wide for 100 px is drawn in two lines, broken at the space, inside a box 36 high",
          ok_two and builder.text_lines(stock, 18, 100, "Subida exponencial") == ["Subida ", "exponencial"], str(why_two))
    spill = draw("Amplitud", 18, 54, 22)[1]
    check("stock's text routine: a word one pixel too wide (55 in 54) loses its last letter to a line below the box, as on the unit",
          builder.text_width(stock, 18, "Amplitud") == 55 and any(y >= TEXT_Y + 22 for _, y in spill)
          and not any(y >= TEXT_Y + 22 for _, y in draw("Amplit.", 18, 54, 22)[1]))
    own_names = sorted({name for e in manifest.get("menu", []) for name in e.get("names", {}).values()})
    if own_names:
        drawn = [(name, whole(name, 18, 100, 36)) for name in own_names]
        check("menu names: stock's own routine draws each of the %d names given for a language whole, inside a row of the list" % len(own_names),
              all(ok for _, (ok, _) in drawn), str([(name, why) for name, (ok, why) in drawn if not ok][:3]))
    if texts:
        bad = []
        for t in texts:
            slot, at, raw = int(t["slot"], 16), int(t["at"], 16), t["text"].encode("utf-8") + b"\0"
            here = struct.unpack_from("<I", image, slot - 0x08007000)[0]
            if here != at or not CAVE_ADDR <= at < CAVE_ADDR + manifest["cave_len"] or image[at - 0x08007000:at - 0x08007000 + len(raw)] != raw \
                    or struct.unpack_from("<I", stock, slot - 0x08007000)[0] != int(t["was"], 16) \
                    or builder.text_lines(stock, t["font"], t["box"][0], t["text"]) != t["lines"] \
                    or len(t["lines"]) * t["font"] > t["box"][1]:
                bad.append(t["slot"])
        check("texts: each of the %d slots points at its text in the cave, laid out as the manifest says" % len(texts),
              not bad, str(bad))
        drawn = [(t["text"], whole(t["text"], t["font"], *t["box"])) for t in texts]
        check("texts: stock's own routine draws each of the %d whole and inside its box" % len(texts),
              all(ok for _, (ok, _) in drawn), str([(text, why) for text, (ok, why) in drawn if not ok][:3]))
        changed = {int(a, 16) for a in manifest["changed_stock_bytes"]}
        check("texts: nothing of stock changed for them but bytes of those pointers",
              all(any(slot <= a < slot + 4 for a in changed) for slot in replaced))

    # ---- audit of every SRAM write made by cave code ---------------------------------------
    allowed_core = {UDEV + 4, UDEV + 8,                              # class / descriptor pointers
                    UDEV + 0x17, UDEV + 0x117,                       # endpoint 0 stall flags
                    UDEV + 0x26, UDEV + 0x28, UDEV + 0x220,          # endpoint 0 data stage
                    UDEV + 0x13A, UDEV + 0x13C, UDEV + 0x140}        # OUT endpoint 1 receive
    bad = []
    n_cave = 0
    for addr, size, value, pc in e.writes:
        if pc < CAVE_ADDR:
            continue
        n_cave += 1
        in_block = LINK_RAM <= addr and addr + size <= LINK_RAM_LIMIT
        in_stack = 0x20036000 <= addr < usbemu.STACK_TOP or 0x20035000 <= addr < TASK_STACK_TOP
        in_table = 0x20000F5A <= addr and addr + size <= 0x20000F5A + 200       # WAVE, patch 4
        in_table = in_table or (addr == 0x20000F54 and size == 4)               # FREQ, patch 7
        if not (in_block or in_stack or in_table or addr in allowed_core):
            bad.append("%08X<-%X (pc %08X)" % (addr, value, pc))
    check("cave code writes only its block, its stack frames, the documented core fields, the generator's table and its frequency (%d writes)" % n_cave,
          n_cave > 0 and not bad, ", ".join(bad[:6]))
    cal = [w for w in e.writes if 0x20000358 <= w[0] < 0x2000044C]
    check("nothing wrote stock's calibration tables in RAM", not cal, str(cal[:3]))

    # ---- what two of stock's screens print (--generator-real-frequency, --meter-ac-note) ----
    from fractions import Fraction
    from unicorn import arm_const as A
    ROWS, SPRINTF, DIGIT_MARK = 0x08015988, 0x080073B4, 0x0800E64C
    ROW_TEXT, ROW_FORMAT = 0x20008360, 0x08015BFC
    GEN_LEVEL, GEN_CURSOR = 0x20001061, 0x20001063
    has_gen_shown = manifest.get("generator_real_frequency", False)
    has_ac_note = manifest.get("meter_ac_note", False)
    check("screens: the manifest's two options are the two calls it lists",
          has_gen_shown == ("0x08015af4" in manifest.get("calls", [])) and has_ac_note == ("0x080162f2" in manifest.get("calls", [])))

    def set_text(hertz):
        return "%02d %03d" % divmod(hertz, 1000)

    def played_text(hertz, divider, period, clock=240_000_000):
        """What the frequency row is to print for the timer's two registers: the frequency
        played, rounded half up to the tenth under 1 kHz and to the hertz from there, or
        stock's text of the frequency set when that rounding gives it. In exact fractions."""
        played = Fraction(clock, (divider + 1) * (period + 1) * 100)
        tenths = int(played * 10 + Fraction(1, 2))
        if tenths < 10000:
            return set_text(hertz) if tenths == hertz * 10 else "%d.%d" % divmod(tenths, 10)
        whole = int(played + Fraction(1, 2))
        return set_text(hertz) if whole == hertz else "%d %03d" % divmod(whole, 1000)

    check("screens: the model of the row gives 697.3 for 697 Hz, 4 124 for 4116 Hz, 1 088 for 1087 Hz, stock's text at 20 and 1000 Hz, "
          "and at 999.96 Hz goes over to the hertz",
          played_text(697, 1720, 1) == "697.3" and played_text(4116, 290, 1) == "4 124" and played_text(1087, 1102, 1) == "1 088"
          and played_text(20, 59999, 1) == "00 020" and played_text(1000, 1199, 1) == "01 000"
          and played_text(999, 0, 1, clock=199992) == "1 000" and played_text(1000, 0, 1, clock=199992) == "01 000")

    if has_gen_shown:
        g = make(image, ram)
        g.regs[CRM_CFG] = PLL_240MHZ
        g.mu.mem_write(0xE000ED88, struct.pack("<I", 0xF << 20))
        g.audit = False

        def row(hertz, level=1, cursor=0, on=1, program=True):
            """The call that replaces the row's sprintf, with stock's arguments: (the text, whether
            its length was returned, whether the buffer past its terminator is as it was)."""
            g.w32(FREQ_AT, hertz)
            g.w8(GEN, 1)
            if program:
                g.call(TIMER_ROUTINE)
            g.w8(GEN, on)
            g.w8(GEN_LEVEL, level)
            g.w8(GEN_CURSOR, cursor)
            g.mu.mem_write(ROW_TEXT, b"\xEE" * 16)
            n = g.call(sym["link_gen_freq_text"], ROW_TEXT, ROW_FORMAT, hertz // 1000, hertz % 1000)
            raw = bytes(g.mu.mem_read(ROW_TEXT, 16))
            text = raw.split(b"\0")[0].decode("ascii")
            return text, n == len(text), raw[len(text) + 1:] == b"\xEE" * (15 - len(text))

        first = row(4116)
        check("generator row: stock's timer routine leaves TMR7 running with 290 and period 1 at 4116 Hz, and the row prints 4 124",
              g.regs.get(TMR7) & 1 and (g.regs.get(TMR7 + 0x28), g.regs.get(TMR7 + 0x2C)) == (290, 1) and first == ("4 124", True, True),
              "%s %s" % (first, [hex(g.regs.get(TMR7 + o, 0)) for o in (0, 0x28, 0x2C)]))
        wrong, own, lengths = [], {}, set()
        for hertz in range(1, 50001):
            text, counted, kept = row(hertz)
            want = played_text(hertz, g.regs[TMR7 + 0x28] & 0xFFFF, g.regs[TMR7 + 0x2C] & 0xFFFF)
            if text != want or not counted or not kept:
                wrong.append((hertz, text, want))
            if text != set_text(hertz):
                own[hertz] = text
            lengths.add(len(text))
        check("generator row: at every frequency from 1 to 50000 Hz, programmed by stock's own routine, the text is the played "
              "frequency of the two registers or stock's text, its length is returned and nothing is written past it",
              not wrong, str(wrong[:6]))
        check("generator row: the examples of the sweep of 2026-12-02 (697.3, 1 088, 1 695, 2 643, 4 124, 6 417) and stock's text "
              "at 20, 49, 118, 184 and 10000 Hz",
              [own.get(f) for f in (697, 1087, 1694, 2640, 4116, 6415)] == ["697.3", "1 088", "1 695", "2 643", "4 124", "6 417"]
              and not any(f in own for f in (20, 49, 118, 184, 10000)), str([own.get(f) for f in (697, 1087, 1694, 2640, 4116, 6415)]))
        low = min(own)
        check("generator row: %d of the 50000 settings print another number, the lowest %d Hz (%s); the texts are 3 to 6 characters "
              "and the widest is no wider than stock's" % (len(own), low, own[low]),
              lengths <= {3, 4, 5, 6} and max(builder.text_width(stock, 18, t) for t in set(own.values()))
              <= max(builder.text_width(stock, 18, set_text(f)) for f in (8888, 48888, 50000)) <= 94,
              "%s %d" % (sorted(lengths), max(builder.text_width(stock, 18, t) for t in set(own.values()))))
        if manifest.get("generator_1hz"):
            check("generator row: with --generator-1hz, 1 Hz is played and stock's text stays", 1 not in own)
        else:
            check("generator row: without --generator-1hz, the 2.2 Hz that 1 Hz gives is printed", own.get(1) == "2.2", str(own.get(1)))
        kept = {
            "the digits of the frequency being set": row(4116, level=2, cursor=0),
            "the same with the high nibble of the cursor byte in use": row(4116, level=2, cursor=0x30),
            "the output off": row(4116, on=0),
        }
        other = {"the digits of the duty being set": row(4116, level=2, cursor=1),
                 "the digits of the amplitude being set": row(4116, level=2, cursor=2),
                 "a row chosen, nothing being set": row(4116, level=1, cursor=0)}
        row(4116)
        g.regs[TMR7] &= ~1
        kept["the timer stopped"] = row(4116, program=False)
        g.regs[TMR7] |= 1
        g.regs[TMR7 + 0x2C] = 64
        kept["a period out of the range the link programs"] = row(4116, program=False)
        g.regs[TMR7 + 0x2C] = 1
        check("generator row: stock's text is left alone with " + ", ".join(kept),
              all(v == ("04 116", True, True) for v in kept.values()), str(kept))
        check("generator row: the played frequency is printed with " + ", ".join(other),
              all(v == ("4 124", True, True) for v in other.values()), str(other))
        outside = (row(0, program=False), row(50001, program=False))
        check("generator row: a frequency word of 0 or over 50000 is formatted by stock's sprintf",
              outside == (("00 000", True, True), ("50 001", True, True)), str(outside))
        row(4116)
        g.regs[CRM_CFG] = 0
        g.call(0x08031430, usbemu.STACK_TOP - 0x100)
        other_clock = g.r32(usbemu.STACK_TOP - 0x100)
        slow = row(4116, program=False)
        check("generator row: with another system clock (%d Hz) the arithmetic follows the clock stock reports" % other_clock,
              other_clock not in (0, 240_000_000) and slow[0] == played_text(4116, 290, 1, clock=other_clock), "%s" % (slow,))
        g.regs[CRM_CFG] = PLL_240MHZ
        g.audit = True
        g.writes.clear()
        before = dict(g.regs)
        for hertz in (697, 4116):
            row(hertz, program=False)
        strays = [w for w in g.writes if w[3] >= CAVE_ADDR and not (ROW_TEXT <= w[0] < ROW_TEXT + 8 or 0x20036000 <= w[0] < usbemu.STACK_TOP)]
        check("generator row: the cave's code writes the text and its own stack frame, and no register of any peripheral",
              g.writes and not strays and dict(g.regs) == before, str(strays[:4]))


        def stack_used(routine, hertz, level=1):
            g.audit = False
            g.w32(FREQ_AT, hertz)
            g.w8(GEN, 1)
            g.call(TIMER_ROUTINE)
            g.w8(GEN_LEVEL, level)
            g.w8(GEN_CURSOR, 0)
            g.audit = True
            g.writes.clear()
            g.call(routine, ROW_TEXT, ROW_FORMAT, hertz // 1000, hertz % 1000)
            return usbemu.STACK_TOP - min(w[0] for w in g.writes if 0x20036000 <= w[0] < usbemu.STACK_TOP)

        stock_stack = stack_used(SPRINTF, 4116)
        link_stack = {"played, in hertz": stack_used(sym["link_gen_freq_text"], 4116), "played, in tenths": stack_used(sym["link_gen_freq_text"], 697),
                      "the one set": stack_used(sym["link_gen_freq_text"], 1000), "digits being set": stack_used(sym["link_gen_freq_text"], 4116, level=2)}
        check("generator row: no path of the call reaches deeper into the stack than stock's sprintf did there (%d bytes): %s"
              % (stock_stack, ", ".join("%s %d" % kv for kv in link_stack.items())),
              stock_stack > 0 and all(v <= stock_stack for v in link_stack.values()))
        g.audit = False

        def rows(img, hertz, level, cursor, divider=None, period=1, language=2):
            """Stock's routine for the three rows, run whole: (where it ended, the texts it had
            drawn, the digit marks, the callee-saved registers, SRAM writes off the stack)."""
            texts, marks = [], []

            def text(mu):
                a = struct.unpack("<4I", mu.mem_read(mu.reg_read(A.UC_ARM_REG_SP), 16))
                texts.append(tuple(mu.reg_read(getattr(A, "UC_ARM_REG_R%d" % i)) for i in range(4))
                             + (cstring(mu, a[0]).decode("utf-8"),) + a[1:])

            def setup(mu):
                mu.mem_map(BAND_PIXELS, BAND_ROOM)
                mu.mem_write(BAND_AT, struct.pack("<HHHHI", 0, 0, 320, 240, BAND_PIXELS))
                mu.mem_map(0x40000000, 0x30000)
                mu.mem_write(CRM_CFG, struct.pack("<I", PLL_240MHZ))
                if divider is not None:
                    mu.mem_write(TMR7, struct.pack("<I", 1))
                    mu.mem_write(TMR7 + 0x28, struct.pack("<I", divider))
                    mu.mem_write(TMR7 + 0x2C, struct.pack("<I", period))
                mu.mem_write(FREQ_AT, struct.pack("<I", hertz))

            mu, at, writes = run_code(img, ram, ROWS, (), {0xE58: 1, 0xF69: level, 0xF6B: cursor, 0xF60: language}, seed,
                                      follow=Everything(), setup=setup, limit=3000000,
                                      skip={TEXT: text, PICTURE: lambda mu: None,
                                            DIGIT_MARK: lambda mu: marks.append(regs_of(mu, ("r0", "r1", "r2", "r3")))})
            return at, texts, marks, regs_of(mu, callee), sorted({w[0] for w in writes if not 0x20035000 <= w[0]} - set(range(ROW_TEXT, ROW_TEXT + 16)))

        apart, n_rows, n_value = [], 0, 0
        for hertz, divider in ((20, 59999), (697, 1720), (1000, 1199), (4116, 290), (35000, 33), (50000, 23)):
            for level, cursor in ((0, 0), (1, 0), (1, 1), (2, 0), (2, 1), (2, 2)):
                ref, got = rows(stock, hertz, level, cursor), rows(image, hertz, level, cursor, divider)
                want = set_text(hertz) if (level, cursor) == (2, 0) else played_text(hertz, divider, 1)
                swapped = [t[:4] + (want,) + t[5:] if t[4] == set_text(hertz) else t for t in ref[1]]
                if not (ref[0] == got[0] == usbemu.RET_MAGIC and got[1] == swapped
                        and ref[2] == got[2] and ref[3] == got[3] and ref[4] == got[4] and len(ref[1]) >= 8):
                    apart.append((hertz, level, cursor, [t for t in got[1] if t not in ref[1]], [t for t in ref[1] if t not in got[1]],
                                  ref[0] == got[0], ref[2] == got[2], ref[3] == got[3], ref[4] == got[4], len(ref[1])))
                n_rows += 1
                n_value += len([t for t in got[1] if t[4] == want and t[:4] == (176, 142, 94, 22)])
        check("generator row: stock's routine for the three rows, run whole over %d states, draws what stock's image draws, in the same "
              "boxes with the same marks, registers and writes, but for the one text, in its box of 94 x 22 at (176, 142) in %d of them"
              % (n_rows, n_value), not apart and n_value > 0, str(apart[:2]))

    if has_ac_note:
        HZ_BOX, HZ_FONT = (0x82, 0x44, 0x3C, 0x10), FONT_AT[16]
        SHOWN_VALUE, SHOWN_DECIMALS, SHOWN_SPECIAL, SHOWN_HERTZ = 0x20001028, 0x2000102C, 0x2000102D, 0x20001032
        ORANGE = 0xFD20

        def hz_call(hertz, value_bits, decimals, special=0, colour=0xFFFF, follow=(), pixels=False):
            """link_meter_hz_draw() with stock's arguments for the text sprintf made of the hertz:
            (where it ended, the arguments the text routine was entered with, the stack pointer
            and the return address there, the callee-saved registers after, SRAM writes off the
            stack, the pixels when the routine really runs)."""
            seen = []
            text_in = ("%d Hz" % hertz).encode() + b"\0"

            def text(mu):
                sp = mu.reg_read(A.UC_ARM_REG_SP)
                a = struct.unpack("<4I", mu.mem_read(sp, 16))
                seen.append(tuple(mu.reg_read(getattr(A, "UC_ARM_REG_R%d" % i)) for i in range(4))
                            + (cstring(mu, a[0]).decode("ascii"),) + a[1:] + (sp, mu.reg_read(A.UC_ARM_REG_LR)))

            def setup(mu):
                mu.mem_map(BAND_PIXELS, BAND_ROOM)
                mu.mem_write(BAND_AT, struct.pack("<HHHHI", 0, 0, 320, 240, BAND_PIXELS))
                mu.mem_write(SCRATCH, text_in)
                mu.mem_write(SHOWN_VALUE, struct.pack("<I", value_bits))
                mu.mem_write(SHOWN_DECIMALS, bytes([decimals, special]))
                mu.mem_write(SHOWN_HERTZ, struct.pack("<H", hertz))
                mu.mem_write(mu.reg_read(A.UC_ARM_REG_SP), struct.pack("<4I", SCRATCH, HZ_FONT, colour, 1))

            mu, at, writes = run_code(image, ram, sym["link_meter_hz_draw"], (), (), dict(seed, r0=HZ_BOX[0], r1=HZ_BOX[1], r2=HZ_BOX[2], r3=HZ_BOX[3]),
                                      follow=follow, setup=setup, limit=3000000, skip={} if pixels else {TEXT: text})
            ink = {}
            if pixels:
                raw = mu.mem_read(BAND_PIXELS, 2 * 320 * 240)
                ink = {(i % 320, i // 320): raw[2 * i] | raw[2 * i + 1] << 8 for i in range(320 * 240) if raw[2 * i] or raw[2 * i + 1]}
            return at, seen, regs_of(mu, callee), sorted({w[0] for w in writes if not 0x20035000 <= w[0]}), ink

        def bits(x):
            return struct.unpack("<I", struct.pack("<f", x))[0]

        def expected(hertz, value_bits, decimals, special):
            magnitude = value_bits & 0x7FFFFFFF
            if hertz >= 1000:
                return "%d Hz" % hertz, ORANGE
            if hertz == 0 and special == 0 and decimals <= 4 and magnitude < 0x7F800000 and magnitude >= bits(20 / 10 ** decimals):
                return "? Hz", 0xFFFF
            return "%d Hz" % hertz, 0xFFFF

        wrong, cases, unknown, orange = [], 0, 0, 0
        values = lambda d: sorted({0, 1, bits(20 / 10 ** d) - 1, bits(20 / 10 ** d), bits(20 / 10 ** d) + 1, bits(0.9609), bits(1.0536),
                                   bits(-0.9609), bits(19999.0), 0x7F7FFFFF, 0x7F800000, 0x7FC00000, 0xFFC00000, 0x80000000})
        for hertz in (0, 1, 49, 50, 400, 999, 1000, 1001, 1696, 9999, 65535):
            for decimals in (0, 1, 2, 3, 4, 5, 0x7F, 0x80, 0xFF):
                for special in (0, 1, 2, 3, 8, 0xFF):
                    for value_bits in values(min(decimals, 4)):
                        at, seen, regs, writes, _ = hz_call(hertz, value_bits, decimals, special)
                        want = expected(hertz, value_bits, decimals, special)
                        cases += 1
                        unknown += want[0] == "? Hz"
                        orange += want[1] == ORANGE
                        ok = (at == usbemu.RET_MAGIC and len(seen) == 1 and seen[0][:4] == HZ_BOX and seen[0][4] == want[0]
                              and seen[0][5:8] == (HZ_FONT, want[1], 1) and seen[0][8] == 0x20036F00 and seen[0][9] == usbemu.RET_MAGIC | 1
                              and regs == tuple(seed[r] for r in callee[:-1]) + (0x20036F00,) and not writes)
                        if not ok:
                            wrong.append((hertz, hex(value_bits), decimals, special, seen))
        check("AC note: over %d states of the hertz, the reading, its decimals and stock's special texts, the text routine is entered once, "
              "as a tail call with stock's box, font and alignment, with \"? Hz\" in %d, orange in %d and stock's own text and white in the "
              "rest; registers kept, no write off the stack" % (cases, unknown, orange),
              not wrong and unknown > 0 and orange > 0 and cases - unknown - orange > 0, str(wrong[:3]))
        check("AC note: the thresholds are 20 counts as floats: 20, 2, 0.2, 0.02 and 0.002",
              [bits(20 / 10 ** d) for d in range(5)] == [0x41A00000, 0x40000000, 0x3E4CCCCD, 0x3CA3D70A, 0x3B03126F])
        measured = [hz_call(0, bits(0.9609), 4)[1][0][4:7], hz_call(400, bits(1.0536), 4)[1][0][4:7], hz_call(1696, bits(1.0340), 4)[1][0][4:7],
                    hz_call(0, bits(0.0003), 4)[1][0][4:7], hz_call(0, bits(0.0), 4, special=2)[1][0][4:7]]
        check("AC note: 0.9609 V with no frequency is \"? Hz\"; 1.0536 V at 400 Hz is stock's; 1696 Hz is orange; 3 counts and the .OL text keep \"0 Hz\"",
              measured == [("? Hz", HZ_FONT, 0xFFFF), ("400 Hz", HZ_FONT, 0xFFFF), ("1696 Hz", HZ_FONT, ORANGE),
                           ("0 Hz", HZ_FONT, 0xFFFF), ("0 Hz", HZ_FONT, 0xFFFF)], str(measured))

        def box_ink(ink):
            return all(HZ_BOX[0] <= x < HZ_BOX[0] + HZ_BOX[2] and HZ_BOX[1] <= y < HZ_BOX[1] + HZ_BOX[3] for x, y in ink)

        def stock_ink(text, colour=0xFFFF):
            def setup(mu):
                mu.mem_map(BAND_PIXELS, BAND_ROOM)
                mu.mem_write(BAND_AT, struct.pack("<HHHHI", 0, 0, 320, 240, BAND_PIXELS))
                mu.mem_write(SCRATCH, text.encode() + b"\0")
                mu.mem_write(mu.reg_read(A.UC_ARM_REG_SP), struct.pack("<4I", SCRATCH, HZ_FONT, colour, 1))
            mu, at, _ = run_code(stock, ram, TEXT, (), (), {"r0": HZ_BOX[0], "r1": HZ_BOX[1], "r2": HZ_BOX[2], "r3": HZ_BOX[3]},
                                 follow=Everything(), setup=setup, limit=3000000)
            raw = mu.mem_read(BAND_PIXELS, 2 * 320 * 240)
            return {(i % 320, i // 320): raw[2 * i] | raw[2 * i + 1] << 8 for i in range(320 * 240) if raw[2 * i] or raw[2 * i + 1]}

        drawn_unknown = hz_call(0, bits(0.9609), 4, follow=Everything(), pixels=True)
        drawn_high = hz_call(1696, bits(1.0340), 4, follow=Everything(), pixels=True)
        drawn_plain = hz_call(400, bits(1.0536), 4, follow=Everything(), pixels=True)
        check("AC note, the text routine really run: \"? Hz\" paints what stock's routine paints for that text, inside the 60 x 16 box, "
              "and it is not what \"0 Hz\" paints",
              drawn_unknown[0] == usbemu.RET_MAGIC and drawn_unknown[4] == stock_ink("? Hz") and box_ink(drawn_unknown[4])
              and drawn_unknown[4] != stock_ink("0 Hz") and len(drawn_unknown[4]) > 20, str(len(drawn_unknown[4])))
        white, high = stock_ink("1696 Hz"), drawn_high[4]
        check("AC note, really run: 1696 Hz paints the pixels stock paints for it, inside the box, in another colour, the full ones in "
              "orange; 400 Hz paints exactly what stock paints",
              set(high) == set(white) and box_ink(high) and high != white and ORANGE in high.values() and 0xFFFF not in high.values()
              and high == stock_ink("1696 Hz", ORANGE) and drawn_plain[4] == stock_ink("400 Hz"),
              "%d %d %s" % (len(high), len(white), sorted({hex(v) for v in high.values()})[:6]))
        check("AC note: the widest text stock can make there, 65535 Hz, and \"? Hz\" fit the 60 px of the box in the 16 px font",
              builder.text_width(stock, 16, "65535 Hz") <= 60 and builder.text_width(stock, 16, "? Hz") <= builder.text_width(stock, 16, "0 Hz"))

        TAIL, TAIL_END = 0x080162A0, 0x0801638E

        def meter_tail(img, hertz, value, decimals, special, shows):
            """The end of stock's routine for the meter's screen, from where it decides to draw the
            frequency to its exit: the texts it draws and its registers there."""
            texts = []

            def text(mu):
                a = struct.unpack("<4I", mu.mem_read(mu.reg_read(A.UC_ARM_REG_SP), 16))
                texts.append(tuple(mu.reg_read(getattr(A, "UC_ARM_REG_R%d" % i)) for i in range(4))
                             + (cstring(mu, a[0]).decode("latin1"),) + a[1:])

            def setup(mu):
                mu.mem_map(BAND_PIXELS, BAND_ROOM)
                mu.mem_write(BAND_AT, struct.pack("<HHHHI", 0, 0, 320, 240, BAND_PIXELS))
                mu.mem_write(SHOWN_VALUE, struct.pack("<f", value))
                mu.mem_write(SHOWN_DECIMALS, bytes([decimals, special]))
                mu.mem_write(SHOWN_HERTZ, struct.pack("<H", hertz))
                # the C library's locale block, which stock's start-up fills after the scatter-load
                # and its "%.4f" reads the decimal point through: the two pointers the unit has there
                mu.mem_write(0x20001264, struct.pack("<I", 0x080BE35D))
                mu.mem_write(0x2000126C, struct.pack("<I", 0x080BE340))
                mu.reg_write(A.UC_ARM_REG_SP, 0x20036E00)

            state = {0xF36: 2 if shows else 1, 0xF2F: 1, 0xF2D: 0, 0xF38: 0xFF}
            mu, at, writes = run_code(img, ram, TAIL, (TAIL_END,), state, dict(seed, r5=STATE_BASE, r8=SCRATCH + 0x100),
                                      follow=Everything(), setup=setup, limit=3000000, skip={TEXT: text})
            return at, texts, regs_of(mu, ("r5", "r8", "r9", "r10", "r11", "sp")), sorted({w[0] for w in writes if not 0x20035000 <= w[0]})

        apart, n_tail = [], 0
        for hertz, value, decimals, special in ((0, 0.9609, 4, 0), (400, 1.0536, 4, 0), (1696, 1.0340, 4, 0), (0, 0.0003, 4, 0), (0, 0.0, 4, 2),
                                                (50, 230.1, 1, 0), (0, 12.34, 2, 0), (1000, 1.0, 3, 0), (999, 1.0, 3, 0), (0, 0.0, 2, 0)):
            for shows in (True, False):
                ref, got = meter_tail(stock, hertz, value, decimals, special, shows), meter_tail(image, hertz, value, decimals, special, shows)
                want_text, want_colour = expected(hertz, bits(value), decimals, special)
                swapped = [t[:4] + (want_text, t[5], want_colour, t[7]) if t[:4] == HZ_BOX else t for t in ref[1]]
                n_tail += 1
                if not (ref[0] == got[0] == TAIL_END and got[1] == swapped and len([t for t in ref[1] if t[:4] == HZ_BOX]) == (1 if shows else 0)
                        and ref[2] == got[2] and ref[3] == got[3] and len(ref[1]) >= 1):
                    apart.append((hertz, value, decimals, special, shows, got[1], ref[1]))
        check("AC note: the end of stock's routine for the meter's screen, run in %d states with and without the frequency shown, draws "
              "what stock's image draws (the reading included), with the same registers and writes, but for that one text or colour" % n_tail,
              not apart, str(apart[:1]))

    # ---- key orders (--key-orders) -----------------------------------------------------------
    has_keys = manifest.get("key_orders", False)
    SCAN, KEY_SEND, KEY_TABLE = 0x080400B8, 0x08041CF0, 0x08046548
    KEY_QUEUE_AT, KEY_BITMAP_AT = 0x20002D70, 0x20002D56
    FAKE_QUEUE = 0x20034000                      # a queue's fields for the hook to read
    KEY_CODE, KEY_CHECK, KEY_RESULT, KEY_SEQ, KEY_LAST, KEY_QUIET, KEY_TICK, N_KEYS = (
        LINK_RAM + o for o in (0xA52, 0xA53, 0xA54, 0xA55, 0xA56, 0xA57, 0xA5C, 0xA60))
    VOLTS_DC, VOLTS_AC, VOLTS_FN, VOLTS_RUN, VOLTS_FRAMES, VOLTS_SEEN, VOLTS_GOT, VOLTS_IDLE, VOLTS_TICK = (
        LINK_RAM + o for o in (0xA64, 0xA66, 0xA68, 0xA69, 0xA6A, 0xA6B, 0xA6C, 0xA6D, 0xA70))
    METER_SEQUENCE = 0x20001055                  # ms[0xF5D]: what stock's handlers of up and down look at in the multimeter
    METER_POSITION, METER_MEASURED, METER_VALUE, METER_SHOWN, METER_UNIT, METER_HOLD, METER_RELATIVE = (
        0x20001025, 0x20001026, 0x20001028, 0x2000102D, 0x20001030, 0x20001034, 0x20001035)
    K_NONE, K_WAITING, K_SENT, K_NOT_LISTED, K_BUSY, K_VOLTAGE, K_EXPIRED, K_PENDING, K_LOOK = range(9)
    LOOK_SCANS, LOOK_FRAMES, NOW_SCANS, IDLE_SCANS, VALID_SCANS, GAP_TICKS = 150, 6, 20, 50, 400, 100
    KEY_WORD = 0x3159454B
    KEY_LIST = {int(mode): tuple(codes) for mode, codes in manifest.get("key_list", {}).items()}
    # The keys as this emulator's pins have them: the input registers of ports A, B, C and E do not
    # follow the lines the scan drives, so a key of the matrix is the two lines that make the scan see
    # it. (register, bit) pairs; B7 reads high when its key is down, the rest low.
    IDR = {"A": 0x40010808, "B": 0x40010C08, "C": 0x40011008, "E": 0x40011808}
    PINS = [(("C", 8),), (("C", 10), ("E", 2)), (("C", 5), ("C", 10)), (("A", 8), ("B", 0)), (("A", 8), ("C", 5)), (("A", 7), ("A", 8)),
            (("B", 7),), (("A", 7), ("E", 3)), (("B", 0), ("E", 3)), (("E", 2), ("E", 3)), (("C", 13),), (("C", 5), ("E", 3)),
            (("A", 7), ("C", 10)), (("A", 8), ("E", 2)), (("B", 0), ("C", 10))]
    SHORT = list(range(1, 16))
    LONG = [0, 16, 0, 17, 18, 19, 20, 0, 21, 22, 0, 0, 0, 0, 23]
    check("keys: stock's table of codes is the one these tests go by",
          stock[0x08046528 - 0x08007000:0x08046528 - 0x08007000 + 30] == bytes(SHORT + LONG))

    class Keyboard:
        """An image with stock's key scan run for real, once for every 10 ticks, on pins that can be
        pressed. What the scan sends is recorded in place of stock's send, with the scan's number."""

        def __init__(self, img, mode=None):
            self.e = k = make(img, ram)
            self.sent, self.scans, self.down = [], 0, set()
            k.stub(KEY_SEND, self._send)
            k.w32(X_TICK_COUNT, 10000)
            k.mu.mem_write(FAKE_QUEUE, bytes(0x50))
            k.w32(FAKE_QUEUE + 0x24, 1)          # the key task waiting on it
            k.w32(FAKE_QUEUE + 0x3C, 15)
            k.w32(FAKE_QUEUE + 0x40, 1)
            k.w32(KEY_QUEUE_AT, FAKE_QUEUE)
            if mode is not None:                 # with the link up, as a host would have it
                k.w8(SYSTEM_MODE, mode)
                stock_disconnect(k)
                k.tick(SETTLE + 5)
                k.enumerate()
            self._pins()

        def _send(self, emu):
            self.sent.append((self.scans, self.e.mu.mem_read(self.e.mu.reg_read(A.UC_ARM_REG_R1), 1)[0],
                              self.e.mu.reg_read(A.UC_ARM_REG_R0), self.e.mu.reg_read(A.UC_ARM_REG_R2)))

        def _pins(self):
            levels = {"A": 0xFFFF, "B": 0xFF7F, "C": 0xFFFF, "E": 0xFFFF}
            for index in self.down:
                for port, bit in PINS[index]:
                    levels[port] ^= 1 << bit
            for port, value in levels.items():
                self.e.regs[IDR[port]] = value

        def press(self, *indexes):
            self.down |= set(indexes)
            self._pins()

        def release(self, *indexes):
            self.down -= set(indexes) if indexes else self.down
            self._pins()

        def scan(self, n=1):
            for _ in range(n):
                self.scans += 1
                self.e.w32(X_TICK_COUNT, self.e.r32(X_TICK_COUNT) + 10)
                self.e.call(SCAN)
            return self

        def codes(self):
            return [c for _, c, _, _ in self.sent]

        def order(self, code, seq=0x21, word=KEY_WORD):
            return request(self.e, 0x06, seq, code, word)

    def typed(img, script):
        """The scans' sends for a script of (index pressed or None to release all, scans)."""
        kb = Keyboard(img)
        for what, scans in script:
            if what is None:
                kb.release()
            else:
                kb.press(*what)
            kb.scan(scans)
        return kb.sent

    scripts = {}
    for index in range(15):
        scripts["key %d pressed for 5 scans" % index] = [((index,), 5), (None, 5)]
        scripts["key %d held for 80 scans" % index] = [((index,), 80), (None, 5)]
    scripts["two keys of one row"] = [((3, 4), 6), (None, 5)]
    scripts["two keys, one after the other"] = [((1,), 4), ((1, 12), 4), (None, 6)]
    scripts["a bounce of one scan"] = [((13,), 1), (None, 3), ((13,), 3), (None, 3)]
    scripts["nothing for 60 scans"] = [(None, 60)]
    by_stock = {name: typed(stock, script) for name, script in scripts.items()}
    singles = [by_stock["key %d pressed for 5 scans" % i] for i in range(15)]
    holds = [by_stock["key %d held for 80 scans" % i] for i in range(15)]
    check("keys, stock's scan in this emulator: each of the fifteen keys, pressed for 5 scans, sends its code once, to the queue's "
          "handle with no wait; held, the eight that have one send their second code at the 70th scan; nothing with no key",
          all(len(s) == 1 and s[0][1] == SHORT[i] and s[0][2] == FAKE_QUEUE and s[0][3] == 0 for i, s in enumerate(singles))
          and all((LONG[i] in [c for _, c, _, _ in h]) == (LONG[i] != 0) for i, h in enumerate(holds))
          and all(next(n for n, c, _, _ in h if c == LONG[i]) == 70 for i, h in enumerate(holds) if LONG[i])
          and by_stock["nothing for 60 scans"] == [], str([s[:2] for s in singles[:3]]))
    by_image = {name: typed(image, script) for name, script in scripts.items()}
    cal_twice, boxes_reset = bool(manifest.get("calibration_twice")), bool(manifest.get("boxes_reset"))
    expected = dict(by_stock)
    if cal_twice:                               # the one thing such an image keeps back: AUTO held, the first time
        expected["key 1 held for 80 scans"] = [x for x in by_stock["key 1 held for 80 scans"] if x[1] != 16]
    check("keys: over %d scripts of the keyboard (every key pressed and held, two at once, a bounce, none) the image's scan sends "
          "what stock's sends, at the same scans%s" % (len(scripts), "; but AUTO held, which it keeps back" if cal_twice else ""),
          by_image == expected and (not cal_twice or by_stock["key 1 held for 80 scans"] != expected["key 1 held for 80 scans"]),
          str([n for n in scripts if by_image[n] != expected[n]][:4]))
    # ---- the two things an image with the key orders may have at the keyboard (--calibration-twice, --boxes-reset)
    # Ahead of the orders' own checks: test_key_mutants.py runs this file up to its first failure.
    if has_keys:
        CAL_TICK, CAL_MODE, N_CAL_KEPT, N_CAL_LET, N_BOXES = (LINK_RAM + o for o in (0xA74, 0xA78, 0xA79, 0xA7A, 0xA7B))
        BOXES_AT, EMPTY, KEY_BOXES = 0x20001040, 0x7FC00000, 0x42
        AUTO_KEY, MOVE_KEY, SAVE_KEY, MENU_KEY = 1, 3, 8, 9      # the keyboard's keys, numbered from 0: code - 1

        def hold(kb, index, scans=80, rest=5):
            """The codes the scan sends for a key held down for `scans` and let go."""
            before = len(kb.sent)
            kb.press(index)
            kb.scan(scans)
            kb.release()
            kb.scan(rest)
            return [c for _, c, _, _ in kb.sent[before:]]

        def key_request(e, code, flag=0, word=KEY_WORD, seq=0x35):
            e.host_out(1, bytes([0x06, seq, code, flag]) + struct.pack("<I", word) + bytes(56))
            for _ in range(100):
                try:
                    rs = e.host_in(1)
                except Nak:
                    e.sof()
                    continue
                if rs[0] not in EVENTS:
                    return rs
            raise RuntimeError("no response")

        def boxes(kb, values=None):
            if values is not None:
                kb.e.mu.mem_write(BOXES_AT, struct.pack("<3f", *values))
            return struct.unpack("<3I", kb.e.mu.mem_read(BOXES_AT, 12))

        FULL = struct.unpack("<3I", struct.pack("<3f", 1.5, 2.5, 3.5))
        by_stock_auto = hold(Keyboard(stock), AUTO_KEY)
        info = request(Keyboard(image, 2).e, 1, 0x61)
        key_panels = bool(manifest.get("key_panels"))
        key_menu = bool(manifest.get("key_menu"))
        key_watch = bool(manifest.get("key_watch"))
        gated = cal_twice or boxes_reset or bool(manifest.get("meter_trend"))   # the three that stand in the gate: its fields
        KEY_LEN = 46 if key_watch else 20 if gated else 16
        WATCH_AT = LINK_RAM + (0xA7C if gated else 0xA74)                    # the fields of --key-watch, after the gate's
        LISTS = (4 if key_panels else 0) | (8 if key_menu else 0)            # INFO's bits for the second list and the third
        WINDOW = 1000 * manifest.get("calibration_window_s", 3)
        check("gate: INFO's byte 47 says which of the two the image was built with, the second list of keys, the third and a window "
              "that is not 3 s, and the KEY answer is %d bytes" % KEY_LEN,
              info[47] == (1 if cal_twice else 0) | (2 if boxes_reset else 0) | LISTS
              | ((WINDOW // 1000) << 4 if WINDOW != 3000 else 0)
              and key_request(Keyboard(image, 2).e, 0)[3] == KEY_LEN, "%#x" % info[47])

        # ---- --reset-twice: in Settings, the blue key on Factory Reset's first option asked for twice
        reset_twice = bool(manifest.get("reset_twice"))
        OK_KEY, UP_KEY, DOWN_KEY, RESET_WAITS, SAVER = 14, 10, 11, 0x80, 0x080293BC
        LEVEL, WHICH, OPTION = STATE_BASE + 0xF69, STATE_BASE + 0xF6A, STATE_BASE + 0xF6B

        def settings(e, level=1, which=6, option=0, mode=4):
            for at, v in ((SYSTEM_MODE, mode), (LEVEL, level), (WHICH, which), (OPTION, option)):
                e.w8(at, v)

        def tap(kb, index, scans=5, rest=5):
            """The codes the scan sends for a key pressed for `scans` and let go."""
            before = len(kb.sent)
            kb.press(index)
            kb.scan(scans)
            kb.release()
            kb.scan(rest)
            return [c for _, c, _, _ in kb.sent[before:]]

        def handlers():
            """A second emulator for stock's own key handlers, and the arguments its settings saver was
            reached with: the saver switches the instrument off and does not return, so the run stops there."""
            h = make(image, ram)
            for routine in (KEY_SEND, 0x080423A8, 0x080421D8, 0x08041C38, 0x0804178C, 0x08041610):
                h.stub(routine, lambda emu: 1)
            h.mu.mem_write(0xE000ED88, struct.pack("<I", 0xF << 20))
            saved = []
            h.mu.hook_add(usbemu.UC_HOOK_CODE, lambda mu, addr, size, _: (saved.append(mu.reg_read(A.UC_ARM_REG_R0)), mu.emu_stop()),
                          begin=SAVER, end=SAVER)
            return h, saved

        def handled(h, saved, code):
            """Stock's handler of a key; True if it got to the settings saver."""
            n = len(saved)
            try:
                h.call(struct.unpack_from("<I", stock, KEY_TABLE - 0x08007000 + 4 * (code - 1))[0] & ~1, limit=3000000)
            except RuntimeError:
                if len(saved) == n:
                    raise
            return len(saved) > n

        def stock_ok(level, which, option):
            h, saved = handlers()
            settings(h, level, which, option)
            got = handled(h, saved, 15)
            return got, saved, (h.r8(SYSTEM_MODE), h.r8(LEVEL), h.r8(WHICH), h.r8(OPTION))

        opened, on_first, on_second = stock_ok(0, 6, 0), stock_ok(1, 6, 0), stock_ok(1, 6, 1)
        check("reset, stock's own handler of the blue key in Settings (emulated): on Factory Reset in the list it opens the two "
              "options with the cursor on the second; on the second it goes back to the list; on the first it calls the "
              "settings saver with 0, the one place that does",
              opened == (False, [], (4, 1, 6, 1)) and on_second == (False, [], (4, 0, 6, 1))
              and on_first[:2] == (True, [0]), "%s %s %s" % (opened, on_first, on_second))
        elsewhere = {(level, which, option): stock_ok(level, which, option)[0]
                     for level in (0, 1) for which in range(7) for option in range(4)}
        check("reset, stock's handler: of the 56 places of the settings' cursor (two levels, seven settings, four options) the "
              "saver is reached from that one alone; and with the setting's high four bits set, from that one still",
              [k for k, v in elsewhere.items() if v] == [(1, 6, 0)] and stock_ok(1, 0x16, 0)[0] and not stock_ok(1, 0x16, 1)[0],
              str([k for k, v in elsewhere.items() if v]))
        h, saved = handlers()
        settings(h, 1, 6, 1)
        walk = []
        for code in (11, 11, 12, 12, 11):
            handled(h, saved, code)
            walk.append(h.r8(OPTION))
        check("reset, stock's handlers of up and down among Factory Reset's options: up to the first and no further, down to "
              "the second and no further", walk == [0, 0, 1, 1, 0] and saved == [], str(walk))

        if not reset_twice:
            kb = Keyboard(image, 2)
            settings(kb.e)
            check("reset: an image without --reset-twice sends the blue key on Factory Reset's first option the first time, "
                  "as stock does", tap(kb, OK_KEY) == [15] and tap(Keyboard(stock), OK_KEY) == [15])
        else:
            kb = Keyboard(image, 2)
            settings(kb.e)
            first = tap(kb, OK_KEY)
            waiting = (kb.e.r8(CAL_MODE), kb.e.r8(N_CAL_KEPT), kb.e.r8(N_CAL_LET), bytes(key_request(kb.e, 0)[24:27]))
            second = tap(kb, OK_KEY)
            after = (kb.e.r8(CAL_MODE), kb.e.r8(N_CAL_KEPT), kb.e.r8(N_CAL_LET), bytes(key_request(kb.e, 0)[24:27]))
            third, fourth = tap(kb, OK_KEY), tap(kb, OK_KEY)
            check("reset: the blue key on Factory Reset's first option sends nothing the first time and its code the second; "
                  "the third starts over; the KEY answer has 0x80 while one waits, and the two counts",
                  first == [] and waiting == (RESET_WAITS, 1, 0, bytes([RESET_WAITS, 1, 0])) and second == [15]
                  and after == (0, 1, 1, bytes([0, 1, 1])) and third == [] and fourth == [15]
                  and (kb.e.r8(N_CAL_KEPT), kb.e.r8(N_CAL_LET)) == (2, 2), "%s %s %s %s %s %s" % (first, waiting, second, after, third, fourth))

            def reset_second_at(ticks_after):
                """A second press whose code comes `ticks_after` the first one's."""
                kb = Keyboard(image, 2)
                settings(kb.e)
                tap(kb, OK_KEY)
                t1 = kb.e.r32(CAL_TICK)
                before = len(kb.sent)
                kb.press(OK_KEY)
                kb.scan(4)
                kb.release()
                while len(kb.sent) == before and kb.e.r32(CAL_TICK) == t1 and kb.scans < 200:
                    kb.e.w32(X_TICK_COUNT, t1 + ticks_after - 10)     # the scan adds its 10
                    kb.scan(1)
                return [c for _, c, _, _ in kb.sent[before:]], kb.e.r32(CAL_TICK) - t1

            edge = {x: reset_second_at(x) for x in (800, WINDOW - 10, WINDOW, WINDOW + 10, 60000)}
            check("reset: the second counts up to %d ticks after the first, and at %d it is a first again" % (WINDOW, WINDOW + 10),
                  [edge[x][0] for x in (800, WINDOW - 10, WINDOW)] == [[15]] * 3
                  and [edge[x] for x in (WINDOW + 10, 60000)] == [([], WINDOW + 10), ([], 60000)], str(edge))

            between = {}
            for name, index, code in (("up", UP_KEY, 11), ("down", DOWN_KEY, 12), ("MENU", 9, 10), ("MOVE", 3, 4)):
                kb = Keyboard(image, 2)
                settings(kb.e)
                between[name] = (tap(kb, OK_KEY), tap(kb, index), kb.e.r8(CAL_MODE), tap(kb, OK_KEY), kb.e.r8(CAL_MODE), code)
            check("reset: any other key of the keyboard after the first press goes as it is and the confirmation starts over: "
                  "the blue key after it is a first again",
                  all(v[:5] == ([], [v[5]], 0, [], RESET_WAITS) for v in between.values()), str(between))

            passes = {}
            for name, state in (("the list", (0, 6, 0)), ("the second option", (1, 6, 1)), ("a third", (1, 6, 2))) + tuple(
                    ("setting %d" % w, (1, w, 0)) for w in range(6)) + (("the oscilloscope's persistence panel", (1, 6, 0, 9)),
                                                                       ("the generator", (1, 6, 0, 3)), ("the multimeter", (1, 6, 0, 1)),
                                                                       ("the oscilloscope", (1, 6, 0, 2)), ("the screen of the modes", (1, 6, 0, 0))):
                kb = Keyboard(image, 2)
                settings(kb.e, *state)
                passes[name] = (tap(kb, OK_KEY), kb.e.r8(N_CAL_KEPT))
            kb = Keyboard(image, 2)
            settings(kb.e, 1, 0x16, 0)
            high = (tap(kb, OK_KEY), kb.e.r8(CAL_MODE))
            check("reset: the blue key goes at once everywhere else: in Settings on the list, on Factory Reset's other option "
                  "and on the first option of the other six settings, and with the same three bytes in the other modes; with "
                  "the setting's high four bits set it is kept back, as stock's handler would reset",
                  all(v == ([15], 0) for v in passes.values()) and high == ([], RESET_WAITS), "%s %s" % (passes, high))

            busy = {}
            for name, at, value in (("a key in the queue", FAKE_QUEUE + 0x38, 1), ("the key task not waiting", FAKE_QUEUE + 0x24, 0)):
                kb = Keyboard(image, 2)
                settings(kb.e, 1, 6, 1)                 # the cursor on the second option, as far as the bytes say
                kb.e.w32(at, value)
                held = tap(kb, OK_KEY)
                kb.e.w32(FAKE_QUEUE + 0x38, 0)
                kb.e.w32(FAKE_QUEUE + 0x24, 1)
                busy[name] = (held, kb.e.r8(CAL_MODE), tap(kb, OK_KEY))
                kb = Keyboard(image, 2)
                settings(kb.e, 1, 6, 1, 2)              # not in Settings: the queue is not looked at
                kb.e.w32(at, value)
                busy[name] += (tap(kb, OK_KEY),)
            check("reset: with a key still in stock's queue, or its key task not waiting, where the cursor will be is not "
                  "known, and the blue key in Settings is kept back as a first; out of Settings it goes",
                  all(v == ([], RESET_WAITS, [15], [15]) for v in busy.values()), str(busy))

            kb = Keyboard(image, 2)
            settings(kb.e)
            mixed = [hold(kb, AUTO_KEY), kb.e.r8(CAL_MODE), tap(kb, OK_KEY), kb.e.r8(CAL_MODE), hold(kb, AUTO_KEY), kb.e.r8(CAL_MODE),
                     tap(kb, OK_KEY), tap(kb, OK_KEY), hold(kb, AUTO_KEY), hold(kb, AUTO_KEY)]
            check("reset and AUTO held, one gate: neither is the other's second. AUTO held in Settings waits as mode 4, the blue "
                  "key after it is a first, AUTO held after that a first again; and each still goes at its own second",
                  mixed == [[], 4, [], RESET_WAITS, [], 4, [], [15], [], [16]], str(mixed))

            kb = Keyboard(image)                        # no tick has run: the link's state is not set up
            settings(kb.e)
            kb.e.mu.mem_write(LINK_RAM, bytes(0x1000))
            none = (tap(kb, OK_KEY), tap(kb, OK_KEY), tap(kb, OK_KEY))
            check("reset: with nowhere to remember the first, none goes", none == ([], [], []), str(none))

            def reset_restarted(ticks):
                """A first press; a restart that keeps the state, the tick count at 0 and `ticks` of the new boot
                run; then one press alone, 800 ticks after the tick of the one before."""
                kb = Keyboard(image, 2)
                settings(kb.e)
                kb.e.w32(X_TICK_COUNT, 5000)
                tap(kb, OK_KEY)
                t1 = kb.e.r32(CAL_TICK)
                kb.e.w32(X_TICK_COUNT, 0)
                kb.e.tick(ticks)
                settings(kb.e)
                kb.e.w32(X_TICK_COUNT, t1 + 800 - 100)
                return tap(kb, OK_KEY), kb.e.r8(CAL_MODE)

            check("reset: a first press is not remembered across a restart: with the state kept and the ticks of the new boot "
                  "run, one press at the same time after power-on is a first",
                  reset_restarted(1) == ([], RESET_WAITS) and reset_restarted(40) == ([], RESET_WAITS), str(reset_restarted(1)))

            # the keys of a person, with stock's own handlers run for what the scan sends
            def person(script):
                kb = Keyboard(image, 2)
                h, saved = handlers()
                settings(h, 0, 6, 0)
                trace = []
                for index in script:
                    kb.e.mu.mem_write(STATE_BASE, bytes(h.mu.mem_read(STATE_BASE, 0x1000)))
                    if index is None:
                        kb.e.w32(X_TICK_COUNT, kb.e.r32(X_TICK_COUNT) + WINDOW + 500)
                        trace.append("wait")
                        continue
                    for code in tap(kb, index):
                        if handled(h, saved, code):
                            trace.append("reset")
                    trace.append((h.r8(LEVEL), h.r8(OPTION)))
                return trace, saved

            plain = person((OK_KEY, UP_KEY, OK_KEY, OK_KEY))
            check("reset, a person's keys with stock's handlers behind the image's scan: from the list, the blue key opens the "
                  "options on the second, up goes to the first, the blue key there does nothing, and again resets (stock's handler "
                  "has put the level at 2 by then)",
                  plain == ([(1, 1), (1, 0), (1, 0), "reset", (2, 0)], [0]), str(plain))
            once = person((OK_KEY, UP_KEY, OK_KEY, DOWN_KEY, OK_KEY, OK_KEY, UP_KEY, OK_KEY))
            late = person((OK_KEY, UP_KEY, OK_KEY, None, OK_KEY, None, OK_KEY))
            check("reset: one press on the first option never resets: not after going down and back to the list and in again, "
                  "and not when the presses are further apart than the window",
                  once == ([(1, 1), (1, 0), (1, 0), (1, 1), (0, 1), (1, 1), (1, 0), (1, 0)], [])
                  and late == ([(1, 1), (1, 0), (1, 0), "wait", (1, 0), "wait", (1, 0)], []), "%s %s" % (once, late))

        # ---- --meter-trend: the multimeter's last readings as a graph where its three boxes are
        import math
        from fractions import Fraction
        meter_trend = bool(manifest.get("meter_trend"))
        TREND_AT = LINK_RAM + 0xA7C + (0x20 if key_watch else 0)
        T_ON, T_SPEED, T_KIND, T_N, T_PAINTS, T_DUE, T_READINGS, T_SAMPLES = (TREND_AT + 2, TREND_AT + 3, TREND_AT + 4, TREND_AT + 8,
                                                                              TREND_AT + 10, TREND_AT + 12, TREND_AT + 16, 112)
        T_PERIODS = (536, 2679, 8036)                # ticks between two readings: 112 of them are 1, 5 and 15 minutes
        FRAME_BUFFER, BAND_AT, BOXES, BOXES_CALL, AFTER_BOXES = 0x60000000, 0x20008350, 0x0801CAB0, 0x08010F0A, 0x08010F0E
        SPRINTF, TEXT, PICTURE = 0x080073B4, 0x0800F154, 0x08039F6C
        LINE, FRAME = 0x055F, 0x6BB0
        check("trend, stock: the display task's one call of the routine of the three boxes is at 0x08010F0A, and the image %s"
              % ("has its own there" if meter_trend else "leaves it"),
              stock[BOXES_CALL - 0x08007000:BOXES_CALL - 0x08007000 + 4] == bytes.fromhex("0bf0d1fd")
              and (image[BOXES_CALL - 0x08007000:BOXES_CALL - 0x08007000 + 4] != bytes.fromhex("0bf0d1fd")) == meter_trend
              and stock.count(bytes.fromhex("2de9f04f85b0"), BOXES - 0x08007000, BOXES - 0x08007000 + 6) == 1)

        class MeterScreen:
            """What the display task does at the boxes' place, on an image: the call at 0x08010F0A run for real,
            into a band given in a buffer with marked memory on both sides. Stock's pictures are not here, and
            neither is its sprintf, which this RAM has no C library set up for: both are stubbed, the same for
            every image. Calls of stock's routine of the boxes and of its text routine are recorded."""

            def __init__(self, img, band=(0, 0, 320, 240)):
                self.h = h = make(img, ram)
                h.mu.mem_write(0xE000ED88, struct.pack("<I", 0xF << 20))
                h.mu.mem_map(FRAME_BUFFER, 0x60000)
                self.band, self.at = band, FRAME_BUFFER + 0x10000
                self.boxes, self.texts = [], []
                h.stub(PICTURE, lambda emu: 0)
                h.stub(SPRINTF, self._sprintf)
                h.mu.hook_add(usbemu.UC_HOOK_CODE, lambda mu, addr, size, _: self.boxes.append(1), begin=BOXES, end=BOXES)
                h.mu.hook_add(usbemu.UC_HOOK_CODE, self._text, begin=TEXT, end=TEXT)
                h.mu.hook_add(usbemu.UC_HOOK_CODE, lambda mu, addr, size, _: mu.reg_write(A.UC_ARM_REG_PC, usbemu.RET_MAGIC | 1),
                              begin=AFTER_BOXES, end=AFTER_BOXES)
                h.tick(3)                                    # the link's state set up
                h.w8(STATE_BASE + 0xF60, 2)                  # English
                self.now = 500000                            # the tick count, which the paints here move on
                self.reading(1.0, 3)
                if img is image and meter_trend:             # ... and the graph's fields, by a first paint, forgotten
                    self.paint()
                    h.mu.mem_write(T_KIND, bytes(12))

            def _sprintf(self, emu):
                emu.mu.mem_write(emu.mu.reg_read(A.UC_ARM_REG_R0), b"1.234V\0")
                return 6

            def _text(self, mu, addr, size, _):
                sp = mu.reg_read(A.UC_ARM_REG_SP)
                text, font, colour, align = struct.unpack("<4I", mu.mem_read(sp, 16))
                self.texts.append((bytes(mu.mem_read(text, 16)).split(b"\0")[0].decode("latin1"),
                                   tuple(mu.reg_read(getattr(A, "UC_ARM_REG_R%d" % i)) for i in range(4)), font, colour, align))

            def reading(self, value, decimals, measuring=1, unit=1, special=0, hold=0, reference=0, bits=None):
                self.h.mu.mem_write(0x20001028, struct.pack("<I", bits) if bits is not None else struct.pack("<f", value))
                for at, v in ((0x2000102C, decimals), (0x2000102D, special), (0x20001026, measuring), (0x20001030, unit),
                              (0x20001034, hold), (0x20001035, reference)):
                    self.h.w8(at, v)

            def paint(self, value=None, decimals=3, dirty=False, direct=False, after=10000, **more):
                """One paint of the place, `after` ticks after the one before (more than any pace's period unless
                said), through the display task's call; or, with `direct`, stock's routine of the boxes itself."""
                self.now = (self.now + after) & 0xFFFFFFFF
                self.h.w32(X_TICK_COUNT, self.now)
                if value is not None or more:
                    self.reading(value if value is not None else 1.0, decimals, **more)
                x, y, w, h = self.band
                self.h.mu.mem_write(FRAME_BUFFER, b"\xA5" * 0x60000)
                # the band cleared, as the task has it; or not, to see what the image clears itself
                self.h.mu.mem_write(self.at, (b"\x34\x12" if dirty else b"\0\0") * (w * h))
                self.h.mu.mem_write(BAND_AT, struct.pack("<HHHHI", x, y, w, h, self.at))
                self.boxes, self.texts = [], []
                self.h.call(BOXES if direct else BOXES_CALL, limit=30_000_000)
                return self

            def pixels(self):
                x, y, w, h = self.band
                return struct.unpack("<%dH" % (w * h), self.h.mu.mem_read(self.at, 2 * w * h))

            def outside(self):
                """True if the memory around the band's buffer is as it was marked."""
                x, y, w, h = self.band
                return (bytes(self.h.mu.mem_read(FRAME_BUFFER, 0x10000)) == b"\xA5" * 0x10000
                        and bytes(self.h.mu.mem_read(self.at + 2 * w * h, 0x50000 - 2 * w * h)) == b"\xA5" * (0x50000 - 2 * w * h))

            def kept(self):
                n = self.h.r8(T_N)
                return list(struct.unpack("<%dh" % n, self.h.mu.mem_read(T_READINGS, 2 * n)))

        if not meter_trend:
            ms = MeterScreen(image).paint(2.238)
            check("trend: an image without --meter-trend calls stock's routine of the boxes there, once a paint",
                  len(ms.boxes) == 1 and ms.outside())
        else:
            def counts_of(value, decimals):
                """The reading's counts as the screen has them: the float times ten to the decimals, halves up."""
                exact = Fraction(struct.unpack("<f", struct.pack("<f", value))[0]) * 10 ** decimals
                return (-1 if exact < 0 else 1) * int(abs(exact) + Fraction(1, 2))

            by_stock, by_image = MeterScreen(stock).paint(2.238), MeterScreen(image).paint(2.238)
            itself = MeterScreen(image).paint(2.238, direct=True)
            check("trend, off: the image paints the boxes' place with one call of stock's routine, pixel for pixel what that "
                  "routine paints called by itself%s, and keeps the reading"
                  % ("" if manifest.get("texts") else ", which is what stock's image paints"),
                  by_image.pixels() == itself.pixels() and (bool(manifest.get("texts")) or by_image.pixels() == by_stock.pixels())
                  and len(by_image.boxes) == 1 and len(by_stock.boxes) == 1 and len(itself.boxes) == 1
                  and any(by_stock.pixels()) and by_image.kept() == [2238] and itself.kept() == [] and by_image.outside()
                  and by_image.h.r8(T_ON) == 0, str(by_image.kept()))

            rng = random.Random(53)
            cases = [(0.0, 3), (-0.0, 3), (1e-30, 4), (2.238, 3), (-2.238, 3), (19.999, 3), (-19.999, 3), (3.2767, 4), (-3.2767, 4),
                     (32767.0, 0), (0.00005, 4), (0.00004999, 4), (1.2345, 0), (0.5, 0), (1.5, 0), (2.5, 0), (-0.5, 0),
                     (32768.0, 0), (-32768.0, 0), (3.2768, 4), (32.7675, 3), (32767.4, 0), (32767.5, 0),   # the last count kept, and the first not
                     (8388607.0, 0), (8388608.0, 0), (1e7, 0), (16777215.0, 0), (16777216.0, 0), (-8388608.0, 1), (4e9, 2), (1e30, 4)]
            cases += [(rng.choice((-1, 1)) * rng.uniform(0, 3.3) * 10 ** rng.randint(-4, 4), d) for d in range(5) for _ in range(60)]
            ms, wrong = MeterScreen(image), []
            for value, decimals in cases:
                ms.h.w8(T_N, 0)
                ms.paint(value, decimals)
                want = counts_of(value, decimals)
                got = ms.kept()
                if got != ([want] if abs(want) <= 32767 else []):
                    wrong.append((value, decimals, want, got))
            check("trend: the reading is kept as the counts on the screen, the float times ten to the decimals rounded, in "
                  "integers: %d readings of 0 to 4 decimals, both signs, halves, zero; one of over 32767 counts is not kept"
                  % len(cases), not wrong and sum(1 for v, d in cases if abs(counts_of(v, d)) > 32767) > 20
                  and {counts_of(32767.4, 0), counts_of(32767.5, 0), counts_of(3.2768, 4)} == {32767, 32768}, str(wrong[:4]))

            ms = MeterScreen(image)
            ms.h.w8(T_N, 0)
            skipped = []
            for name, more in (("a NaN", dict(bits=0x7FC00000)), ("an infinity", dict(bits=0x7F800000)), ("minus infinity", dict(bits=0xFF800000)),
                               ("2^11 and over", dict(bits=0x45000000)), ("a text on the screen", dict(special=1)),
                               ("an overload", dict(special=2)), ("HOLD", dict(hold=1)), ("five decimals", dict(decimals=5)),
                               ("five decimals of zero", dict(decimals=5, bits=0)), ("six", dict(decimals=6, bits=0)),
                               ("255", dict(decimals=255, bits=0))):
                ms.h.w8(T_N, 0)
                ms.paint(1.5, **dict(dict(decimals=3), **more))
                skipped.append((name, ms.kept()))
            paints0 = struct.unpack("<H", ms.h.mu.mem_read(T_PAINTS, 2))[0]
            ms.paint(1.5)
            check("trend: nothing is kept of what is no number on the screen, of a reading under HOLD, or of one with decimals "
                  "the screen does not have; every paint is counted",
                  all(got == [] for _, got in skipped) and ms.kept() == [1500]
                  and struct.unpack("<H", ms.h.mu.mem_read(T_PAINTS, 2))[0] == paints0 + 1, str(skipped))

            ms, restarts = MeterScreen(image), {}
            for name, more in (("the function", dict(measuring=2)), ("the unit", dict(unit=0)), ("the decimals", dict(decimals=2)),
                               ("PRM's reference", dict(reference=1))):
                for value in (1.0, 1.1, 1.2):
                    ms.paint(value, 3)
                before = ms.kept()
                ms.paint(1.3, **dict(dict(decimals=3), **more))
                restarts[name] = (before[-3:], ms.kept())
            check("trend: the readings start over when the function, the unit, the decimals or PRM's reference change",
                  all(before == [1000, 1100, 1200] and len(after) == 1 for before, after in restarts.values()), str(restarts))

            # PRM's reference on: stock's number is the difference, in mV with 4 decimals under 10 mV and 3 from there
            def kind_decimals(ms):
                return ms.h.mu.mem_read(T_KIND + 2, 1)[0]

            prm = dict(unit=0, reference=1)
            ms, got = MeterScreen(image), {}
            ms.paint(-1.5, 4, **prm), ms.paint(2.9, 4, **prm), ms.paint(1.2345, 4, **prm), ms.paint(-1.2345, 4, **prm)
            got["four decimals"] = (ms.kept(), kind_decimals(ms))
            ms.paint(-12.5, 3, **prm)
            got["then three"] = (ms.kept(), kind_decimals(ms))
            ms.paint(2.9, 4, **prm)
            got["then four again"] = (ms.kept(), kind_decimals(ms))
            ms.paint(123.45, 2, **prm)
            got["then two"] = (ms.kept(), kind_decimals(ms))
            check("trend, PRM on: readings of other decimals in the same function and unit are kept with the ones before, all at "
                  "the fewer decimals, each count a tenth of what it was, to the nearest; a later one with more decimals is "
                  "kept at those fewer",
                  got == {"four decimals": ([-15000, 29000, 12345, -12345], 4),
                          "then three": ([-1500, 2900, 1235, -1235, -12500], 3),
                          "then four again": ([-1500, 2900, 1235, -1235, -12500, 2900], 3),
                          "then two": ([-150, 290, 124, -124, -1250, 290, 12345], 2)}, str(got))
            ms, got = MeterScreen(image), {}
            ms.paint(1.5, 4, **prm), ms.paint(5.0, 4, **prm)
            got["5 mV at four decimals"] = (ms.kept(), kind_decimals(ms))
            ms.paint(-9.9999, 4, **prm)
            got["-9.9999"] = (ms.kept(), kind_decimals(ms))
            ms.paint(3.27, 2, after=10, **prm)
            got["two decimals before its time"] = (ms.kept(), kind_decimals(ms))
            ms.paint(40000.0, 0, **prm)
            got["40000 with no decimals"] = (ms.kept(), kind_decimals(ms))
            check("trend, PRM on: a reading of more than 32767 counts at its decimals is kept at fewer, and the ones before go "
                  "with it; one that does not fit with none is not kept and changes nothing; fewer decimals in a paint that "
                  "keeps no reading change nothing either",
                  got == {"5 mV at four decimals": ([1500, 5000], 3), "-9.9999": ([1500, 5000, -10000], 3),
                          "two decimals before its time": ([1500, 5000, -10000], 3),
                          "40000 with no decimals": ([1500, 5000, -10000], 3)}, str(got))
            ms, got = MeterScreen(image), {}
            ms.paint(1.2345, 4, **prm), ms.paint(-0.0051, 4, **prm), ms.paint(123.45, 2, **prm)
            got["from four decimals to two"] = (ms.kept(), kind_decimals(ms))
            ms.paint(0.5, 0, **prm)
            got["to none"] = (ms.kept(), kind_decimals(ms))
            check("trend, PRM on: two decimals fewer at once make each count a hundredth, and none at all leaves whole numbers",
                  got == {"from four decimals to two": ([123, -1, 12345], 2), "to none": ([1, 0, 123, 1], 0)}, str(got))
            ms, got = MeterScreen(image), {}
            ms.paint(1.5, 1, **prm), ms.paint(-2.4, 1, **prm), ms.paint(5000.0, 1, **prm)
            got["5000.0 with one decimal"] = (ms.kept(), kind_decimals(ms))
            ms.paint(-32767.0, 1, **prm), ms.paint(32768.0, 1, **prm)
            got["-32767 and 32768"] = (ms.kept(), kind_decimals(ms))
            check("trend, PRM on: a reading of too many counts with one decimal is kept with none, down to -32767 and up to 32767",
                  got == {"5000.0 with one decimal": ([2, -2, 5000], 0), "-32767 and 32768": ([2, -2, 5000, -32767], 0)}, str(got))
            ms, got = MeterScreen(image), {}
            ms.paint(5.0, 4, **prm)
            got["the first, too many counts"] = (ms.kept(), kind_decimals(ms))
            ms.paint(1.0, 4, **prm), ms.paint(1.0, 4, unit=1, reference=1)
            got["another unit"] = (ms.kept(), kind_decimals(ms))
            ms.paint(1.1, 4, unit=1, reference=1), ms.paint(1.0, 3, unit=1, reference=1, measuring=5)
            got["another function"] = (ms.kept(), kind_decimals(ms))
            ms.paint(1.0, 3, unit=1, reference=1), ms.paint(1.2, 3, unit=1, reference=1), ms.paint(1.0, 3, unit=1)
            got["PRM off"] = (ms.kept(), kind_decimals(ms))
            ms.paint(1.0, 2, unit=1)
            got["other decimals with PRM off"] = (ms.kept(), kind_decimals(ms))
            ms.h.w8(T_N, 0)
            ms.paint(2.5, 3, unit=1, reference=1), ms.h.w8(T_N, 0), ms.paint(2.5, 4, unit=1, reference=1)
            got["none kept, other decimals"] = (ms.kept(), kind_decimals(ms))
            check("trend, PRM on: the first reading is kept at the decimals it fits in; another unit starts the readings over, "
                  "and so do another function and PRM going off; with PRM off other decimals start them over as before; and with none kept the "
                  "decimals are the reading's own",
                  got == {"the first, too many counts": ([5000], 3), "another unit": ([10000], 4),
                          "another function": ([1000], 3), "PRM off": ([1000], 3),
                          "other decimals with PRM off": ([100], 2), "none kept, other decimals": ([25000], 4)}, str(got))
            ms = MeterScreen(image)
            ms.h.w8(T_ON, 1)
            ms.paint(-1.4, 4, **prm), ms.paint(-1.8, 4, **prm), ms.paint(-12.5, 3, **prm)
            check("trend, PRM on: the numbers beside the graph have the decimals of the readings kept",
                  [t[0] for t in ms.texts] == ["-1.400", "-12.500", "1min"], str(ms.texts))

            ms = MeterScreen(image)
            for k in range(150):
                ms.paint(k / 1000.0, 3)
            check("trend: %d readings are kept, the oldest first; with more, the oldest goes" % T_SAMPLES,
                  ms.kept() == list(range(150 - T_SAMPLES, 150)), str(ms.kept()[:3]))

            def kept_at(times, period):
                """The paints whose reading is kept, by the rule: the first, and then each first paint at or
                past a time that goes on by the period; from the paint itself after a period or more with none."""
                out, due = [], None
                for k, now in enumerate(times):
                    if due is not None and now < due:
                        continue
                    due = now + period if due is None or now - due >= period else due + period
                    out.append(k)
                return out

            paces = {}
            for speed, step in ((0, 100), (1, 500), (2, 1500)):
                ms = MeterScreen(image)
                ms.h.w8(T_SPEED, speed)
                span = 112 * T_PERIODS[speed]
                times = list(range(0, span, step))
                for k in times:
                    ms.paint((k // step) / 1000.0, 3, after=step)
                paces[speed] = (ms.kept(), kept_at(times, T_PERIODS[speed])[-T_SAMPLES:], len(times))
            check("trend, the pace: with a paint every 100, 500 and 1500 ticks, the readings kept in 60, 300 and 900 s are 112 "
                  "at the three paces, the ones the rule gives: a period apart on average, whenever the paints come",
                  all(len(kept) == 112 and kept == want for kept, want, _ in paces.values()), str({s: (len(k), k[:5]) for s, (k, w, n) in paces.items()}))
            ms, times, at_now = MeterScreen(image), [], 0
            for k, after in enumerate([100] * 12 + [20000, 100, 100, 100, 100, 100, 300, 536, 536, 10, 10, 1000, 5]):
                at_now += after
                times.append(at_now)
                ms.paint(k / 1000.0, 3, after=after)
            gaps = (ms.kept(), kept_at(times, 536))
            ms = MeterScreen(image)
            ms.now = 0xFFFFF000 - 100
            for k in range(120):
                ms.paint(k / 1000.0, 3, after=100)
            wrapped = (ms.kept(), kept_at(list(range(0, 12000, 100)), 536), ms.now < 0x10000)
            check("trend, the pace: after a time with no paint the next reading is kept and the times start from it; and the "
                  "rule holds across the wrap of the tick count",
                  gaps[0] == gaps[1] and 12 in gaps[0] and wrapped[0] == wrapped[1] and wrapped[2] and len(wrapped[0]) > 20,
                  "%s %s" % (gaps, wrapped[0][:6]))

            # the graph on the screen
            ms = MeterScreen(image)
            ms.h.w8(T_ON, 1)
            ramp = [2.238 + 0.001 * k for k in range(30)]
            for value in ramp:
                ms.paint(value, 3)
            px = ms.pixels()
            at = lambda x, y: px[y * 320 + x]
            rows = [190 + (2267 - (2238 + k)) * 41 // 29 for k in range(30)]
            check("trend, on: stock's routine of the boxes is not called; each reading is two columns of the line's colour at "
                  "its row, the highest at row 190 and the lowest at 231, joined to the one before; nothing is written "
                  "outside the band",
                  ms.boxes == [] and ms.outside() and rows[0] == 231 and rows[-1] == 190
                  and all(at(14 + 2 * k, rows[k]) == LINE and at(15 + 2 * k, rows[k]) == LINE for k in range(30))
                  and all(at(14 + 2 * k, r) == LINE for k in range(1, 30) for r in range(rows[k], rows[k - 1] + 1))
                  and at(14 + 60, 231) == 0 and at(14, 189) == 0,
                  str([(k, hex(at(14 + 2 * k, rows[k]))) for k in range(30) if at(14 + 2 * k, rows[k]) != LINE][:4]))
            down = MeterScreen(image)
            down.h.w8(T_ON, 1)
            for k in range(30):
                down.paint(2.267 - 0.001 * k, 3)
            dpx = down.pixels()
            check("trend, on: falling readings are joined too, each to the one before",
                  all(dpx[r * 320 + 14 + 2 * k] == LINE for k in range(1, 30) for r in range(rows[29 - k + 1], rows[29 - k] + 1))
                  and dpx[190 * 320 + 14] == LINE and dpx[231 * 320 + 14 + 58] == LINE and dpx[190 * 320 + 14 + 58] == 0)
            jumpy = MeterScreen(image)
            jumpy.h.w8(T_ON, 1)
            for k in range(20):
                jumpy.paint(1.0 if k % 2 else 2.0, 3)
            jpx = jumpy.pixels()
            column = lambda x: [y for y in range(187, 235) if jpx[y * 320 + x] == LINE]
            check("trend, on: a reading that jumps from the top to the bottom and back is joined by a line one column wide: "
                  "the first column of each reading has the whole way, the second its own row alone",
                  all(column(14 + 2 * k) == list(range(190, 232)) for k in range(1, 20))
                  and all(column(15 + 2 * k) == [231 if k % 2 else 190] for k in range(20)) and column(14) == [190]
                  and column(14 + 40) == [], str((column(16)[:3], column(17))))
            soiled = MeterScreen(image)
            soiled.h.w8(T_ON, 1)
            spx = soiled.paint(1.0, 3, dirty=True).pixels()
            check("trend, on: the image clears the place itself, (10, 184) to (309, 235), and nothing round it",
                  all(spx[y * 320 + x] == 0 for x, y in ((10, 184), (309, 184), (100, 200), (200, 233), (240, 190)))
                  and all(spx[y * 320 + x] == 0x1234 for x, y in ((9, 184), (310, 235), (100, 183), (100, 236), (0, 0), (319, 239))))
            check("trend, on: a frame of the grey of stock's labels round the boxes' place, the highest and the lowest reading "
                  "written as the screen writes them, in the 16 px font, and the pace between them",
                  all(at(x, 186) == FRAME and at(x, 235) == FRAME for x in (10, 100, 309))
                  and all(at(x, y) == FRAME for x in (10, 309) for y in (187, 210, 234))
                  and at(9, 200) == 0 and at(310, 200) == 0 and at(100, 185) == 0
                  and ms.texts == [("2.267", (242, 189, 64, 16), 0x200010E4, 0xFFFF, 1), ("2.238", (242, 217, 64, 16), 0x200010E4, 0xFFFF, 1),
                                   ("1min", (242, 203, 64, 16), 0x200010E4, FRAME, 1)], str(ms.texts))

            numbers = {}
            for name, values, decimals, speed in (("negative, no decimals", (-215.0, -214.0, -230.0), 0, 2), ("four decimals", (0.0012, 1.9999), 4, 1),
                                                  ("across zero", (-0.05, 0.05), 2, 0)):
                ms = MeterScreen(image)
                ms.h.w8(T_ON, 1)
                ms.h.w8(T_SPEED, speed)
                for value in values:
                    ms.paint(value, decimals)
                numbers[name] = [text for text, *_ in ms.texts]
            check("trend, on: the numbers with a sign, with no decimals and with four, and the three paces",
                  numbers == {"negative, no decimals": ["-214", "-230", "15min"], "four decimals": ["1.9999", "0.0012", "5min"],
                              "across zero": ["0.05", "-0.05", "1min"]}, str(numbers))

            ms = MeterScreen(image)
            ms.h.w8(T_ON, 1)
            for _ in range(20):
                ms.paint(1.5, 3)
            px = ms.pixels()
            flat = {y for y in range(187, 235) for x in range(14, 54) if px[y * 320 + x] == LINE}
            check("trend, on: a steady reading is one line across the middle, the scale 8 counts from bottom to top; with no "
                  "reading kept there is the frame and the pace, and no number",
                  flat == {210} and [text for text, *_ in ms.texts] == ["1.504", "1.496", "1min"]
                  and (lambda m: (m.h.w8(T_ON, 1), m.paint(1.0, 3, special=1), [text for text, *_ in m.texts])[2])(MeterScreen(image)) == ["1min"],
                  "%s %s" % (sorted(flat), [text for text, *_ in ms.texts]))

            whole = MeterScreen(image)
            whole.h.w8(T_ON, 1)
            part = MeterScreen(image, band=(100, 200, 60, 20))
            part.h.w8(T_ON, 1)
            for k in range(80):
                value = 1.0 + 0.3 * math.sin(k / 5.0)
                whole.paint(value, 3)
                part.paint(value, 3)
            full, piece = whole.pixels(), part.pixels()
            check("trend, on: painted into a band that is a part of the place, 60 by 20 inside it, the band has what the whole "
                  "screen has there and nothing is written outside its buffer",
                  part.outside() and any(p == LINE for p in piece)
                  and all(piece[(y - 200) * 60 + (x - 100)] == full[y * 320 + x] for y in range(200, 220) for x in range(100, 160)))
            edge = MeterScreen(image, band=(0, 0, 320, 187))
            edge.h.w8(T_ON, 1)
            edge.paint(1.0, 3)
            away = MeterScreen(image, band=(0, 0, 320, 100))
            away.h.w8(T_ON, 1)
            away.paint(1.0, 3)
            check("trend, on: a band that ends at the frame's first row has that row and nothing under it; one that does not "
                  "reach the place has nothing; neither writes outside",
                  edge.outside() and away.outside() and edge.pixels()[186 * 320 + 100] == FRAME
                  and not any(away.pixels()) and not any(edge.pixels()[:184 * 320]))

            # the keys
            def trend_now(e):
                return e.r8(T_ON), e.r8(T_SPEED), e.r8(T_N)

            kb = Keyboard(image, 1)
            tap(kb, DOWN_KEY)                            # the fields set up
            kb.e.w8(T_N, 9)
            steps = []
            for index in (UP_KEY, UP_KEY, UP_KEY, UP_KEY, DOWN_KEY, DOWN_KEY, UP_KEY):
                sent = tap(kb, index)
                steps.append((sent, trend_now(kb.e)))
                if steps[-1][1][2] == 0:
                    kb.e.w8(T_N, 9)
            check("trend, the keys in the multimeter: up puts the graph on with the readings kept; up again goes to the next "
                  "pace, 1, 4, 16 and round, and starts the readings over; down takes it off and keeps the pace; each key "
                  "goes on to stock",
                  steps == [([11], (1, 0, 9)), ([11], (1, 1, 0)), ([11], (1, 2, 0)), ([11], (1, 0, 0)), ([12], (0, 0, 9)),
                            ([12], (0, 0, 9)), ([11], (1, 0, 9))], str(steps))
            others = {}
            for mode in (0, 2, 3, 4, 9):
                kb = Keyboard(image, 2)
                kb.e.w8(SYSTEM_MODE, mode)
                others[mode] = (tap(kb, UP_KEY), tap(kb, UP_KEY), trend_now(kb.e), tap(kb, DOWN_KEY))
            kb = Keyboard(image, 1)
            rest = [(tap(kb, index), trend_now(kb.e)) for index in (9, 12, 13, 14, 4)]     # MENU, left, right, the blue key, SELECT
            check("trend, the keys: up and down do nothing to the graph out of the multimeter, and no other key does in it",
                  all(v == ([11], [11], (0, 0, 0), [12]) for v in others.values()) and all(now == (0, 0, 0) for _, now in rest),
                  "%s %s" % (others, rest))
            h, saved = handlers()
            h.w8(SYSTEM_MODE, 1)
            before = bytes(h.mu.mem_read(STATE_BASE, 0x1000))
            unchanged = []
            for code in (11, 12):
                handled(h, saved, code)
                unchanged.append(bytes(h.mu.mem_read(STATE_BASE, 0x1000)) == before)
            check("trend, stock's own handlers of up and down in the multimeter (emulated): neither changes a byte of stock's "
                  "state", unchanged == [True, True] and saved == [])
            # ... and what they do with ms[0xF5D], the byte the image's list looks at before it takes the two as orders
            sequence, command = {}, []
            for byte, entry in ((0x01, 1), (0x10, 5), (0xFF, 3), (0xB0, 1), (0xB5, 4)):
                for code in (11, 12):
                    h.mu.mem_write(STATE_BASE, before)
                    h.w8(STATE_BASE + 0xF2D, entry), h.w8(STATE_BASE + 0xF5D, byte)
                    was = bytes(h.mu.mem_read(STATE_BASE, 0x1000))
                    handled(h, saved, code)
                    now = bytes(h.mu.mem_read(STATE_BASE, 0x1000))
                    sequence[byte, entry, code] = [(i, now[i]) for i in range(0x1000) if now[i] != was[i]]
            for code, place in ((11, 0x0800A3CA), (12, 0x0800ABA4)):
                h.mu.mem_write(STATE_BASE, before)
                h.w8(STATE_BASE + 0xF2D, 5), h.w8(STATE_BASE + 0xF5D, 0xB3)
                hook = h.mu.hook_add(usbemu.UC_HOOK_CODE, lambda mu, addr, size, _: (command.append(addr), mu.emu_stop()),
                                     begin=place, end=place)
                try:
                    handled(h, saved, code)
                except Exception:
                    pass
                h.mu.hook_del(hook)
            h.mu.mem_write(STATE_BASE, before)
            check("trend, stock's own handlers of up and down in the multimeter (emulated) and ms[0xF5D]: with its high four bits "
                  "not 0xB they store 0 in it and change nothing else; with 0xB there and the menu not on its entry 5 they change "
                  "nothing; with 0xB there and the menu on entry 5 they go to the code that sends the meter's task a command "
                  "(0x0800A3CA, 0x0800ABA4)",
                  all(diff == ([(0xF5D, 0)] if byte >> 4 != 0xB else []) for (byte, entry, code), diff in sequence.items())
                  and command == [0x0800A3CA, 0x0800ABA4] and saved == [], "%s %s" % (sequence, [hex(c) for c in command]))
            kb = Keyboard(image)                         # no tick has run: the link's state is not set up
            kb.e.w8(SYSTEM_MODE, 1)
            kb.e.mu.mem_write(LINK_RAM, bytes(0xFE0))
            bare = (tap(kb, UP_KEY), bytes(kb.e.mu.mem_read(TREND_AT, 12)))
            ms = MeterScreen(image)
            ms.h.mu.mem_write(LINK_RAM, bytes(0xFE0))
            ms.paint(1.0, 3)
            check("trend: with the link's state not set up the key goes and nothing is written, and the paint is stock's",
                  bare == ([11], bytes(12)) and len(ms.boxes) == 1 and bytes(ms.h.mu.mem_read(TREND_AT, 12)) == bytes(12))
            ms = MeterScreen(image)
            ms.h.mu.mem_write(TREND_AT, b"\xEE" * 240)     # as an image without the graph could have left those bytes
            ms.paint(1.25, 3)
            check("trend: fields that another image left in the RAM are set up before they are used: the graph off, the first "
                  "pace, one reading", (ms.h.r8(T_ON), ms.h.r8(T_SPEED), ms.kept(), len(ms.boxes)) == (0, 0, [1250], 1))

            kb = Keyboard(image, 1)
            ms = MeterScreen(image)
            ms.h.w8(T_SPEED, 1)
            for k in range(8):
                ms.paint(-0.2 + 0.01 * k, 2)
            kb.e.mu.mem_write(TREND_AT, bytes(ms.h.mu.mem_read(TREND_AT, 240)))
            kb.e.w8(T_ON, 1)
            rc_trend, said_trend = io_capture(lambda: fnlink.main(["trend"], transport=EmuTransport(kb.e)))
            rc_info2, said_info2 = io_capture(lambda: fnlink.main(["info"], transport=EmuTransport(kb.e)))
            check("trend, fnlink: `trend` reads the graph from the link's RAM: on, the pace, what it is of, the readings; `info` "
                  "has its line",
                  rc_trend == 0 and "on the screen; a reading every 2.679 s, 112 of them 5 min; 8 kept of 112" in said_trend
                  and "DC Voltage, in V with 2 decimals" in said_trend and "from         -0.20 to -0.13; the last -0.13" in said_trend
                  and "-0.20 -0.19 -0.18 -0.17 -0.16 -0.15 -0.14 -0.13" in said_trend
                  and rc_info2 == 0 and "up puts a graph of the last readings where the three boxes are" in said_info2,
                  said_trend[-300:])
        if not meter_trend:
            rc_trend, said_trend = io_capture(lambda: fnlink.main(["trend"], transport=EmuTransport(Keyboard(image, 1).e)))
            check("trend, fnlink: `trend` on an image without the graph is refused", rc_trend != 0, said_trend[-120:])

        # ---- --key-watch: the keyboard's keys counted by code, and a host's lock on them
        def watch(kb, flag=0):
            """(the answer's length, whether a lock stands, keys dropped, {code: count} of those found) from a KEY request for no key."""
            rs = key_request(kb.e, 0, flag)
            return rs[3], rs[28], rs[29], {c: n for c, n in enumerate(rs[30:54]) if n}

        def tap(kb, index, scans=6, rest=5):
            return hold(kb, index, scans, rest)

        POWER, MOVE, MENU_K = 0, 3, 9                    # the keys' numbers on the pins: their codes are one more
        SCRIPT = ((MOVE, 6), (MOVE, 6), (MENU_K, 6), (AUTO_KEY, 6), (AUTO_KEY, 80), (POWER, 6))
        ks = Keyboard(stock)
        by_stock = [c for index, scans in SCRIPT for c in hold(ks, index, scans)]
        kb = Keyboard(image, 2)
        by_image = [c for index, scans in SCRIPT for c in hold(kb, index, scans)]
        got = watch(kb)
        info3 = request(Keyboard(image, 2).e, 1, 0x62)
        if not key_watch:
            check("watch: an image without --key-watch answers a KEY request for no key with %d bytes whatever its fourth byte, "
                  "drops no key after one that asks for a lock, and INFO is %d bytes" % (KEY_LEN, INFO_LEN),
                  got[0] == KEY_LEN and key_request(kb.e, 0, 0x4C)[3] == KEY_LEN and tap(kb, MOVE) == tap(ks, MOVE) != []
                  and info3[3] == INFO_LEN and (INFO_LEN == 44 or info3[52] == FEATURES3), str(got))
        else:
            counted = {c: by_stock.count(c) for c in set(by_stock)}
            check("watch, counting: for a script of six presses on the pins (MOVE twice, MENU, AUTO, AUTO held, power) the image "
                  "counts by code the keys that stock's own scan sends for it, the AUTO held that the gate keeps back too, and "
                  "the answer to a KEY request for no key is 46 bytes with no lock and no key dropped",
                  got == (46, 0, 0, counted) and len(by_stock) >= 6 and 16 in counted and counted.get(1) == 1
                  and (by_image == by_stock or (cal_twice and by_image == [c for c in by_stock if c != 16])), "%s %s %s" % (got, by_stock, by_image))
            kb = Keyboard(image, 2)
            kb.order(14)
            kb.scan(60)
            ordered = (kb.codes(), watch(kb)[3])
            check("watch, counting: a key that a host orders is sent and is not counted as one of the keyboard's",
                  ordered == ([14], {}), str(ordered))
            kb = Keyboard(image, 2)
            first = watch(kb, 0x4C)
            dropped = [tap(kb, MOVE), tap(kb, MENU_K), hold(kb, AUTO_KEY, 80)]
            power = tap(kb, POWER)
            kb.order(14)
            kb.scan(60)
            under = (kb.codes(), watch(kb, 0x4C))
            check("watch, the lock: after a KEY request for no key with 0x4C in its fourth byte the answer says a lock stands; "
                  "MOVE, MENU and AUTO held on the pins send nothing and are counted, as found and as dropped; the power key "
                  "is sent; and a key that the host orders is sent",
                  first[:3] == (46, 1, 0) and dropped == [[], [], []] and power == [1] and under[0] == [1, 14]
                  and under[1] == (46, 1, 3, {4: 1, 10: 1, 16: 1, 1: 1}), "%s %s %s %s" % (first, dropped, power, under))
            kb = Keyboard(image, 2)
            watch(kb, 0x4C)
            kb.scan(250)                                 # 2500 ticks
            held = tap(kb, MOVE)
            watch(kb, 0x4C)                              # asked again: 3000 ticks more from here
            kb.scan(250)
            still = (tap(kb, MOVE), watch(kb)[1])
            kb.scan(300)                                 # past 3000 ticks with no request
            ran_out = (watch(kb)[1], tap(kb, MOVE), watch(kb)[1:3])
            check("watch, the lock's end: asked again within its 3000 ticks it goes on and MOVE is still dropped; 3000 ticks "
                  "after the last request the answer says no lock, MOVE on the pins is sent again, and the count of keys "
                  "dropped stays",
                  held == [] and still == ([], 1) and ran_out == (0, tap(ks, MOVE), (0, 2)), "%s %s %s" % (held, still, ran_out))
            ka = Keyboard(image, 2)
            watch(ka, 0x4C)
            t0 = ka.e.r32(WATCH_AT + 4)                  # the tick the link took the request at
            ka.scan(289)
            inside = (tap(ka, MOVE), ka.e.r32(X_TICK_COUNT) - t0, ka.e.r8(WATCH_AT + 2), ka.e.r8(WATCH_AT + 3))
            kc = Keyboard(image, 2)
            watch(kc, 0x4C)
            t0 = kc.e.r32(WATCH_AT + 4)
            kc.scan(300)
            outside = (tap(kc, MOVE), kc.e.r32(X_TICK_COUNT) - t0, kc.e.r8(WATCH_AT + 2), kc.e.r8(WATCH_AT + 3))
            check("watch, the lock's 3000 ticks: MOVE pressed from tick 2900 to 2950 after the request and let go is dropped, "
                  "with the lock's byte still set at tick 3000; pressed from 3010 to 3060 it is sent, by tick 3110, and the "
                  "lock's byte is 0 after it",
                  inside == ([], 3000, 1, 1) and outside == (tap(ks, MOVE), 3110, 0, 0), "%s %s" % (inside, outside))
            both = []
            for flag in (0x4C, 0):                       # a key on the keyboard while an order waits, under the lock and not
                kd = Keyboard(image, 2)
                watch(kd, flag)
                kd.press(MOVE)
                kd.scan(2)
                rs = kd.order(14)
                kd.scan(4)
                kd.release()
                kd.scan(60)
                both.append((rs[9], kd.codes(), watch(kd)[2:4]))
            check("watch, the lock while an order waits: MOVE on the keyboard with an order for the right arrow waiting is "
                  "dropped and counted, and the order is sent after it; with no lock both are sent, MOVE first",
                  both == [(K_WAITING, [14], (1, {4: 1})), (K_WAITING, [4, 14], (0, {4: 1}))], str(both))
            kb = Keyboard(image, 2)
            watch(kb, 0x4C)
            off = (watch(kb, 0x55)[1], tap(kb, MOVE))
            kb2 = Keyboard(image, 2)
            watch(kb2, 0x4C)
            tap(kb2, MOVE)
            kb2.e.audit = False
            kb2.e.w32(X_TICK_COUNT, 0)                   # a restart with the RAM kept: the ticks start again
            kb2.e.tick(1)
            kb2.e.w32(X_TICK_COUNT, 10000)
            kb2.scan(1)
            lock_byte = kb2.e.r8(WATCH_AT + 2)
            kb2.e.tick(SETTLE + 5)
            after = (lock_byte, tap(kb2, MOVE), kb2.e.r8(WATCH_AT + 3), kb2.e.r8(WATCH_AT + 8 + 4))
            kb3 = Keyboard(image, 2)
            watch(kb3, 0x4C)
            kb3.e.audit = False
            kb3.e.w32(UDEV + 4, STOCK_CLASS)             # the link without the bus: stock's class in its place
            lost = tap(kb3, MOVE)
            check("watch, the lock's other ends: 0x55 in the fourth byte takes it off and MOVE is sent; at a restart with the RAM "
                  "kept the first scan of the new boot clears it, MOVE is sent, and the counts of the boot before are kept; and "
                  "with the link off the bus MOVE is sent at once",
                  off == (0, tap(ks, MOVE)) and after == (0, tap(ks, MOVE), 1, 2) and lost == tap(ks, MOVE), "%s %s %s" % (off, after, lost))
            kb = Keyboard(image, 2)
            kb.e.audit = False
            kb.e.mu.mem_write(WATCH_AT, bytes([0x11, 0x22, 1, 9]) + struct.pack("<I", 10000) + bytes(range(100, 124)))
            stale = tap(kb, MOVE)
            fresh = watch(kb)
            check("watch, a state left by an image without these fields (their place full of other bytes, a lock among them): "
                  "the first scan sets them up, MOVE is sent and counted once, nothing else is counted and no lock stands",
                  stale == tap(ks, MOVE) and fresh == (46, 0, 0, {4: 1}), "%s %s" % (stale, fresh))
            sizes = []
            for kb_flash in (1024, 0x0302):              # the second has its two bytes different, and neither is 0
                e3 = Keyboard(image, 2).e
                e3.mu.mem_write(0x1FFFF7E0, struct.pack("<H", kb_flash))
                info3 = request(e3, 1, 0x63)
                sizes.append(struct.unpack_from("<H", info3, 54)[0])
            check("watch, INFO: 48 bytes, byte 52 with bit 0 for the keys counted (and bit 1 if the generator starts off), and "
                  "the flash size register, 1024 and then 770 here, in bytes 54 and 55",
                  info3[3] == 48 and info3[52] == FEATURES3 and info3[52] & 1 and sizes == [1024, 0x0302],
                  "%s %s" % (bytes(info3[52:56]).hex(), sizes))
        check("gate, stock: AUTO held sends its code 16 at the 70th scan, and nothing else",
              by_stock_auto == [16], str(by_stock_auto))

        if not cal_twice:
            kb = Keyboard(image, 2)
            check("gate: an image without --calibration-twice sends AUTO held the first time, as stock does",
                  hold(kb, AUTO_KEY) == by_stock_auto and hold(kb, AUTO_KEY) == by_stock_auto)
        else:
            kb = Keyboard(image, 2)
            first = hold(kb, AUTO_KEY)
            waiting = (kb.e.r8(CAL_MODE), kb.e.r8(N_CAL_KEPT), kb.e.r8(N_CAL_LET), key_request(kb.e, 0)[24:27])
            second = hold(kb, AUTO_KEY)
            after = (kb.e.r8(CAL_MODE), kb.e.r8(N_CAL_KEPT), kb.e.r8(N_CAL_LET), key_request(kb.e, 0)[24:27])
            third = hold(kb, AUTO_KEY)
            fourth = hold(kb, AUTO_KEY)
            check("gate, the oscilloscope: AUTO held sends nothing the first time and its code the second; the third starts "
                  "over; the KEY answer has the mode one is waiting in and the two counts",
                  first == [] and waiting == (2, 1, 0, bytes([2, 1, 0])) and second == [16] and after == (0, 1, 1, bytes([0, 1, 1]))
                  and third == [] and fourth == [16] and (kb.e.r8(N_CAL_KEPT), kb.e.r8(N_CAL_LET)) == (2, 2),
                  "%s %s %s %s %s %s" % (first, waiting, second, after, third, fourth))

            def second_at(ticks_after):
                """A second long press whose code comes `ticks_after` the first one's."""
                kb = Keyboard(image, 2)
                hold(kb, AUTO_KEY)
                t1 = kb.e.r32(CAL_TICK)
                before = len(kb.sent)
                kb.press(AUTO_KEY)
                kb.scan(69)
                kb.e.w32(X_TICK_COUNT, t1 + ticks_after - 10)     # the scan adds its 10
                kb.scan(1)
                return [c for _, c, _, _ in kb.sent[before:]], kb.e.r32(CAL_TICK) - t1

            edge = {t: second_at(t) for t in (800, WINDOW - 10, WINDOW, WINDOW + 10, 60000)}
            check("gate: the second counts up to %d ticks after the first, and at %d it is a first again" % (WINDOW, WINDOW + 10),
                  [edge[t][0] for t in (800, WINDOW - 10, WINDOW)] == [[16]] * 3
                  and [edge[t] for t in (WINDOW + 10, 60000)] == [([], WINDOW + 10), ([], 60000)], str(edge))

            kb = Keyboard(image, 2)
            kb.e.w32(X_TICK_COUNT, 0xFFFFFF00)                    # the tick count about to wrap
            wrap = (hold(kb, AUTO_KEY), hold(kb, AUTO_KEY), kb.e.r32(X_TICK_COUNT) < 0x1000)
            check("gate: the two ticks are compared modulo 2^32: with the scans alone run across the wrap of the tick count, "
                  "the second is still a second", wrap == ([], [16], True), str(wrap))

            # ---- a restart. The link's state is set up when its magic is missing and not at every boot: on the
            # unit the RAM kept it through a power-off while the tick count started again (2026-12-09). A first
            # long press remembered from before would then let one press alone through at the same time after
            # power-on. link_tick() forgets it while the tick count is under BOOT_HOLDOFF.
            def ticking(kb, scans):
                """Scans with the ticks between them run for real, as on the unit: the SysTick handler ten
                times, then stock's scan."""
                for _ in range(scans):
                    kb.scans += 1
                    kb.e.tick(10)
                    kb.e.call(SCAN)

            def hold_ticking(kb, index, scans=80, rest=5):
                before = len(kb.sent)
                kb.press(index)
                ticking(kb, scans)
                kb.release()
                ticking(kb, rest)
                return [c for _, c, _, _ in kb.sent[before:]]

            def restarted(ticks):
                """A first long press; a restart that keeps the state, the tick count at 0 and `ticks` of the new
                boot run; then one long press alone, its code 800 ticks after the tick of the one before."""
                kb = Keyboard(image, 2)
                hold(kb, AUTO_KEY)
                t1, kept = kb.e.r32(CAL_TICK), kb.e.r8(CAL_MODE)
                kb.e.w32(X_TICK_COUNT, 0)
                kb.e.tick(ticks)
                waiting = kb.e.r8(CAL_MODE)
                before = len(kb.sent)
                kb.press(AUTO_KEY)
                kb.scan(69)
                kb.e.w32(X_TICK_COUNT, t1 + 800 - 10)             # the scan adds its 10
                kb.scan(1)
                return kept, waiting, [c for _, c, _, _ in kb.sent[before:]], kb.e.r8(CAL_MODE), kb.e.r8(N_CAL_LET)

            again = {n: restarted(n) for n in (0, 1, 500)}
            check("gate, a restart with the state kept: after one tick of the new boot the long press from before is "
                  "forgotten, and one alone at the same time after power-on is a first and sends nothing (with no tick "
                  "run, the control, it would go)",
                  again[0] == (2, 2, [16], 0, 1) and again[1] == again[500] == (2, 0, [], 2, 0), str(again))

            def tick_at(count, mode=None):
                """What is waiting after the SysTick handler has run once with the tick count at `count`."""
                kb = Keyboard(image, 2)
                hold(kb, AUTO_KEY)
                if mode is not None:
                    kb.e.w8(SYSTEM_MODE, mode)
                kb.e.w32(X_TICK_COUNT, (count - 1) & 0xFFFFFFFF)
                kb.e.tick(1)
                return kb.e.r8(CAL_MODE)

            edge = {c: tick_at(c) for c in (0, 1, BOOT_HOLDOFF - 1, BOOT_HOLDOFF, BOOT_HOLDOFF + 1, 10000, 0xFFFFFFFF)}
            check("gate: it is forgotten at every tick under %d and at none from there on" % BOOT_HOLDOFF,
                  edge == {0: 0, 1: 0, BOOT_HOLDOFF - 1: 0, BOOT_HOLDOFF: 2, BOOT_HOLDOFF + 1: 2, 10000: 2, 0xFFFFFFFF: 2}, str(edge))
            modes = {m: (tick_at(1, m), tick_at(BOOT_HOLDOFF, m)) for m in (0, 1, 3, 4, 5, 7, 9)}
            check("gate: and in every mode, the ones where the link lets go of the bus too", all(v == (0, 2) for v in modes.values()), str(modes))

            kb = Keyboard(image, 2)
            kb.e.w32(X_TICK_COUNT, 0)
            early = [hold_ticking(kb, AUTO_KEY), hold_ticking(kb, AUTO_KEY)]
            mid = (kb.e.r32(X_TICK_COUNT) < BOOT_HOLDOFF, kb.e.r8(CAL_MODE), kb.e.r8(N_CAL_KEPT), kb.e.r8(N_CAL_LET))
            ticking(kb, 150)
            late = [kb.e.r32(X_TICK_COUNT) >= BOOT_HOLDOFF, hold_ticking(kb, AUTO_KEY), kb.e.r8(CAL_MODE), hold_ticking(kb, AUTO_KEY)]
            check("gate, with the ticks run between the scans: two long presses in the first %d ticks after boot send nothing, "
                  "each a first that is forgotten; after them it takes two, as always" % BOOT_HOLDOFF,
                  early == [[], []] and mid == (True, 0, 2, 0) and late == [True, [], 2, [16]]
                  and (kb.e.r8(N_CAL_KEPT), kb.e.r8(N_CAL_LET)) == (3, 1), "%s %s %s" % (early, mid, late))

            kb = Keyboard(image, 2)
            kb.e.w32(X_TICK_COUNT, 0x100000000 - 760)             # the first's code 60 ticks before the wrap
            wrap_ticking = (hold_ticking(kb, AUTO_KEY), kb.e.r32(X_TICK_COUNT) < 0x1000, kb.e.r8(CAL_MODE), hold_ticking(kb, AUTO_KEY))
            check("gate, with the ticks run: after the wrap of the tick count, every 49.7 days, the count is under %d again "
                  "and a first from before it is forgotten" % BOOT_HOLDOFF, wrap_ticking == ([], True, 0, []), str(wrap_ticking))

            kb = Keyboard(image, 2)
            mixed = [hold(kb, AUTO_KEY)]
            kb.e.w8(SYSTEM_MODE, 1)
            mixed += [hold(kb, AUTO_KEY), kb.e.r8(CAL_MODE), hold(kb, AUTO_KEY)]
            check("gate: a second in another mode is a first there", mixed == [[], [], 1, [16]], str(mixed))

            kb = Keyboard(image, 2)
            between = [hold(kb, AUTO_KEY), hold(kb, AUTO_KEY, scans=5), hold(kb, MENU_KEY), hold(kb, AUTO_KEY)]
            ref = Keyboard(stock)
            ref_between = [hold(ref, AUTO_KEY, scans=5), hold(ref, MENU_KEY)]
            check("gate: a short AUTO and MENU held between the two go as stock sends them, and the second still counts",
                  between[0] == [] and between[1:3] == ref_between == [[2], [22]] and between[3] == [16], "%s %s" % (between, ref_between))

            others = {}
            for index in range(15):
                if index != AUTO_KEY:
                    others[index] = (hold(Keyboard(image, 2), index), hold(Keyboard(stock), index))
            check("gate: every other key held is sent the first time, as stock sends it",
                  all(a == b for a, b in others.values()) and others[MOVE_KEY][0] == [17], str({k: v for k, v in others.items() if v[0] != v[1]}))

            kb = Keyboard(image, 2)
            kb.e.w32(LINK_RAM, 0)                                 # the link's state not set up
            lost = (hold(kb, AUTO_KEY), hold(kb, AUTO_KEY), hold(kb, MOVE_KEY), kb.e.r32(CAL_TICK), kb.e.r8(CAL_MODE))
            check("gate: with the link's state not set up no AUTO held goes at all, nothing is written, and the other keys go",
                  lost == ([], [], [17], 0, 0), str(lost))

            kb = Keyboard(image, 2)
            rs = kb.order(16)
            check("gate: AUTO held is still not a key a host can order", rs[9] == K_NOT_LISTED and kb.scan(120).sent == [], "%d" % rs[9])

        if not boxes_reset:
            kb = Keyboard(image, 1)
            boxes(kb, (1.5, 2.5, 3.5))
            got = (hold(kb, SAVE_KEY, scans=5), boxes(kb), key_request(kb.e, 0, KEY_BOXES)[2], boxes(kb))
            check("gate: an image without --boxes-reset leaves the boxes alone, at SAVE and at the request",
                  got == ([9], FULL, 0, FULL), str(got))
        else:
            kb = Keyboard(image, 1)
            boxes(kb, (1.5, 2.5, 3.5))
            got = (hold(kb, SAVE_KEY, scans=5), boxes(kb), kb.e.r8(N_BOXES), hold(Keyboard(stock), SAVE_KEY, scans=5))
            check("gate, the multimeter: SAVE is sent as stock sends it and the three boxes hold stock's empty value",
                  got == ([9], (EMPTY,) * 3, 1, [9]), str(got))
            elsewhere = {}
            for mode in (0, 2, 3, 5, 9):
                kb = Keyboard(image, 2)                         # the link up, then the mode's byte alone
                kb.e.w8(SYSTEM_MODE, mode)
                boxes(kb, (1.5, 2.5, 3.5))
                elsewhere[mode] = (hold(kb, SAVE_KEY, scans=5), boxes(kb), kb.e.r8(N_BOXES), key_request(kb.e, 0, KEY_BOXES)[27], boxes(kb))
            check("gate: in any other mode SAVE is sent and the boxes are left, at the key and at the request",
                  all(v == ([9], FULL, 0, 0, FULL) for v in elsewhere.values()), str(elsewhere))
            kb = Keyboard(image, 1)
            boxes(kb, (1.5, 2.5, 3.5))
            usb = [key_request(kb.e, 0)[27], boxes(kb)]                          # asking alone does nothing
            rs = key_request(kb.e, 0, KEY_BOXES)
            usb += [rs[2], rs[3], rs[27], boxes(kb)]
            boxes(kb, (1.5, 2.5, 3.5))
            usb += [key_request(kb.e, 0, KEY_BOXES, word=KEY_WORD ^ 1)[2], boxes(kb),      # the wrong word: refused
                    key_request(kb.e, 15, KEY_BOXES)[9], boxes(kb), kb.scan(120).codes()]  # with an order: the order alone
            check("gate, by USB: a KEY request for no key with 0x42 in its fourth byte empties them; without it, with the wrong "
                  "word or with an order it does not, and the order goes as it would",
                  usb == [0, FULL, 0, KEY_LEN, 1, (EMPTY,) * 3, 2, FULL, K_WAITING, FULL, [15]], str(usb))
            kb = Keyboard(image, 1)
            kb.e.w32(LINK_RAM, 0)
            boxes(kb, (1.5, 2.5, 3.5))
            check("gate: with the link's state not set up SAVE still empties the boxes, and counts nothing",
                  (hold(kb, SAVE_KEY, scans=5), boxes(kb), kb.e.r8(N_BOXES)) == ([9], (EMPTY,) * 3, 0))

        # the host tool on it
        kb = Keyboard(image, 1)
        boxes(kb, (1.5, 2.5, 3.5))
        rc_info, said_info = io_capture(lambda: fnlink.main(["info"], transport=EmuTransport(kb.e)))
        rc_boxes, said_boxes = io_capture(lambda: fnlink.main(["boxes"], transport=EmuTransport(kb.e)))
        left = boxes(kb)
        rc_press, said_press = io_capture(lambda: fnlink.main(["press"], transport=EmuTransport(kb.e)))
        kb = Keyboard(image, 2)
        boxes(kb, (1.5, 2.5, 3.5))
        rc_scope, said_scope = io_capture(lambda: fnlink.main(["boxes"], transport=EmuTransport(kb.e)))
        check("gate, fnlink: `info` has a line for each of the two the image has and none for the other; `press` alone shows their counts",
              rc_info == 0 and rc_press == 0
              and ("AUTO held starts the oscilloscope's calibration only when held a second time" in said_info) == cal_twice
              and ("SAVE in the multimeter empties its MAX, MEAN and MIN boxes" in said_info) == boxes_reset
              and ("AUTO held    kept back 0, let through 0 so far; none waiting for a second" in said_press)
              == (cal_twice and not manifest.get("reset_twice"))
              and ("asked twice  AUTO held and Factory Reset's first option: kept back 0, let through 0 so far; none waiting "
                   "for a second" in said_press) == bool(manifest.get("reset_twice"))
              and ("Factory Reset's first option resets only when the blue key is pressed a second time" in said_info)
              == bool(manifest.get("reset_twice"))
              and ("boxes        emptied 1 so far" in said_press) == boxes_reset, said_press[-200:])
        if boxes_reset:
            check("gate, fnlink: `boxes` empties them in the multimeter and says so; in the oscilloscope it does nothing and says that",
                  rc_boxes == 0 and "MAX, MEAN and MIN emptied (1 so far)" in said_boxes and left == (EMPTY,) * 3
                  and rc_scope == 1 and "nothing was done" in said_scope and boxes(kb) == FULL, said_boxes + said_scope)
        else:
            check("gate, fnlink: `boxes` on an image without --boxes-reset is refused and nothing is touched",
                  rc_boxes != 0 and rc_scope != 0 and left == FULL and boxes(kb) == FULL, "%s %s" % (rc_boxes, rc_scope))

    if not has_keys:
        kb = Keyboard(image, 2)
        rs = kb.order(11)
        check("keys: an image built without --key-orders has no KEY request (bad command), and its scan is stock's",
              rs[2] == 1 and rs[3] == 0 and image[SCAN - 0x08007000:0x08040560 - 0x08007000] == stock[SCAN - 0x08007000:0x08040560 - 0x08007000]
              and kb.scan(200).sent == [])
    else:
        check("keys: the manifest's list is the builder's, the scan differs from stock's in the four bytes at 0x080404EE alone, and "
              "the branch there goes to the stub, which goes back to 0x080404F2",
              KEY_LIST == builder.key_list(key_panels, key_menu, meter_trend) and manifest["key_site"] == "0x080404ee"
              and [i for i in range(SCAN - 0x08007000, 0x08040600 - 0x08007000) if image[i] != stock[i]] == [0x080404EE - 0x08007000 + i for i in range(4)]
              and builder.dec_bw(0x080404EE, image[0x080404EE - 0x08007000:0x080404EE - 0x08007000 + 4]) == sym["link_stub_key"]
              and builder.dec_bw(sym["link_stub_key_resume"], image[sym["link_stub_key_resume"] - 0x08007000:sym["link_stub_key_resume"] - 0x08007000 + 4]) == 0x080404F2)

        # -- the list, every mode and every code, as the request sees it and as the scan sees it
        kb = Keyboard(image, 2)
        k = kb.e
        k.audit = False
        k.w8(METER_POSITION, 0)                  # Automatic, where the multimeter's rule asks nothing
        PANEL_LEVEL, PANEL_WHICH, PANEL_ROW = 0x200000F8 + 0xF69, 0x200000F8 + 0xF6A, 0x200000F8 + 0xF6B
        k.w8(PANEL_LEVEL, 3)                     # and mode 9 at a level its menu has not: what it takes by level is further down
        allowed = lambda mode, code: code in KEY_LIST.get(mode, ())
        wrong = []
        for mode in range(256):
            k.w8(SYSTEM_MODE, mode)
            for code in range(256):
                got = k.call(sym["key_refusal"], code)
                if got != (0 if allowed(mode, code) else K_NOT_LISTED):
                    wrong.append((mode, code, got))
        n_listed = sum(len(c) for c in KEY_LIST.values())
        check("keys: key_refusal() over the 65536 pairs of mode and code lets through the %d of the list (%s) and refuses every other as not listed"
              % (n_listed, "; ".join("mode %d: %s" % (m, " ".join(builder.KEY_NAMES[c] for c in KEY_LIST[m])) for m in sorted(KEY_LIST))),
              not wrong and n_listed == (32 if key_menu else 30 if key_panels else 26) + (2 if meter_trend else 0), str(wrong[:6]))
        prm = {}
        k.w8(SYSTEM_MODE, 1)
        for position in range(10):
            for measured in range(13):
                k.w8(METER_POSITION, position), k.w8(METER_MEASURED, measured)
                meter_state = bytes(5) + bytes([position, measured]) + bytes(49)
                prm[position, measured] = (k.call(sym["key_refusal"], 7), "prm" in fnlink.key_names(1, LISTS, b"", meter_state))
        k.w8(METER_POSITION, 0), k.w8(METER_MEASURED, 0), k.w8(SYSTEM_MODE, 2)
        check("keys: PRM (7) and MENU (10) are in the oscilloscope's list in an image with the third list and in no other; in the "
              "multimeter, over its ten entries and thirteen functions, PRM is let through in DC volts (entry 1 measuring 1) and "
              "in resistance (entry 3 measuring 5) by such an image, and nowhere by any, and fnlink says the same",
              [7 in KEY_LIST[2], 10 in KEY_LIST[2]] == [key_menu] * 2 and 7 not in KEY_LIST[1] + KEY_LIST[3] + KEY_LIST[9]
              and not (key_menu and not key_panels)
              and all(v == ((0, True) if key_menu and at in ((1, 1), (3, 5)) else (K_NOT_LISTED, False)) for at, v in prm.items()),
              str(KEY_LIST) + str({at: v for at, v in prm.items() if v[0] == 0}))
        k.w8(SYSTEM_MODE, 1)
        arrows = {}
        for byte in (0x00, 0x01, 0x10, 0xB0, 0xB5, 0xFF):
            k.w8(METER_SEQUENCE, byte)
            arrows[byte] = (k.call(sym["key_refusal"], 11), k.call(sym["key_refusal"], 12),
                            fnlink.key_names(1, LISTS, b"", bytes(53) + bytes([byte, 0, 0]), FEATURES3)[-2:] == ("up", "down"),
                            fnlink.key_names(1, LISTS, b"", bytes(53) + bytes([byte, 0, 0]), FEATURES3 & ~0x10)[-2:] == ("up", "down"))
        k.w8(METER_SEQUENCE, 0), k.w8(SYSTEM_MODE, 2)
        check("keys: up (11) and down (12) are in the multimeter's list in an image with the graph, while ms[0xF5D] is 0 (the byte "
              "stock's handlers of the two look at there), and with any other value in it they are refused as not listed; in an "
              "image without the graph they are never in it; fnlink says the same, and without the image's bit for them it "
              "lists neither",
              arrows == {byte: ((0, 0, True, False) if meter_trend and byte == 0 else (K_NOT_LISTED, K_NOT_LISTED, False, False))
                         for byte in arrows}, str(arrows))
        check("keys: the list has no power key (1), no SAVE (9, 21), no AUTO held (16), no MENU held (22), no 20, nothing above 23, "
              "no key at all outside modes 1, 2, 3 and 9, and 23 only in the generator of an image with the second list",
              set(KEY_LIST) == {1, 2, 3, 9} and not {1, 9, 16, 20, 21, 22} & {c for codes in KEY_LIST.values() for c in codes}
              and [m for m, codes in KEY_LIST.items() if 23 in codes] == ([3] if key_panels else [])
              and max(c for codes in KEY_LIST.values() for c in codes if c != 23) == 19 and KEY_LIST[9] == (10,))

        # -- the second list (--key-panels): the keys that put up the panels of CH1, CH2 and the trigger, and their inside
        K_CH1, K_TRIGGER, K_CH2, K_OK, K_OK_HELD, K_MENU, K_UP, K_DOWN = 3, 6, 8, 15, 23, 10, 11, 12

        K_PRM, K_RIGHT_KEY = 7, 14

        def panel_keys(level, which, row):
            """The codes an image takes in mode 9 with stock's three bytes so: with the second list, and with the third."""
            if key_menu:
                panel, ok = which & 0x0F, {K_OK}
                if level == 0 and panel <= 7:                       # the list of the menu's eight entries
                    return {K_MENU, K_UP, K_DOWN, K_OK}
                if level == 1 and panel in (3, 4):                  # a channel's panel: four rows
                    return {K_MENU, K_UP, K_DOWN} | (ok if row <= 3 else set())
                if level == 1 and panel == 5:
                    return {K_MENU, K_UP, K_DOWN, K_OK}
                if level == 1 and panel == 7 and row <= 8:          # the mathematics: places 1 to 8
                    return {K_MENU, K_DOWN, K_RIGHT_KEY} | (ok if row else set())
                if level == 1 and panel == 6 and row <= 3:          # the persistence: rows 1 to 3
                    return {K_MENU, K_DOWN} | (ok if row else set())
                if level == 1 and panel in (0, 1, 2) and row <= 1:  # the display's mode, the cursors, the measurements
                    return {K_MENU, K_DOWN, K_OK}
                if level == 2 and panel == 2 and row & 0x0F <= 1 and row >> 4 <= 11:    # the grid of the measurements
                    return {K_MENU, K_DOWN, K_RIGHT_KEY, K_OK}
                return {K_MENU}
            if not key_panels or level != 1 or which not in (3, 4, 5):
                return {K_MENU}
            return {K_MENU, K_UP, K_DOWN} | ({K_OK} if which == 5 or row == 0 else set())

        grid = [(level, which, row) for level in (0, 1, 2, 3, 255)
                for which in (0, 1, 2, 3, 4, 5, 6, 7, 8, 0x0F, 0x10, 0x12, 0x16, 0x23, 0x25, 0x27, 0x28, 0xF7, 255)
                for row in (0, 1, 2, 3, 4, 5, 8, 9, 0x0F, 0x10, 0x11, 0x12, 0x40, 0x50, 0xB0, 0xB1, 0xC0, 0xC1, 0xF0, 255)]
        wrong, tool_wrong, n_ok = [], [], 0
        k.w8(SYSTEM_MODE, 9)
        for level, which, row in grid:
            k.w8(PANEL_LEVEL, level), k.w8(PANEL_WHICH, which), k.w8(PANEL_ROW, row)
            want = panel_keys(level, which, row)
            got = {code for code in range(1, 256) if k.call(sym["key_refusal"], code) == 0}
            others = {code for code in range(1, 256) if k.call(sym["key_refusal"], code) not in (0, K_NOT_LISTED)}
            n_ok += K_OK in got
            if got != want or others:
                wrong.append((level, which, row, sorted(got), sorted(others)))
            ui = bytes(8) + bytes([9, level, which, row]) + bytes(4)
            names = {fnlink.KEYS[n][0] for n in fnlink.key_names(9, LISTS, ui)}
            if names != want:
                tool_wrong.append((level, which, row, sorted(names)))
        n_model = sum(K_OK in panel_keys(*state) for state in grid)
        check("panels: in mode 9, over %d states of stock's three bytes (level, panel, row) and every code, key_refusal() lets through "
              "MENU everywhere%s; and fnlink's copy of the list says the same in each"
              % (len(grid), "; on the menu's list (level 0, entries 0 to 7 by the low four bits) up, down and the blue key; at level 1, "
                 "by the low four bits of the panel: up and down in 3, 4 and 5 on any row with the blue key on rows 0 to 3 of a "
                 "channel's and on every row of the trigger's; down and the blue key on rows 0 and 1 of panels 0, 1 and 2; down on "
                 "rows 0 to 3 of panel 6 with the blue key on 1 to 3; down and right on places 0 to 8 of panel 7 with the blue key "
                 "on 1 to 8; at level 2 of panel 2, down, right and the blue key on cells 0 to 11 of either channel; nothing else "
                 "anywhere, and PRM nowhere (the blue key goes in %d of the states)" % n_model if key_menu
                 else "; up and down too at level 1 in panels 3, 4 and 5 and nowhere else; and the blue key there on every row "
                 "of 5 and on row 0 alone of 3 and 4" if key_panels else " and nothing else, whatever they are"),
              not wrong and not tool_wrong and n_ok == n_model and (n_ok > 0) == key_panels, str((wrong[:3], tool_wrong[:3], n_ok)))
        if key_menu:
            spots = {state: panel_keys(*state) for state in ((0, 0x27, 0), (1, 0x16, 0), (1, 0x16, 3), (1, 0x16, 4), (1, 0x27, 8), (1, 0x27, 9),
                                                             (1, 3, 3), (1, 4, 4), (1, 0, 2), (2, 2, 0xB1), (2, 2, 0xC0), (2, 2, 0x02), (2, 3, 0), (0, 8, 0))}
            check("menu: the model itself at fourteen states: the list entered at its last entry; the persistence on its row 0 (no "
                  "blue key), 3 and 4 (nothing); the mathematics on its places 8 and 9; a channel's rows 3 and 4; the display's "
                  "mode on a row it has not; the grid's last cell of CH2, its cell 12, a row that is no channel; level 2 of another "
                  "panel; an entry the list has not",
                  [sorted(v) for v in spots.values()] == [[10, 11, 12, 15], [10, 12], [10, 12, 15], [10], [10, 12, 14, 15], [10],
                                                          [10, 11, 12, 15], [10, 11, 12], [10], [10, 12, 14, 15], [10], [10], [10], [10]],
                  str(spots))
        stale = {}
        k.w8(PANEL_LEVEL, 1), k.w8(PANEL_WHICH, 5), k.w8(PANEL_ROW, 0)          # the bytes of a panel, in other modes
        for mode in (1, 2, 3, 0, 5):
            k.w8(SYSTEM_MODE, mode)
            stale[mode] = tuple(code for code in range(1, 256) if k.call(sym["key_refusal"], code) == 0)
        check("panels: those three bytes change nothing outside mode 9: each mode has its list with them as inside the trigger's panel",
              stale == {mode: KEY_LIST.get(mode, ()) for mode in (1, 2, 3, 0, 5)}, str(stale))
        k.w8(PANEL_LEVEL, 0), k.w8(PANEL_WHICH, 0), k.w8(PANEL_ROW, 0)
        openers = {}
        for mode in (1, 2, 3, 9):
            k.w8(SYSTEM_MODE, mode)
            openers[mode] = [code for code in (K_CH1, K_TRIGGER, K_CH2, K_OK_HELD) if k.call(sym["key_refusal"], code) == 0]
        k.w8(SYSTEM_MODE, 9), k.w8(PANEL_LEVEL, 1), k.w8(PANEL_WHICH, 3)
        openers["panel up"] = [code for code in (K_CH1, K_TRIGGER, K_CH2) if k.call(sym["key_refusal"], code) == 0]
        k.w8(PANEL_LEVEL, 0), k.w8(PANEL_WHICH, 0)
        check("panels: CH1, TRIGGER and CH2 are taken in the oscilloscope and in no other mode, not with a panel up either, and the blue "
              "key held in the generator alone%s" % ("" if key_panels else "; this image, built without the second list, takes none of them"),
              openers == ({1: [], 2: [K_CH1, K_TRIGGER, K_CH2], 3: [K_OK_HELD], 9: [], "panel up": []} if key_panels
                          else {1: [], 2: [], 3: [], 9: [], "panel up": []}), str(openers))
        said_names = fnlink.key_names(2, LISTS), fnlink.key_names(3, LISTS), fnlink.key_names(1, LISTS, b"", bytes(56), FEATURES3)
        check("panels, fnlink: the names `press` takes in the oscilloscope, the generator and the multimeter are the image's codes",
              all({fnlink.KEYS[n][0] for n in names} == set(KEY_LIST[mode]) for names, mode in zip(said_names[:2], (2, 3)))
              and {fnlink.KEYS[n][0] for n in said_names[2]} == set(KEY_LIST[1]), str(said_names))
        k.w8(SYSTEM_MODE, 2)
        k.w8(PANEL_LEVEL, 3)                     # mode 9 at a level its menu has not, as above

        def arm(code, tick=None, quiet=30, check_byte=None):
            """An order as the request leaves it, with the keyboard quiet for `quiet` scans."""
            k.w32(KEY_TICK, k.r32(X_TICK_COUNT) if tick is None else tick)
            k.w8(KEY_RESULT, K_WAITING)
            k.w8(KEY_QUIET, quiet)
            k.w8(KEY_CHECK, (~code & 0xFF) if check_byte is None else check_byte)
            k.w8(KEY_CODE, code)

        def hook(physical=0):
            """link_key_scan() as the stub calls it: (what the scan goes on with, the order's result, whether one is still stored)."""
            out = k.call(sym["link_key_scan"], physical)
            return out, k.r8(KEY_RESULT), k.r8(KEY_CODE)

        wrong = []
        for mode in range(256):
            k.w8(SYSTEM_MODE, mode)
            for code in range(1, 256):
                arm(code)
                got = hook()
                want = (code, K_SENT, 0) if allowed(mode, code) else (0, K_NOT_LISTED, 0)
                if got != want:
                    wrong.append((mode, code, got))
        check("keys: the scan's hook, with an order of each of the 255 codes stored in each of the 256 modes and everything else in its "
              "favour, hands over the %d pairs of the list and drops every other" % n_listed, not wrong, str(wrong[:6]))
        k.w8(SYSTEM_MODE, 2)
        k.w8(PANEL_LEVEL, 0)

        # -- each condition on its own
        k.w32(N_KEYS, 0)
        arm(11)
        sent_once = (hook(), k.r32(N_KEYS), k.r8(KEY_QUIET), hook(), k.r32(N_KEYS))
        check("keys: an order is handed over once: the count goes up by one, the quiet scans start again, and the next scan has nothing",
              sent_once == ((11, K_SENT, 0), 1, 0, (0, K_SENT, 0), 1), str(sent_once))
        arm(11)
        with_key = hook(physical=4)
        check("keys: with a key of the keyboard in this scan the scan goes on with that key and the order waits",
              with_key == (4, K_WAITING, 11) and k.r8(KEY_QUIET) == 0, str(with_key))
        waits = {}
        arm(11, quiet=29)
        waits["29 quiet scans"] = hook()                     # this scan is the 30th: it goes
        arm(11, quiet=28)
        waits["28 quiet scans"] = hook()
        arm(11)
        k.mu.mem_write(KEY_BITMAP_AT, b"\x08\x00")
        waits["a key down"] = hook() + (k.r8(KEY_QUIET),)
        k.mu.mem_write(KEY_BITMAP_AT, b"\x00\x00")
        arm(11)
        k.w32(FAKE_QUEUE + 0x38, 1)
        waits["a key in the queue"] = hook()
        k.w32(FAKE_QUEUE + 0x38, 0)
        k.w32(FAKE_QUEUE + 0x24, 0)
        waits["the key task not waiting"] = hook()
        k.w32(FAKE_QUEUE + 0x24, 2)
        waits["two tasks waiting"] = hook()
        k.w32(FAKE_QUEUE + 0x24, 1)
        waits["and then"] = hook()
        check("keys: the order goes at the 30th scan with no key and not at the 29th; it waits while a key is down (and the count of "
              "quiet scans starts again), while the queue has something in it, and unless exactly one task waits on the queue",
              waits == {"29 quiet scans": (11, K_SENT, 0), "28 quiet scans": (0, K_WAITING, 11), "a key down": (0, K_WAITING, 11, 0),
                        "a key in the queue": (0, K_WAITING, 11), "the key task not waiting": (0, K_WAITING, 11),
                        "two tasks waiting": (0, K_WAITING, 11), "and then": (11, K_SENT, 0)}, str(waits))
        now = k.r32(X_TICK_COUNT)
        ages = {}
        for label, tick in (("1000 ticks old", now - 1000), ("1001 ticks old", now - 1001), ("from 3 ticks ahead", now + 3),
                            ("from before a reset", now + 500000)):
            arm(11, tick=tick)
            ages[label] = hook()
        k.w32(X_TICK_COUNT, 5)
        arm(11, tick=0xFFFFFFF0)
        ages["across the wrap of the tick"] = hook()
        k.w32(X_TICK_COUNT, now)
        arm(11, quiet=0, tick=now - 1001)
        ages["old, with the keyboard in use"] = hook(physical=3)
        check("keys: an order goes up to 1000 ticks after it was stored and is dropped as expired at 1001, even with a key in the scan; "
              "one whose tick is ahead of the clock, as one left in RAM from before a reset would be, is dropped; the two ticks are "
              "compared modulo 2^32 (what the ticks of a boot and of the wrap do, run for real, is further down)",
              ages == {"1000 ticks old": (11, K_SENT, 0), "1001 ticks old": (0, K_EXPIRED, 0), "from 3 ticks ahead": (0, K_EXPIRED, 0),
                       "from before a reset": (0, K_EXPIRED, 0), "across the wrap of the tick": (11, K_SENT, 0),
                       "old, with the keyboard in use": (3, K_EXPIRED, 0)}, str(ages))
        flips = []
        for bit in range(8):
            arm(11, check_byte=(~11 & 0xFF) ^ (1 << bit))
            flips.append(hook())
            k.w8(KEY_CODE, 0)
            arm(11 ^ (1 << bit), check_byte=~11 & 0xFF)
            flips.append(hook())
        k.w32(LINK_RAM, k.r32(LINK_RAM) ^ 1)
        arm(11)
        no_magic = hook() + (k.r8(KEY_QUIET),)
        k.w32(LINK_RAM, k.r32(LINK_RAM) ^ 1)
        ours = k.r32(UDEV + 4)
        k.w32(UDEV + 4, 0x08046708)
        not_ours = hook()
        k.w32(UDEV + 4, ours)
        check("keys: a code and its complement that differ in any one bit send nothing and the order is dropped; without the state's "
              "magic the hook touches nothing; with the bus not the link's the order is dropped",
              flips == [(0, K_EXPIRED, 0)] * 16 and no_magic == (0, K_WAITING, 11, 30) and not_ours == (0, K_EXPIRED, 0),
              "%s %s %s" % (flips[:3], no_magic, not_ours))
        busy = {}
        for off, values in ((0x2F, (1, 0x80)), (0x30, (1,)), (0x33, (1,)), (0xF2C, (0xFF, 1)), (0xE10, (1, 2, 3, 0xFF))):
            for v in values:
                k.w8(STATE_BASE + off, v)
                arm(11)
                busy[(off, v)] = (k.call(sym["key_refusal"], 11),) + hook()
                k.w8(STATE_BASE + off, 0)
        check("keys: with any of the four flags stock's key task goes by up, or a capture being saved, an order is refused as busy, by "
              "the request and by the scan", all(v == (K_BUSY, 0, K_BUSY, 0) for v in busy.values()) and len(busy) == 10, str(busy))

        # -- the multimeter: the two looks
        def fbits(x):
            return struct.unpack("<I", struct.pack("<f", x))[0]

        ONE = fbits(1.0)
        FN_KEYS = (2, 13, 14)                    # AUTO, left, right

        class Looks:
            """The rule of volts_watch() and of key_refusal() for the multimeter, written again from
            its description in link.c: what the image's state has to be after each scan."""

            def __init__(self):
                self.dc = self.ac = self.fn = self.run = self.got = self.idle = self.seen = self.tick = 0

            def scan(self, tick, frames, mode, position, measured, shown, hold, unit, bits, relative=0):
                if (tick - self.tick) & 0xFFFFFFFF > GAP_TICKS:
                    self.dc = self.ac = self.fn = self.run = self.got = 0
                    self.idle = 255
                self.tick = tick
                fresh = (frames - self.seen) & 0xFF
                self.seen = frames
                self.idle = 0 if fresh else min(255, self.idle + 1)
                self.dc, self.ac = max(0, self.dc - 1), max(0, self.ac - 1)
                if mode != 1 or position != 1 or measured not in (1, 2):
                    self.dc = self.ac = self.fn = self.run = self.got = 0
                    return
                if measured != self.fn:
                    self.fn, self.run, self.got = measured, 0, 0
                if shown or hold or relative or unit != 1 or (bits & 0x7FFFFFFF) >= ONE or self.idle > IDLE_SCANS:
                    self.run = self.got = 0
                    return
                if self.run:
                    self.got = min(255, self.got + fresh)
                self.run = min(LOOK_SCANS, self.run + 1)
                if self.run >= LOOK_SCANS and self.got >= LOOK_FRAMES:
                    if measured == 1:
                        self.dc = VALID_SCANS
                    else:
                        self.ac = VALID_SCANS

            def refusal(self, code, mode, position, measured):
                if mode != 1:
                    return 0
                if position > 7:
                    return K_BUSY
                if position == 5 and code == 13:
                    return K_LOOK
                if position == 1 and code in FN_KEYS:
                    if not self.dc or not self.ac:
                        return K_LOOK
                    if self.fn != measured or self.run < NOW_SCANS or not self.got:
                        return K_WAITING
                return 0

            def fields(self):
                return (self.dc, self.ac, self.fn, self.run, self.got, self.idle, self.seen, self.tick)

        def volts_fields():
            return (k.r16(VOLTS_DC), k.r16(VOLTS_AC), k.r8(VOLTS_FN), k.r8(VOLTS_RUN), k.r8(VOLTS_GOT), k.r8(VOLTS_IDLE),
                    k.r8(VOLTS_SEEN), k.r32(VOLTS_TICK))

        def said_by_history(history, n, function):
            """Whether the scans up to the n-th, as they were, hold what the rule asks for a look of
            `function` still counting at n. Worked out from the record alone, not from any counter:
            a stretch of scans in the voltage entry on that function, each with a number under 1 V,
            in volts, not held, not relative, no more than half a second from a frame, 150 of them or more with 6
            frames or more arriving after its first scan, ending less than 400 scans back, and since
            then no scan out of the voltage entry and no gap."""
            def quiet(i, f):
                h = history[i]
                return (h["mode"] == 1 and h["position"] == 1 and h["measured"] == f and not h["shown"] and not h["hold"]
                        and not h["relative"] and h["unit"] == 1 and (h["bits"] & 0x7FFFFFFF) < ONE and h["idle"] <= IDLE_SCANS)
            i = n
            while i >= 0 and n - i < VALID_SCANS:
                h = history[i]
                if h["mode"] != 1 or h["position"] != 1 or h["measured"] not in (1, 2):
                    return False                 # out of the voltage entry since: nothing kept
                if quiet(i, function):
                    start, frames = i, 0         # the stretch that ends at i
                    while start > 0 and not history[start]["gap"] and quiet(start - 1, function):
                        frames += history[start]["fresh"]
                        start -= 1
                    if i - start + 1 >= LOOK_SCANS and frames >= LOOK_FRAMES:
                        return True
                if h["gap"]:
                    return False
                i -= 1
            return False

        def now_by_history(history, n):
            """... and for the last 200 ms: 20 scans or more on the function of the n-th, quiet, with a frame."""
            f = history[n]["measured"]
            q = lambda h: (h["mode"] == 1 and h["position"] == 1 and h["measured"] == f and not h["shown"] and not h["hold"]
                           and not h["relative"] and h["unit"] == 1 and (h["bits"] & 0x7FFFFFFF) < ONE and h["idle"] <= IDLE_SCANS)
            if not q(history[n]):
                return False
            start, frames = n, 0
            while start > 0 and not history[start]["gap"] and q(history[start - 1]):
                frames += history[start]["fresh"]
                start -= 1
            return n - start + 1 >= NOW_SCANS and frames >= 1

        def looks_run(seed, scans, calm=False):
            """`scans` scans of a multimeter whose screen, function, frames and clock change at random,
            the image against the rule after every one. Returns what went wrong and what was seen.
            `calm` is leads mostly on nothing and a host going between DC and AC: looks get made, and
            what is met is their edges (the 150th scan, the sixth frame, the 400th scan after)."""
            rng = random.Random(seed)
            kv = Keyboard(image, 1)
            nonlocal k
            k = kv.e
            k.audit = False
            model, history, wrong = Looks(), [], []
            seen = {"looks": 0, "go": 0, "look": 0, "not yet": 0, "resets": 0, "both": 0}
            st = {"mode": 1, "position": 1, "measured": 1, "shown": 0, "hold": 0, "relative": 0, "unit": 1, "bits": 0}
            tick, frames, since, period, idle = k.r32(X_TICK_COUNT), 0, 0, 17, 0
            quiet_bits = (0, fbits(0.0003), fbits(0.0151), fbits(-0.4), fbits(0.9999), ONE - 1, 0x80000000, 1)
            loud_bits = (ONE, fbits(-1.0), fbits(1.0518), fbits(9.19), fbits(230.0), fbits(151.0), 0x7F800000, 0x7FC00000, 0xFFC00000)
            left = 0
            for n in range(scans):
                if left == 0 and calm:
                    left = rng.choice((19, 20, 21, 140, 149, 150, 151, 152, 160, 200, 249, 250, 251, 399, 400, 401))
                    what = rng.random()
                    if what < 0.55:
                        st["measured"] = 3 - st["measured"] if st["measured"] in (1, 2) else 1
                    elif what < 0.70:
                        st["bits"] = rng.choice(quiet_bits)
                    elif what < 0.76:
                        st["bits"] = rng.choice(loud_bits)
                        left = rng.choice((1, 2, 17))
                    elif what < 0.86:
                        period = rng.choice((17, 16, 24, 25, 26, 27, 30, 50, 51))
                    elif what < 0.88:
                        st["hold"], left = 1 - st["hold"], rng.choice((1, 30))
                    elif what < 0.90:
                        st["relative"], left = 1 - st["relative"], rng.choice((1, 30))
                    elif what < 0.93:
                        st["position"], left = rng.choice((0, 2)), 1
                    elif what < 0.96:
                        tick = (tick + rng.choice((90, 91))) & 0xFFFFFFFF       # a scan 100 ticks after the one before, or 101
                    else:
                        st.update(mode=1, position=1, shown=0, hold=0, relative=0, unit=1, bits=rng.choice(quiet_bits))
                        period = 17
                elif left == 0:
                    left = rng.choice((1, 3, 20, 60, 149, 150, 151, 170, 250, 420, 600))
                    what = rng.random()
                    if what < 0.30:
                        st["measured"] = 3 - st["measured"] if st["measured"] in (1, 2) else rng.choice((1, 2))
                    elif what < 0.50:
                        st["bits"] = rng.choice(quiet_bits + loud_bits)
                    elif what < 0.56:
                        st["shown"] = rng.choice((0, 0, 1, 2, 3))
                    elif what < 0.58:
                        st["hold"] = rng.choice((0, 0, 1))
                    elif what < 0.60:
                        st["relative"] = rng.choice((0, 0, 1))
                    elif what < 0.64:
                        st["unit"] = rng.choice((1, 1, 2, 0xFF))
                    elif what < 0.70:
                        st["position"] = rng.choice((1, 1, 1, 0, 2, 5, 8))
                    elif what < 0.74:
                        st["mode"] = rng.choice((1, 1, 2, 3))
                    elif what < 0.78:
                        st["measured"] = rng.choice((0, 1, 2, 5))
                    elif what < 0.84:
                        period = rng.choice((17, 17, 16, 40, 51, 52, 0))        # 0: the chip says nothing
                    elif what < 0.88:
                        tick = (tick + rng.choice((90, 91, 92, 100, 5000, 0x80000000, -tick & 0xFFFFFFFF))) & 0xFFFFFFFF
                    else:
                        st.update(mode=1, position=1, shown=0, hold=0, relative=0, unit=1, bits=rng.choice(quiet_bits))
                        period = 17
                left -= 1
                tick = (tick + 10) & 0xFFFFFFFF
                since += 1
                fresh = 0
                if period and since >= period:
                    fresh, since = rng.choice((1, 1, 1, 2)), 0
                    frames = (frames + fresh) & 0xFF
                bits = st["bits"]
                if (bits & 0x7FFFFFFF) < ONE and bits not in (0, 0x80000000) and rng.random() < 0.004:
                    bits = fbits(151.0)          # the count before its decimal point, for one scan
                    seen["resets"] += 1
                gap = (tick - model.tick) & 0xFFFFFFFF > GAP_TICKS
                idle = 255 if gap and not fresh else 0 if fresh else min(255, idle + 1)
                k.w32(X_TICK_COUNT, tick)
                k.w8(VOLTS_FRAMES, frames)
                k.w8(SYSTEM_MODE, st["mode"])
                k.w8(METER_POSITION, st["position"])
                k.w8(METER_MEASURED, st["measured"])
                k.w8(METER_SHOWN, st["shown"])
                k.w8(METER_HOLD, st["hold"])
                k.w8(METER_RELATIVE, st["relative"])
                k.w8(METER_UNIT, st["unit"])
                k.w32(METER_VALUE, bits)
                k.call(sym["link_key_scan"], 0)
                model.scan(tick, frames, st["mode"], st["position"], st["measured"], st["shown"], st["hold"], st["unit"], bits, st["relative"])
                history.append(dict(st, bits=bits, fresh=fresh, gap=gap, idle=idle))
                if volts_fields() != model.fields():
                    wrong.append(("fields", n, volts_fields(), model.fields()))
                    break
                seen["looks"] += (model.dc == VALID_SCANS) + (model.ac == VALID_SCANS)
                seen["both"] += bool(model.dc and model.ac)
                if st["mode"] == 1:
                    for code in (2, 13, 14, 4, 15):
                        got = k.call(sym["key_refusal"], code)
                        want = model.refusal(code, 1, st["position"], st["measured"])
                        if got != want:
                            wrong.append(("refusal", n, code, got, want))
                        if st["position"] == 1 and code in FN_KEYS:
                            seen[{0: "go", K_LOOK: "look", K_WAITING: "not yet"}.get(got, "go")] += 1
                            by_record = (said_by_history(history, n, 1) and said_by_history(history, n, 2) and now_by_history(history, n))
                            if (got == 0) != by_record:
                                wrong.append(("record", n, code, got, by_record))
                    if wrong:
                        break
            return wrong, seen

        # -- each entry of the menu, each key, each state of the looks
        kb = Keyboard(image, 1)
        k = kb.e
        k.audit = False

        def meter(position=1, measured=1, value=0.0, shown=0, unit=1, hold=0, bits=None):
            k.w8(METER_RELATIVE, 0)
            k.w8(METER_POSITION, position)
            k.w8(METER_MEASURED, measured)
            k.w32(METER_VALUE, fbits(value) if bits is None else bits)
            k.w8(METER_SHOWN, shown)
            k.w8(METER_UNIT, unit)
            k.w8(METER_HOLD, hold)

        def looks(dc=0, ac=0, fn=0, run=0, got=0):
            k.w16(VOLTS_DC, dc)
            k.w16(VOLTS_AC, ac)
            k.w8(VOLTS_FN, fn)
            k.w8(VOLTS_RUN, run)
            k.w8(VOLTS_GOT, got)

        wrong, n_cases, counts = [], 0, {0: 0, K_LOOK: 0, K_WAITING: 0, K_BUSY: 0}
        for code in KEY_LIST[1]:
            for position in range(10):
                for measured in (0, 1, 2, 3, 5):
                    for dc in (0, 1, 400):
                        for ac in (0, 1, 400):
                            for fn in (0, 1, 2):
                                for run in (0, 19, 20, 150):
                                    for got in (0, 1, 6):
                                        meter(position=position, measured=measured, value=230.0)
                                        looks(dc, ac, fn, run, got)
                                        got_r = k.call(sym["key_refusal"], code)
                                        if position > 7:
                                            want = K_BUSY
                                        elif position == 5 and code == 13:
                                            want = K_LOOK
                                        elif position == 1 and code in FN_KEYS:
                                            want = (K_LOOK if not dc or not ac
                                                    else K_WAITING if fn != measured or run < 20 or not got else 0)
                                        else:
                                            want = 0
                                        n_cases += 1
                                        counts[want] += 1
                                        if got_r != want:
                                            wrong.append((code, position, measured, dc, ac, fn, run, got, got_r))
        check("keys, multimeter: key_refusal() over %d states (each key of the list, entries 0 to 9 of the menu, what is measured, "
              "each look none, in its last scan or fresh, the function watched, the run at 0, 19, 20 and 150 scans, 0, 1 or 6 frames): "
              "in the voltage entry AUTO, left and right want both looks (%d refused) and then 20 quiet scans of the function it is "
              "on with a frame (%d not yet); left in the temperature entry is always refused; beyond entry 7 everything is (%d); the "
              "rest go (%d), whatever number the screen has"
              % (n_cases, counts[K_LOOK], counts[K_WAITING], counts[K_BUSY], counts[0]),
              not wrong and all(counts.values()), str(wrong[:4]))
        looks()
        meter(position=0)

        # -- a restart. The link's state is set up when its magic is missing and not at every boot: on the unit the
        # RAM kept it through a power-off while the tick count started again (2026-12-09). An order and the two looks
        # are ended by the scan comparing ticks, which cannot tell when the new boot's first scan comes at a tick count
        # at or just past the one they were stored at. link_tick() says that a boot is young (key_boot), and the first
        # scan to find it said forgets them.
        KEY_BOOT, STORED_AT = LINK_RAM + 0xA58, 20000

        def before_restart(kb, order=4):
            """The multimeter in DC volts showing 0 V, both looks counting with their run behind them, and an order
            of MOVE waiting, all of the tick STORED_AT; then the tick count at 0, as a restart leaves it."""
            e = kb.e
            e.w32(X_TICK_COUNT, STORED_AT)
            e.w8(METER_RELATIVE, 0), e.w8(METER_POSITION, 1), e.w8(METER_MEASURED, 1), e.w32(METER_VALUE, 0)
            e.w8(METER_SHOWN, 0), e.w8(METER_UNIT, 1), e.w8(METER_HOLD, 0)
            e.w16(VOLTS_DC, 300), e.w16(VOLTS_AC, 300), e.w8(VOLTS_FN, 1), e.w8(VOLTS_RUN, LOOK_SCANS), e.w8(VOLTS_GOT, 10)
            e.w8(VOLTS_IDLE, 0), e.w8(VOLTS_SEEN, e.r8(VOLTS_FRAMES)), e.w32(VOLTS_TICK, STORED_AT)
            if order:
                e.w32(KEY_TICK, STORED_AT), e.w8(KEY_RESULT, K_WAITING), e.w8(KEY_QUIET, 30)
                e.w8(KEY_CHECK, ~order & 0xFF), e.w8(KEY_CODE, order)
            e.w8(KEY_BOOT, 0)
            e.w32(X_TICK_COUNT, 0)

        def first_scan(kb, at):
            """The scan's hook with the tick count at `at`: (what the scan goes on with, the order's result, whether
            one is still stored, the two looks, the run and its frames, the flag after)."""
            e = kb.e
            e.w32(X_TICK_COUNT, at)
            out = e.call(sym["link_key_scan"], 0)
            return (out, e.r8(KEY_RESULT), e.r8(KEY_CODE), e.r16(VOLTS_DC), e.r16(VOLTS_AC), e.r8(VOLTS_RUN), e.r8(VOLTS_GOT), e.r8(KEY_BOOT))

        def restarted_scan(ticks, at=STORED_AT + 10):
            kb = Keyboard(image, 1)
            kb.e.audit = False
            before_restart(kb)
            kb.e.tick(ticks)
            return first_scan(kb, at)

        again = {n: restarted_scan(n) for n in (0, 1, 500)}
        check("keys, a restart with the state kept and the new boot's first scan 10 ticks past the tick an order and the two looks "
              "were stored at: after one tick of the new boot, or 500, the order is dropped as expired, both looks are gone and the "
              "run starts again; with no tick run, the control, the scan could not tell: MOVE would be sent and the looks stand",
              again[0] == (4, K_SENT, 0, VALID_SCANS, 299, LOOK_SCANS, 10, 0) and again[1] == again[500] == (0, K_EXPIRED, 0, 0, 0, 0, 0, 0),
              str(again))
        later = {at: restarted_scan(1, at)[:5] for at in (10, STORED_AT, STORED_AT + 100, STORED_AT + 1000, 5000000)}
        check("keys, a restart: and so at whatever tick count that first scan comes, before the stored tick, at it or long after",
              all(v == (0, K_EXPIRED, 0, 0, 0) for v in later.values()), str(later))

        def boot_flag(count, mode=1):
            """The flag after the SysTick handler has run once with the tick count at `count`."""
            kb = Keyboard(image, 1)
            kb.e.w8(SYSTEM_MODE, mode)
            kb.e.w8(KEY_BOOT, 0)
            kb.e.w32(X_TICK_COUNT, (count - 1) & 0xFFFFFFFF)
            kb.e.tick(1)
            return kb.e.r8(KEY_BOOT)

        edge = {c: boot_flag(c) for c in (0, 1, BOOT_HOLDOFF - 1, BOOT_HOLDOFF, BOOT_HOLDOFF + 1, 10000, 0xFFFFFFFF)}
        modes = {m: (boot_flag(1, m), boot_flag(BOOT_HOLDOFF, m)) for m in (0, 2, 3, 4, 5, 7, 9)}
        check("keys, a restart: the boot is said young at every tick under %d and at none from there on, in every mode, the ones "
              "where the link lets go of the bus too" % BOOT_HOLDOFF,
              edge == {0: 1, 1: 1, BOOT_HOLDOFF - 1: 1, BOOT_HOLDOFF: 0, BOOT_HOLDOFF + 1: 0, 10000: 0, 0xFFFFFFFF: 0}
              and all(v == (1, 0) for v in modes.values()), "%s %s" % (edge, modes))

        def scans_ticking(kb, scans, frame_every=5):
            """Scans with the ticks between them run for real, as on the unit: the SysTick handler ten times, then
            stock's scan; a data frame of the meter chip every `frame_every` scans. The scan number at which a look
            in DC was first standing after one, or None."""
            first = None
            for i in range(scans):
                kb.scans += 1
                kb.e.tick(10)
                if frame_every and i % frame_every == 0:
                    kb.e.w8(VOLTS_FRAMES, (kb.e.r8(VOLTS_FRAMES) + 1) & 0xFF)
                kb.e.call(SCAN)
                if first is None and kb.e.r16(VOLTS_DC):
                    first = i + 1
            return first

        kb = Keyboard(image, 1)
        kb.e.audit = False
        before_restart(kb)
        first = scans_ticking(kb, 1)
        at_first = (kb.e.r32(X_TICK_COUNT), kb.e.r8(KEY_RESULT), kb.e.r8(KEY_CODE), kb.e.r16(VOLTS_DC), kb.e.r16(VOLTS_AC), kb.codes())
        young = scans_ticking(kb, BOOT_HOLDOFF // 10 - 2)                 # up to tick 2990, a frame every 5 scans, 0 V all along
        in_holdoff = (kb.e.r32(X_TICK_COUNT), young, kb.e.r16(VOLTS_DC), kb.e.r8(VOLTS_RUN))
        made = scans_ticking(kb, LOOK_SCANS + 20)
        kb.e.w32(KEY_TICK, kb.e.r32(X_TICK_COUNT)), kb.e.w8(KEY_RESULT, K_WAITING), kb.e.w8(KEY_QUIET, 30)
        kb.e.w8(KEY_CHECK, ~4 & 0xFF), kb.e.w8(KEY_CODE, 4)
        scans_ticking(kb, 1)
        after = (kb.e.r8(KEY_BOOT), kb.e.r8(KEY_RESULT), kb.codes())
        check("keys, a restart with the ticks run between the scans: the new boot's first scan, at tick 10, drops the order from "
              "before and both looks, and nothing is sent; no look is made while the boot is young, with the screen at 0 V and "
              "the frames coming all along; one is made at the %dth scan counting the one that follows tick %d, the run of a "
              "look; and an order of MOVE given then goes" % (LOOK_SCANS, BOOT_HOLDOFF - 1),
              first is None and at_first == (10, K_EXPIRED, 0, 0, 0, []) and in_holdoff == (BOOT_HOLDOFF - 10, None, 0, 0)
              and made == LOOK_SCANS and after == (0, K_SENT, [4]), "%s %s %s %s" % (at_first, in_holdoff, made, after))

        kb = Keyboard(image, 1)
        kb.e.audit = False
        before_restart(kb, order=0)
        kb.e.w32(VOLTS_TICK, 0xFFFFFFFF - 5), kb.e.w32(X_TICK_COUNT, 0xFFFFFFFF - 5)      # the last scan 5 ticks before the wrap
        kb.e.w32(KEY_TICK, 0xFFFFFFFF - 5), kb.e.w8(KEY_RESULT, K_WAITING), kb.e.w8(KEY_QUIET, 0)
        kb.e.w8(KEY_CHECK, ~4 & 0xFF), kb.e.w8(KEY_CODE, 4)                               # an order given then, the keyboard just used
        scans_ticking(kb, 1)
        wrapped = (kb.e.r32(X_TICK_COUNT), kb.e.r8(KEY_RESULT), kb.e.r8(KEY_CODE), kb.e.r16(VOLTS_DC), kb.e.r16(VOLTS_AC), kb.codes())
        check("keys, with the ticks run across the wrap of the tick count, every 49.7 days: the count is under %d again, and an "
              "order waiting and the looks are dropped as at a restart" % BOOT_HOLDOFF,
              wrapped == (4, K_EXPIRED, 0, 0, 0, []), str(wrapped))

        # -- stock's own handlers say which keys lead where: the rule guards every way into the source
        def lands(code, position, variant):
            h = make(image, ram)
            for routine in (KEY_SEND, 0x080423A8, 0x080421D8, 0x08041C38, 0x0804178C, 0x08041610):
                h.stub(routine, lambda emu: 1)
            h.mu.mem_write(0xE000ED88, struct.pack("<I", 0xF << 20))
            h.w8(SYSTEM_MODE, 1)
            h.w8(METER_POSITION, position)
            h.w8(METER_MEASURED, 0x55)
            h.w8(0x2000102E, variant)
            entry = struct.unpack_from("<I", stock, KEY_TABLE - 0x08007000 + 4 * (code - 1))[0]
            h.call(entry & ~1, limit=3000000)
            return h.r8(METER_POSITION), h.r8(METER_MEASURED)

        way = {(code, p): lands(code, p, 1) for code in (2, 4, 13, 14, 15) for p in range(8)}
        SOURCE = (2, 3, 4)                       # continuity and diode, resistance, capacitance
        into_source = sorted((code, p) for (code, p), (to, _) in way.items() if to in SOURCE and p not in SOURCE)
        into_auto = sorted((code, p) for (code, p), (to, _) in way.items() if to == 0 and p != 0)
        check("keys, multimeter: stock's handlers, each run from each entry of the menu: right goes one entry on and left one back, "
              "round the eight; AUTO goes to Automatic from all; MOVE and the blue key stay in the entry. So the keys that take the "
              "multimeter into continuity, resistance or capacitance from outside the three are right in the voltage entry and left "
              "in the temperature entry, and no other, and the first is refused without the looks and the second always",
              all(way[(14, p)][0] == (p + 1) % 8 and way[(13, p)][0] == (p - 1) % 8 and way[(2, p)][0] == 0
                  and way[(4, p)][0] == p and way[(15, p)][0] == p for p in range(8))
              and into_source == [(13, 5), (14, 1)]
              and into_auto == [(2, p) for p in range(1, 8)] + [(13, 1), (14, 7)]
              and way[(14, 0)][1] == 1 and way[(13, 2)][1] == 1 and way[(4, 1)][1] in (1, 2),
              "%s %s %s" % (into_source, into_auto, {key: v for key, v in way.items() if key[0] in (13, 14)}))

        # -- the whole of it: stock's scan, orders by request, frames through stock's USART handler
        f_dc = bytes.fromhex("5AA5E60BCA070A00820000FD")       # 0.0151 V, from the unit
        echo = bytes.fromhex("AA55050C000000AA0011")

        class Bench:
            """The instrument in its multimeter with a host attached: a scan every 10 ms, a frame of the
            meter chip every `period` scans through stock's USART2 handler and the link's own poll,
            and the handlers of MOVE, left and right as stock's were seen to act on the entry."""

            def __init__(self, position=1, measured=1, value=0.0):
                nonlocal k, kb
                self.kb = kb = Keyboard(image, 1)
                k = kb.e
                k.audit = False
                self.period, self.since, self.frame = 17, 0, f_dc
                self.record, self.idle = None, 255   # a list here, and every scan is written down in it
                self.volts = {1: value, 2: 0.0}  # what the leads would read in DC and in AC
                meter(position=position, measured=measured, value=value)
                kb.e.stub(KEY_SEND, self._send)

            def _send(self, emu):
                code = emu.mu.mem_read(emu.mu.reg_read(A.UC_ARM_REG_R1), 1)[0]
                self.kb.sent.append((self.kb.scans, code, 0, 0))
                position, measured = k.r8(METER_POSITION), k.r8(METER_MEASURED)
                if code == 4 and position == 1:
                    k.w8(METER_MEASURED, 3 - measured)   # the number stays: stock's handler does not touch it
                    self.since = -6              # the chip takes a while to answer in the new function
                elif code in (13, 14):
                    k.w8(METER_POSITION, (position + (1 if code == 14 else -1)) % 8)
                    k.w8(METER_MEASURED, 1 if k.r8(METER_POSITION) == 1 else 5)
                elif code == 2:
                    k.w8(METER_POSITION, 0)
                elif code == 15:
                    k.w8(METER_HOLD, 1 - k.r8(METER_HOLD))

            def run(self, scans):
                for _ in range(scans):
                    self.since += 1
                    fresh = 0
                    if self.period and self.since >= self.period:
                        self.since, fresh = 0, 1
                        feed_meter(k, self.frame)
                        if k.r8(METER_POSITION) == 1 and k.r8(METER_MEASURED) in (1, 2) and not k.r8(METER_HOLD):
                            k.w32(METER_VALUE, fbits(self.volts[k.r8(METER_MEASURED)]))
                    if self.record is not None:
                        self.idle = 0 if fresh else min(255, self.idle + 1)
                        self.record.append({"mode": k.r8(SYSTEM_MODE), "position": k.r8(METER_POSITION), "measured": k.r8(METER_MEASURED),
                                            "shown": k.r8(METER_SHOWN), "hold": k.r8(METER_HOLD), "relative": k.r8(METER_RELATIVE),
                                            "unit": k.r8(METER_UNIT), "bits": k.r32(METER_VALUE), "fresh": fresh,
                                            "gap": not self.record, "idle": self.idle, "scan": self.kb.scans + 1})
                    self.kb.scan()
                return self

            def until_frame(self):
                """Scans up to and with the one a frame comes in."""
                self.run(1)
                while self.since:
                    self.run(1)
                return self

            def order(self, code):
                self.seq = (getattr(self, "seq", 0x30) + 1) & 0xFF
                return self.kb.order(code, seq=self.seq)[9]

            def result(self):
                return self.kb.order(0)[9]

            def looks(self):
                rs = self.kb.order(0)
                return struct.unpack_from("<HHBBBB", rs, 16)

        b = Bench()
        frames0 = k.r8(VOLTS_FRAMES)
        feed_meter(k, f_dc)
        feed_meter(k, echo)
        feed_meter(k, bytes.fromhex("00FF5A00AA00"))
        feed_meter(k, f_dc, sof_every=2)
        check("keys, multimeter: the frames a look counts are the meter chip's data frames as stock's USART2 handler takes them in: "
              "two of them, an echo of a command and some noise count two", (k.r8(VOLTS_FRAMES) - frames0) & 0xFF == 2)

        b = Bench()
        story = {}
        story["right at once"] = b.order(14)
        b.run(16)
        story["before the first frame"] = b.looks()[3]
        b.run(1 + 148)                           # the scan of the first frame is the first of the run
        story["149 scans under 1 V in DC"] = b.looks()[:2]
        b.run(1)
        story["150 scans"] = b.looks()[:2]
        story["right with the DC look alone"] = b.order(14)
        story["MOVE"] = (b.order(4), b.run(40).result(), k.r8(METER_MEASURED))
        story["right 0.4 s into AC"] = b.order(14)
        b.run(108)
        story["1.47 s into AC"] = tuple(bool(x) for x in b.looks()[:2])
        b.run(4)
        story["1.51 s into AC"] = tuple(bool(x) for x in b.looks()[:2])
        story["right with both looks"] = (b.order(14), b.run(40).result(), k.r8(METER_POSITION), b.kb.codes())
        check("keys, multimeter, leads on nothing, with stock's scan run for real: right is refused for want of a look at first and "
              "with the DC look alone; no scan counts before the chip's first frame; the DC look is there at the 150th scan under "
              "1 V and not at the 149th, and counts for 400; MOVE goes, and the AC look is there 1.5 s later, with the six frames "
              "it needs; with both looks right goes, once, and the multimeter is in continuity",
              story == {"right at once": K_LOOK, "before the first frame": 0, "149 scans under 1 V in DC": (0, 0), "150 scans": (400, 0),
                        "right with the DC look alone": K_LOOK, "MOVE": (K_WAITING, K_SENT, 2), "right 0.4 s into AC": K_LOOK,
                        "1.47 s into AC": (True, False), "1.51 s into AC": (True, True),
                        "right with both looks": (K_WAITING, K_SENT, 2, [4, 14])}, str(story))

        slow = {}
        b = Bench()
        b.period = 26
        b.run(26 + 149)                          # 150 scans from the first frame, and five frames in them
        slow["a frame every 260 ms: 150 scans"] = b.looks()[:2] + (b.looks()[4],)
        b.run(6)
        slow["156 scans"] = b.looks()[:2]
        b.run(1)
        slow["the sixth frame"] = b.looks()[:2]
        b = Bench()
        b.period = 52
        b.run(700)
        slow["a frame every 520 ms, 7 s"] = b.looks()[:2]
        b = Bench()
        k.w8(METER_RELATIVE, 1)                  # as after PRM with 9 V on the leads: the screen says 0.000
        b.run(700)
        slow["relative, 7 s of 0.000 V"] = (b.looks()[:2], b.order(14))
        check("keys, multimeter: with a frame of the chip every 260 ms the look waits for the sixth; with one every 520 ms there is "
              "never one; with the reference of PRM on, when 0.000 on the screen can be any voltage, there is never one either",
              slow == {"a frame every 260 ms: 150 scans": (0, 0, 5), "156 scans": (0, 0), "the sixth frame": (400, 0),
                       "a frame every 520 ms, 7 s": (0, 0), "relative, 7 s of 0.000 V": ((0, 0), K_LOOK)}, str(slow))

        def attempt(dc_volts, ac_volts, key=14, first=1):
            """Leads on something that reads `dc_volts` in DC and `ac_volts` in AC: the DC look, MOVE, the
            AC look, and the key, each given all the time it could want. What the key's orders ended as."""
            b = Bench(measured=first, value=dc_volts if first == 1 else ac_volts)
            b.volts = {1: dc_volts, 2: ac_volts}
            ends = [b.order(key)]
            b.run(250)
            ends.append(b.order(key))
            b.order(4)
            b.run(300)
            ends.append(b.order(key))
            b.run(120)
            ends.append(b.result())
            first_sent, first_position = b.kb.codes().count(key), k.r8(METER_POSITION)
            b.order(4)
            b.run(300)
            ends.append(b.order(key))
            b.run(120)
            ends.append(b.result())
            return ends, b.kb.codes().count(key), k.r8(METER_POSITION), first_sent, first_position

        cases = {"the mains: 0 V DC, 230 V AC": attempt(0.0, 230.0), "a battery: 9 V DC, 0 V AC": attempt(9.0, 0.0),
                 "12 V DC with ripple: 12 V and 1.2 V": attempt(12.0, 1.2), "1 V exactly in AC": attempt(0.0, 1.0),
                 "-48 V DC": attempt(-48.0, 0.02), "the mains, starting in AC": attempt(0.0, 230.0, first=2),
                 "the mains, left": attempt(0.0, 230.0, key=13), "the mains, AUTO": attempt(0.0, 230.0, key=2),
                 "a battery, AUTO": attempt(9.0, 0.0, key=2)}
        check("keys, multimeter, leads on a voltage that one of the two functions does not see (%s): through the DC look, MOVE, "
              "the AC look and back, with all the time each could want, the key that leaves the voltage entry is refused for want "
              "of a look every time it is ordered, is never sent, and the multimeter stays in the voltage entry" % "; ".join(cases),
              all(ends == [K_LOOK] * 6 and sent == 0 and position == 1 for ends, sent, position, _, _ in cases.values()), str(cases))
        clear = {"0.9999 V DC and 0.9999 V AC": attempt(0.9999, 0.9999), "-0.5 V DC, 0.3 V AC": attempt(-0.5, 0.3)}
        check("keys, multimeter: the same with under 1 V in both: the key goes once the second look is there, once, to continuity",
              all(ends[:4] == [K_LOOK, K_LOOK, K_WAITING, K_SENT] and first_sent == 1 and first_position == 2
                  for ends, _, _, first_sent, first_position in clear.values()), str(clear))

        def after_looks():
            """Both looks made on quiet leads, the multimeter back on DC with 2 s of it."""
            b = Bench()
            b.run(200)
            b.order(4)
            b.run(260)
            b.order(4)
            b.run(160)                           # the DC look made again, the AC one with 241 scans left
            return b

        late = {}
        b = after_looks()
        late["both looks, back in DC"] = (b.looks()[:2], k.r8(METER_MEASURED))
        b.volts[1] = 5.0
        b.run(20)
        late["5 V appear: right"] = (b.order(14), b.run(99).result(), b.run(3).result(), b.kb.codes().count(14))
        b = after_looks()
        k.w32(METER_VALUE, fbits(151.0))
        late["the count before its point, for one scan: right"] = [b.order(14), b.run(1).result()]
        k.w32(METER_VALUE, 0)
        late["the count before its point, for one scan: right"] += [b.run(18).result(), b.run(3).result(), b.kb.codes().count(14)]
        b = after_looks()
        k.w8(METER_HOLD, 1)
        late["HOLD: right"] = (b.order(14), b.run(104).result(), b.kb.codes().count(14))
        b = after_looks()
        k.w8(METER_RELATIVE, 1)
        late["the reference of PRM on: right"] = (b.order(14), b.run(104).result(), b.kb.codes().count(14))
        b = after_looks().until_frame()
        b.period = 0
        b.run(49)
        late["no frame for 0.49 s: right"] = (b.order(14), b.run(3).result(), b.kb.codes().count(14))
        b = after_looks().until_frame()
        b.period = 0
        b.run(52)
        late["no frame for 0.52 s: right"] = (b.order(14), b.run(104).result(), b.kb.codes().count(14))
        b = after_looks()
        b.run(239)
        late["with 2 scans left of the AC look: right"] = (b.looks()[1], b.order(14), b.run(3).result())
        b = after_looks()
        b.run(241)
        late["4 s after the AC look: right"] = (b.looks()[1], b.order(14))
        b = after_looks()
        k.w8(METER_POSITION, 0)
        b.run(1)
        k.w8(METER_POSITION, 1)
        b.run(30)
        late["out of the voltage entry for one scan: right"] = (b.looks()[:2], b.order(14))
        b = after_looks()
        k.w8(SYSTEM_MODE, 3)
        b.run(1)
        k.w8(SYSTEM_MODE, 1)
        b.run(30)
        late["out of the multimeter for one scan: right"] = (b.looks()[:2], b.order(14))
        b = after_looks()
        k.w32(X_TICK_COUNT, 700)                 # the RAM of the link outlives a reset; the tick does not
        b.run(30)
        late["a reset: right"] = (b.looks()[:2], b.order(14))
        b = after_looks()
        k.w32(X_TICK_COUNT, k.r32(X_TICK_COUNT) + 91)
        b.run(30)
        late["no scan for 101 ms: right"] = (b.looks()[:2], b.order(14))
        b = after_looks()
        k.w32(X_TICK_COUNT, k.r32(X_TICK_COUNT) + 90)
        b.run(30)
        late["no scan for 100 ms: right"] = (tuple(bool(x) for x in b.looks()[:2]), b.order(14), b.run(3).result())
        check("keys, multimeter, with both looks made: " + "; ".join(late),
              late == {"both looks, back in DC": ((400, 241), 1),
                       "5 V appear: right": (K_WAITING, K_WAITING, K_VOLTAGE, 0),
                       "the count before its point, for one scan: right": [K_WAITING, K_WAITING, K_WAITING, K_SENT, 1],
                       "HOLD: right": (K_WAITING, K_VOLTAGE, 0),
                       "the reference of PRM on: right": (K_WAITING, K_VOLTAGE, 0),
                       "no frame for 0.49 s: right": (K_WAITING, K_SENT, 1),
                       "no frame for 0.52 s: right": (K_WAITING, K_VOLTAGE, 0),
                       "with 2 scans left of the AC look: right": (2, K_WAITING, K_SENT),
                       "4 s after the AC look: right": (0, K_LOOK),
                       "out of the voltage entry for one scan: right": ((0, 0), K_LOOK),
                       "out of the multimeter for one scan: right": ((0, 0), K_LOOK),
                       "a reset: right": ((0, 0), K_LOOK), "no scan for 101 ms: right": ((0, 0), K_LOOK),
                       "no scan for 100 ms: right": ((True, True), K_WAITING, K_SENT)}, str(late))

        def soak(seed, scans):
            """A host that orders the multimeter's keys at random while what the leads are on changes at
            random: orders by request, stock's scan, frames through stock's USART handler. Every key
            sent from the voltage entry that wants the looks is held against the record of the scans."""
            rng = random.Random(seed)
            b = Bench()
            b.record = []
            wrong, sent, asked = [], {2: 0, 13: 0, 14: 0}, 0
            quiet, loud = (0.0, 0.004, -0.3, 0.9999), (1.0, 5.0, -12.0, 230.0)
            n_sent = 0

            def go(scans):
                """`scans` scans, the leads changing what they are on now and then."""
                while scans > 0:
                    step = min(scans, rng.choice((1, 7, 20, 60)))
                    b.run(step)
                    scans -= step
                    what = rng.random()
                    if what < 0.02:
                        b.volts[rng.choice((1, 2))] = rng.choice(loud)
                    elif what < 0.22:
                        b.volts[rng.choice((1, 2))] = rng.choice(quiet)
                    elif what < 0.23:
                        b.period = rng.choice((17, 17, 17, 30, 60))

            def order(code):
                nonlocal asked
                b.order(code)
                asked += 1

            while b.kb.scans < scans:
                if k.r8(METER_POSITION) != 1 and rng.random() < 0.7:
                    k.w8(METER_POSITION, 1)      # somebody at the keyboard, back to the voltage entry
                    k.w8(METER_MEASURED, 1)
                if rng.random() < 0.75:          # a host that does it as it should, give or take
                    go(rng.choice((140, 150, 170, 220, 260)))
                    order(4)
                    go(rng.choice((140, 152, 170, 220, 300, 420)))
                    order(rng.choice((14, 13, 2)))
                    go(rng.choice((30, 60, 110)))
                else:                            # and one that knows nothing
                    go(rng.choice((1, 3, 10, 25, 80)))
                    order(rng.choice((4, 4, 14, 14, 13, 2, 15)))
                for scan, code, _, _ in b.kb.sent[n_sent:]:
                    at = scan - b.record[0]["scan"]             # the record's entry of the scan that sent it
                    h = b.record[at]
                    if code in sent and h["position"] == 1 and h["mode"] == 1:
                        sent[code] += 1
                        if not (said_by_history(b.record, at, 1) and said_by_history(b.record, at, 2) and now_by_history(b.record, at)):
                            wrong.append((scan, code, h))
                n_sent = len(b.kb.sent)
            return wrong, sent, asked

        soaked = [soak(seed, 30000) for seed in (11, 12, 13)]
        soak_sent = {code: sum(s[1][code] for s in soaked) for code in (2, 13, 14)}
        check("keys, multimeter, the whole of it at random: over 90000 scans with the leads going on and off voltages and %d orders "
              "of a host that follows the procedure three times in four and knows nothing the fourth, right, left and AUTO were sent from the voltage entry %d, %d and %d times, and every "
              "time the record of the scans before held the look in DC, the look in AC and the quiet 200 ms"
              % (sum(s[2] for s in soaked), soak_sent[14], soak_sent[13], soak_sent[2]),
              not any(s[0] for s in soaked) and all(n >= 5 for n in soak_sent.values()), str([s[0][:2] for s in soaked]) + str(soak_sent))

        other = {}
        b = Bench(position=5, measured=7)
        other["left in temperature"] = (b.order(13), b.run(40).result(), k.r8(METER_POSITION))
        other["right in temperature"] = (b.order(14), b.run(40).result(), k.r8(METER_POSITION))
        b = Bench(position=8, measured=1)
        other["entry 8, each key"] = [b.order(code) for code in KEY_LIST[1]]
        b = Bench(position=0, measured=2, value=230.0)
        other["Automatic showing 230 V AC: right"] = (b.order(14), b.run(40).result(), k.r8(METER_POSITION))
        b = Bench(position=3, measured=5, value=230.0)
        other["resistance: left"] = (b.order(13), b.run(40).result(), k.r8(METER_POSITION))
        b = Bench(measured=2, value=230.0)
        b.volts = {1: 0.0, 2: 230.0}
        other["230 V AC: MOVE, the blue key, to the oscilloscope"] = [(b.order(code), b.run(40).result()) for code in (4, 15, 18)]
        check("keys, multimeter, the rest: left in the temperature entry is refused and right goes; in entry 8 every key is refused "
              "as busy; in Automatic right goes to the voltage entry whatever the screen shows; in resistance left goes to "
              "continuity, the source being on the leads already; with 230 V AC on the screen MOVE, the blue key and the key to "
              "the oscilloscope go",
              other == {"left in temperature": (K_LOOK, K_LOOK, 5), "right in temperature": (K_WAITING, K_SENT, 6),
                        "entry 8, each key": [K_BUSY] * len(KEY_LIST[1]),
                        "Automatic showing 230 V AC: right": (K_WAITING, K_SENT, 1), "resistance: left": (K_WAITING, K_SENT, 2),
                        "230 V AC: MOVE, the blue key, to the oscilloscope": [(K_WAITING, K_SENT)] * 3}, str(other))
        # -- and at random, the image against the rule and against the record (looks_run, above)
        runs = []
        for seed in range(1, 10):
            runs.append(looks_run(seed, 15000, calm=True) if seed > 5 else looks_run(seed, 12000))
            if runs[-1][0]:
                break
        seen = {name: sum(r[1][name] for r in runs) for name in runs[0][1]}
        check("keys, multimeter: over 120000 scans of a screen whose function, number, unit, hold, frames and clock change at random, "
              "the image's looks are after every scan what the rule written again says, key_refusal() answers what it says for AUTO, "
              "left, right, MOVE and the blue key, and a key that wants the looks goes exactly when the record of the scans themselves "
              "holds a look in DC, a look in AC and a quiet 200 ms (%d times it went, %d refused for a look, %d for not yet; %d looks "
              "counted, %d runs cut by a count seen before its decimal point)"
              % (seen["go"], seen["look"], seen["not yet"], seen["looks"], seen["resets"]),
              not any(r[0] for r in runs) and seen["go"] > 5000 and seen["look"] > 5000 and seen["not yet"] > 500 and seen["resets"] > 50,
              str([r[0][:2] for r in runs if r[0]][:2]) + str(seen))

        kb = Keyboard(image, 2)
        k = kb.e
        meter(position=1, measured=2, value=230.0)
        arm(14)
        check("keys: outside the multimeter what its screen last showed counts for nothing", hook() == (14, K_SENT, 0))
        meter(position=0)

        # -- the request
        kb = Keyboard(image, 2)
        k = kb.e
        k.audit = True
        k.writes.clear()
        first = kb.order(0)
        no_word = (kb.order(11, word=0), kb.order(11, word=KEY_WORD ^ 1), kb.order(0, word=0))
        key_len = 46 if manifest.get("key_watch") else 20 if cal_twice or boxes_reset or manifest.get("meter_trend") else 16   # four more with either of the two options, 30 with --key-watch
        check("keys: KEY with no order yet answers none, with %d bytes, eight of them the multimeter's looks (none); without the word "
              "\"KEY1\" in the address field it is a bad range and nothing is stored" % key_len,
              first[2] == 0 and first[3] == key_len and first[8:12] == bytes([0, K_NONE, 0, 2]) and struct.unpack_from("<I", first, 12)[0] == 0
              and first[16:22] == bytes(6)
              and all(r[2] == 2 and r[3] == 0 for r in no_word) and k.r8(KEY_CODE) == 0 and kb.scan(40).sent == [], first[:16].hex())
        refused = [kb.order(code)[8:12] for code in (1, 9, 16, 22, 23, 24, 0xFF)]
        check("keys: an order for the power key, SAVE, AUTO held, MENU held, 23, 24 or 255 is answered as not listed, each with its own "
              "number, and no scan sends anything",
              refused == [bytes([n + 1, K_NOT_LISTED, code, 2]) for n, code in enumerate((1, 9, 16, 22, 23, 24, 0xFF))]
              and k.r8(KEY_CODE) == 0 and kb.scan(60).sent == [], str([r.hex() for r in refused]))
        scans0, tick0 = kb.scans, k.r32(X_TICK_COUNT)
        waiting = kb.order(11)
        second = kb.order(12)
        status = kb.order(0)
        check("keys: an order of the list is answered as waiting and stored with its complement and the tick; a second one meanwhile "
              "is refused as pending and changes nothing; the status says waiting",
              waiting[8:12] == bytes([8, K_WAITING, 11, 2]) and second[8:12] == bytes([8, K_PENDING, 11, 2]) and status[8:12] == bytes([8, K_WAITING, 11, 2])
              and (k.r8(KEY_CODE), k.r8(KEY_CHECK), k.r32(KEY_TICK)) == (11, 0xF4, tick0) and kb.sent == [],
              "%s %s %s %d" % (waiting[8:12].hex(), second[8:12].hex(), status[8:12].hex(), k.r32(KEY_TICK)))
        kb.scan(40)
        done = kb.order(0)
        check("keys: stock's scan, run for real, sends the order's code once, to the queue's handle with no wait, at the first scan "
              "with 30 quiet ones behind it; the status then says sent, and the count is 1",
              kb.sent == [(scans0 + 1, 11, FAKE_QUEUE, 0)] and done[8:12] == bytes([8, K_SENT, 11, 2]) and struct.unpack_from("<I", done, 12)[0] == 1
              and kb.scan(100).sent == [(scans0 + 1, 11, FAKE_QUEUE, 0)], "%s %s" % (kb.sent, done[8:16].hex()))
        ours = [w for w in k.writes if w[3] >= CAVE_ADDR and not (LINK_RAM <= w[0] < LINK_RAM_LIMIT or 0x20036000 <= w[0] < usbemu.STACK_TOP
                                                                   or w[0] in allowed_core)]
        check("keys: through all of that the cave's code wrote its own state and the stack, and nothing of stock's but the byte of the "
              "scan's frame that carries the key", not ours, str([(hex(a), hex(pc)) for a, _, _, pc in ours[:4]]))

        def together(first_scans, held, after, code=11, index=3):
            """An order given while key `index` is down: held for `held` scans more, then `after` scans."""
            kb = Keyboard(image, 2)
            kb.scan(40)
            kb.press(index)
            kb.scan(first_scans)
            base = kb.scans
            kb.order(code)
            kb.scan(held)
            kb.release()
            kb.scan(after)
            return [(n - base, c) for n, c, _, _ in kb.sent], kb.order(0)[9]

        short = together(2, 3, 60)
        longer = together(2, 120, 60)
        check("keys: an order given while a key is down waits for it: the key's own code goes at its release and the order's 30 scans "
              "after; if the key stays down for more than a second the order is dropped and only the keyboard's codes go",
              short == ([(4, 4), (34, 11)], K_SENT) and longer[1] == K_EXPIRED and [c for _, c in longer[0]] == [17],
              "%s %s" % (short, longer))
        kb = Keyboard(image, 2)
        kb.scan(40)
        kb.order(13)
        kb.e.w8(SYSTEM_MODE, 0)
        kb.scan(40)
        gone = (kb.sent, kb.e.r8(KEY_RESULT))
        check("keys: an order stored in the oscilloscope is not sent if the instrument is on the screen of the modes when its scan comes",
              gone[0] == [] and gone[1] in (K_NOT_LISTED, K_EXPIRED), str(gone))

        # -- the stub in stock's scan: registers, stack, and the scan as a whole
        def stub_run(physical, order_code):
            kb = Keyboard(image, 2)
            k = kb.e
            kb.scan(40)
            if order_code:
                kb.order(order_code)
            frame = 0x20036E00
            k.mu.mem_write(frame, bytes(range(0x40, 0x80)))
            k.w8(frame + 10, physical)
            regs_in = {"r1": 0x11111111, "r2": 0x22222222, "r3": 0x33333333, "r4": 0x40011008, "r5": 0x55555555, "r6": 0x66666666,
                       "r7": 0x77777777, "r8": 0x88888888, "r9": 0x99999999, "r10": 0xAAAAAAAA, "r11": 0x20002D56, "r12": 0xCCCCCCCC,
                       "lr": 0xDDDDDDD1, "sp": frame}
            for name, v in regs_in.items():
                k.mu.reg_write(getattr(A, "UC_ARM_REG_" + name.upper()), v)
            k.audit = True
            k.writes.clear()
            # the function the stub calls may use r1, r2, r3 and r12 as it likes: here it finds them
            # scribbled on at its entry, so that it is the stub that has to bring them back
            def scribble(mu, addr, size, _):
                for name in ("R1", "R2", "R3", "R12"):
                    mu.reg_write(getattr(A, "UC_ARM_REG_" + name), 0xBAD00000 | ord(name[-1]))
            junk = k.mu.hook_add(usbemu.UC_HOOK_CODE, scribble, begin=sym["link_key_scan"], end=sym["link_key_scan"])
            gate = sym.get("link_key_gate")          # the second function the stub calls, in an image that has it
            junk2 = k.mu.hook_add(usbemu.UC_HOOK_CODE, scribble, begin=gate, end=gate) if gate else None
            # stopped by a hook: the block at 0x080404F2 was translated by the scans above, and
            # this unicorn does not end a block it already has at the address emu_start is given
            stop = k.mu.hook_add(usbemu.UC_HOOK_CODE, lambda mu, addr, size, _: mu.emu_stop(), begin=0x080404F2, end=0x080404F2)
            k.mu.emu_start(sym["link_stub_key"] | 1, 0, count=5000)
            k.mu.hook_del(stop)
            k.mu.hook_del(junk)
            if junk2 is not None:
                k.mu.hook_del(junk2)
            regs_out = {name: k.mu.reg_read(getattr(A, "UC_ARM_REG_" + name.upper())) for name in regs_in}
            low = min([w[0] for w in k.writes if 0x20036000 <= w[0] < frame] or [frame])
            other = [w for w in k.writes if not (0x20036000 <= w[0] < frame or LINK_RAM <= w[0] < LINK_RAM_LIMIT) and w[0] != frame + 10]
            after = bytes(k.mu.mem_read(frame, 0x40))
            return (k.mu.reg_read(A.UC_ARM_REG_PC), k.mu.reg_read(A.UC_ARM_REG_R0), k.r8(frame + 10), regs_out == regs_in,
                    after[:10] + after[11:] == bytes(range(0x40, 0x4A)) + bytes(range(0x4B, 0x80)), frame - low, other)

        stubs = {"no key, no order": stub_run(0, 0), "a key, no order": stub_run(7, 0), "no key, an order": stub_run(0, 12),
                 "a key and an order": stub_run(7, 12)}
        deepest = max(v[5] for v in stubs.values())
        # what stock's own send, called from the same place, takes before it calls anything
        at = KEY_SEND - 0x08007000              # push {r7, lr}; sub sp, #imm7 * 4
        send_frame = 8 + (stock[at + 2] & 0x7F) * 4 if stock[at:at + 2] == b"\x80\xb5" and stock[at + 3] == 0xB0 and stock[at + 2] & 0x80 else 0
        check("keys: the stub leaves at 0x080404F2 with the scan's key in r0 and in the scan's frame, or the order's when there was no "
              "key, every other register and the rest of the frame as they were whatever the function it calls does with the four it may "
              "use, %d bytes of stack at most, which stock's send takes from the "
              "same place once it has made one call (its frame is %d), and no write elsewhere" % (deepest, send_frame),
              stubs["no key, no order"][:5] == (0x080404F2, 0, 0, True, True) and stubs["a key, no order"][:5] == (0x080404F2, 7, 7, True, True)
              and stubs["no key, an order"][:5] == (0x080404F2, 12, 12, True, True) and stubs["a key and an order"][:5] == (0x080404F2, 7, 7, True, True)
              and send_frame == 64 and deepest <= send_frame + 8 and not any(v[6] for v in stubs.values()),
              str({n: v[:6] for n, v in stubs.items()}))

        # -- stock's handlers for the keys of the list, from the scatter-loaded RAM, the sends recorded
        def handler(mode, code, state=()):
            h = make(image, ram)
            # no scheduler here, and no task or queue yet in the scatter-loaded RAM: the send to a
            # queue, the take of a semaphore, the receive from a queue and its reset, and the
            # suspending and resuming of the meter's two tasks at a change of mode return at once
            for routine in (KEY_SEND, 0x080423A8, 0x080421D8, 0x08041C38, 0x0804178C, 0x08041610):
                h.stub(routine, lambda emu: 1)
            h.mu.mem_write(0xE000ED88, struct.pack("<I", 0xF << 20))
            reached = []
            for place in (0x080293BC, 0x08035AFC, 0x08009C78, 0x08033F7C, 0x08020E98):
                h.mu.hook_add(usbemu.UC_HOOK_CODE, lambda mu, addr, size, _: reached.append(addr), begin=place, end=place)
            h.w8(SYSTEM_MODE, mode)
            for off, v in state:
                h.w8(STATE_BASE + off, v)
            h.audit = True
            h.writes.clear()
            entry = struct.unpack_from("<I", stock, KEY_TABLE - 0x08007000 + 4 * (code - 1))[0]
            h.call(entry & ~1, limit=3000000)
            bad = sorted({w[0] - STATE_BASE for w in h.writes if w[0] - STATE_BASE in (0x30, 0xE10) or 0x260 <= w[0] - STATE_BASE <= 0x352})
            flash = sorted(a for a in h.regs if 0x40022000 <= a < 0x40022400)
            return reached, bad, flash, h.r8(SYSTEM_MODE)

        variations = {1: [((0xF2D, p), (0xF2E, v)) for p in range(8) for v in (1, 2)],
                      2: [((0x354, a), (0x2E, r)) for a in (0, 1, 2, 3, 0x80, 0x81) for r in (0, 1)],
                      3: [((0xF69, level), (0xF6B, cursor), (0xE58, on)) for level in (0, 1, 2) for cursor in (0, 1, 2, 0x10, 0x40) for on in (0, 1)],
                      9: [((0x355, 1), (0xF69, 1), (0xF6A, panel)) for panel in (2, 3, 4, 5)] + [((0xF69, 0), (0xF6A, 0))]}
        wrong, n_runs, ends = [], 0, {}
        for mode, codes in sorted(KEY_LIST.items()):
            for code in codes:
                for state in variations[mode]:
                    reached, bad, flash, after = handler(mode, code, state)
                    n_runs += 1
                    ends.setdefault((mode, code), set()).add(after)
                    if reached or bad or flash or after not in (1, 2, 3, 9):
                        wrong.append((mode, code, state, reached, bad, flash, after))
        moves = {pair: sorted(v) for pair, v in ends.items() if v != {pair[0]}}
        check("keys: stock's own handler for each key of the list, run %d times over settings of its mode, never enters the routine that "
              "saves the settings and switches off, the one that programs flash, the power function, the option bytes or the "
              "calibration, never writes the calibration's flag, the save's or the tables, never touches the flash controller, and "
              "ends in mode 1, 2 or 3 (or closes a panel, or puts one up): the mode changes with %s and with nothing else" % (
                  n_runs, ", ".join("%s in mode %d (to %s)" % (builder.KEY_NAMES[c], m, "/".join(map(str, v))) for (m, c), v in sorted(moves.items()))),
              not wrong and moves == {(1, 18): [2], (1, 19): [3], (2, 17): [1], (2, 19): [3], (3, 17): [1], (3, 18): [2], (9, 10): [2],
                                      **({(2, K_CH1): [9], (2, K_TRIGGER): [9], (2, K_CH2): [9]} if key_panels else {}),
                                      **({(2, K_PRM): [9], (2, K_MENU): [9]} if key_menu else {})},
              str(wrong[:3]) + str(moves))
        if key_panels:
            # inside the three panels: every key the image takes there, in every state it takes it in
            def inside(panel, row, code, channels):
                h = make(image, ram)
                for routine in (KEY_SEND, 0x080423A8, 0x080421D8, 0x08041C38, 0x0804178C, 0x08041610):
                    h.stub(routine, lambda emu: 1)
                h.mu.mem_write(0xE000ED88, struct.pack("<I", 0xF << 20))
                reached = []
                for place in (0x080293BC, 0x08035AFC, 0x08009C78, 0x08033F7C, 0x08020E98):
                    h.mu.hook_add(usbemu.UC_HOOK_CODE, lambda mu, addr, size, _: reached.append(addr), begin=place, end=place)
                for off, v in ((0xF68, 9), (0xF69, 1), (0xF6A, panel), (0xF6B, row), (0x355, 1), (0x14, channels),
                               (0x15, {1: 1, 2: 0x12, 3: 2}[channels]), (0x16, 1 if channels == 2 else 0)):
                    h.w8(STATE_BASE + off, v)
                before = bytes(h.mu.mem_read(STATE_BASE, 0x1000))
                h.audit = True
                h.writes.clear()
                entry = struct.unpack_from("<I", stock, KEY_TABLE - 0x08007000 + 4 * (code - 1))[0]
                h.call(entry & ~1, limit=3000000)
                after = bytes(h.mu.mem_read(STATE_BASE, 0x1000))
                bad = sorted({w[0] - STATE_BASE for w in h.writes if w[0] - STATE_BASE in (0x30, 0xE10) or 0x260 <= w[0] - STATE_BASE <= 0x352})
                flash = sorted(a for a in h.regs if 0x40022000 <= a < 0x40022400)
                changed = sorted(i for i in range(0x1000) if before[i] != after[i] and not 0x356 <= i < 0xE00)
                return reached, bad, flash, changed, after

            wrong, seen, n_runs = [], {}, 0
            for panel in (3, 4, 5):
                for channels in (1, 2, 3):                   # CH1 alone, CH2 alone, both
                    for row in range(4 if panel != 5 else 3):
                        for code in sorted(panel_keys(1, panel, row)):
                            reached, bad, flash, changed, after = inside(panel, row, code, channels)
                            n_runs += 1
                            seen.setdefault((panel, row, code), set()).update(changed)
                            closes = code == K_MENU
                            if (reached or bad or flash or after[0xF68] != (2 if closes else 9)
                                    or (not closes and (after[0xF69], after[0xF6A]) != (1, panel))):
                                wrong.append((panel, row, code, channels, reached, bad, flash, after[0xF68]))
            moved = {key: sorted(v) for key, v in seen.items() if key[2] == K_OK}
            check("panels: stock's own handlers inside the panels of CH1, CH2 and the trigger, for every key the image takes on each "
                  "row with CH1 alone, CH2 alone and both on (%d runs), never enter the save, the flash routine, the power "
                  "function, the option bytes or the calibration, write none of the calibration's bytes and leave the panel up, or "
                  "close it with MENU; up and down change nothing but the row; and the blue key changes, outside the trace, "
                  "only the channels' bytes, the trigger's channel, the arrows' and ms[0xE08] and ms[0xE09] on row 0 of a "
                  "channel's panel, and the trigger's mode, edge and channel on its three rows%s" % (
                      n_runs, "; and on a channel's rows 1, 2 and 3, which an image with the third list takes it on, its one byte "
                      "of the probe's factor (6, 7), of the coupling (0, 1) and of the FFT (10, 11)" if key_menu else ""),
                  not wrong and all(set(v) <= {0xF6B} for key, v in seen.items() if key[2] in (K_UP, K_DOWN))
                  and set(moved) == {(3, 0, K_OK), (4, 0, K_OK), (5, 0, K_OK), (5, 1, K_OK), (5, 2, K_OK)} | (
                      {(p, r, K_OK) for p in (3, 4) for r in (1, 2, 3)} if key_menu else set())
                  and (not key_menu or [moved[p, r, K_OK] for p in (3, 4) for r in (1, 2, 3)] == [[6], [0], [10], [7], [1], [11]])
                  and set(moved[3, 0, K_OK]) | set(moved[4, 0, K_OK]) <= {0x14, 0x15, 0x16, 0x354, 0xE08, 0xE09}
                  and (0x17 in moved[5, 0, K_OK]) and moved[5, 1, K_OK] == [0x18] and set(moved[5, 2, K_OK]) <= {0x16, 0x354},
                  str(wrong[:3]) + str(moved))

        if key_menu:
            # the third list: every key the image takes on the menu's list, inside each of the other panels and on the grid
            # of the measurements, in every state it takes it in, with stock's own handler; and the keys that lead there
            SCOPE_ON = ((0x14, 3), (0x15, 2), (0x16, 0), (0x2E, 1))

            def stock_run(mode, state, codes):
                """Stock's handlers for `codes`, one after another, on the scatter-loaded RAM with `state` over it: for
                each, the bytes of stock's state it changed outside the trace (offset -> value) and the state after;
                and whether any reached a place no key may, wrote a byte of the calibration or touched the flash."""
                h = make(image, ram)
                for routine in (KEY_SEND, 0x080423A8, 0x080421D8, 0x08041C38, 0x0804178C, 0x08041610):
                    h.stub(routine, lambda emu: 1)
                h.mu.mem_write(0xE000ED88, struct.pack("<I", 0xF << 20))
                reached = []
                for place in (0x080293BC, 0x08035AFC, 0x08009C78, 0x08033F7C, 0x08020E98):
                    h.mu.hook_add(usbemu.UC_HOOK_CODE, lambda mu, addr, size, _: reached.append(addr), begin=place, end=place)
                h.w8(SYSTEM_MODE, mode)
                for off, v in state:
                    h.w8(STATE_BASE + off, v)
                h.audit = True
                steps, bad = [], []
                for code in codes:
                    before = bytes(h.mu.mem_read(STATE_BASE, 0x1000))
                    h.writes.clear()
                    h.call(struct.unpack_from("<I", stock, KEY_TABLE - 0x08007000 + 4 * (code - 1))[0] & ~1, limit=3000000)
                    after = bytes(h.mu.mem_read(STATE_BASE, 0x1000))
                    bad += [w[0] - STATE_BASE for w in h.writes if w[0] - STATE_BASE in (0x30, 0xE10) or 0x260 <= w[0] - STATE_BASE <= 0x352]
                    steps.append(({i: after[i] for i in range(0x1000) if before[i] != after[i] and not 0x356 <= i < 0xE00}, after))
                return steps, bool(reached or bad or [a for a in h.regs if 0x40022000 <= a < 0x40022400])

            def at_menu(level, which, row, code, opened=0, state=()):
                steps, wrong_place = stock_run(9, SCOPE_ON + ((0xF69, level), (0xF6A, which), (0xF6B, row), (0x355, opened)) + tuple(state), (code,))
                changed, after = steps[0]
                return changed, (after[0xF68], after[0xF69], after[0xF6A], after[0xF6B]), wrong_place

            def stays(where):
                """Whether the bytes after a key are still a place the model has keys for besides MENU."""
                return where[0] == 9 and panel_keys(*where[1:]) != {K_MENU}

            wrong, n_runs = [], 0
            # the list of the eight entries, each with the first entry drawn at 0, 1 and 2
            for entry in range(8):
                for first in (0, 1, 2):
                    for opened in (0, 1):
                        for code in sorted(panel_keys(0, entry | first << 4, 0)):
                            changed, where, bad = at_menu(0, entry | first << 4, 0, code, opened)
                            n_runs += 1
                            want = {K_MENU: where[0] == 2 and set(changed) <= {0xF68, 0xF6A, 0x355},
                                    K_UP: set(changed) <= {0xF6A} and where[2] & 0x0F == max(entry - 1, 0) and stays(where),
                                    K_DOWN: set(changed) <= {0xF6A} and where[2] & 0x0F == min(entry + 1, 7) and stays(where),
                                    K_OK: changed == {0xF69: 1} and stays(where)}[code]
                            if bad or not want:
                                wrong.append(("list", entry, first, opened, code, changed, where, bad))
            walk = [step[1][0xF6A] for step in stock_run(9, SCOPE_ON + ((0xF69, 0), (0xF6A, 0), (0xF6B, 0)), (K_DOWN,) * 8 + (K_UP,) * 8)[0]]
            check("menu: stock's own handlers on the list of the oscilloscope's menu, for the four keys the image takes there on each "
                  "of its eight entries with the list drawn from its entry 0, 1 and 2 (%d runs): MENU closes it, up and down "
                  "change the byte of the entry alone and stop at the two ends, the blue key changes the level alone, to 1; none "
                  "reaches the save, the flash routine, the power function, the option bytes or the calibration; and eight downs "
                  "and eight ups from the top give that byte what the unit logged (2026-12-10): 01 02 03 04 05 16 27, nothing, "
                  "26 25 24 23 22 11 00, nothing" % n_runs,
                  not wrong and walk == [1, 2, 3, 4, 5, 0x16, 0x27, 0x27, 0x26, 0x25, 0x24, 0x23, 0x22, 0x11, 0x00, 0x00],
                  str(wrong[:3]) + str(walk))

            # the panels of the display's mode (0), the cursors (1), the measurements (2), the persistence (6), the mathematics (7)
            wrong, n_runs, set_by_ok = [], 0, {}
            for panel, rows in ((0, range(2)), (1, range(2)), (2, range(2)), (6, range(4)), (7, range(9))):
                for row in rows:
                    for first in (0, 2):
                        for opened in (0, 1):
                            for code in sorted(panel_keys(1, panel | first << 4, row)):
                                changed, where, bad = at_menu(1, panel | first << 4, row, code, opened)
                                n_runs += 1
                                if code == K_MENU:
                                    want = (where[0] == 2 and set(changed) <= {0x355, 0xF68, 0xF69, 0xF6A, 0xF6B} if opened
                                            else where == (9, 0, panel | first << 4, 0) and set(changed) <= {0xF69, 0xF6B})
                                elif code in (K_DOWN, K_RIGHT_KEY):
                                    want = set(changed) <= {0xF6B} and where[:3] == (9, 1, panel | first << 4) and stays(where)
                                else:
                                    set_by_ok.setdefault((panel, row), set()).add(tuple(sorted(changed.items())))
                                    want = stays(where) and where[3] == row and where[1] == (2 if panel == 2 else 1)
                                if bad or not want:
                                    wrong.append((panel, row, first, opened, code, changed, where, bad))
            cursors = {(row, start): at_menu(1, 1, row, K_OK, 0, ((0x23A, start),))[0] for row, start in ((0, 0), (0, 1), (1, 0), (1, 2))}
            back = {(panel, row): at_menu(1, panel, row, K_OK, 0, ((off, row),))[0]
                    for panel, off, rows in ((6, 0x3C, range(1, 4)), (7, 0x35, range(1, 9))) for row in rows}
            display = [at_menu(1, 0, row, K_OK, 0, ((0x34, start),))[0] for row in (0, 1) for start in (0, 1)]
            check("menu: stock's own handlers inside the panels of the display's mode, the cursors, the measurements, the persistence "
                  "and the mathematics, for every key the image takes on each row, come to from the list and by a key (%d runs): "
                  "MENU goes back to the list, or closes the panel that a key put up; down and right change the cursor's byte "
                  "alone and leave it on a row the image knows; the blue key changes ms[0x34] alone in the display's mode (0 to 1 "
                  "and 1 to 0, on either row, as on the unit), ms[0x23A] and the cursors' own bytes after it in the cursors (to 1 "
                  "on row 0 and to 2 on row 1, and back to 0 from each, as on the unit), the level alone, to 2, in the "
                  "measurements, ms[0x3C] alone in the persistence (the row's number, and 0 when it is that already) and "
                  "ms[0x35] alone in the mathematics (the place's number, 1 to 8, and 0 when it is that already); none reaches "
                  "the save, the flash routine, the power function, the option bytes or the calibration" % n_runs,
                  not wrong and all(set_by_ok[0, row] == {((0x34, 1),)} for row in (0, 1)) and display == [{0x34: 1}, {0x34: 0}] * 2
                  and all(set(c) <= set(range(0x23A, 0x260)) for c in cursors.values())
                  and [c.get(0x23A) for c in cursors.values()] == [1, 0, 2, 0]
                  and all(set_by_ok[2, row] == {((0xF69, 2),)} for row in (0, 1))
                  and all(set_by_ok[6, row] == {((0x3C, row),)} for row in (1, 2, 3)) and (6, 0) not in set_by_ok
                  and all(set_by_ok[7, row] == {((0x35, row),)} for row in range(1, 9)) and (7, 0) not in set_by_ok
                  and all(changed == {0x3C if panel == 6 else 0x35: 0} for (panel, row), changed in back.items()),
                  str(wrong[:3]) + str({key: sorted(v)[:2] for key, v in set_by_ok.items() if key[0] != 1}) + str(cursors)[:300] + str(back))

            # the grid of the measurements: twelve cells for each of the two channels
            wrong, n_runs = [], 0
            for channel in (0, 1):
                for cell in range(12):
                    for opened in (0, 1):
                        for mask in (0x0000, 0x0105, 0x0FFF):
                            at = 0x4C + 2 * channel
                            for code in sorted(panel_keys(2, 2, cell << 4 | channel)):
                                if code != K_OK and mask:
                                    continue
                                changed, where, bad = at_menu(2, 2, cell << 4 | channel, code, opened, ((at, mask & 0xFF), (at + 1, mask >> 8)))
                                n_runs += 1
                                if code == K_MENU:
                                    want = where[0] == 2 if opened else where == (9, 1, 2, channel) and set(changed) <= {0xF69, 0xF6B}
                                elif code == K_DOWN:
                                    want = set(changed) <= {0xF6B} and where == (9, 2, 2, (cell + (cell % 4 != 3)) << 4 | channel)
                                elif code == K_RIGHT_KEY:
                                    want = set(changed) <= {0xF6B} and where == (9, 2, 2, (cell + (4 if cell < 8 else 0)) << 4 | channel)
                                else:
                                    new = mask ^ (1 << cell)
                                    want = (where == (9, 2, 2, cell << 4 | channel)
                                            and changed == {at + (cell >> 3): (new >> 8 if cell >> 3 else new & 0xFF)})
                                if bad or not want or (code != K_MENU and not stays(where)):
                                    wrong.append((channel, cell, opened, hex(mask), code, changed, where, bad))
            check("menu: stock's own handlers on the grid of the measurements, for the four keys the image takes on each of the twelve "
                  "cells of each channel (%d runs): the blue key changes one bit of the channel's two bytes, the cell's number "
                  "(ms[0x4C] and ms[0x4D] for CH1, ms[0x4E] and ms[0x4F] for CH2: on the unit bits 0, 4 and 5 of CH1 and bit 0 "
                  "of CH2), from a mask with none on, with some and with the twelve; down is the next cell and stops at the foot of "
                  "each of the three columns, right is four on and stops in the last column, and neither changes anything else; "
                  "MENU goes back to the panel, or closes it when a key had put it up; none reaches the save, the flash routine, "
                  "the power function, the option bytes or the calibration" % n_runs, not wrong, str(wrong[:3]))

            # the ways in, and PRM in the multimeter
            ways = {}
            for code in (K_MENU, K_PRM, K_CH1, K_CH2, K_TRIGGER):
                for stale in ((0, 0, 0, 0), (2, 0x27, 0xC1, 0), (1, 0x16, 3, 1)):
                    steps, bad = stock_run(2, SCOPE_ON + tuple(zip((0xF69, 0xF6A, 0xF6B, 0x355), stale)), (code,))
                    after = steps[0][1]
                    ways[code, stale] = (after[0xF68], after[0xF69], after[0xF6A], after[0xF6B], after[0x355], bad,
                                         set(steps[0][0]) <= {0x355, 0xF68, 0xF69, 0xF6A, 0xF6B})
            relative = {}
            for position, measured, unit in ((1, 1, 1), (3, 5, 2)):
                steps, bad = stock_run(1, ((0xF2D, position), (0xF2E, measured), (0xF36, 1), (0xF38, unit), (0xF3D, 0)), (K_PRM, K_PRM))
                relative[position, measured] = ([sorted(changed) for changed, _ in steps], [after[0xF3D] for _, after in steps],
                                                [after[0xF2E] for _, after in steps], [after[0xF68] for _, after in steps], bad)
            check("menu: from the oscilloscope, whatever the menu's bytes were left at, MENU puts up the list on its entry 0 and PRM, "
                  "CH1, CH2 and TRIGGER their panels (2, 3, 4 and 5), each with the cursor's byte at 0 and the mode at 9, changing "
                  "nothing else outside the trace; PRM marks its panel as put up by a key, as the other three do, and MENU leaves "
                  "that mark as it was. In the multimeter, in DC volts and in resistance, PRM puts the reference on (ms[0xF3D] 1) "
                  "and again takes it off, changing besides only the unit's byte and the three boxes, and not the function",
                  all(ways[K_MENU, stale] == (9, 0, 0, 0, stale[3], False, True) for stale in ((0, 0, 0, 0), (2, 0x27, 0xC1, 0), (1, 0x16, 3, 1)))
                  and all(ways[code, stale] == (9, 1, panel, 0, 1, False, True) for code, panel in ((K_PRM, 2), (K_CH1, 3), (K_CH2, 4), (K_TRIGGER, 5))
                          for stale in ((0, 0, 0, 0), (2, 0x27, 0xC1, 0), (1, 0x16, 3, 1)))
                  and all(set(first) <= {0xF38, 0xF3D} | set(range(0xF48, 0xF54)) and second == [0xF3D] and (on, fn, mode, bad) ==
                          ([1, 0], [measured, measured], [1, 1], False)
                          for (position, measured), ((first, second), on, fn, mode, bad) in relative.items()),
                  str(ways) + str(relative))

        # -- the host tool
        class KeyTransport(EmuTransport):
            """The emulated device with a scan every 10 ms of bus time, and stock's change of mode for
            the three keys that make one: the send is where the key task would take the key."""

            def __init__(self, kb):
                self.kb, self.ms, self.every = kb, 0, 10
                EmuTransport.__init__(self, kb.e, self._ms)
                kb.e.stub(KEY_SEND, self._send)

            def _ms(self, emu):
                self.ms += 1
                if self.ms % self.every == 0:
                    self.kb.scan()

            def _send(self, emu):
                code = emu.mu.mem_read(emu.mu.reg_read(A.UC_ARM_REG_R1), 1)[0]
                self.kb.sent.append((self.kb.scans, code, 0, 0))
                to = {17: 1, 18: 2, 19: 3}.get(code)
                if to is not None:
                    emu.w8(SYSTEM_MODE, to)
                    stock_disconnect(emu)

            def write(self, report):
                if not self.kb.e.connected():
                    raise OSError("the device is gone")
                EmuTransport.write(self, report)

            def read(self, timeout_ms):
                try:
                    return EmuTransport.read(self, timeout_ms)
                except RuntimeError:
                    if self.kb.e.connected():
                        raise
                    raise OSError("the device is gone") from None

            def reopen(self, seconds):
                self.kb.e.tick(SETTLE + 5)
                self.kb.e.enumerate()

        slept = []
        real_sleep, fnlink.time.sleep = fnlink.time.sleep, lambda s: slept.append(s)
        try:
            kb = Keyboard(image, 3)
            tr = KeyTransport(kb)
            rc_list, said_list = io_capture(lambda: fnlink.main(["press"], transport=tr))
            print(said_list, end="")
            kb.scan(40)
            rc_up, said_up = io_capture(lambda: fnlink.main(["press", "up"], transport=tr))
            print(said_up, end="")
            rc_bad, said_bad = io_capture(lambda: fnlink.main(["press", "auto"], transport=tr))
            rc_raw, said_raw = io_capture(lambda: fnlink.main(["press", "--code", "2"], transport=tr))
            print(said_raw, end="")
            kb.scan(40)
            rc_mode, said_mode = io_capture(lambda: fnlink.main(["press", "meter"], transport=tr))
            print(said_mode, end="")
            kb.scan(40)
            tr.every = 1                         # a scan in every millisecond: the key goes before its order is answered
            rc_soon, said_soon = io_capture(lambda: fnlink.main(["press", "generator"], transport=tr))
            print(said_soon, end="")
        finally:
            fnlink.time.sleep = real_sleep
        check("fnlink press: with no name, the keys of the generator's list and no order yet; `press up` is sent by the scan and "
              "reported with the generator's line; `press auto` in the generator is refused by the tool with nothing sent, and "
              "`press --code 2` by the image; `press meter` is sent, the link comes back in the multimeter and the tool says so; and "
              "so it does when the change of mode takes the link away before the order itself has been answered",
              rc_list == 0 and "keys         menu, up, down, left, right, ok, meter, scope" in said_list and "none so far" in said_list
              and rc_up == 0 and "result       sent by the instrument's key scan" in said_up and "generator  " in said_up
              and rc_bad == 2 and rc_raw == 1 and "refused: not a key the image's list has" in said_raw and kb.codes() == [11, 17, 19]
              and rc_mode == 0 and "mode         1 (multimeter), from 3" in said_mode
              and rc_soon == 0 and "the link went away before the answer" in said_soon and "mode         3 (signal generator), from 1" in said_soon,
              said_list + said_up + said_bad + said_raw + said_mode + said_soon)

        class PanelTransport(KeyTransport):
            """KeyTransport with what stock's handlers do to the mode and the panel's three bytes for the keys
            of the second list, as logged on the unit: CH1, CH2 and TRIGGER put a panel up, down and up move
            its cursor over four rows, MENU closes it."""

            def _send(self, emu):
                KeyTransport._send(self, emu)
                code, mode = self.kb.sent[-1][1], emu.r8(SYSTEM_MODE)
                if mode == 2 and code in (K_CH1, K_CH2, K_TRIGGER):
                    emu.w8(SYSTEM_MODE, 9), emu.w8(PANEL_LEVEL, 1), emu.w8(PANEL_WHICH, {K_CH1: 3, K_CH2: 4, K_TRIGGER: 5}[code])
                elif mode == 9 and code == K_DOWN:
                    emu.w8(PANEL_ROW, min(emu.r8(PANEL_ROW) + 1, 3))
                elif mode == 9 and code == K_UP:
                    emu.w8(PANEL_ROW, max(emu.r8(PANEL_ROW) - 1, 0))
                elif mode == 9 and code == K_MENU:
                    emu.w8(SYSTEM_MODE, 2), emu.w8(PANEL_LEVEL, 0), emu.w8(PANEL_WHICH, 0), emu.w8(PANEL_ROW, 0)

        real_sleep, fnlink.time.sleep = fnlink.time.sleep, lambda s: slept.append(s)
        try:
            kb = Keyboard(image, 2)
            tr = PanelTransport(kb)
            said = {}
            for step in ("ch1", "ok", "down", "ok", "--code 15", "ch2", "", "menu", "trigger", "down", "ok", "menu"):
                kb.scan(40)
                said[len(said), step] = io_capture(lambda: fnlink.main(["press"] + step.split(), transport=tr))
            scope_codes, scope_mode = kb.codes(), kb.e.r8(SYSTEM_MODE)
            kb = Keyboard(image, 3)
            tr = PanelTransport(kb)
            kb.scan(40)
            rc_out, said_out = io_capture(lambda: fnlink.main(["press", "output"], transport=tr))
        finally:
            fnlink.time.sleep = real_sleep
        rcs = [rc for rc, _ in said.values()]
        text = {key: words for key, (_, words) in said.items()}
        print(text[0, "ch1"] + text[2, "down"] + text[6, ""], end="")
        if key_menu:
            check("fnlink press, the second list in an image with the third: `press ch1` in the oscilloscope is sent and the tool says "
                  "CH1's panel is up, on the row of the channel; `ok` goes there, and after `down`, on the probe's row, too, by name "
                  "and by code; `ch2` is refused with a panel up; `press` alone names the panel and its four keys; `menu` closes "
                  "it; in the trigger's panel `ok` goes on its second row; and `press output` in the generator sends the blue key held",
                  rcs == [0, 0, 0, 0, 0, 2, 0, 0, 0, 0, 0, 0] and scope_codes == [3, 15, 12, 15, 15, 10, 6, 12, 15, 10] and scope_mode == 2
                  and "panel        CH1's, the cursor on row 0 (the channel on or off)" in text[0, "ch1"]
                  and "mode         9 (" in text[0, "ch1"]
                  and "panel        CH1's, the cursor on row 1 (the probe's factor)\n" in text[2, "down"]
                  and "keys         menu, up, down, ok\n" in text[6, ""] and "panel        CH1's, the cursor on row 1" in text[6, ""]
                  and "mode         2 (oscilloscope), from 9" in text[7, "menu"]
                  and "panel        the trigger's, the cursor on row 1 (its edge)" in text[9, "down"]
                  and rc_out == 0 and kb.codes() == [23] and "result       sent by the instrument's key scan" in said_out,
                  str(rcs) + str(scope_codes) + "".join(text.values()) + said_out)
        elif key_panels:
            check("fnlink press, the second list: `press ch1` in the oscilloscope is sent and the tool says CH1's panel is up, on the row of "
                  "the channel; `ok` goes there; after `down`, on the probe's row, the tool refuses `ok` with nothing sent and the image "
                  "refuses its code; `ch2` is refused with a panel up; `press` alone names the panel and its keys; `menu` closes it; in "
                  "the trigger's panel `ok` goes on its second row; and `press output` in the generator sends the blue key held",
                  rcs == [0, 0, 0, 2, 1, 2, 0, 0, 0, 0, 0, 0] and scope_codes == [3, 15, 12, 10, 6, 12, 15, 10] and scope_mode == 2
                  and "panel        CH1's, the cursor on row 0 (the channel on or off)" in text[0, "ch1"]
                  and "mode         9 (" in text[0, "ch1"]
                  and "panel        CH1's, the cursor on row 1 (the probe's factor): the blue key is not taken here" in text[2, "down"]
                  and "refused: not a key the image's list has" in text[4, "--code 15"]
                  and "keys         menu, up, down\n" in text[6, ""] and "panel        CH1's, the cursor on row 1" in text[6, ""]
                  and "mode         2 (oscilloscope), from 9" in text[7, "menu"]
                  and "panel        the trigger's, the cursor on row 1 (its edge)" in text[9, "down"]
                  and rc_out == 0 and kb.codes() == [23] and "result       sent by the instrument's key scan" in said_out,
                  str(rcs) + str(scope_codes) + "".join(text.values()) + said_out)
        else:
            check("fnlink press, an image without the second list: `press ch1`, `trigger` and `output` are refused by the tool, and nothing "
                  "is sent but what stock's own list has",
                  rcs[0] == 2 and rcs[8] == 2 and rc_out == 2 and K_CH1 not in scope_codes and K_TRIGGER not in scope_codes
                  and kb.codes() == [], str(rcs) + str(scope_codes))

        class StockKeysTransport(KeyTransport):
            """KeyTransport in the generator with stock's own handler run for every key the scan sends, in a
            second emulator that keeps its RAM from one key to the next; stock's state is copied back to the
            device's after each, so what the tool reads is what stock's code left."""

            def __init__(self, kb, level=1, row=0, tenths=30, waveform=1, deaf=False):
                KeyTransport.__init__(self, kb)
                self.deaf = deaf
                self.h = h = make(image, ram)
                for routine in (KEY_SEND, 0x080423A8, 0x080421D8, 0x08041C38, 0x0804178C, 0x08041610):
                    h.stub(routine, lambda emu: 1)
                h.mu.mem_write(0xE000ED88, struct.pack("<I", 0xF << 20))
                self.reached = []
                for place in (0x080293BC, 0x08035AFC, 0x08009C78, 0x08033F7C, 0x08020E98):
                    h.mu.hook_add(usbemu.UC_HOOK_CODE, lambda mu, addr, size, _: self.reached.append(addr), begin=place, end=place)
                h.w8(SYSTEM_MODE, 3)
                for off, v in ((0xF69, level), (0xF6A, 1), (0xF6B, row), (0xE58, 1), (0xE59, waveform), (0xE60, 50), (0xE61, tenths)):
                    h.w8(STATE_BASE + off, v)
                h.mu.mem_write(STATE_BASE + 0xE5C, struct.pack("<I", 1000))
                h.call(0x08029E14, limit=3000000)       # stock's builder: the table of that waveform and amplitude
                self._copy()

            def _copy(self):
                self.kb.e.mu.mem_write(STATE_BASE, bytes(self.h.mu.mem_read(STATE_BASE, 0x1000)))

            def table(self):
                return struct.unpack("<100H", bytes(self.h.mu.mem_read(0x20000F5A, 200)))

            def _send(self, emu):
                KeyTransport._send(self, emu)
                if not self.deaf:
                    entry = struct.unpack_from("<I", stock, KEY_TABLE - 0x08007000 + 4 * (self.kb.sent[-1][1] - 1))[0]
                    self.h.call(entry & ~1, limit=3000000)
                    self._copy()

        def amplitude(volts, mode=3, **state):
            kb = Keyboard(image, mode)
            tr = StockKeysTransport(kb, **state) if mode == 3 else KeyTransport(kb)
            kb.scan(40)
            before = tr.table() if mode == 3 else ()
            rc, said = io_capture(lambda: fnlink.main(["amplitude"] + ([str(volts)] if volts is not None else []), transport=tr))
            return rc, said, kb.codes(), tr, before

        real_sleep, fnlink.time.sleep = fnlink.time.sleep, lambda s: slept.append(s)
        try:
            rc_a, said_a, codes_a, tr_a, before_a = amplitude(2.5)
            rc_show, said_show, codes_show, _, _ = amplitude(None, tenths=17)
            rc_same, said_same, codes_same, _, _ = amplitude(3.0)
            rc_list, _, codes_list, tr_list, _ = amplitude(1.2, level=0)
            rc_edit, _, codes_edit, tr_edit, _ = amplitude(3.0, level=2, row=0x12, tenths=7, waveform=4)
            rc_low, _, codes_low, tr_low, _ = amplitude(0.1, tenths=4, waveform=0)
            rc_big, _, codes_big, _, _ = amplitude(3.1)
            rc_fine, _, codes_fine, _, _ = amplitude(0.25)
            rc_scope, _, codes_scope, _, _ = amplitude(2.0, mode=2)
            rc_deaf, _, codes_deaf, tr_deaf, _ = amplitude(2.0, deaf=True)
        finally:
            fnlink.time.sleep = real_sleep
        print(said_a, end="")
        gen_a = bytes(tr_a.h.mu.mem_read(STATE_BASE + 0xE58, 10))
        ui = lambda tr: (tr.h.r8(STATE_BASE + 0xF69), tr.h.r8(STATE_BASE + 0xF6B), tr.h.r8(STATE_BASE + 0xE61))
        check("fnlink amplitude, with stock's own handler run for every key ordered: from 3.0 V with the cursor on the frequency of a "
              "square, `amplitude 2.5` orders down, down, ok, five downs, ok, up, up; stock's byte ends at 25, its table is the one its "
              "builder makes for 2.5 V, and the cursor is back on the frequency; no handler reaches the save, the flash routine or "
              "the calibration",
              rc_a == 0 and codes_a == [12, 12, 15, 12, 12, 12, 12, 12, 15, 11, 11] and gen_a[9] == 25 and ui(tr_a) == (1, 0, 25)
              and max(before_a) == round(4094 * 30 / 33 + 20) == 3742 and max(tr_a.table()) == round(4094 * 25 / 33 + 20) == 3122
              and min(tr_a.table()) == 20
              and not tr_a.reached and "amplitude    3.0 V, to be 2.5 V" in said_a and "amplitude    2.5 V\n" in said_a
              and "generator    Square Wave (index 1), 1kHz, duty 50 %, 2.5 V" in said_a,
              str((rc_a, codes_a, gen_a.hex(), ui(tr_a), max(before_a), max(tr_a.table()), tr_a.reached)) + said_a)
        check("fnlink amplitude: with no number it says the amplitude and sends nothing; asked for what it already is, nothing; from "
              "the list of waveforms it goes in with the blue key and comes back out with MENU; from a value being changed, on its "
              "tens, it comes out and goes in again, which stock does on the tenths, and ends in it; down to 0.1 V on a sine, which has "
              "no duty row",
              (rc_show, codes_show) == (0, []) and "amplitude    1.7 V" in said_show and (rc_same, codes_same) == (0, [])
              and "none: it is that already" in said_same
              and rc_list == 0 and codes_list[0] == 15 and codes_list[-1] == 10 and ui(tr_list) == (0, 0, 12)
              and rc_edit == 0 and codes_edit == [15, 15] + [11] * 23 + [15, 15] and ui(tr_edit)[0] == 2
              and ui(tr_edit)[1] & 0x0F == 2 and ui(tr_edit)[2] == 30
              and rc_low == 0 and codes_low == [12, 15, 12, 12, 12, 15, 11] and ui(tr_low) == (1, 0, 1),
              str((rc_show, codes_show, rc_same, codes_same, rc_list, codes_list, ui(tr_list), rc_edit, codes_edit[:4], ui(tr_edit),
                   rc_low, codes_low, ui(tr_low))))
        check("fnlink amplitude: 3.1 V, 0.25 V and the oscilloscope are refused with nothing sent; and with an instrument that takes "
              "the key and does nothing, the command stops after that one key",
              (rc_big, codes_big) == (2, []) and (rc_fine, codes_fine) == (2, []) and (rc_scope, codes_scope) == (2, [])
              and (rc_deaf, codes_deaf) == (2, [12]) and ui(tr_deaf) == (1, 0, 30),
              str((rc_big, codes_big, rc_fine, codes_fine, rc_scope, codes_scope, rc_deaf, codes_deaf)))

        class BenchTransport(EmuTransport):
            """The bench above as fnlink sees it: a scan and the meter chip's frames as bus time goes by,
            and a clock and a sleep that are that bus time."""

            def __init__(self, bench):
                self.bench, self.ms = bench, 0
                EmuTransport.__init__(self, bench.kb.e, self._ms)

            def _ms(self, emu):
                self.ms += 1
                if self.ms % 10 == 0:
                    self.bench.run(1)

            def sleep(self, seconds):
                for _ in range(int(round(seconds * 1000))):
                    self._ms(None)

            def clock(self):
                return self.ms / 1000.0

        def pressed(volts, *words, relative=0):
            """`fnlink press ...` on a multimeter in DC volts with leads that read volts[1] in DC and volts[2] in AC."""
            b = Bench(value=volts[1])
            b.volts = dict(volts)
            k.w8(METER_RELATIVE, relative)
            tr = BenchTransport(b)
            real = fnlink.time.sleep, fnlink.time.monotonic
            fnlink.time.sleep, fnlink.time.monotonic = tr.sleep, tr.clock
            try:
                tr.sleep(0.3)
                out = [io_capture(lambda: fnlink.main(["press"] + list(w), transport=tr)) for w in words]
            finally:
                fnlink.time.sleep, fnlink.time.monotonic = real
            for _, said in out:
                print(said, end="")
            return out, b.kb.codes(), k.r8(METER_POSITION), k.r8(METER_MEASURED)

        nothing = pressed({1: 0.0, 2: 0.004}, [], ["right"])
        mains = pressed({1: 0.0, 2: 230.0}, ["right"], [])
        battery = pressed({1: 9.0, 2: 0.0}, ["left"])
        raw = pressed({1: 0.0, 2: 0.0}, ["--code", "14"], ["move"], ["ok"])
        ref = pressed({1: 0.0, 2: 0.0}, ["right"], relative=1)
        check("fnlink press, in the multimeter's voltage entry: with leads on nothing `press right` is refused at first for want of "
              "the looks, the tool has the multimeter look in DC, sends MOVE, has it look in AC, orders the key again and it goes, "
              "to continuity; with 230 V AC on the leads the tool gets the DC look, sends MOVE, finds AC not under 1 V and sends "
              "nothing more; with 9 V DC it sends nothing at all; `press --code 14` is refused by the image and the tool makes no "
              "look for it; `press move` and `press ok` go; with the reference of PRM on and 0.000 on the screen it sends nothing, and says why",
              [rc for rc, _ in nothing[0]] == [0, 0] and "looks        DC not made, AC not made; now in DC volts" in nothing[0][0][1]
              and "look         DC volts: under 1 V" in nothing[0][1][1] and "look         AC volts: under 1 V" in nothing[0][1][1]
              and nothing[0][1][1].count("order        number") == 2 and "result       sent by the instrument's key scan" in nothing[0][1][1]
              and nothing[1:] == ([4, 14], 2, 5)
              and [rc for rc, _ in mains[0]] == [1, 0] and "in AC volts the multimeter does not stay under 1 V" in mains[0][0][1]
              and "DC not made, AC not made; now in AC volts, under 1 V for 0.00 s" in mains[0][1][1] and mains[1:] == ([4], 1, 2)
              and battery[0][0][0] == 1 and "in DC volts the multimeter does not stay under 1 V" in battery[0][0][1] and battery[1:] == ([], 1, 1)
              and [rc for rc, _ in raw[0]] == [1, 0, 0] and "refused: this key would put the instrument's own source" in raw[0][0][1]
              and "look  " not in raw[0][0][1].replace("looks ", "") and raw[1:] == ([4, 15], 1, 2)
              and ref[0][0][0] == 1 and "no look can be made (the reference of PRM is on" in ref[0][0][1] and "nothing was sent" in ref[0][0][1] and ref[1:] == ([], 1, 1),
              "%s %s %s %s %s" % (nothing[1:], mains[1:], battery[1:], raw[1:], ref[1:]))

        # ---- the named orders: timebase, volts, waveform, duty, function. The tool on the emulated device,
        # with stock's own handler run for every key the scan sends, as for `amplitude` above.
        def io_all(fn):
            """(what fn returned, what it printed and what it said of an error)."""
            import contextlib
            import io
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                rc = fn()
            return rc, buf.getvalue()

        def stock_handlers():
            """A second emulator for stock's handlers, with what they cannot have here stubbed and the places
            no key of the list may reach watched."""
            h = make(image, ram)
            for routine in (KEY_SEND, 0x080423A8, 0x080421D8, 0x08041C38, 0x0804178C, 0x08041610):
                h.stub(routine, lambda emu: 1)
            h.mu.mem_write(0xE000ED88, struct.pack("<I", 0xF << 20))
            reached = []
            for place in (0x080293BC, 0x08035AFC, 0x08009C78, 0x08033F7C, 0x08020E98):
                h.mu.hook_add(usbemu.UC_HOOK_CODE, lambda mu, addr, size, _: reached.append(addr), begin=place, end=place)
            return h, reached

        def stock_key(h, code):
            h.call(struct.unpack_from("<I", stock, KEY_TABLE - 0x08007000 + 4 * (code - 1))[0] & ~1, limit=3000000)

        class ScopeKeysTransport(KeyTransport):
            """KeyTransport in the oscilloscope with stock's own handler run for every key the scan sends, in
            a second emulator that keeps its RAM from one key to the next; stock's state is copied back to
            the device's after each. `deaf` are the codes whose handler is not run. With `busy_ms`, the flag
            of stock's AUTO sequence is up, for which the image refuses an order as busy, until that many
            milliseconds of bus time have gone by; for good with -1."""

            def __init__(self, kb, timebase=16, volts=(6, 6), on=3, arrows=0, probes=(0, 0), cursors=0, deaf=(), busy_ms=0):
                KeyTransport.__init__(self, kb)
                self.deaf, self.busy_ms = deaf, busy_ms
                self.h, self.reached = stock_handlers()
                self.h.w8(SYSTEM_MODE, 2)
                for off, v in ((0x2D, timebase), (2, volts[0]), (3, volts[1]), (6, probes[0]), (7, probes[1]), (0x14, on),
                               (0x15, {3: 2, 1: 1, 2: 0x12}[on]), (0x16, 1 if on == 2 else 0), (0x2E, 1), (0x354, arrows), (0x23A, cursors),
                               (0x2F, 1 if busy_ms else 0)):
                    self.h.w8(STATE_BASE + off, v)
                self._copy()

            def _ms(self, emu):
                KeyTransport._ms(self, emu)
                if self.busy_ms > 0 and self.ms >= self.busy_ms:
                    self.busy_ms = 0
                    self.h.w8(STATE_BASE + 0x2F, 0)
                    self.kb.e.w8(STATE_BASE + 0x2F, 0)

            def _copy(self):
                self.kb.e.mu.mem_write(STATE_BASE, bytes(self.h.mu.mem_read(STATE_BASE, 0x1000)))

            def _send(self, emu):
                KeyTransport._send(self, emu)
                if self.kb.sent[-1][1] not in self.deaf:
                    stock_key(self.h, self.kb.sent[-1][1])
                    self._copy()

            def now(self):
                """(time base, CH1's range, CH2's range, the arrows' byte) in stock's state."""
                return tuple(self.h.r8(STATE_BASE + off) for off in (0x2D, 2, 3, 0x354))

        def scoped(words, mode=2, **state):
            kb = Keyboard(image, mode)
            tr = ScopeKeysTransport(kb, **state) if mode == 2 else KeyTransport(kb)
            kb.scan(40)
            rc, said = io_all(lambda: fnlink.main(list(words), transport=tr))
            return rc, said, kb.codes(), tr.now() if mode == 2 else (), tr

        K_SELECT, K_MOVE, K_LEFT, K_RIGHT = 5, 4, 13, 14
        real_sleep, fnlink.time.sleep = fnlink.time.sleep, lambda s: slept.append(s)
        try:
            tb_fast = scoped(["timebase", "50us"])
            tb_slow = scoped(["timebase", "20 ms"], timebase=11, arrows=0x81)
            tb_cursors = scoped(["timebase", "1ms"], arrows=0x03, cursors=3)
            tb_show = scoped(["timebase"], timebase=19)
            tb_same = scoped(["timebase", "2ms"])
            tb_ends = (scoped(["timebase", "10ns"], timebase=2), scoped(["timebase", "20s"], timebase=27),
                       scoped(["timebase", "50s"], timebase=27))
            tb_bad = [scoped(["timebase", w]) for w in ("3ms", "2", "ms", "2 kV", "2ms/div")]
            tb_mode = scoped(["timebase", "1ms"], mode=3)
            tb_deaf = scoped(["timebase", "500us"], arrows=0x01, deaf=(K_RIGHT,))
            tb_busy = (scoped(["timebase", "1ms"], busy_ms=30), scoped(["timebase", "1ms"], busy_ms=-1))
            v_up = scoped(["volts", "ch1", "1V"], volts=(4, 6))
            v_ch2 = scoped(["volts", "ch2", "100mV"])
            v_trigger = scoped(["volts", "CH2", "5v"], arrows=0x82)
            v_probe = (scoped(["volts", "1", "10V"], volts=(4, 6), probes=(1, 0)), scoped(["volts", "ch1", "200V"], probes=(1, 0)),
                       scoped(["volts", "ch1", "10mV"], probes=(1, 0)))
            v_show = (scoped(["volts", "ch2"], volts=(4, 8), probes=(0, 1)), scoped(["volts", "ch2"], on=1))
            v_off = scoped(["volts", "ch2", "1V"], volts=(6, 4), on=1)
            v_alone = (scoped(["volts", "ch2", "1V"], volts=(6, 4), on=2), scoped(["volts", "ch2", "1V"], volts=(6, 4), on=2, arrows=0x80),
                       scoped(["volts", "ch1", "2V"], on=1, arrows=0x01))
            v_ends = (scoped(["volts", "ch1", "10mV"], volts=(1, 6)), scoped(["volts", "ch1", "10V"], volts=(8, 6)),
                      scoped(["volts", "ch1", "20V"]), scoped(["volts", "ch1", "3V"]))
            v_deaf = scoped(["volts", "ch2", "2V"], deaf=(K_MOVE,))
        finally:
            fnlink.time.sleep = real_sleep
        print(tb_slow[1] + v_ch2[1], end="")
        every = [tb_fast, tb_slow, tb_cursors, tb_show, tb_same, tb_mode, tb_deaf, v_up, v_ch2, v_trigger, v_off, v_deaf,
                 *tb_ends, *tb_bad, *v_probe, *v_show, *v_alone, *v_ends]
        check("fnlink timebase, with stock's own handler run for every key ordered: from 2 ms `timebase 50us` orders right five times "
              "and stock's index goes from 16 to 11; from 50 us with the arrows on the position and on CH2, `timebase 20ms` orders "
              "SELECT twice to the scales, left eight times and SELECT once more, and the arrows' byte is 0x81 again; with the "
              "cursors on and the arrows on them, SELECT once and three times; the two ranges are not touched",
              tb_fast[:4] == (0, tb_fast[1], [K_RIGHT] * 5, (11, 6, 6, 0x00)) and "timebase     2ms per division, to be 50us" in tb_fast[1]
              and "keys         5 of the instrument's own: right right right right right" in tb_fast[1]
              and "timebase     50us per division\n" in tb_fast[1] and "scope        RUN, 50us/div" in tb_fast[1]
              and tb_slow[0] == 0 and tb_slow[2] == [K_SELECT] * 2 + [K_LEFT] * 8 + [K_SELECT] and tb_slow[3] == (19, 6, 6, 0x81)
              and "arrows     position" in tb_slow[1]
              and tb_cursors[0] == 0 and tb_cursors[2] == [K_SELECT, K_RIGHT] + [K_SELECT] * 3 and tb_cursors[3] == (15, 6, 6, 0x03),
              str((tb_fast[0], tb_fast[2:4], tb_slow[0], tb_slow[2:4], tb_cursors[0], tb_cursors[2:4])) + tb_fast[1])
        check("fnlink timebase: alone it shows it and sends nothing; asked for what it is, nothing; down to 10 ns and up to 20 s, "
              "stock's two ends, and 50 s is refused by the tool; a time that is not a step of 1, 2 and 5, one without its unit and "
              "other nonsense are refused with nothing sent; so is any of it in the generator",
              tb_show[0] == 0 and tb_show[2] == [] and "timebase     20ms per division (index 19)" in tb_show[1]
              and tb_same[0] == 0 and tb_same[2] == [] and "none: it is that already" in tb_same[1]
              and tb_ends[0][0] == 0 and tb_ends[0][2] == [K_RIGHT] * 2 and tb_ends[0][3][0] == 0
              and tb_ends[1][0] == 0 and tb_ends[1][2] == [K_LEFT] and tb_ends[1][3][0] == 28
              and tb_ends[2][0] == 2 and tb_ends[2][2] == [] and "10ns, 20ns, 50ns ... 20s per division" in tb_ends[2][1]
              and all(r[0] == 2 and r[2] == [] and "Nothing was sent" in r[1] for r in tb_bad)
              and tb_mode[0] == 2 and tb_mode[2] == [] and "the time base is the oscilloscope's" in tb_mode[1],
              str([(r[0], r[2]) for r in (tb_show, tb_same, *tb_ends, *tb_bad, tb_mode)]))
        check("fnlink timebase, a key that does not do what it does (its handler not run): after SELECT twice and one right the tool "
              "finds the time base where it was, says so, and sends nothing more",
              tb_deaf[0] == 2 and tb_deaf[2] == [K_SELECT, K_SELECT, K_RIGHT] and tb_deaf[3] == (16, 6, 6, 0x00)
              and "after `right` (key 3 of this command) the instrument is not at 1ms per division" in tb_deaf[1]
              and "nothing more was sent" in tb_deaf[1], str(tb_deaf[:4]))
        check("fnlink timebase, the instrument in the middle of something (the flag of stock's AUTO sequence up): the order is refused "
              "as busy and given again until it goes, and the tool says how many times; with the flag up for good it gives up after "
              "two seconds with nothing sent",
              tb_busy[0][0] == 0 and tb_busy[0][2] == [K_RIGHT] and tb_busy[0][3][0] == 15
              and fnlink.re.search(r"busy         [0-9]+ orders? refused while the instrument was in the middle of something", tb_busy[0][1]) is not None
              and tb_busy[1][0] == 2 and tb_busy[1][2] == [] and "`right` was not sent (refused: the instrument is in the middle of something" in tb_busy[1][1],
              str([(r[0], r[2], r[3]) for r in tb_busy]) + tb_busy[0][1])
        check("fnlink volts: `volts ch1 1V` from 200 mV orders up twice; `volts ch2 100mV` with the arrows on CH1 orders MOVE, down "
              "three times and MOVE again, and CH1's range is not touched; with the arrows on the trigger level and on CH2, SELECT "
              "once, up twice and SELECT twice; the time base is not touched",
              v_up[0] == 0 and v_up[2] == [K_UP] * 2 and v_up[3] == (16, 6, 6, 0x00) and "volts        CH1 200mV per division, to be 1V" in v_up[1]
              and v_ch2[0] == 0 and v_ch2[2] == [K_MOVE] + [K_DOWN] * 3 + [K_MOVE] and v_ch2[3] == (16, 6, 3, 0x00)
              and "keys         5 of the instrument's own: move down down down move" in v_ch2[1] and "volts        CH2 100mV per division\n" in v_ch2[1]
              and v_trigger[0] == 0 and v_trigger[2] == [K_SELECT] + [K_UP] * 2 + [K_SELECT] * 2 and v_trigger[3] == (16, 6, 8, 0x82),
              str((v_up[0], v_up[2:4], v_ch2[0], v_ch2[2:4], v_trigger[0], v_trigger[2:4])) + v_ch2[1])
        check("fnlink volts, the probe: with CH1's at X10 the volts asked for are the screen's, `volts ch1 10V` is stock's index 6 "
              "and the ends are 100 mV and 100 V; alone it shows the range, the probe and whether the channel is off",
              v_probe[0][0] == 0 and v_probe[0][2] == [K_UP] * 2 and v_probe[0][3][1] == 6
              and v_probe[1][0] == 2 and v_probe[1][2] == [] and "100mV, 200mV, 500mV ... 100V per division" in v_probe[1][1]
              and v_probe[2][0] == 2 and v_probe[2][2] == []
              and v_show[0][0] == 0 and v_show[0][2] == [] and "volts        CH2 50V per division (index 8, probe X10)\n" in v_show[0][1]
              and v_show[1][0] == 0 and "; the channel is off" in v_show[1][1], str([(r[0], r[2], r[3]) for r in v_probe + v_show]))
        check("fnlink volts, one channel: a channel that is off is refused with nothing sent; CH2 alone with the arrows on CH1, "
              "which stock's MOVE does not change there, is refused with nothing sent; CH2 alone with the arrows on it goes, and "
              "CH1 alone with the arrows on its position; the ends are stock's, 10 mV and 10 V, and a range past them or not a step "
              "is refused",
              v_off[0] == 2 and v_off[2] == [] and "CH2 is off" in v_off[1]
              and v_alone[0][0] == 2 and v_alone[0][2] == [] and "CH2 is the only channel on and up and down are acting on CH1" in v_alone[0][1]
              and v_alone[1][0] == 0 and v_alone[1][2] == [K_UP] * 2 and v_alone[1][3] == (16, 6, 6, 0x80)
              and v_alone[2][0] == 0 and v_alone[2][2] == [K_SELECT] * 2 + [K_UP] + [K_SELECT] and v_alone[2][3] == (16, 7, 6, 0x01)
              and v_ends[0][0] == 0 and v_ends[0][2] == [K_DOWN] and v_ends[0][3][1] == 0
              and v_ends[1][0] == 0 and v_ends[1][2] == [K_UP] and v_ends[1][3][1] == 9
              and all(r[0] == 2 and r[2] == [] for r in v_ends[2:]),
              str([(r[0], r[2], r[3]) for r in (v_off, *v_alone, *v_ends)]))
        check("fnlink volts, MOVE not doing what it does: the tool stops after it, before any up or down, and says where the arrows are; "
              "and in none of these runs does a handler reach the save, the flash routine, the power function, the option bytes or "
              "the calibration",
              v_deaf[0] == 2 and v_deaf[2] == [K_MOVE] and v_deaf[3] == (16, 6, 6, 0x00)
              and "after `move` (key 1 of this command) the instrument is not with up and down acting on CH2" in v_deaf[1]
              and not any(r[4].reached for r in every if r[3]), str(v_deaf[:4]))

        # -- the third list with the tool, stock's own handler run for every key: the menu, PRM's panel and its grid, and
        # the three settings of a channel's panel by their names
        def session(steps, **state):
            """fnlink run once for each of `steps` on one oscilloscope."""
            kb = Keyboard(image, 2)
            tr = ScopeKeysTransport(kb, **state)
            out = []
            for words in steps:
                kb.scan(40)
                out.append(io_all(lambda: fnlink.main(words.split(), transport=tr)))
            return out, kb.codes(), tr

        real_sleep, fnlink.time.sleep = fnlink.time.sleep, lambda s: slept.append(s)
        try:
            m_out, m_codes, m_tr = session(["press menu", "press"] + ["press down"] * 6 + ["press ok", "press ok", "press --code 15",
                                           "press down", "press ok", "press right", "press menu", "press menu"])
            g_out, g_codes, g_tr = session(["press prm", "press ok", "press right", "press down", "press ok", "press up", "press menu"])
            p_x10 = scoped(["probe", "ch1", "x10"])
            p_x1 = scoped(["probe", "CH1", "X1"], probes=(1, 0))
            c_dc = scoped(["coupling", "ch2", "dc"])
            f_on = scoped(["fft", "1", "on"])
            r_show = [scoped(words.split()) for words in ("probe ch2", "coupling ch1", "fft ch2")]
            r_same = scoped(["probe", "ch1", "x1"])
            r_mode = scoped(["fft", "ch1", "on"], mode=3)
            r_deaf = scoped(["probe", "ch1", "x10"], deaf=(K_OK,))
            r_alone = (scoped(["coupling", "ch1", "dc"], on=2), scoped(["coupling", "ch2", "dc"], on=2))
            d_out, d_codes, d_tr = session(["display", "display xy", "display xy", "display", "display yt"])
            d_low, d_low_codes, d_low_tr = session(["press menu", "press down", "press down", "press menu", "display xy"])
            d_mode = scoped(["display", "xy"], mode=3)
            d_deaf = scoped(["display", "xy"], deaf=(K_OK,))
            r_stays = scoped(["press", "ch1"], on=2)[4]
            r_stays.kb.scan(40)
            r_down = io_all(lambda: fnlink.main(["press", "down"], transport=r_stays))
            kb = Keyboard(image, 1)
            kb.e.w8(METER_POSITION, 1), kb.e.w8(METER_MEASURED, 1)
            tr = KeyTransport(kb)
            prm_said = []
            for measured, words in ((1, "press"), (1, "press prm"), (2, "press prm"), (2, "press --code 7")):
                kb.e.w8(METER_MEASURED, measured)
                kb.scan(40)
                prm_said.append(io_all(lambda: fnlink.main(words.split(), transport=tr)))
            prm_codes = kb.codes()

            class MeterPrmTransport(KeyTransport):
                """KeyTransport in the multimeter's DC volts with stock's own handler run for every key the
                scan sends, as ScopeKeysTransport has it for the oscilloscope; `screen` is the screen's byte,
                ms[0xF35], 0 with a number up."""

                def __init__(self, kb, screen):
                    KeyTransport.__init__(self, kb)
                    self.h, self.reached = stock_handlers()
                    self.h.w8(SYSTEM_MODE, 1)
                    for addr, v in ((METER_POSITION, 1), (METER_MEASURED, 1), (STATE_BASE + 0xF35, screen)):
                        self.h.w8(addr, v)
                    self.kb.e.mu.mem_write(STATE_BASE, bytes(self.h.mu.mem_read(STATE_BASE, 0x1000)))

                def _send(self, emu):
                    KeyTransport._send(self, emu)
                    stock_key(self.h, self.kb.sent[-1][1])
                    self.kb.e.mu.mem_write(STATE_BASE, bytes(self.h.mu.mem_read(STATE_BASE, 0x1000)))

            ref_said, ref_bytes, ref_codes, ref_reached = [], [], [], []
            for screen, orders in ((1, 1), (2, 1), (0, 2)):
                kb = Keyboard(image, 1)
                rt = MeterPrmTransport(kb, screen)
                for _ in range(orders):
                    kb.scan(40)
                    ref_said.append(io_all(lambda: fnlink.main(["press", "prm"], transport=rt)))
                    ref_bytes.append(rt.h.r8(STATE_BASE + 0xF3D))
                ref_codes += kb.codes()
                ref_reached += rt.reached
            if meter_trend:
                # the graph's two keys as orders, with stock's own handlers run for each
                kb = Keyboard(image, 1)
                at = MeterPrmTransport(kb, 0)
                stock_before = bytes(at.h.mu.mem_read(STATE_BASE, 0x1000))
                arrow_said, arrow_graph = [], []
                for word in ("up", "up", "down", "up"):
                    kb.scan(40)
                    arrow_said.append(io_all(lambda: fnlink.main(["press", word], transport=at)))
                    arrow_graph.append(tuple(kb.e.mu.mem_read(T_ON, 2)))
                arrow_stock = bytes(at.h.mu.mem_read(STATE_BASE, 0x1000)) == stock_before
                kb.e.w8(METER_SEQUENCE, 0x10)
                kb.scan(40)
                arrow_said.append(io_all(lambda: fnlink.main(["press", "down"], transport=at)))
                arrow_graph.append(tuple(kb.e.mu.mem_read(T_ON, 2)))
                rc_info3, said_info3 = io_capture(lambda: fnlink.main(["info"], transport=EmuTransport(kb.e)))
                check("fnlink press, up and down in the multimeter of an image with the graph, stock's handlers run for each: "
                      "up puts the graph on, up again takes the next pace, down takes it off and up puts it back at that pace, "
                      "each sent by the scan and none changing a byte of stock's state; with ms[0xF5D] not 0 the tool refuses "
                      "down and sends nothing; `info` says the two go as orders",
                      [rc for rc, _ in arrow_said] == [0, 0, 0, 0, 2] and kb.codes() == [11, 11, 12, 11]
                      and arrow_graph == [(1, 0), (1, 1), (0, 1), (1, 1), (1, 1)] and arrow_stock and not at.reached
                      and all("result       sent by the instrument's key scan" in said for _, said in arrow_said[:4])
                      and "down is not a key the list has for mode 1" in arrow_said[4][1] and "Nothing was sent" in arrow_said[4][1]
                      and rc_info3 == 0 and "the two keys go as orders too (press up, press down)" in said_info3,
                      str(arrow_graph) + str(kb.codes()) + "".join(said for _, said in arrow_said)[-600:])
            kb = Keyboard(image, 2)
            wt = KeyTransport(kb)
            kb.press(3)                                  # MOVE on the pins, let go: one key for the count
            kb.scan(6)
            kb.release()
            kb.scan(5)
            watch_said = [io_all(lambda: fnlink.main(words.split(), transport=wt))
                          for words in ("keyboard", "lock --seconds 1", "keyboard", "lock --off", "info", "press")]
            watch_codes = kb.codes()
        finally:
            fnlink.time.sleep = real_sleep
        m_rc, m_text = [rc for rc, _ in m_out], [said for _, said in m_out]
        g_rc, g_text = [rc for rc, _ in g_out], [said for _, said in g_out]
        base12 = bytes(r_show[0][4].h.mu.mem_read(STATE_BASE, 12))         # the two channels' settings with no key sent
        mask_before = struct.unpack("<H", bytes(stock_handlers()[0].mu.mem_read(STATE_BASE + 0x4C, 2)))[0]
        if key_menu:
            print(m_text[0] + m_text[8] + g_text[1] + p_x10[1] + c_dc[1], end="")
            check("fnlink press, the third list: `press menu` in the oscilloscope puts up the menu's list and the tool says which "
                  "entry the cursor is on; `press` alone lists menu, up, down and ok; six downs are the persistence; `ok` goes "
                  "into its panel, where on row 0 the tool refuses `ok` with nothing sent and the image its code; after `down`, "
                  "`ok` sets ms[0x3C] to 1; `right` is refused there; `menu` goes back to the list and `menu` again to the "
                  "oscilloscope",
                  m_rc == [0] * 9 + [2, 1, 0, 0, 2, 0, 0] and m_codes == [K_MENU] + [K_DOWN] * 6 + [K_OK, K_DOWN, K_OK, K_MENU, K_MENU]
                  and "mode         9 (" in m_text[0] and "menu         the oscilloscope's list, the cursor on entry 0 (the display's mode)" in m_text[0]
                  and "keys         menu, up, down, ok\n" in m_text[1]
                  and "the cursor on entry 6 (the persistence)" in m_text[7]
                  and "panel        of the persistence (entry 6 of the menu), the cursor's byte 0x00" in m_text[8]
                  and "refused: not a key the image's list has" in m_text[10]
                  and "the cursor's byte 0x01" in m_text[12] and m_tr.h.r8(STATE_BASE + 0x3C) == 1
                  and "menu         the oscilloscope's list, the cursor on entry 6" in m_text[14]
                  and "mode         2 (oscilloscope), from 9" in m_text[15] and m_tr.h.r8(STATE_BASE + 0xF68) == 2 and not m_tr.reached,
                  str(m_rc) + str(m_codes) + "".join(m_text))
            check("fnlink press, the third list: `press prm` puts up the panel of the measurements, `ok` its grid, on cell 0 of CH1; "
                  "`right` and `down` are cell 5, where `ok` changes bit 5 of CH1's mask and nothing else of it; `up` is refused "
                  "there; and `menu` closes it all from the grid, the panel having been put up by its key (as on the unit)",
                  g_rc == [0, 0, 0, 0, 0, 2, 0] and g_codes == [K_PRM, K_OK, K_RIGHT, K_DOWN, K_OK, K_MENU]
                  and "panel        of the measurements (entry 2 of the menu), the cursor's byte 0x00" in g_text[0]
                  and "panel        the grid of the measurements, of CH1, the cursor on cell 0 of 12" in g_text[1]
                  and "the cursor on cell 5 of 12" in g_text[3]
                  and struct.unpack("<H", bytes(g_tr.h.mu.mem_read(STATE_BASE + 0x4C, 2)))[0] == mask_before ^ 0x20
                  and "mode         2 (oscilloscope), from 9" in g_text[6]
                  and g_tr.h.r8(STATE_BASE + 0xF68) == 2 and not g_tr.reached, str(g_rc) + str(g_codes) + "".join(g_text))
            check("fnlink probe, coupling and fft, with stock's own handler run for every key ordered: `probe ch1 x10` orders CH1, "
                  "down, the blue key and MENU, and stock's byte of the probe is 1, back in the oscilloscope; `probe ch1 x1` from "
                  "X10 the same keys, and it is 0; `coupling ch2 dc` orders CH2, down twice, the blue key and MENU, and CH2's "
                  "coupling is 1; `fft 1 on` three downs, and CH1's FFT is 1; nothing else of the two channels' twelve bytes changes",
                  p_x10[0] == 0 and p_x10[2] == [K_CH1, K_DOWN, K_OK, K_MENU] and "probe        CH1 X1, to be X10" in p_x10[1]
                  and "keys         4 of the instrument's own: ch1 down ok menu" in p_x10[1] and "probe        CH1 X10\n" in p_x10[1]
                  and p_x10[4].h.r8(STATE_BASE + 6) == 1 and p_x10[4].h.r8(STATE_BASE + 0xF68) == 2
                  and p_x1[0] == 0 and p_x1[2] == [K_CH1, K_DOWN, K_OK, K_MENU] and p_x1[4].h.r8(STATE_BASE + 6) == 0
                  and c_dc[0] == 0 and c_dc[2] == [K_CH2, K_DOWN, K_DOWN, K_OK, K_MENU] and "coupling     CH2 AC, to be DC" in c_dc[1]
                  and "coupling     CH2 DC\n" in c_dc[1] and c_dc[4].h.r8(STATE_BASE + 1) == 1
                  and f_on[0] == 0 and f_on[2] == [K_CH1] + [K_DOWN] * 3 + [K_OK, K_MENU] and "fft          CH1 on\n" in f_on[1]
                  and f_on[4].h.r8(STATE_BASE + 10) == 1
                  and all(bytes(r[4].h.mu.mem_read(STATE_BASE, 12)) == base12[:at] + b"\x01" + base12[at + 1:]
                          for r, at in ((p_x10, 6), (c_dc, 1), (f_on, 10)))
                  and not any(r[4].reached for r in (p_x10, p_x1, c_dc, f_on)),
                  str([(r[0], r[2], bytes(r[4].h.mu.mem_read(STATE_BASE, 12)).hex()) for r in (p_x10, p_x1, c_dc, f_on)]) + p_x10[1] + f_on[1])
            d_keys = [K_MENU, K_OK, K_OK, K_MENU, K_MENU]
            check("fnlink display, with stock's own handler run for every key ordered: alone it shows Y-T and sends nothing; `display "
                  "xy` orders MENU, the blue key twice and MENU twice, stock's byte ms[0x34] is 1 and the oscilloscope is back in "
                  "mode 2; asked again, nothing; `display yt` the same five keys, and the byte is 0; the channels' twelve bytes do "
                  "not change, and no handler reaches the save, the flash routine, the power function or the calibration",
                  [rc for rc, _ in d_out] == [0] * 5 and d_codes == d_keys * 2
                  and d_out[0][1] == "display      Y-T\n" and "display      Y-T, to be X-Y" in d_out[1][1]
                  and "keys         5 of the instrument's own: menu ok ok menu menu" in d_out[1][1] and "display      X-Y\n" in d_out[1][1]
                  and "none: it is that already" in d_out[2][1] and d_out[3][1] == "display      X-Y\n"
                  and "display      X-Y, to be Y-T" in d_out[4][1] and "display      Y-T\n" in d_out[4][1]
                  and d_tr.h.r8(STATE_BASE + 0x34) == 0 and d_tr.h.r8(STATE_BASE + 0xF68) == 2
                  and bytes(d_tr.h.mu.mem_read(STATE_BASE, 12)) == base12 and not d_tr.reached,
                  str(([rc for rc, _ in d_out], d_codes)) + "".join(said for _, said in d_out))
            check("fnlink display, after the menu's list was left with its cursor two entries down: where stock's MENU leaves the "
                  "cursor when the list comes up again, the order gets to the first entry and sets X-Y; in the generator it is "
                  "refused with nothing sent; and with the blue key not doing what it does (its handler not run) the tool stops "
                  "after it and says that the menu is up and how to close it",
                  d_low[4][0] == 0 and "display      X-Y\n" in d_low[4][1] and d_low_tr.h.r8(STATE_BASE + 0x34) == 1
                  and d_low_tr.h.r8(STATE_BASE + 0xF68) == 2 and not d_low_tr.reached
                  and d_low_codes[:4] == [K_MENU, K_DOWN, K_DOWN, K_MENU] and d_low_codes[4] == K_MENU and d_low_codes[-4:] == d_keys[1:]
                  and all(code == K_UP for code in d_low_codes[5:-4])
                  and d_mode[0] == 2 and d_mode[2] == [] and "Nothing was sent" in d_mode[1]
                  and d_deaf[0] == 2 and d_deaf[2] == [K_MENU, K_OK]
                  and "after `ok` (key 2 of this command) the instrument is not in the panel of the display's mode" in d_deaf[1]
                  and "`press menu` closes it" in d_deaf[1],
                  str((d_low[4][0], d_low_codes, d_mode[0], d_mode[2], d_deaf[0], d_deaf[2])) + d_low[4][1] + d_deaf[1])
            check("fnlink probe, coupling and fft: alone each shows the setting and sends nothing; asked for what it is, nothing; in "
                  "the generator it is refused with nothing sent; with the blue key not doing what it does (its handler not run) "
                  "the tool stops after it, says that the setting has not changed and that a panel is up, and how to close it; "
                  "with CH2 alone on, `coupling ch2 dc` goes and `coupling ch1 dc` is refused with nothing sent, because in the "
                  "panel of a channel that is off stock's down does not leave the first row (`press ch1`, `press down`: row 0)",
                  all(r[0] == 0 and r[2] == [] for r in r_show) and "probe        CH2 X1\n" in r_show[0][1]
                  and "coupling     CH1 AC\n" in r_show[1][1] and "fft          CH2 off\n" in r_show[2][1]
                  and r_same[0] == 0 and r_same[2] == [] and "none: it is that already" in r_same[1]
                  and r_mode[0] == 2 and r_mode[2] == [] and "Nothing was sent" in r_mode[1]
                  and r_deaf[0] == 2 and r_deaf[2] == [K_CH1, K_DOWN, K_OK]
                  and "after `ok` (key 3 of this command) the instrument is not with the probe's factor of CH1 changed" in r_deaf[1]
                  and "A panel is up: `press menu` closes it" in r_deaf[1]
                  and r_alone[0][0] == 2 and r_alone[0][2] == [] and "CH1 is off" in r_alone[0][1]
                  and r_alone[1][0] == 0 and r_alone[1][2] == [K_CH2, K_DOWN, K_DOWN, K_OK, K_MENU] and r_alone[1][4].h.r8(STATE_BASE + 1) == 1
                  and r_down[0] == 0 and r_stays.kb.codes() == [K_CH1, K_DOWN] and "panel        CH1's, the cursor on row 0" in r_down[1],
                  str([(r[0], r[2]) for r in (*r_show, r_same, r_mode, r_deaf, *r_alone)]) + r_deaf[1] + r_alone[0][1] + r_down[1])
            check("fnlink press, PRM in the multimeter: in DC volts `press` alone lists it and `press prm` is sent (with no handler "
                  "run here the reference stays as it was, and the tool says so and returns 1); in AC volts the tool refuses it "
                  "with nothing sent, and the image refuses its code",
                  [rc for rc, _ in prm_said] == [0, 1, 2, 1] and prm_codes == [K_PRM]
                  and "keys         auto, move, left, right, ok, scope, generator, prm%s\n" % (", up, down" if meter_trend else "") in prm_said[0][1]
                  and "result       sent by the instrument's key scan" in prm_said[1][1]
                  and "reference    not changed, still off" in prm_said[1][1]
                  and "refused: not a key the image's list has" in prm_said[3][1], str(prm_codes) + "".join(said for _, said in prm_said))
            if manifest.get("key_watch"):
                print(watch_said[0][1] + watch_said[1][1], end="")
                check("fnlink keyboard and lock: `keyboard` lists MOVE, found once, and no lock; `lock --seconds 1` says the keys "
                      "are dropped, takes the lock off at its end and says none was dropped; `keyboard` then has no lock; "
                      "`lock --off` says so too; `info` has the line of the keys counted and the flash's size; `press` alone "
                      "ends with the keyboard's lines; and none of them sends a key",
                      [rc for rc, _ in watch_said] == [0] * 6 and watch_codes == [4]
                      and "  MOVE            1   (code 4)" in watch_said[0][1] and "lock         none: the keyboard's keys go through; 0 keys dropped" in watch_said[0][1]
                      and "lock         the keyboard's keys are dropped for 1 s, all but power" in watch_said[1][1]
                      and "lock         taken off; 0 keys were dropped under it" in watch_said[1][1]
                      and "lock         none" in watch_said[2][1] and "lock         none" in watch_said[3][1]
                      and "keys         the keyboard's keys are counted by code (keyboard)" in watch_said[4][1]
                      and "flash        " in watch_said[4][1] and "keyboard     1 keys found on it" in watch_said[5][1],
                      "".join(said for _, said in watch_said))
            else:
                check("fnlink keyboard and lock, an image without --key-watch: both are refused by the tool, which says what "
                      "they take, and `press` alone has no line of the keyboard",
                      [rc for rc, _ in watch_said[:4]] == [2] * 4 and all("--key-watch" in said for _, said in watch_said[:4])
                      and "keyboard " not in watch_said[5][1] and watch_codes == [4], "".join(said for _, said in watch_said))
            print(ref_said[0][1] + ref_said[2][1], end="")
            check("fnlink press, PRM in the multimeter with stock's handler run for it: with the screen's byte at 1 or at 2 the key "
                  "is sent, ms[0xF3D] stays 0, and the tool says the reference is not changed, with the byte it read, and "
                  "returns 1; with the byte at 0 the first `press prm` sets ms[0xF3D] and the tool shows REF on, the second "
                  "clears it, and neither has that line",
                  [rc for rc, _ in ref_said] == [1, 1, 0, 0] and ref_bytes == [0, 0, 1, 0] and ref_codes == [K_PRM] * 4 and not ref_reached
                  and all("result       sent by the instrument's key scan" in said for _, said in ref_said)
                  and "reference    not changed, still off: stock takes PRM only while the screen has a number, and its byte read 1 before" in ref_said[0][1]
                  and "its byte read 2 before" in ref_said[1][1]
                  and "REF on" in ref_said[2][1] and "REF on" not in ref_said[3][1]
                  and not any("reference " in said for _, said in ref_said[2:]),
                  str(ref_bytes) + str(ref_codes) + str(ref_reached) + "".join(said for _, said in ref_said))
        else:
            check("fnlink display, an image without the third list: alone it shows the mode; `display xy` is refused by the tool, "
                  "which says what it takes, and no key is sent",
                  d_out[0] == (0, "display      Y-T\n") and d_out[1][0] == 2 and "--key-menu" in d_out[1][1] and d_codes == []
                  and d_deaf[0] == 2 and d_deaf[2] == [], str((d_out[:2], d_codes, d_deaf[:3])))
            check("fnlink, an image without the third list: `press menu` and `press prm` in the oscilloscope, `probe ch1 x10`, "
                  "`coupling ch2 dc`, `fft 1 on` and `press prm` in the multimeter are refused by the tool, or by the image, and "
                  "no key is sent for any; alone, the three still show the setting",
                  m_rc[0] == 2 and g_rc[0] == 2 and K_MENU not in m_codes and K_PRM not in g_codes
                  and all(r[0] == 2 and r[2] == [] and "--key-menu" in r[1] for r in (p_x10, c_dc, f_on))
                  and all(r[0] == 0 and r[2] == [] for r in r_show) and "probe        CH2 X1\n" in r_show[0][1]
                  and [rc for rc, _ in prm_said][1:] == [2, 2, 1] and prm_codes == [],
                  str((m_rc, g_rc, m_codes, g_codes, [(r[0], r[2]) for r in (p_x10, c_dc, f_on)], prm_codes)))

        # -- the generator: the waveform and the duty
        def built(waveform, duty, tenths=30):
            """The table stock's own builder makes for a waveform, a duty and an amplitude."""
            h, _ = stock_handlers()
            h.w8(SYSTEM_MODE, 3)
            for off, v in ((0xE58, 1), (0xE59, waveform), (0xE60, duty), (0xE61, tenths)):
                h.w8(STATE_BASE + off, v)
            h.mu.mem_write(STATE_BASE + 0xE5C, struct.pack("<I", 1000))
            h.call(0x08029E14, limit=3000000)
            return struct.unpack("<100H", bytes(h.mu.mem_read(0x20000F5A, 200)))

        def generated(words, duty=50, **state):
            kb = Keyboard(image, 3)
            tr = StockKeysTransport(kb, **state)
            if duty != 50:
                tr.h.w8(STATE_BASE + 0xE60, duty)
                tr.h.call(0x08029E14, limit=3000000)
                tr._copy()
            kb.scan(40)
            rc, said = io_all(lambda: fnlink.main(list(words), transport=tr))
            now = tuple(tr.h.r8(STATE_BASE + off) for off in (0xE59, 0xE60, 0xF69, 0xF6B))     # waveform, duty, level, row and digit
            return rc, said, kb.codes(), now, tr

        last_wave = max([12] + [m["index"] for m in menu])
        real_sleep, fnlink.time.sleep = fnlink.time.sleep, lambda s: slept.append(s)
        try:
            w_sine = generated(["waveform", "sine"])
            w_list = generated(["waveform", "4"], level=0)
            w_none = generated(["waveform", "half"], level=2, row=0x11)
            w_row = generated(["waveform", "Sawtooth", "wave"], row=2)
            w_show = generated(["waveform"], waveform=7)
            w_same = generated(["waveform", "square"])
            w_bad = [generated(["waveform", w]) for w in ("index", "nothing like it", str(last_wave + 1))]
            w_last = generated(["waveform", str(last_wave)], level=0, waveform=last_wave - 2)
            w_added = generated(["waveform", menu[1]["label"].split()[0]], waveform=12) if len(menu) > 1 else None
            w_scope = scoped(["waveform", "sine"])
            d_25 = generated(["duty", "25"])
            d_top = generated(["duty", "100"], duty=93, level=0)
            d_far = generated(["duty", "7"], duty=93, row=2, waveform=2)
            d_edit = generated(["duty", "60"], level=2, row=0x11)
            d_zero = generated(["duty", "0"], duty=5)
            d_show = (generated(["duty"], duty=37), generated(["duty"], waveform=0))
            d_same = generated(["duty", "50"])
            d_bad = [generated(["duty", "101"]), generated(["duty", "-1"]), generated(["duty", "30"], waveform=0),
                     generated(["duty", "30"], waveform=3, level=0)]
            d_scope = scoped(["duty", "30"])
            d_deaf = generated(["duty", "48"], deaf=True)
        finally:
            fnlink.time.sleep = real_sleep
        print(w_none[1] + d_25[1], end="")
        gens = [w_sine, w_list, w_none, w_row, w_show, w_same, w_last, d_25, d_top, d_far, d_edit, d_zero, d_same, d_deaf, *w_bad, *d_show, *d_bad]
        check("fnlink waveform, with stock's own handler run for every key ordered: from a square with the cursor on the frequency, "
              "`waveform sine` orders MENU, up and the blue key, and stock's table is its builder's for a sine; from the list, "
              "`waveform 4` is three downs and nothing else; from the tens of the duty being changed, `waveform half` is MENU twice, "
              "down twice and the blue key, and it says that the cursor is left on the frequency because that waveform has no duty; "
              "from the amplitude's row to the sawtooth and back on the amplitude's row",
              w_sine[0] == 0 and w_sine[2] == [K_MENU, K_UP, K_OK] and w_sine[3] == (0, 50, 1, 0) and w_sine[4].table() == built(0, 50)
              and built(0, 50) != built(1, 50) and "waveform     1 (Square Wave), to be 0 (Sine Wave)" in w_sine[1]
              and "generator    Sine Wave (index 0)" in w_sine[1]
              and w_list[0] == 0 and w_list[2] == [K_DOWN] * 3 and w_list[3] == (4, 50, 0, 0) and w_list[4].table() == built(4, 50)
              and w_none[0] == 0 and w_none[2] == [K_MENU, K_MENU, K_DOWN, K_DOWN, K_OK] and w_none[3] == (3, 50, 1, 0)
              and "cursor       this waveform has no row for the duty: the cursor is left on the frequency's" in w_none[1]
              and w_row[0] == 0 and w_row[2] == [K_MENU, K_DOWN, K_OK, K_DOWN, K_DOWN] and w_row[3] == (2, 50, 1, 2),
              str([(r[0], r[2], r[3]) for r in (w_sine, w_list, w_none, w_row)]) + w_sine[1])
        check("fnlink waveform: alone it shows the list and sends nothing; asked for the one it is on, nothing; a name two waveforms "
              "start with, one that none has and a number past the list are refused with nothing sent; the last of the list is "
              "reached%s; in the oscilloscope it is refused" % ("; and an entry the image added, by the start of its name" if w_added else ""),
              w_show[0] == 0 and w_show[2] == [] and "waveform     7 (Index Up)" in w_show[1] and "  12  Lorentz waves" in w_show[1]
              and w_same[0] == 0 and w_same[2] == [] and "none: it is that already" in w_same[1]
              and all(r[0] == 2 and r[2] == [] and "Nothing was sent" in r[1] for r in w_bad)
              and "is 7 (Index Up) and 8 (Index Decrease)" in w_bad[0][1] and "the list has waveforms 0 to %d" % last_wave in w_bad[2][1]
              and w_last[0] == 0 and w_last[2] == [K_DOWN] * 2 and w_last[3][0] == last_wave
              and (w_added is None or (w_added[0] == 0 and w_added[2] == [K_MENU, K_DOWN, K_DOWN, K_OK] and w_added[3][0] == 14))
              and w_scope[0] == 2 and w_scope[2] == [] and "the waveform is the signal generator's" in w_scope[1],
              str([(r[0], r[2], r[3]) for r in (w_show, w_same, *w_bad, w_last)]) + str(w_added and w_added[:4]))
        check("fnlink duty, with stock's own handler run for every key ordered: from 50 % on a square with the cursor on the frequency, "
              "`duty 25` orders down, the blue key, five downs, left, two downs, the blue key and up; stock's byte ends at 25, its "
              "table is its builder's for 25 %, and the cursor is back on the frequency; from the list and 93 %, `duty 100` goes in "
              "with the blue key, seven ups, and out with MENU; `duty 7` from 93 % of a sawtooth, on the amplitude's row, is six "
              "downs, left and eight downs, and ends on the amplitude's row; from the tens of the duty being changed it comes out, "
              "goes in on the units, and is left changing it; down to 0",
              d_25[0] == 0 and d_25[2] == [K_DOWN, K_OK] + [K_DOWN] * 5 + [K_LEFT] + [K_DOWN] * 2 + [K_OK, K_UP] and d_25[3] == (1, 25, 1, 0)
              and d_25[4].table() == built(1, 25) and built(1, 25) != built(1, 50) and "duty         50 %, to be 25 %" in d_25[1]
              and "duty         25 %\n" in d_25[1] and "generator    Square Wave (index 1), 1kHz, duty 25 %" in d_25[1]
              and d_top[0] == 0 and d_top[2] == [K_OK, K_DOWN, K_OK] + [K_UP] * 7 + [K_OK, K_MENU] and d_top[3] == (1, 100, 0, 0)
              and d_top[4].table() == built(1, 100)
              and d_far[0] == 0 and d_far[2] == [K_UP, K_OK] + [K_DOWN] * 6 + [K_LEFT] + [K_DOWN] * 8 + [K_OK, K_DOWN] and d_far[3] == (2, 7, 1, 2)
              and d_far[4].table() == built(2, 7)
              and d_edit[0] == 0 and d_edit[2] == [K_OK, K_OK, K_LEFT, K_UP, K_OK, K_OK] and d_edit[3] == (1, 60, 2, 1)
              and d_zero[0] == 0 and d_zero[2] == [K_DOWN, K_OK] + [K_DOWN] * 5 + [K_OK, K_UP] and d_zero[3] == (1, 0, 1, 0),
              str([(r[0], r[2], r[3]) for r in (d_25, d_top, d_far, d_edit, d_zero)]) + d_25[1])
        check("fnlink duty: alone it shows it, and says so when the waveform does not use it; asked for what it is, nothing; over 100, "
              "under 0, and on a waveform without the duty's row, from a row or from the list, it is refused with nothing sent; in "
              "the oscilloscope too; with a key that does not do what it does it stops after the first and says where the screen "
              "is; and in none of the generator's runs does a handler reach the save, the flash routine or the calibration",
              d_show[0][0] == 0 and d_show[0][2] == [] and "duty         37 %\n" in d_show[0][1]
              and d_show[1][0] == 0 and "which this waveform (0) does not use" in d_show[1][1]
              and d_same[0] == 0 and d_same[2] == [] and "none: it is that already" in d_same[1]
              and [r[0] for r in d_bad] == [2, 2, 2, 2] and all(r[2] == [] for r in d_bad)
              and "the duty is the square's and the sawtooth's" in d_bad[2][1] and "Nothing was sent" in d_bad[3][1]
              and d_scope[0] == 2 and d_scope[2] == []
              and d_deaf[0] == 2 and d_deaf[2] == [K_DOWN] and "after `down` (key 1 of this command) the instrument is not on a row further down" in d_deaf[1]
              and not any(r[4].reached for r in gens),
              str([(r[0], r[2], r[3]) for r in (*d_show, d_same, *d_bad, d_deaf)]) + d_deaf[1])

        # -- the multimeter: the function. The bench above, with stock's own handler in place of its model.
        class StockBench(Bench):
            """Bench with stock's own handler run for every key the scan sends: in a second emulator given
            the device's state as it is at that moment, and the bytes it changed copied back."""

            def __init__(self, **state):
                Bench.__init__(self, **state)
                self.h, self.reached = stock_handlers()
                # the variant of the entry, which stock's MOVE goes by: 1 or 2, as the unit has it in each function
                k.w8(STATE_BASE + 0xF36, {2: 2, 3: 2, 9: 2, 11: 2}.get(k.r8(METER_MEASURED), 1))

            def run(self, scans):
                """Bench's scans, with one thing more of the meter's task, which is not run here: stock's keys
                write the unit's byte and the task writes it again with the next reading, in volts here."""
                for _ in range(scans):
                    reading = self.period and self.since + 1 >= self.period
                    Bench.run(self, 1)
                    if reading and k.r8(METER_POSITION) == 1 and k.r8(METER_MEASURED) in (1, 2) and not k.r8(METER_HOLD):
                        k.w8(METER_UNIT, 1)
                        k.w8(METER_SHOWN, 0)
                return self

            def _send(self, emu):
                code = emu.mu.mem_read(emu.mu.reg_read(A.UC_ARM_REG_R1), 1)[0]
                self.kb.sent.append((self.kb.scans, code, 0, 0))
                before = bytes(k.mu.mem_read(STATE_BASE, 0x1000))
                self.h.mu.mem_write(STATE_BASE, before)
                stock_key(self.h, code)
                after = bytes(self.h.mu.mem_read(STATE_BASE, 0x1000))
                for i in range(0x1000):
                    if before[i] != after[i]:
                        k.w8(STATE_BASE + i, after[i])
                if code == 4 and before[0xF2D] == 1:
                    self.since = -6              # the chip takes a while to answer in the new function

        def functioned(volts, position, measured, *words):
            """`fnlink function ...` on a multimeter in an entry, with leads that read volts[1] in DC and volts[2] in AC."""
            b = StockBench(position=position, measured=measured, value=volts[1] if position == 1 else 0.0)
            b.volts = dict(volts)
            tr = BenchTransport(b)
            real = fnlink.time.sleep, fnlink.time.monotonic
            fnlink.time.sleep, fnlink.time.monotonic = tr.sleep, tr.clock
            try:
                tr.sleep(0.3)
                out = [io_all(lambda: fnlink.main(["function"] + list(w), transport=tr)) for w in words]
            finally:
                fnlink.time.sleep, fnlink.time.monotonic = real
            return out, b.kb.codes(), (k.r8(METER_POSITION), k.r8(METER_MEASURED)), b.reached

        QUIET, BATTERY = {1: 0.0, 2: 0.004}, {1: 9.0, 2: 0.0}
        f_volts = functioned(QUIET, 5, 7, ["dcv"])
        f_ac = functioned(QUIET, 1, 1, ["acv"], ["acv"], ["dcv"])
        f_ohm = functioned(QUIET, 1, 1, ["ohm"])
        f_live = functioned(BATTERY, 1, 1, ["ohm"])
        f_temp = functioned(QUIET, 1, 1, ["temp"])
        f_cap = functioned(QUIET, 5, 7, ["cap"])
        f_auto = (functioned(QUIET, 6, 9, ["auto"]), functioned(QUIET, 1, 1, ["auto"]), functioned(BATTERY, 1, 1, ["auto"]))
        f_diode = functioned(QUIET, 3, 5, ["diode"], ["continuity"])
        f_amps = functioned(QUIET, 6, 8, ["aca"], ["dcma"])
        f_show = functioned(QUIET, 2, 4, [])
        print(f_ohm[0][0][1] + f_cap[0][0][1], end="")
        kb = Keyboard(image, 2)
        f_scope = io_all(lambda: fnlink.main(["function", "dcv"], transport=KeyTransport(kb))) + (kb.codes(),)
        routes = {(a, b): fnlink.meter_route(a, b) for a in range(8) for b in range(1, 8) if a != b}
        K_AUTO = 2
        check("fnlink function, the way round the menu: never left in the temperature entry; from the voltage entry to temperature "
              "by the left, through Automatic and the two currents, and not through the three entries where the instrument's "
              "source is on the leads; from temperature to capacitance by the right, seven keys; out of capacitance to the voltage "
              "entry by the left, three; and otherwise the shorter way",
              all(not (name == "left" and 5 in [(a - i) % 8 for i in range(n)]) for (a, b), (name, n) in routes.items())
              and all((a + (n if name == "right" else -n)) % 8 == b and 1 <= n <= 7 for (a, b), (name, n) in routes.items())
              and routes[1, 5] == ("left", 4) and routes[5, 4] == ("right", 7) and routes[4, 1] == ("left", 3)
              and routes[6, 3] == ("right", 5) and routes[0, 2] == ("right", 2) and routes[7, 6] == ("left", 1)
              and all((name, n) == (("right", (b - a) % 8) if 5 in [(a - i) % 8 for i in range((a - b) % 8)] or (b - a) % 8 <= (a - b) % 8
                                    else ("left", (a - b) % 8)) for (a, b), (name, n) in routes.items() if (a, b) != (1, 5)),
              str({key: v for key, v in routes.items() if v[1] > 4}))
        check("fnlink function, with stock's own handler run for every key ordered and the multimeter's screen under 1 V: from "
              "temperature, `function dcv` is four rights, which the image lets go; in the voltage entry `acv` is MOVE, again "
              "nothing, and `dcv` MOVE; `function ohm` finds right refused for want of the looks, has the multimeter look in DC, "
              "sends MOVE, has it look in AC, and then right twice; `function temp` is the looks and four lefts; from temperature, "
              "`function cap` is four rights, the looks in the voltage entry, and three more",
              f_volts[0][0][0] == 0 and f_volts[1:3] == ([K_RIGHT] * 4, (1, 1)) and "look  " not in f_volts[0][0][1]
              and [rc for rc, _ in f_ac[0]] == [0, 0, 0] and f_ac[1:3] == ([K_MOVE, K_MOVE], (1, 1)) and "none: it is that already" in f_ac[0][1][1]
              and f_ohm[0][0][0] == 0 and f_ohm[1:3] == ([K_MOVE, K_RIGHT, K_RIGHT], (3, 5))
              and "look         `right` in the voltage entry" in f_ohm[0][0][1] and "look         AC volts: under 1 V" in f_ohm[0][0][1]
              and "keys         2 of the instrument's own: right right" in f_ohm[0][0][1] and "function     entry 3 of the menu (resistance)" in f_ohm[0][0][1]
              and f_temp[0][0][0] == 0 and f_temp[1:3] == ([K_MOVE] + [K_LEFT] * 4, (5, 7))
              and f_cap[0][0][0] == 0 and f_cap[1:3] == ([K_RIGHT] * 4 + [K_MOVE] + [K_RIGHT] * 3, (4, 6)),
              str([(r[0][0][0], r[1], r[2]) for r in (f_volts, f_ac, f_ohm, f_temp, f_cap)]) + f_ohm[0][0][1])
        check("fnlink function, with 9 V on the leads: `function ohm` and `function auto` from the voltage entry send nothing at all "
              "and say that the multimeter does not stay under 1 V; from the small current's AC, `function auto` is AUTO alone, and "
              "from the voltage entry with quiet leads the looks and AUTO",
              f_live[0][0][0] == 2 and f_live[1:3] == ([], (1, 1)) and "does not stay under 1 V" in f_live[0][0][1]
              and "`right` was not sent" in f_live[0][0][1]
              and f_auto[2][0][0][0] == 2 and f_auto[2][1:3] == ([], (1, 1))
              and f_auto[0][0][0][0] == 0 and f_auto[0][1] == [K_AUTO] and f_auto[0][2][0] == 0
              and f_auto[1][0][0][0] == 0 and f_auto[1][1] == [K_MOVE, K_AUTO] and f_auto[1][2][0] == 0,
              str([(r[0][0][0], r[1], r[2]) for r in (f_live, *f_auto)]) + f_live[0][0][1])
        check("fnlink function, the second function of an entry: from resistance, `function diode` is left and MOVE, and `continuity` "
              "MOVE again; from the small current, `function aca` is right and MOVE, and `dcma` left; alone it shows the entry and "
              "what is measured and sends nothing; in the oscilloscope it is refused; and in none of these runs does a handler "
              "reach the save, the flash routine, the power function, the option bytes or the calibration",
              [rc for rc, _ in f_diode[0]] == [0, 0] and f_diode[1:3] == ([K_LEFT, K_MOVE, K_MOVE], (2, 3))
              and "function     entry 2 of the menu (continuity and diode), measuring 4 (Diode)" in f_diode[0][0][1]
              and [rc for rc, _ in f_amps[0]] == [0, 0] and f_amps[1:3] == ([K_RIGHT, K_MOVE, K_LEFT], (6, 8))
              and f_show[0][0][0] == 0 and f_show[1] == [] and "function     mode 1, entry 2 of the menu (continuity and diode), measuring 4 (Diode)" in f_show[0][0][1]
              and "names        auto, dcv, acv, continuity, diode, ohm, cap, temp, dcma, acma, dca, aca" in f_show[0][0][1]
              and f_scope[0] == 2 and f_scope[2] == [] and "the function is the multimeter's" in f_scope[1]
              and not any(r[3] for r in (f_volts, f_ac, f_ohm, f_live, f_temp, f_cap, *f_auto, f_diode, f_amps)),
              str([(r[0][0][0], r[1], r[2]) for r in (f_diode, f_amps)]) + f_show[0][0][1])

    failed = [r for r in results if not r[1]]
    print("\n%d checks, %d failed" % (len(results), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
