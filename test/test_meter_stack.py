#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""--meter-stack: the stack of stock's dvom_RX task, in emulation.

Three things, all with stock's own code running on the RAM its own start-up leaves:

  1. Stock's routine creates its queues, timers and tasks, and the six stacks come out where
     `fnlink.py tasks` read them on the unit (sessions/2026-12-04_key_orders/before_flash.txt).
     Then stock's scheduler start creates its own two, IDLE and Tmr Svc, and is stopped where
     it would start the first task: they too are where the unit has them. So the emulation
     lays the heap out as the unit does.
  2. The same with the image of --meter-stack (or, without --image, with the one byte the
     builder changes): nothing before the task moves, the task has 768 bytes, what comes
     after it is 256 bytes higher, and the heap still has room.
  3. How deep the task goes for one frame of the meter chip, for frames of sessions/ in each
     function they have, without and with the reference of PRM: 280 bytes without, 304 or
     320 with. Under those go the 8 bytes a task starts below the end of its stack and the 204
     of an interrupt and a change of task (26 + 25 words), which is what the unit's 492 is.

    python3 test/test_meter_stack.py --stock APP_2C53T_V1.2.0_251015.bin [--image IMAGE] [--frames 3]

It needs unicorn. No device is needed.
"""
from __future__ import annotations

import argparse
import collections
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "test"))

import build_link_image as builder                              # noqa: E402
import fnlink                                                   # noqa: E402
import usbemu                                                   # noqa: E402
from unicorn import UC_HOOK_CODE                                # noqa: E402
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP   # noqa: E402

CREATE_FROM, CREATE_TO = 0x0802CBFA, 0x0802CD76     # from the first queue to after the last task
START_SCHEDULER, START_FIRST_TASK = 0x080416D8, 0x080419D4      # the first creates IDLE and Tmr Svc, then calls the second
TASK_FUNCTION = 0x0803DAC0                          # dvom_RX
SEMAPHORE_TAKE = 0x080423A8
PRM_HANDLER = 0x0800D548                            # entry 6 of the key table at 0x08046548
FRAME, METER_STATE, MODE = 0x20004E11, 0x20001020, 0x20001060
HEAP_START, HEAP_END = 0x20006340, 0x20008330
TASK_START, SWITCH = 8, 4 * (26 + 25)               # under the end of the stack; an interrupt with FP state and the port's save

failures = checks = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures, checks
    checks += 1
    if not ok:
        failures += 1
        print("FAIL  %s%s" % (name, "  (" + detail + ")" if detail else ""))


def created(image: bytes) -> bytes:
    """RAM after stock's own routine has created its queues, timers and six tasks, and its
    scheduler start has created its two, up to where it would start the first task."""
    e = usbemu.UsbEmu(image, usbemu.initial_ram(image))
    mu = e.mu
    mu.reg_write(UC_ARM_REG_SP, usbemu.STACK_TOP - 0x100)
    # r1 is the item size of the first queue: stock sets it at 0x0802CBEA, among writes to a
    # peripheral that are left out here. r2 is the kind of queue, which does not change its size.
    mu.reg_write(UC_ARM_REG_R1, 1)
    mu.reg_write(UC_ARM_REG_R2, 0)
    mu.emu_start(CREATE_FROM | 1, CREATE_TO, count=2_000_000)
    if mu.reg_read(UC_ARM_REG_PC) != CREATE_TO:
        raise RuntimeError("the creation did not reach %#x" % CREATE_TO)
    started = []
    e.stub(START_FIRST_TASK, lambda _: started.append(1))
    e.call(START_SCHEDULER, limit=1_000_000)
    if started != [1]:
        raise RuntimeError("the scheduler start did not get to its first task")
    return bytes(mu.mem_read(0x20000000, 0x38000))


def heap(ram: bytes) -> list:
    """(address, bytes, allocated) of each block of stock's heap, headers included."""
    blocks, at = [], HEAP_START
    while True:
        _, size = struct.unpack_from("<II", ram, at - 0x20000000)
        blocks.append((at, size & 0x7FFFFFFF, size >> 31))
        if size & 0x7FFFFFFF == 0 or at > HEAP_END:
            return blocks
        at += size & 0x7FFFFFFF


def tasks(ram: bytes) -> dict:
    base, length = fnlink.TASK_HEAP
    return {t["name"]: t for t in fnlink.find_tasks(ram[base - 0x20000000:base - 0x20000000 + length], base)}


def depth(image: bytes, ram: bytes, frame: bytes, state: bytes, reference: bool):
    """(bytes the task goes under its entry for this frame, the reference flag, complete)."""
    e = usbemu.UsbEmu(image, ram)
    mu = e.mu
    mu.mem_write(METER_STATE, (state + bytes(0x30))[:0x30])       # the state the frame was logged with
    mu.mem_write(METER_STATE + 0x14, b"\0\0")                     # HOLD and the reference off
    mu.mem_write(MODE, b"\x01")                                   # the multimeter
    if reference:
        e.call(PRM_HANDLER, limit=3_000_000)
    flag = mu.mem_read(METER_STATE + 0x15, 1)[0]
    mu.mem_write(FRAME, frame)
    takes = [0]

    def take(_):
        takes[0] += 1
        if takes[0] > 1:                                          # back at the wait for the next frame
            mu.emu_stop()
        return 1

    e.stub(SEMAPHORE_TAKE, take)
    low = [usbemu.STACK_TOP]
    hook = mu.hook_add(UC_HOOK_CODE, lambda m, a, s, u: low.__setitem__(0, min(low[0], m.reg_read(UC_ARM_REG_SP))))
    try:
        e.call(TASK_FUNCTION, limit=5_000_000)
    except RuntimeError:                                          # the task function never returns: stopped at the wait
        pass
    mu.hook_del(hook)
    return usbemu.STACK_TOP - low[0], flag, takes[0] == 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--stock", required=True, type=Path)
    ap.add_argument("--image", type=Path, help="an image built with --meter-stack (default: stock with that one byte)")
    ap.add_argument("--frames", type=int, default=3, help="frames to run of each function (default 3)")
    args = ap.parse_args()
    stock = args.stock.read_bytes()
    builder.validate_stock(stock, builder.HOOKS, meter_stack=True)
    at, was, now, second = builder.METER_STACK
    off = at - builder.APP_BASE
    if args.image:
        image = args.image.read_bytes()
    else:
        image = stock[:off] + bytes([now]) + stock[off + 1:]
    check("the image creates the dvom_RX task with %d words and stock with %d" % (now, was),
          image[off:off + 2] == bytes([now, second]) and stock[off:off + 2] == bytes([was, second]), image[off:off + 2].hex())

    # 1. stock, against the unit
    unit = {}
    for line in (ROOT / "sessions" / "2026-12-04_key_orders" / "before_flash.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"(\S+(?: Svc)?)\s+(\d+)\s+0x([0-9A-F]{8})\s+(\d+)\s+\d+\s+\d+\s+\d+$", line)
        if m:
            unit[m.group(1)] = (int(m.group(3), 16), int(m.group(4)), int(m.group(2)))
    ram_stock = created(stock)
    emu = {n: (t["stack"], t["size"], t["priority"]) for n, t in tasks(ram_stock).items()}
    check("the unit's log has its eight tasks", len(unit) == 8 and unit.get("dvom_RX") == (0x20007838, 512, 3), str(unit))
    check("stock in emulation: the eight stacks are where the unit has them, with its sizes and priorities",
          emu == unit, "emulated %s, unit %s" % (sorted(emu.items()), sorted(unit.items())))
    blocks = heap(ram_stock)
    check("stock in emulation: the heap ends in one free block of 968 bytes at 0x20007F68, as RAM of the unit does",
          blocks[-2:] == [(0x20007F68, 968, 0), (HEAP_END, 0, 0)] and all(b[2] for b in blocks[:-2]), str(blocks[-3:]))

    # 2. the image
    ram = created(image)
    new = tasks(ram)
    old = tasks(ram_stock)
    before = ("display", "key", "osc", "fpga", "dvom_TX")
    check("the image: the five tasks created before it are where they were",
          all((new[n]["stack"], new[n]["size"], new[n]["tcb"]) == (old[n]["stack"], old[n]["size"], old[n]["tcb"]) for n in before))
    check("the image: dvom_RX has %d bytes of stack, from the address it had" % (4 * now),
          (new["dvom_RX"]["stack"], new["dvom_RX"]["size"]) == (0x20007838, 4 * now), str(new.get("dvom_RX")))
    grown = 4 * (now - was)
    check("the image: the two tasks after it are %d bytes higher and keep their 512" % grown,
          all((new[n]["stack"], new[n]["size"]) == (old[n]["stack"] + grown, 512) for n in ("IDLE", "Tmr Svc")),
          str([(n, hex(new[n]["stack"]), new[n]["size"]) for n in ("IDLE", "Tmr Svc") if n in new]))
    blocks = heap(ram)
    check("the image: the heap ends where it did, with %d bytes still free" % (968 - grown),
          blocks[-2:] == [(0x20007F68 + grown, 968 - grown, 0), (HEAP_END, 0, 0)] and all(b[2] for b in blocks[:-2]), str(blocks[-3:]))
    check("the image: every block before the task's stack is the block stock has",
          heap(ram)[:20] == heap(ram_stock)[:20] and heap(ram_stock)[20][0] == 0x20007830)
    top = struct.unpack_from("<I", ram, new["dvom_RX"]["tcb"] - 0x20000000)[0]
    end = new["dvom_RX"]["stack"] + new["dvom_RX"]["size"]
    check("a new task's saved context is 17 words and ends %d bytes under the end of its stack" % TASK_START,
          end - top == 4 * 17 + TASK_START and (top + 4 * 17) % 8 == 0, "%d" % (end - top))
    check("`tasks` reads far enough to find a control block at the end of stock's heap",
          fnlink.TASK_HEAP[0] <= HEAP_START and fnlink.TASK_HEAP[0] + fnlink.TASK_HEAP[1] >= HEAP_END + 8, str(fnlink.TASK_HEAP))

    # 3. how deep the task goes
    line = re.compile(r".*?raw ((?:[0-9a-f]{2} ){11}[0-9a-f]{2})\s+state ([0-9a-f]+)")
    seen = collections.defaultdict(dict)
    for path in sorted((ROOT / "sessions").glob("**/*.txt")):
        for text in path.read_text(encoding="utf-8", errors="replace").splitlines():
            m = line.match(text)
            if m and len(m.group(2)) >= 0x30:
                state = bytes.fromhex(m.group(2))
                seen[(state[5], state[6])].setdefault(bytes.fromhex(m.group(1).replace(" ", "")), state)
    plain, referenced, incomplete = {}, {}, 0
    for key in sorted(seen):
        for frame, state in list(seen[key].items())[:args.frames]:
            for reference in (False, True):
                d, flag, complete = depth(image, ram, frame, state, reference)
                incomplete += not complete
                if reference and flag:
                    referenced[key] = max(referenced.get(key, 0), d)
                elif not reference:
                    plain[key] = max(plain.get(key, 0), d)
    check("every frame run was handled to the end, back to the wait for the next", incomplete == 0, "%d were not" % incomplete)
    check("frames of DC and AC volts, resistance and the currents were run, with the reference too",
          {(1, 1), (1, 2), (3, 5), (6, 8)} <= set(referenced), str(sorted(referenced)))
    deepest = max(plain.values())
    check("without the reference no frame takes the task more than 280 bytes deep", deepest == 280, str(plain))
    check("with it: 304 in volts and small currents, 320 in resistance",
          referenced.get((1, 1)) == 304 and referenced.get((1, 2)) == 304 and referenced.get((6, 8)) == 304
          and referenced.get((3, 5)) == 320 and max(referenced.values()) == 320, str(referenced))
    worst = TASK_START + max(referenced.values()) + SWITCH
    check("stock's 512 bytes hold the %d of a frame without the reference, the unit's deepest, and not the %d and %d with it"
          % (TASK_START + deepest + SWITCH, TASK_START + 304 + SWITCH, worst),
          TASK_START + deepest + SWITCH == 492 <= 4 * was < TASK_START + 304 + SWITCH < worst)
    check("the image's %d bytes hold the deepest seen with the reference, %d, with %d to spare"
          % (4 * now, worst, 4 * now - worst), 4 * now - worst >= 200)

    print("depth of one frame, by menu entry and function: %s; with the reference: %s" % (
        ", ".join("%d/%d %d" % (k[0], k[1], v) for k, v in sorted(plain.items())),
        ", ".join("%d/%d %d" % (k[0], k[1], v) for k, v in sorted(referenced.items()))))
    print("%d checks, %d failed" % (checks, failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
