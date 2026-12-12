#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the stock-link image: the user's own FNIRSI 2C53T stock V1.2.0 APP + two hooks + a
code cave that adds a USB HID link (see link.c).

    python3 build_link_image.py --stock APP_2C53T_V1.2.0_251015.bin --out APP_2C53T_V1.2.0_link.bin

Nothing stock is redistributed: the script reads the stock image you already have and refuses
any other version by sha256, because every address in link.c is a V1.2.0 fact.

What it does:
  1. compiles link.c + stubs.S with arm-none-eabi-gcc (-mgeneral-regs-only, no libc) and
     links them at 0x080BE700 with cave.ld, which asserts there is no .data and no .bss;
  2. verifies the stock image (sha256, length, the original bytes at each hook and the
     stock facts the cave relies on), then overwrites each hook with `b.w <stub>`;
  3. pads with 0xFF to the cave address and appends the cave;
  4. re-reads its own output and checks that only the hook bytes differ inside the
     original image and that each branch lands on its stub.

The result flashes like any stock APP image, through the factory IAP drive.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fnlink  # noqa: E402  (the waveform shapes, shared with the host tool)

APP_BASE = 0x08007000
STOCK_SHA256 = "a17c5c35c97bb898f15672a1747bc1041d8ed507c16999ddba0d1e4e2ec0c760"
STOCK_LEN = 0xB7680
CAVE_ADDR = 0x080BE700
CAVE_MAX = 0x3000                   # 0x2000 until --meter-trend; the bootloader takes an image up to the flash's end
NOP = bytes.fromhex("00bf")

# (address, original bytes it replaces, stub symbol, address the stub resumes at)
# The original bytes are replaced by `b.w <stub>` and padded with nops.
HOOKS = (
    # SysTick handler: push {r7, lr}; mov.w r0, #16  ->  resumes at msr BASEPRI, r0
    (0x0802A994, bytes.fromhex("80b54ff01000"), "link_stub_tick", 0x0802A99A),
    # fpga task, tail of the command loop: movw r0, #0xc10  ->  resumes at movt r0, #0x4001
    (0x0803E49A, bytes.fromhex("40f61040"), "link_stub_fpga", 0x0803E49E),
)

# Only with --generator-1hz, in the same form as HOOKS: stock's routine that programs TMR7 for
# the generator's frequency (0x08029D40), where it stores the period register and takes one
# off the divider: str r0, [r4, #0x2c]; vadd.f32 s0, s0, s2  ->  resumes at vcvt.u32.f32 s0, s0
GEN1HZ_HOOK = (0x08029DB6, bytes.fromhex("e06230ee010a"), "link_stub_gen1hz", 0x08029DBC)
GEN1HZ_FACTS = (
    (0x08029D9C, bytes.fromhex("b5f57a6f"), "generator timer: 200 x hertz against 4000"),
    (0x08029DA6, bytes.fromhex("80ee080abfee001a4ff0010038bf1320"), "generator timer: the division, -1.0, period 1 or 19"),
    (0x08029DBC, bytes.fromhex("bceec00a84ed0a0a"), "generator timer: the divider converted and stored after the hook"),
)

# Only with --generator-off-at-start, in the same form as HOOKS. Stock's start-up code takes the
# generator's settings from one word of the settings page (0x0802CE1C: ldm r3, {r0, r1, r2, r3}):
#     0802ce26: lsrs r0, r2, #8 ; lsrs r1, r2, #16 ; lsrs r7, r2, #24
#     0802ce2c: strb.w r2, [sl, #0xe58]                 <- the output's byte: the hook
#     0802ce30: strb.w r0, [sl, #0xe59]                 the waveform; then the duty and the amplitude
# so the instrument starts with the output as it was when it was switched off. The stub stores 0
# there and goes on (boot.S): the state stock itself starts in after a power-off with the output
# off, which was seen on the unit (2026-12-10). Nothing else of the word is touched, and the page
# is not written.
GENOFF_HOOK = (0x0802CE2C, bytes.fromhex("8af8582e"), "link_stub_gen_off", 0x0802CE30)
# Only with --reset-twice: no byte of stock changes, but the gate goes by what stock's handler
# of the blue key does in Settings, and the builder checks it is the code that was read.
RESET_FACTS = (
    (0x0800BE86, bytes.fromhex("95f8692f012a00f28c83"), "blue key in Settings: nothing past level 1"),
    (0x0800BE90, bytes.fromhex("95f86a0f00f00f00411f18bf511c"), "blue key in Settings: the setting's low four bits; the level one up"),
    (0x0800BEA6, bytes.fromhex("012900f04d82"), "blue key on Factory Reset in the list: to 0x0800C346"),
    (0x0800BEAC, bytes.fromhex("022940f06c83"), "blue key in Settings: on only from among the options"),
    (0x0800BEC8, bytes.fromhex("5f03"), "blue key among the options: the seventh setting goes to 0x0800C57A"),
    (0x0800C346, bytes.fromhex("012085f86b0f"), "Factory Reset opens with the cursor on its second option"),
    (0x0800C57A, bytes.fromhex("95f86b0f002800f0e282"), "Factory Reset's first option goes to 0x0800CB48"),
    (0x0800CB48, bytes.fromhex("00201cf037fc"), "the settings saver called with 0: defaults, and off"),
)

GENOFF_FACTS = (
    (0x0802CE1C, bytes.fromhex("0fcb"), "start-up: four words of the settings page"),
    (0x0802CE26, bytes.fromhex("100a110c170e"), "start-up: the generator's word taken apart"),
    (0x0802CE30, bytes.fromhex("8af8590e"), "start-up: the waveform's byte stored after the hook"),
)

# Only with --meter-stack: one byte of data in an instruction, no code added. Stock creates the
# task that handles the meter chip's frames, dvom_RX, with 128 words (512 bytes) of stack:
#     0802cd5c: movw r0, #0xdac1 ... movt r0, #0x803    the task's function, 0x0803DAC0
#     0802cd6c: movs r2, #0x80                          <- the immediate becomes 0xC0, 192 words
#     0802cd72: bl   0x080426a0                         the call that creates a task
# With the reference of PRM on, the task goes deeper than those 512 bytes hold when an
# interrupt and a change of task find it at its deepest (docs/stock_v120_notes.md). The task
# is the last one stock creates before the scheduler makes its own two, and stock's heap has
# 968 bytes it never uses, so the 256 more come out of those and nothing before the task moves.
# (address, the immediate in stock, the immediate in the image, the instruction's second byte)
METER_STACK = (0x0802CD6C, 0x80, 0xC0, 0x22)
METER_STACK_FACTS = (
    (0x0802CD5C, bytes.fromhex("4df6c120"), "movw r0, #0xdac1: the task created here is dvom_RX"),
    (0x0802CD64, bytes.fromhex("c0f60300"), "movt r0, #0x803"),
    (0x0802CD6C, bytes.fromhex("80220323"), "movs r2, #0x80; movs r3, #3: 128 words, priority 3"),
    (0x0802CD72, bytes.fromhex("15f095fc"), "bl 0x080426a0: the call that creates a task"),
    (0x0802CD76, bytes.fromhex("3068"), "after it the function goes on to send and take: no task is created after dvom_RX"),
)

# (address, original bytes it replaces, stub symbol). The original instruction is replaced by
# `bl <stub>`, which returns to the instruction after it. Only with --languages.
LANGUAGE_CALLS = (
    # Settings > Language, OK: ldrb.w r0, [r5, #0xf6b]  (the row, stored as the language + 1 below)
    (0x0800BECA, bytes.fromhex("95f86b0f"), "link_stub_language"),
)

# What --languages relies on besides the bytes it replaces.
LANGUAGE_FACTS = (
    (0x0800BD60, bytes.fromhex("2de9f04186b040f2f805c2f20005"), "settings OK handler: push {r4-r8, lr}; r5 = state base"),
    (0x0800BECE, bytes.fromhex("42f66c56013042f65354c2f2000685f8600f"),
     "settings OK handler: adds r0, #1 and strb.w r0, [r5, #0xf60] after the call"),
)

# ---- key orders over USB (--key-orders) ------------------------------------------------------
# One instruction of stock's key scan, the load of the key it has found, becomes
# `b.w link_stub_key`; the stub returns to the instruction after it. The code of an order is
# sent by the scan's own call. link.c has the rules, and the list below is the same one as
# its key_list(): the emulator tests go through every mode and code against it.
KEY_HOOK = (0x080404EE, bytes.fromhex("9df80a00"), "link_stub_key", 0x080404F2)
KEY_LIST = {                    # mode: the key codes an order may be
    1: (2, 4, 13, 14, 15, 18, 19),
    2: (2, 4, 5, 11, 12, 13, 14, 15, 17, 19),
    3: (10, 11, 12, 13, 14, 15, 17, 18),
    9: (10,),
}
KEY_NAMES = {2: "auto", 4: "move", 5: "select", 10: "menu", 11: "up", 12: "down", 13: "left", 14: "right", 15: "ok",
             17: "meter", 18: "scope", 19: "generator", 3: "ch1", 6: "trigger", 8: "ch2", 23: "output", 7: "prm"}
# --key-panels: what link.c's key_list() adds with LINK_KEY_PANELS. By mode, and in mode 9 by the
# panel that is up (state[0xF6A] with state[0xF69] at 1): the codes on any row, and the ones on
# row 0 only (state[0xF6B]). Anything else in mode 9 keeps KEY_LIST[9].
KEY_LIST_MORE = {2: (3, 6, 8), 3: (23,)}
KEY_PANELS = {3: {"any": (10, 11, 12), "row0": (15,)},
              4: {"any": (10, 11, 12), "row0": (15,)},
              5: {"any": (10, 11, 12, 15), "row0": ()}}


# --key-menu: what link.c's key_list() adds with LINK_KEY_MENU, by mode. What it takes in mode 9, by the
# level, the panel and the row, and PRM in the multimeter, which goes by the function, are in link.c
# alone; test/test_link_emu.py holds them to a model of its own.
KEY_LIST_MENU = {2: (7, 10)}


# --meter-trend: the graph's two keys in the multimeter, which link.c's key_list() has there while
# state[0xF5D] is 0 (with LINK_TREND).
KEY_LIST_TREND = {1: (11, 12)}


def key_list(panels: bool, menu: bool = False, trend: bool = False) -> dict:
    """The list by mode of an image, with or without --key-panels, --key-menu and --meter-trend."""
    return {mode: tuple(sorted(codes + (KEY_LIST_MORE.get(mode, ()) if panels else ()) + (KEY_LIST_MENU.get(mode, ()) if menu else ())
                               + (KEY_LIST_TREND.get(mode, ()) if trend else ())))
            for mode, codes in KEY_LIST.items()}
KEY_FACTS = (
    (0x0802CC80, bytes.fromhex("40f2b902c8f800000ff6b060c0f604020a2116f079f8"),
     "start-up: the timer \"Timer1\", every 10 ticks, calls 0x080400B9"),
    (0x080400B8, bytes.fromhex("2de9f04f85b0"), "key scan: push {r4-r11, lr}; sub sp, #0x14"),
    (0x080404E0, bytes.fromhex("d0b241f208040128c4f201040cd89df80a0048b142f67050c2f2000000680df10a01002201f0f4fb"),
     "key scan: with one event or none, the code at [sp, #10], if not 0, goes to the queue at 0x20002D70 with no wait"),
    (0x08041CF0, bytes.fromhex("80b58eb0"), "the send: push {r7, lr}; sub sp, #0x38"),
    (0x08046528, bytes.fromhex("0102030405060708090a0b0c0d0e0f001000111213140015160000000017"),
     "key scan: the codes of the fifteen keys, pressed (1 to 15) and held (16 to 23)"),
    (0x08046548, bytes.fromhex("e19f000851cb0008cdcf000821d10008f9d2000819d4000849d50008add60008e5d70008e99f000849a1000801a90008"
                               "f9b10008cdb7000861bd000859df0008f5e20008e5e30008f5e400080de6000831e6000835d8000855d90008"),
     "key task: its table of twenty-three handlers"),
    (0x08040048, bytes.fromhex("306821464ff0ff3202f0c2f80128f7d197f8100e00f0fe01022903d187f8105e04e000bf0128e3d0ff28e1d0"
                               "97f82f0097f8301097f83320084397f82c1f10430843d5d19df8070008eb800050f8040c8047cde7"),
     "key task: it waits on the queue for ever, drops the key while a capture is saved or one of four flags is up, "
     "and calls the handler of the code"),
)

# ---- the frequency the generator plays, on its own screen (--generator-real-frequency) ------
# The sprintf of the frequency row becomes `bl link_gen_freq_text`, which takes the same four
# arguments and writes the text in the same buffer. Display only.
GENFREQ_CALLS = (
    (0x08015AF4, bytes.fromhex("f1f75efc"), "link_gen_freq_text"),
)
GENFREQ_FACTS = (
    (0x08015ACC, bytes.fromhex("d5f85c0e44f6d351c1f26201a0fb01124ff618419209cff6ff7102fb0103"),
     "generator rows: r2 = hertz / 1000 and r3 = hertz % 1000, from state[0xE5C]"),
    (0x08015AEA, bytes.fromhex("48f26030c2f2000042a1"), "generator rows: r0 = 0x20008360 and r1 = the format"),
    (0x08015BFC, b"%02d %03d\0", "generator rows: the format of the frequency"),
    (0x08015AF8, bytes.fromhex("95f8690f0228"), "generator rows: the result of the sprintf is not used"),
    (0x080073B4, bytes.fromhex("0fb41cb5"), "sprintf: push {r0-r3}; push {r2-r4, lr}"),
)

# ---- a frequency the AC V screen does not have, or a high one, marked (--meter-ac-note) ------
# The call that draws "%d Hz" becomes `bl link_meter_hz_draw`, which takes the same eight
# arguments and passes them on to the same routine, with another colour or another text.
# Display only.
ACNOTE_CALLS = (
    (0x080162F2, bytes.fromhex("f8f72fff"), "link_meter_hz_draw"),
)
ACNOTE_FACTS = (
    (0x080162C8, bytes.fromhex("b5f83a2f3aa14046f1f770f8"),
     "meter screen: sprintf(r8, \"%d Hz\", state[0xF3A])"),
    (0x080163B8, b"%d Hz\0", "meter screen: the format of the frequency"),
    (0x080162D4, bytes.fromhex("41f2e4014ff6ff70c2f200010127cde900810290822044213c2210230397"),
     "meter screen: the text in r8, the font at 0x200010E4, white, align 1, in (130, 68, 60, 16)"),
    (0x080162F6, bytes.fromhex("95f8350f"), "meter screen: the result of the text routine is not used"),
    (0x0800F154, bytes.fromhex("2de9f04f93b0dde91c9a"),
     "text routine: push {r4-r11, lr}; sub sp, #0x4c; the fifth and sixth arguments from the stack"),
)

# Only with --meter-trend: the one call of stock's routine that draws the multimeter's MAX, MEAN
# and MIN boxes, in the display task, with the band cleared before it:
#     08010f0a: bl 0x0801cab0       <- becomes bl link_meter_boxes
#     08010f0e: bl 0x08042ee0
# link_meter_boxes() keeps the reading on screen and calls stock's routine itself unless the
# graph is on, when it paints the same place, (10, 184, 300, 52).
TREND_CALLS = (
    (0x08010F0A, bytes.fromhex("0bf0d1fd"), "link_meter_boxes"),
)
TREND_FACTS = (
    (0x0801CAB0, bytes.fromhex("2de9f04f85b0"), "the boxes' routine: push {r4-r11, lr}; sub sp, #20"),
    (0x0801CAC6, bytes.fromhex("0a20b8214ff496723423"), "the boxes' routine: its place is (10, 184, 300, 52)"),
    (0x08010F0E, bytes.fromhex("31f0e7ff"), "display task: the call after the boxes' does not take their result"),
    (0x08010E7A, bytes.fromhex("90f8680f01286bd1"), "display task: the boxes' place is painted in the multimeter only"),
    (0x08010E8A, bytes.fromhex("0a202080b82060804ff49670a0803420e080"), "display task: as one band, (10, 184, 300, 52)"),
    (0x0800F154, bytes.fromhex("2de9f04f93b0dde91c9a"),
     "text routine: push {r4-r11, lr}; sub sp, #0x4c; the fifth and sixth arguments from the stack"),
)

# ---- Settings > Language with one entry per language (--language-menu) ----------------------
# The first instruction of the Language case of stock's options routine, ldrb.w r0, [r3, #0xf69],
# becomes `b.w link_stub_langpanel`; the stub's placeholder becomes `b.w LANGMENU_RESUME`, the
# routine's own exit.
LANGMENU_SITE = (0x0801CF7E, bytes.fromhex("93f8690f"), "link_stub_langpanel")
LANGMENU_RESUME = 0x0801D28C
# (address, stock value, new value, what): the last row the cursor reaches in the options of
# the first setting
LANGMENU_LIMIT = (0x0800B1D8, 0x01, 0x07, "last option of the Language setting")
# The names shown, in the order of the language byte (1 Chinese ... 8 Korean): each language's
# own. Stock's fonts have no glyph for the first character of the usual name of Japanese, so
# that one is in hiragana.
LANGMENU_NAMES = ("中文", "English", "Русский", "にほんご", "Español", "Português", "Deutsch", "한국어")
# stock's fonts for text: {height in px: address of the character map}; the map has a pointer to a
# sorted list of 16-bit code points at +8 and their number at +16
FONT_CMAPS = {15: 0x08077B10, 16: 0x080819A8, 18: 0x0808C3CC, 20: 0x0809A194, 25: 0x080A1630, 28: 0x080BA1B8}
LANGMENU_FACTS = (
    (0x0801CF50, bytes.fromhex("2de9f04f8bb0"), "options routine: push {r4-r11, lr}; sub sp, #0x2c"),
    (0x0801CF5E, bytes.fromhex("93f86a0f00f00f00062800f29081dfe810f00700"),
     "options routine: seven cases on the settings row, the first at 0x0801CF7E"),
    (0x0801D28C, bytes.fromhex("0bb0bde8f08f"), "options routine: add sp, #0x2c; pop {r4-r11, pc}"),
    (0x0801D26E, bytes.fromhex("41f21412c2f20002"), "options routine: text with the font at 0x20001114"),
    (0x0801D480, bytes.fromhex("48f250323e204ff03f0ec2f2"), "options routine: the band descriptor at 0x20008350"),
    (0x0800ABC2, bytes.fromhex("96f86a1f0ff2106201f00f0196f86b0f515c884280f0ec82"),
     "next-option key: stops at the byte of the table at 0x0800B1D8 for the settings row"),
    (0x0800B1D8, bytes.fromhex("01010303000001"), "last option of each of the seven settings"),
    (0x0800BECA, bytes.fromhex("95f86b0f42f66c56013042f65354c2f2000685f8600f"),
     "settings OK handler: the language is the option under the cursor plus one"),
    (0x0800F154, bytes.fromhex("2de9f04f93b0dde9"), "text routine: string and font at [sp], [sp, #4]"),
    (0x08039F6C, bytes.fromhex("2de9f04385b00446"), "picture routine (path, x, y)"),
    (0x0804C180, bytes.fromhex("738cffff5f05"), "menu colours: [1] white, [2] the cursor's"),
    (0x080BC499, b"3:/System file/72.jpg\0", "picture: bar under the cursor"),
    (0x080BC54A, b"3:/System file/75.jpg\0", "picture: mark, chosen, on the bar"),
    (0x080BC5FC, b"3:/System file/78.jpg\0", "picture: mark, not chosen, on the bar"),
    (0x080BC4F2, b"3:/System file/74.jpg\0", "picture: mark, chosen"),
    (0x080BC5CF, b"3:/System file/77.jpg\0", "picture: mark, not chosen"),
)

# ---- texts replaced (--texts) ----------------------------------------------------------------
# Stock keeps its texts as pointers in tables, a row per language. A text is replaced by
# pointing its slot at a string of ours placed after the cave's code: four bytes of data per
# text and no code. What a text may be is checked here against stock's own fonts.
# {height in px: address of the glyph descriptors}: 8 bytes a glyph, in the order of the
# character map's list, the advance in px in the top 12 bits of the first word
FONT_GLYPHS = {15: 0x08076938, 16: 0x080807F0, 18: 0x0808B214, 20: 0x08098FDC, 25: 0x080A0468, 28: 0x080B9000}
TEXT_MAX_BYTES = 96
TEXT_FACTS = (
    (0x0800F154, bytes.fromhex("2de9f04f93b0dde9"), "text routine: string and font at [sp], [sp, #4]"),
)

# ---- entries added to the generator's menu (--menu-wave, --menu-usb-wave) -------------------
STOCK_WAVEFORMS = 13
MENU_MAX = 8
MENU_LABEL_MAX = 17                 # stock's longest English name, "Reverse Step Wave"
LANGUAGE_CODES = ("zh", "en", "ru", "ja", "es", "pt", "de", "ko")      # in the order of the language byte, 1 to 8
MENU_NAME_BOX = (18, 100, 36)       # font, width and height of a row of the generator's list (0x0801579C)
# stock's table builder: push.w {r4-r11, lr} -> `b.w link_stub_wave`; the stub's placeholder
# becomes `b.w MENU_BUILDER_RESUME`
MENU_BUILDER = (0x08029E14, bytes.fromhex("2de9f04f"), "link_stub_wave")
MENU_BUILDER_RESUME = 0x08029E18
# (address, original instruction, stub): each replaced by `bl <stub>`
MENU_CALLS = tuple((a, bytes.fromhex("50f8340c"), "link_stub_name")      # ldr r0, [r0, #-0x34]: a row's name
                   for a in (0x080157E6, 0x0801583C, 0x08015886, 0x080158D0, 0x0801591A, 0x08015964)) + (
    (0x080108EA, bytes.fromhex("90f8590e"), "link_stub_icon_r0"),        # ldrb.w r0, [r0, #0xe59]: big picture
    (0x080127BC, bytes.fromhex("94f8591e"), "link_stub_icon_r1"),        # ldrb.w r1, [r4, #0xe59]: small picture
    (0x0801F8EE, bytes.fromhex("90f8590e"), "link_stub_icon_r0"),        # ldrb.w r0, [r0, #0xe59]: small picture
)
# (address of an 8-bit immediate, its stock value, what it is): each grows by the number of
# added entries
MENU_IMMEDIATES = (
    (0x0800A9C2, 0x0B, "next-waveform key: last index it steps from"),
    (0x0800C2AA, 0x06, "list opens: first row, compare"), (0x0800C2AE, 0x07, "list opens: first row, limit"),
    (0x0800D912, 0x07, "list opens (2): compare"), (0x0800D916, 0x07, "list opens (2): limit"),
    (0x0800E5F8, 0x07, "list opens (3): compare"), (0x0800E5FC, 0x07, "list opens (3): limit"),
    (0x0802E000, 0x06, "start-up: first row, compare"), (0x0802E004, 0x07, "start-up: first row, limit"),
)
MENU_FACTS = (
    (0x08029E18, bytes.fromhex("8eb0"), "table builder: sub sp, #0x38 after the hook"),
    (0x0802A98C, bytes.fromhex("0eb0bde8f08f"), "table builder: add sp, #0x38; pop {r4-r11, pc} (its only exit)"),
    (0x08029E22, bytes.fromhex("96f8592e0c2a"), "table builder: thirteen cases on the waveform byte"),
    (0x0801579C, bytes.fromhex("2de9f04784b0"), "waveform list: push {r4-r10, lr}"),
    (0x0800A9BE, bytes.fromhex("96f8590e0b2800f2f583"), "next-waveform key: ldrb, cmp #11, bhi"),
    (0x0800C2A6, bytes.fromhex("95f8590e062888bf0720"), "list opens: min(index, 7)"),
    (0x0800D90E, bytes.fromhex("94f8590e072828bf0720"), "list opens (2): min(index, 7)"),
    (0x0800E5F8, bytes.fromhex("072928bf0721"), "list opens (3): min(index, 7)"),
    (0x0802DFFC, bytes.fromhex("9af8590e062888bf0720"), "start-up: min(index, 7)"),
    (0x0804D848, bytes.fromhex("ff07800800097f09"), "stock's sine table"),
)


def parse_menu(waves, usb) -> list:
    """--menu-wave LABEL=SHAPE[:ARG][@ICON] ... and --menu-usb-wave LABEL[@ICON] as a list of entries."""
    entries = []

    def label_icon(text):
        label, _, icon = text.partition("@")
        label = label.strip()
        if not 1 <= len(label) <= MENU_LABEL_MAX or any(not 0x20 <= ord(c) <= 0x7E or c in '"\\' for c in label):
            raise BuildError("menu label %r: 1 to %d printable ASCII characters, no quote or backslash" % (label, MENU_LABEL_MAX))
        try:
            n = int(icon) if icon else 0
        except ValueError:
            raise BuildError("menu icon %r: the index of a stock waveform, 0 to 12" % icon) from None
        if not 0 <= n < STOCK_WAVEFORMS:
            raise BuildError("menu icon %d: the index of a stock waveform, 0 to 12" % n)
        return label, n

    for text in waves or ():
        left, sep, spec = text.partition("=")
        if not sep:
            raise BuildError("--menu-wave %r: LABEL=SHAPE[:ARG][@ICON]" % text)
        spec, _, icon = spec.partition("@")
        label, n = label_icon(left + ("@" + icon if icon else ""))
        shape, _, arg = spec.strip().partition(":")
        try:
            if Path(spec).is_file():
                values = fnlink.parse_wave_text(Path(spec).read_text())
                samples = fnlink.wave_normalise(fnlink.wave_resample(values))
            elif shape == "harmonics":
                samples = fnlink.wave_shape(shape, harmonics=fnlink.parse_harmonics(arg))
            else:
                samples = fnlink.wave_shape(shape, float(arg) if arg else 50.0)
        except (fnlink.LinkError, ValueError) as e:
            raise BuildError("--menu-wave %r: %s" % (text, e)) from None
        entries.append({"label": label, "icon": n, "source": spec.strip(), "samples": samples})
    if usb:
        label, n = label_icon(usb)
        entries.append({"label": label, "icon": n, "source": "usb", "samples": None})
    if len(entries) > MENU_MAX:
        raise BuildError("%d menu entries: at most %d" % (len(entries), MENU_MAX))
    for k, e in enumerate(entries):
        e["index"] = STOCK_WAVEFORMS + k
    return entries


def c_literal(text: str) -> str:
    """A text as the inside of a C string literal, UTF-8, non-ASCII as hex escapes."""
    out, escaped = "", False
    for c in text:
        if ord(c) < 0x80:
            # a hex escape runs on through hex digits: close the literal before one
            out += ('""' if escaped and c in "0123456789abcdefABCDEF" else "") + ("\\" + c if c in '"\\' else c)
            escaped = False
        else:
            out += "".join("\\x%02X" % b for b in c.encode("utf-8"))
            escaped = True
    return out


def parse_menu_names(specs, entries, stock: bytes) -> dict:
    """--menu-names LANG=NAME|NAME|...: the names of the added entries in one language, in the
    order of the entries; an empty one keeps the entry's label. Each entry gets its `names`,
    {language code: name}."""
    names = {}
    px, width, height = MENU_NAME_BOX
    for spec in specs or ():
        code, sep, rest = spec.partition("=")
        code = code.strip().lower()
        if not sep or code not in LANGUAGE_CODES or code in names:
            raise BuildError("--menu-names %r: LANG=NAME|NAME|..., LANG one of %s, each once" % (spec, " ".join(LANGUAGE_CODES)))
        given = [" ".join(n.split()) for n in rest.split("|")]
        if len(given) != len(entries):
            raise BuildError("--menu-names %s: %d names for %d menu entries" % (code, len(given), len(entries)))
        for name in given:
            if not name:
                continue
            if len(name.encode("utf-8")) > TEXT_MAX_BYTES or any(ord(c) < 0x20 for c in name):
                raise BuildError("--menu-names %s: %r: a text of at most %d bytes" % (code, name, TEXT_MAX_BYTES))
            lines = text_lines(stock, px, width, name)
            if len(lines) * px > height:
                raise BuildError("--menu-names %s: %r takes %d lines of %d px and a row of the list is %d px wide and %d high"
                                 % (code, name, len(lines), px, width, height))
        names[code] = given
    for k, e in enumerate(entries):
        e["names"] = {code: given[k] for code, given in names.items() if given[k]}


def menu_header(entries) -> str:
    baked = [e for e in entries if e["samples"] is not None]
    usb = [e for e in entries if e["samples"] is None]
    rows = ",\n".join("    { %s }" % ", ".join(str(v) for v in e["samples"]) for e in baked) or "    { 0 }"
    own = ""
    if any(e.get("names") for e in entries):
        own = ("""#define MENU_TRANSLATED 1
/* the entries' names in a language, where they have one: [language - 1][entry], UTF-8 */
static const char * const menu_wave_name_in[%d][MENU_EXTRA] = {
%s
};
""" % (len(LANGUAGE_CODES), ",\n".join(
            "    { %s }" % ", ".join('"%s"' % c_literal(e["names"][code]) if code in e.get("names", {}) else "0" for e in entries)
            for code in LANGUAGE_CODES)))
    return ("""/* generated by build_link_image.py: the entries added to the generator's menu */
#define MENU_EXTRA      %du
#define MENU_BAKED      %d
#define MENU_USB_INDEX  %du
static const uint16_t menu_wave_data[%d][100] = {
%s
};
static const uint8_t menu_wave_icon[MENU_EXTRA] = { %s };
static const char * const menu_wave_name[MENU_EXTRA] = { %s };
""" % (len(entries), len(baked), usb[0]["index"] if usb else 0, max(len(baked), 1), rows,
       ", ".join(str(e["icon"]) for e in entries), ", ".join('"%s"' % e["label"] for e in entries))) + own


def font_characters(stock: bytes, cmap: int) -> set:
    """The code points one of stock's fonts has a glyph for."""
    off = cmap - APP_BASE
    listed, count = struct.unpack_from("<I", stock, off + 8)[0], struct.unpack_from("<H", stock, off + 16)[0]
    return set(struct.unpack_from("<%dH" % count, stock, listed - APP_BASE))


def font_advances(stock: bytes, px: int) -> dict:
    """{code point: advance in px} of one of stock's fonts."""
    off = FONT_CMAPS[px] - APP_BASE
    listed = struct.unpack_from("<I", stock, off + 8)[0]
    first = struct.unpack_from("<H", stock, off + 6)[0]            # the glyph of the first character listed
    count = struct.unpack_from("<H", stock, off + 16)[0]
    codes = struct.unpack_from("<%dH" % count, stock, listed - APP_BASE)
    words = struct.unpack_from("<%dI" % (2 * count), stock, FONT_GLYPHS[px] + 8 * first - APP_BASE)
    return {cp: words[2 * i] >> 20 for i, cp in enumerate(codes)}


def text_width(stock: bytes, px: int, text: str) -> int:
    """The width stock's text routine gives a text in one of its fonts: the sum of the advances.
    A text no wider than its box is drawn on one line; see text_lines() for the rest."""
    adv = font_advances(stock, px)
    missing = [c for c in text if ord(c) not in adv]
    if missing:
        raise BuildError("text %r: the %d px font has no %s" % (text, px, " ".join("U+%04X" % ord(c) for c in missing)))
    return sum(adv[ord(c)] for c in text)


def text_lines(stock: bytes, px: int, width: int, text: str) -> list:
    """The lines stock's text routine (0x0800F154) makes of a text in a box of this width, as its
    first pass does (0x0800F22A..0x0800F2A0): a line ends after the last space before the
    character that does not fit, and a word wider than the box is broken where it stops
    fitting, which is refused here. The routine keeps these lines when they fit the height
    of the box (a line is as high as the font's name says) and otherwise falls back to
    breaking anywhere, with whatever is below the box left to chance."""
    adv = font_advances(stock, px)
    text_width(stock, px, text)                              # refuses a character without a glyph
    lines, start, i, acc, spaced = [], 0, 0, 0, False
    while i < len(text):
        acc += adv[ord(text[i])]
        spaced = spaced or text[i] == " "
        if acc <= width:
            i += 1
            continue
        if text[i] == " ":
            cut = i + 1                                      # the space that did not fit ends the line
        elif not spaced:
            raise BuildError("text %r: %r does not fit in %d px in the %d px font: stock would break the word"
                             % (text, text[start:].split(" ")[0], width, px))
        else:
            cut = text.rindex(" ", start, i) + 1
        lines.append(text[start:cut])
        start = i = cut
        acc, spaced = 0, False
    lines.append(text[start:])
    return lines


def parse_texts(paths, stock: bytes) -> list:
    """--texts FILE ...: lines of `SLOT WAS FONT WIDTH HEIGHT TEXT`. SLOT is the address of the
    pointer replaced and WAS the pointer stock has there; FONT (px) is the font the text is
    drawn in and WIDTH and HEIGHT (px) the box, which the text must fit as stock lays it out."""
    texts, seen = [], set()
    for path in paths or ():
        try:
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        except OSError as e:
            raise BuildError("--texts %s: %s" % (path, e)) from None
        for n, line in enumerate(lines, 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            where = "%s line %d" % (path, n)
            parts = line.split(None, 5)
            try:
                slot, was = int(parts[0], 16), int(parts[1], 16)
                px, width, height = int(parts[2]), int(parts[3]), int(parts[4])
                text = " ".join(parts[5].split())
            except (ValueError, IndexError):
                raise BuildError("%s: SLOT WAS FONT WIDTH HEIGHT TEXT, the first two in hex" % where) from None
            if px not in FONT_CMAPS:
                raise BuildError("%s: font %d: one of %s" % (where, px, sorted(FONT_CMAPS)))
            if slot % 4 or not APP_BASE <= slot <= APP_BASE + len(stock) - 4 or slot in seen:
                raise BuildError("%s: slot %#010x: a pointer of the stock image, once" % (where, slot))
            found = struct.unpack_from("<I", stock, slot - APP_BASE)[0]
            if found != was:
                raise BuildError("%s: slot %#010x holds %#010x, not %#010x" % (where, slot, found, was))
            end = stock.find(b"\0", was - APP_BASE) if APP_BASE <= was < APP_BASE + len(stock) else -1
            if not 0 < end - (was - APP_BASE) <= 200:
                raise BuildError("%s: %#010x is not a text of the stock image" % (where, was))
            raw = text.encode("utf-8")
            if not 1 <= len(raw) <= TEXT_MAX_BYTES or any(ord(c) < 0x20 for c in text):
                raise BuildError("%s: a text of 1 to %d bytes" % (where, TEXT_MAX_BYTES))
            try:
                lines = text_lines(stock, px, width, text)
            except BuildError as e:
                raise BuildError("%s: %s" % (where, e)) from None
            if len(lines) * px > height:
                raise BuildError("%s: %r takes %d line%s of %d px (%d px wide) and its box is %d px wide and %d high: "
                                 "stock would not draw it whole" % (where, text, len(lines), "s" * (len(lines) > 1), px,
                                                                    text_width(stock, px, text), width, height))
            seen.add(slot)
            texts.append({"slot": slot, "was": was, "font": px, "box": [width, height], "lines": lines, "text": text})
    return texts


def place_texts(cave: bytes, texts) -> bytes:
    """The cave with the texts after its code, each text given its address (`at`)."""
    out = bytearray(cave)
    placed = {}
    for t in texts:
        raw = t["text"].encode("utf-8") + b"\0"
        if raw not in placed:
            placed[raw] = CAVE_ADDR + len(out)
            out += raw
        t["at"] = placed[raw]
    out += b"\0" * (-len(out) % 4)
    return bytes(out)


def check_language_names(stock: bytes) -> None:
    """Stock's text routine ends a string at a character without a glyph: refuse such a name."""
    for px, cmap in FONT_CMAPS.items():
        have = font_characters(stock, cmap)
        if len(have) < 500:
            raise BuildError("the %d px font lists %d characters: not the font expected" % (px, len(have)))
        for name in LANGMENU_NAMES:
            missing = [c for c in name if ord(c) not in have]
            if missing:
                raise BuildError("language name %s: the %d px font has no %s" % (
                    name, px, " ".join("U+%04X" % ord(c) for c in missing)))


def language_header() -> str:
    def literal(name):
        out, escaped = "", False
        for c in name:
            if ord(c) < 0x80:
                # a hex escape runs on through hex digits: close the literal before one
                out += ('""' if escaped and c in "0123456789abcdefABCDEF" else "") + c
                escaped = False
            else:
                out += "".join("\\x%02X" % b for b in c.encode("utf-8"))
                escaped = True
        return out
    rows = "\n".join('    "%s",%s/* %s */' % (literal(n), " " * max(1, 44 - len(literal(n))), n) for n in LANGMENU_NAMES)
    return ("""/* generated by build_link_image.py: the names of Settings > Language, UTF-8 */
#define LANGUAGES %du
static const char * const language_name[LANGUAGES] = {
%s
};
""" % (len(LANGMENU_NAMES), rows))


# Stock facts the cave depends on, as (address, expected bytes, what it is). Checked against
# the image so a mismatch stops the build instead of producing a wrong patch.
STOCK_FACTS = (
    (0x08007090, bytes.fromhex("e5e80208"), "USB interrupt vector -> 0x0802E8E4"),
    (0x0802E8EA, bytes.fromhex("42f6243ac2f2000a"), "usb irq: core at 0x20002B24"),
    (0x08040B24, bytes.fromhex("2de9f0410b06"), "usbd_ept_open prologue"),
    (0x08040874, bytes.fromhex("80b501f07f02"), "usbd_ept_close prologue"),
    (0x08040EB4, bytes.fromhex("70b501f07f01"), "usbd_ept_send prologue"),
    (0x08036DB4, bytes.fromhex("b0b54ff2e870"), "serial-string descriptor function"),
    (0x0802A99A, bytes.fromhex("80f31188"), "msr BASEPRI, r0 after the hook"),
    (0x08042796, bytes.fromhex("46f2d420c2f20000"), "xTaskIncrementTick: xTickCount at 0x200062D4"),
    (0x0801067E, bytes.fromhex("40f2f800c2f2000090f8680f0728"), "USB Sharing: system mode at 0x20001060 == 7"),
    (0x080106B6, bytes.fromhex("45f64040c4f20000016821f00201"), "USB Sharing: connect sequence"),
    (0x0802E7E4, bytes.fromhex("44f6106cc2f2000c"), "USART2 irq: meter rx index at 0x20004E10"),
    (0x0802E7F4, bytes.fromhex("44f61161c2f20001"), "USART2 irq: meter rx buffer at 0x20004E11"),
    (0x0802E862, bytes.fromhex("0c2b"), "USART2 irq: a data frame is 12 bytes"),
    (0x0803E498, bytes.fromhex("7868"), "fpga task: ldr r0, [r7, #4] before the hook"),
    (0x0803E49E, bytes.fromhex("c4f201004021"), "fpga task: movt r0, #0x4001; movs r1, #0x40 after the hook"),
    (0x0803E4CA, bytes.fromhex("9df83610"), "fpga task: command byte at [sp, #0x36]"),
    (0x0803E5EE, bytes.fromhex("81f8b025"), "fpga task: command 4 stores into state[0x5B0]"),
    # patch 7: the modes in which the link holds the bus
    (0x0800BD90, bytes.fromhex("95f8690f411c85f8681f"), "screen of the modes, OK: the mode is the row + 1"),
    (0x0800E638, bytes.fromhex("90f8681f022918bf7047052180f8681f"), "an oscilloscope key turns mode 2 into 5"),
    (0x0800C56C, bytes.fromhex("072085f8680f"), "settings, fifth row: the one store of mode 7"),
    (0x0800E308, bytes.fromhex("dfe801f00e23230404152327"), "entering mode 1: USB disconnected only when coming from 7"),
    (0x0800E3F8, bytes.fromhex("dfe801f00f5e5e5e0505505e78"), "entering mode 2: USB disconnected only when coming from 7"),
    (0x0800E508, bytes.fromhex("dfe801f00f5065650505576569"), "entering mode 3: USB disconnected only when coming from 7"),
    # patch 7: the FREQ request
    (0x08029D50, bytes.fromhex("d1f85c0e"), "generator timer: the frequency at state[0xE5C]"),
    (0x08029D54, bytes.fromhex("41f20044c4f20004"), "generator timer: TMR7 at 0x40001400"),
    (0x08029D5E, bytes.fromhex("91f8581e"), "generator timer: the output's flag at state[0xE58]"),
    (0x08029D80, bytes.fromhex("07f056fb"), "generator timer: bl to the clocks at 0x08031430"),
    (0x08031430, bytes.fromhex("10b541f20401c4f20201"), "the clocks: prologue, CRM at 0x40021004"),
    (0x080314B8, bytes.fromhex("0260"), "the clocks: the system clock stored first"),
    (0x0800A45A, bytes.fromhex("4cf25031"), "generator, frequency up: stops at 50000"),
)

CFLAGS = [
    "-mcpu=cortex-m4", "-mthumb", "-mfloat-abi=soft", "-mgeneral-regs-only",
    "-Os", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-fno-builtin", "-nostdlib",
    "-fno-tree-loop-distribute-patterns", "-fno-stack-protector",
    "-fno-asynchronous-unwind-tables", "-fomit-frame-pointer", "-ffunction-sections",
]

TOOLS = ("gcc", "ld", "objcopy", "nm")


class BuildError(RuntimeError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- Thumb-2 B.W (encoding T4, ARMv7-M ARM A7.7.12) ---------------------------------------

def enc_bw(src: int, dst: int) -> bytes:
    """`b.w dst` placed at src."""
    off = dst - (src + 4)
    if off % 2 or not -(1 << 24) <= off < (1 << 24):
        raise BuildError("b.w offset out of range or odd: %#x" % off)
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    hw1 = 0xF000 | (s << 10) | ((off >> 12) & 0x3FF)
    hw2 = 0x9000 | (j1 << 13) | (j2 << 11) | ((off >> 1) & 0x7FF)
    return struct.pack("<HH", hw1, hw2)


def enc_bl(src: int, dst: int) -> bytes:
    """`bl dst` placed at src (encoding T1): the b.w encoding with bit 14 of the second half set."""
    hw1, hw2 = struct.unpack("<HH", enc_bw(src, dst))
    return struct.pack("<HH", hw1, hw2 | 0x4000)


def dec_bw(src: int, code: bytes, link: bool = False) -> int:
    """Target of the `b.w` at src (inverse of enc_bw), or of the `bl` with link=True."""
    hw1, hw2 = struct.unpack("<HH", code[:4])
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xD000) != (0xD000 if link else 0x9000):
        raise BuildError("not a %s: %04x %04x" % ("bl" if link else "b.w", hw1, hw2))
    s = (hw1 >> 10) & 1
    i1 = (~(((hw2 >> 13) & 1) ^ s)) & 1
    i2 = (~(((hw2 >> 11) & 1) ^ s)) & 1
    off = (s << 24) | (i1 << 23) | (i2 << 22) | ((hw1 & 0x3FF) << 12) | ((hw2 & 0x7FF) << 1)
    if s:
        off -= 1 << 25
    return src + 4 + off


# --- the stock image ------------------------------------------------------------------------

def validate_stock(stock: bytes, hooks, calls=(), menu=(), langmenu=False, texts=False, gen1hz=False, keys=False,
                   meter_stack=False, reset_twice=False) -> None:
    got = sha256(stock)
    if got != STOCK_SHA256:
        raise BuildError("stock image sha256 is %s, not V1.2.0 (%s): refusing" % (got, STOCK_SHA256))
    if len(stock) != STOCK_LEN:
        raise BuildError("stock image is %#x bytes, expected %#x" % (len(stock), STOCK_LEN))
    for addr, orig, _, _ in hooks:
        off = addr - APP_BASE
        if stock[off:off + len(orig)] != orig:
            raise BuildError("hook %#010x: found %s, expected %s" % (addr, stock[off:off + len(orig)].hex(), orig.hex()))
    for addr, orig, _ in calls:
        off = addr - APP_BASE
        if stock[off:off + len(orig)] != orig:
            raise BuildError("call %#010x: found %s, expected %s" % (addr, stock[off:off + len(orig)].hex(), orig.hex()))
    if keys:
        addr, orig = KEY_HOOK[:2]
        if stock[addr - APP_BASE:addr - APP_BASE + len(orig)] != orig:
            raise BuildError("key scan %#010x: found %s, expected %s" % (
                addr, stock[addr - APP_BASE:addr - APP_BASE + len(orig)].hex(), orig.hex()))
    if menu:
        for addr, orig, _ in (MENU_BUILDER,) + MENU_CALLS:
            off = addr - APP_BASE
            if stock[off:off + len(orig)] != orig:
                raise BuildError("menu site %#010x: found %s, expected %s" % (addr, stock[off:off + len(orig)].hex(), orig.hex()))
        for addr, value, what in MENU_IMMEDIATES:
            if stock[addr - APP_BASE] != value:
                raise BuildError("menu immediate %#010x (%s): found %#x, expected %#x" % (addr, what, stock[addr - APP_BASE], value))
    if langmenu:
        addr, orig, _ = LANGMENU_SITE
        if stock[addr - APP_BASE:addr - APP_BASE + len(orig)] != orig:
            raise BuildError("language menu site %#010x: found %s, expected %s" % (
                addr, stock[addr - APP_BASE:addr - APP_BASE + len(orig)].hex(), orig.hex()))
        addr, value, _, what = LANGMENU_LIMIT
        if stock[addr - APP_BASE] != value:
            raise BuildError("%#010x (%s): found %#x, expected %#x" % (addr, what, stock[addr - APP_BASE], value))
        check_language_names(stock)
    for addr, want, what in (STOCK_FACTS + (LANGUAGE_FACTS if LANGUAGE_CALLS[0] in calls else ())
                             + (GENFREQ_FACTS if GENFREQ_CALLS[0] in calls else ())
                             + (ACNOTE_FACTS if ACNOTE_CALLS[0] in calls else ()) + (MENU_FACTS if menu else ())
                             + (TREND_FACTS if TREND_CALLS[0] in calls else ())
                             + (KEY_FACTS if keys else ())
                             + (LANGMENU_FACTS if langmenu else ()) + (TEXT_FACTS if texts else ())
                             + (GEN1HZ_FACTS if gen1hz else ())
                             + (GENOFF_FACTS if GENOFF_HOOK in hooks else ())
                             + (METER_STACK_FACTS if meter_stack else ())
                             + (RESET_FACTS if reset_twice else ())):
        off = addr - APP_BASE
        if stock[off:off + len(want)] != want:
            raise BuildError("stock fact failed at %#010x (%s): found %s" % (addr, what, stock[off:off + len(want)].hex()))


# --- the cave -------------------------------------------------------------------------------

def find_tools() -> dict[str, str]:
    tools = {}
    for t in TOOLS:
        name = "arm-none-eabi-" + t
        path = shutil.which(name)
        if not path:
            raise BuildError("%s not found on PATH (Ubuntu: sudo apt install gcc-arm-none-eabi)" % name)
        tools[t] = path
    return tools


def run(cmd: list[str]) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise BuildError("command failed: %s\n%s%s" % (" ".join(cmd), r.stdout, r.stderr))
    return r.stdout


def build_cave(tools: dict[str, str], vid: int, pid: int, calls=(), menu=(), langmenu=False, gen1hz=False,
               keys=False, gate=(), more=()) -> tuple[bytes, dict[str, int]]:
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        defs = ["-DLINK_USB_VID=%#x" % vid, "-DLINK_USB_PID=%#x" % pid]
        if GENFREQ_CALLS[0] in calls:
            defs += ["-DLINK_GEN_SHOWN"]
        if ACNOTE_CALLS[0] in calls:
            defs += ["-DLINK_AC_NOTE"]
        if keys:
            defs += ["-DLINK_KEYS"]
        defs += ["-D" + name for name in gate]           # LINK_CAL_TWICE, LINK_BOXES: in the key orders' hook
        defs += ["-D" + name for name in more]           # LINK_KEY_PANELS, LINK_CAL_WINDOW=n: link.c alone
        if menu:
            (t / "menu_waves.h").write_text(menu_header(menu))
            defs += ["-DLINK_MENU", "-I", str(t)]
        run([tools["gcc"], *CFLAGS, *defs, "-c", str(HERE / "link.c"), "-o", str(t / "link.o")])
        run([tools["gcc"], *CFLAGS, "-c", str(HERE / "stubs.S"), "-o", str(t / "stubs.o")])
        objects = [str(t / "stubs.o"), str(t / "link.o")]
        if LANGUAGE_CALLS[0] in calls:                  # the language stub is only linked in on request
            run([tools["gcc"], *CFLAGS, "-c", str(HERE / "lang.S"), "-o", str(t / "lang.o")])
            objects.append(str(t / "lang.o"))
        if menu:                                        # ... and so are the menu's stubs
            run([tools["gcc"], *CFLAGS, "-c", str(HERE / "menu.S"), "-o", str(t / "menu.o")])
            objects.append(str(t / "menu.o"))
        if langmenu:                                    # ... and the list of languages
            (t / "language_names.h").write_text(language_header(), encoding="utf-8")
            run([tools["gcc"], *CFLAGS, "-I", str(t), "-c", str(HERE / "langmenu.c"), "-o", str(t / "langmenu_c.o")])
            run([tools["gcc"], *CFLAGS, "-c", str(HERE / "langmenu.S"), "-o", str(t / "langmenu_s.o")])
            objects += [str(t / "langmenu_s.o"), str(t / "langmenu_c.o")]
        if gen1hz:                                      # ... and the generator's 1 Hz
            run([tools["gcc"], *[f for f in CFLAGS if f not in ("-mfloat-abi=soft", "-mgeneral-regs-only")],
                 "-c", str(HERE / "gen.S"), "-o", str(t / "gen.o")])
            objects.append(str(t / "gen.o"))
        if keys:                                        # ... and the key orders
            run([tools["gcc"], *CFLAGS, *(["-DLINK_GATE"] if gate else []), "-c", str(HERE / "keys.S"), "-o", str(t / "keys.o")])
            objects.append(str(t / "keys.o"))
        if "LINK_GEN_OFF" in more:                      # ... and the generator's output off at power-on
            run([tools["gcc"], *CFLAGS, "-c", str(HERE / "boot.S"), "-o", str(t / "boot.o")])
            objects.append(str(t / "boot.o"))
        run([tools["ld"], "-T", str(HERE / "cave.ld"), "--gc-sections", "-o", str(t / "cave.elf"), *objects])
        run([tools["objcopy"], "-O", "binary", str(t / "cave.elf"), str(t / "cave.bin")])
        syms = {}
        for line in run([tools["nm"], str(t / "cave.elf")]).splitlines():
            parts = line.split()
            if len(parts) == 3:
                syms[parts[2]] = int(parts[0], 16)
        cave = (t / "cave.bin").read_bytes()
    if not cave or len(cave) > CAVE_MAX:
        raise BuildError("cave is %d bytes, limit %d" % (len(cave), CAVE_MAX))
    needed = [h[2] for h in HOOKS] + [c[2] for c in calls] + ["link_tick", "link_fpga_tail"]
    if menu:
        needed += [MENU_BUILDER[2], "link_stub_wave_resume"] + sorted({c[2] for c in MENU_CALLS})
        needed += ["link_wave_build", "link_wave_name", "link_wave_icon"]
        # the stub's way back into stock's builder, written here so that it costs no register
        at = syms.get("link_stub_wave_resume", 0) - CAVE_ADDR
        if not 0 <= at <= len(cave) - 4 or cave[at:at + 4] != bytes.fromhex("aff30080"):
            raise BuildError("link_stub_wave_resume is not the nop.w placeholder")
        cave = cave[:at] + enc_bw(CAVE_ADDR + at, MENU_BUILDER_RESUME) + cave[at + 4:]
    if gen1hz:
        needed += [GEN1HZ_HOOK[2]]
    if "LINK_GEN_OFF" in more:
        needed += [GENOFF_HOOK[2]]
    if keys:
        needed += [KEY_HOOK[2], "link_stub_key_resume", "link_key_scan"] + (["link_key_gate"] if gate else [])
        at = syms.get("link_stub_key_resume", 0) - CAVE_ADDR
        if not 0 <= at <= len(cave) - 4 or cave[at:at + 4] != bytes.fromhex("aff30080"):
            raise BuildError("link_stub_key_resume is not the nop.w placeholder")
        cave = cave[:at] + enc_bw(CAVE_ADDR + at, KEY_HOOK[3]) + cave[at + 4:]
    if langmenu:
        needed += [LANGMENU_SITE[2], "link_stub_langpanel_resume", "link_language_panel"]
        at = syms.get("link_stub_langpanel_resume", 0) - CAVE_ADDR
        if not 0 <= at <= len(cave) - 4 or cave[at:at + 4] != bytes.fromhex("aff30080"):
            raise BuildError("link_stub_langpanel_resume is not the nop.w placeholder")
        cave = cave[:at] + enc_bw(CAVE_ADDR + at, LANGMENU_RESUME) + cave[at + 4:]
    for need in needed:
        if need not in syms:
            raise BuildError("symbol %s missing from the cave" % need)
        if not CAVE_ADDR <= syms[need] < CAVE_ADDR + len(cave):
            raise BuildError("%s is at %#x, outside the cave" % (need, syms[need]))
    return cave, syms


# --- assembling and self-checking the image -------------------------------------------------

def assemble(stock: bytes, cave: bytes, syms: dict[str, int], hooks, calls=(), menu=(), langmenu=False, texts=(),
             keys=False, meter_stack=False) -> bytes:
    img = bytearray(stock)
    for addr, orig, stub, _ in hooks:
        off = addr - APP_BASE
        patch = enc_bw(addr, syms[stub]) + NOP * ((len(orig) - 4) // 2)
        if len(patch) != len(orig):
            raise BuildError("hook %#010x: cannot fill %d bytes" % (addr, len(orig)))
        img[off:off + len(orig)] = patch
    for addr, orig, stub in calls:
        off = addr - APP_BASE
        if len(orig) != 4:
            raise BuildError("call %#010x: a bl replaces exactly 4 bytes" % addr)
        img[off:off + 4] = enc_bl(addr, syms[stub])
    if menu:
        addr, _, stub = MENU_BUILDER
        img[addr - APP_BASE:addr - APP_BASE + 4] = enc_bw(addr, syms[stub])
        for addr, _, stub in MENU_CALLS:
            img[addr - APP_BASE:addr - APP_BASE + 4] = enc_bl(addr, syms[stub])
        for addr, value, _ in MENU_IMMEDIATES:
            img[addr - APP_BASE] = value + len(menu)
    if langmenu:
        addr, _, stub = LANGMENU_SITE
        img[addr - APP_BASE:addr - APP_BASE + 4] = enc_bw(addr, syms[stub])
        img[LANGMENU_LIMIT[0] - APP_BASE] = LANGMENU_LIMIT[2]
    if keys:
        addr, _, stub, _ = KEY_HOOK
        img[addr - APP_BASE:addr - APP_BASE + 4] = enc_bw(addr, syms[stub])
    for t in texts:
        struct.pack_into("<I", img, t["slot"] - APP_BASE, t["at"])
    if meter_stack:
        img[METER_STACK[0] - APP_BASE] = METER_STACK[2]
    img += b"\xff" * (CAVE_ADDR - APP_BASE - len(img))
    img += cave
    return bytes(img)


def self_check(stock: bytes, image: bytes, cave: bytes, syms: dict[str, int], hooks, calls=(), menu=(), langmenu=False, texts=(),
               keys=False, meter_stack=False) -> list[int]:
    if image[CAVE_ADDR - APP_BASE:] != cave:
        raise BuildError("cave bytes are not where they should be")
    if set(image[len(stock):CAVE_ADDR - APP_BASE]) - {0xFF}:
        raise BuildError("padding is not all 0xFF")
    diff = [APP_BASE + i for i in range(len(stock)) if stock[i] != image[i]]
    allowed = {addr + i for addr, orig, _, _ in hooks for i in range(len(orig))}
    allowed |= {addr + i for addr, orig, _ in calls for i in range(len(orig))}
    if menu:
        allowed |= {addr + i for addr, orig, _ in (MENU_BUILDER,) + MENU_CALLS for i in range(len(orig))}
        allowed |= {addr for addr, _, _ in MENU_IMMEDIATES}
    if langmenu:
        allowed |= {LANGMENU_SITE[0] + i for i in range(4)} | {LANGMENU_LIMIT[0]}
    if keys:
        allowed |= {KEY_HOOK[0] + i for i in range(4)}
    if meter_stack:
        allowed |= {METER_STACK[0]}
    for t in texts:
        if allowed & {t["slot"] + i for i in range(4)}:
            raise BuildError("text slot %#010x is in something else this image changes" % t["slot"])
        allowed |= {t["slot"] + i for i in range(4)}
    stray = [a for a in diff if a not in allowed]
    if not diff or stray:
        raise BuildError("bytes changed outside the hooks: %s" % ", ".join("%#x" % a for a in stray[:8]))
    for addr, orig, stub, resume in hooks:
        off = addr - APP_BASE
        if dec_bw(addr, image[off:off + 4]) != syms[stub]:
            raise BuildError("hook %#010x does not branch to %s" % (addr, stub))
        if image[off + 4:off + len(orig)] != NOP * ((len(orig) - 4) // 2):
            raise BuildError("hook %#010x is not padded with nops" % addr)
        # The stub must hand control back to the instruction after the displaced ones.
        if struct.pack("<I", resume | 1) not in cave:
            raise BuildError("resume address %#x not found in the cave" % resume)
    for addr, orig, stub in calls:
        off = addr - APP_BASE
        if dec_bw(addr, image[off:off + 4], link=True) != syms[stub]:
            raise BuildError("call %#010x does not reach %s" % (addr, stub))
    if keys:
        addr, _, stub, resume = KEY_HOOK
        if dec_bw(addr, image[addr - APP_BASE:addr - APP_BASE + 4]) != syms[stub]:
            raise BuildError("the key scan does not branch to %s" % stub)
        back = syms["link_stub_key_resume"]
        if dec_bw(back, image[back - APP_BASE:back - APP_BASE + 4]) != resume:
            raise BuildError("the key stub does not go back to %#x" % resume)
    if menu:
        addr, _, stub = MENU_BUILDER
        if dec_bw(addr, image[addr - APP_BASE:addr - APP_BASE + 4]) != syms[stub]:
            raise BuildError("the table builder does not branch to %s" % stub)
        back = syms["link_stub_wave_resume"]
        if dec_bw(back, image[back - APP_BASE:back - APP_BASE + 4]) != MENU_BUILDER_RESUME:
            raise BuildError("the stub does not go back to %#x" % MENU_BUILDER_RESUME)
        for addr, _, stub in MENU_CALLS:
            if dec_bw(addr, image[addr - APP_BASE:addr - APP_BASE + 4], link=True) != syms[stub]:
                raise BuildError("menu call %#010x does not reach %s" % (addr, stub))
        for addr, value, what in MENU_IMMEDIATES:
            if image[addr - APP_BASE] != value + len(menu) or image[addr - APP_BASE + 1] != stock[addr - APP_BASE + 1]:
                raise BuildError("menu immediate %#010x (%s) is not %#x" % (addr, what, value + len(menu)))
    if langmenu:
        addr, _, stub = LANGMENU_SITE
        if dec_bw(addr, image[addr - APP_BASE:addr - APP_BASE + 4]) != syms[stub]:
            raise BuildError("the Language case does not branch to %s" % stub)
        back = syms["link_stub_langpanel_resume"]
        if dec_bw(back, image[back - APP_BASE:back - APP_BASE + 4]) != LANGMENU_RESUME:
            raise BuildError("the language stub does not leave through %#x" % LANGMENU_RESUME)
        if image[LANGMENU_LIMIT[0] - APP_BASE] != LANGMENU_LIMIT[2]:
            raise BuildError("the last option of the Language setting is not %d" % LANGMENU_LIMIT[2])
        for name in LANGMENU_NAMES:
            if name.encode("utf-8") + b"\0" not in cave:
                raise BuildError("language name %s is not in the cave" % name)
    at = METER_STACK[0] - APP_BASE
    if image[at:at + 2] != bytes([METER_STACK[2] if meter_stack else METER_STACK[1], METER_STACK[3]]):
        raise BuildError("the dvom_RX task is not created with %d words of stack" % (METER_STACK[2] if meter_stack else METER_STACK[1]))
    for t in texts:
        at = struct.unpack_from("<I", image, t["slot"] - APP_BASE)[0]
        raw = t["text"].encode("utf-8") + b"\0"
        if not CAVE_ADDR <= at < CAVE_ADDR + len(cave) or image[at - APP_BASE:at - APP_BASE + len(raw)] != raw:
            raise BuildError("slot %#010x does not point at %r" % (t["slot"], t["text"]))
    return diff


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the FNIRSI 2C53T stock-link image (stock V1.2.0 + USB HID link).")
    ap.add_argument("--stock", required=True, type=Path, help="APP_2C53T_V1.2.0_251015.bin (your own copy)")
    ap.add_argument("--out", required=True, type=Path, help="output image")
    ap.add_argument("--vid", type=lambda s: int(s, 0), default=0x1209, help="USB vendor id (default 0x1209)")
    ap.add_argument("--pid", type=lambda s: int(s, 0), default=0x0001, help="USB product id (default 0x0001, test PID)")
    ap.add_argument("--without-scope-hook", action="store_true",
                    help="leave the fpga task untouched: link, memory read and meter stream only "
                         "(a first image to flash, with the SysTick hook as the only change)")
    ap.add_argument("--generator-1hz", action="store_true",
                    help="make the generator give 1 Hz when set to 1 Hz (stock gives 2.2 Hz: the timer's divider does not "
                         "fit its 16 bits); changes 6 more bytes of stock, in the routine that programs the timer")
    ap.add_argument("--calibration-twice", action="store_true",
                    help="with --key-orders: AUTO held, which starts the oscilloscope's calibration, does it only "
                         "when held a second time within 3 s (the calibration rewrites the tables stock saves)")
    ap.add_argument("--calibration-window", type=int, default=3, metavar="SECONDS",
                    help="with --calibration-twice: how long after the first AUTO held a second one still counts, 3 to 9 s "
                         "(default 3)")
    ap.add_argument("--meter-trend", action="store_true",
                    help="with --key-orders: in the multimeter, up puts a graph of the last readings where the MAX, MEAN and "
                         "MIN boxes are, up again makes it slower, and down brings the boxes back; the cave may then be "
                         "longer than 8192 bytes")
    ap.add_argument("--reset-twice", action="store_true",
                    help="with --calibration-twice: in Settings, the blue key on Factory Reset's first option, which puts "
                         "the settings back to stock's defaults and switches the instrument off, does it only when it is "
                         "pressed a second time, the next key and within the same window")
    ap.add_argument("--key-panels", action="store_true",
                    help="with --key-orders: a second list of keys. In the oscilloscope CH1, CH2 and TRIGGER, which put a panel "
                         "up; inside those panels up, down and, on the row of the channel on or off and on the trigger's rows, "
                         "the blue key; in the generator the blue key held, which stops and starts the output")
    ap.add_argument("--key-menu", action="store_true",
                    help="with --key-panels and --meter-stack: a third list of keys, the rest of the oscilloscope's menu. MENU and "
                         "PRM in the oscilloscope; on the menu's list up, down and the blue key; the blue key on every row of a "
                         "channel's panel (the probe's factor, the coupling and the FFT too); down and the blue key in the panels "
                         "of the display's mode, the cursors, the persistence, the mathematics (right as well) and the "
                         "measurements, with their grid; and PRM in the multimeter, the relative reading, in DC volts and in "
                         "resistance")
    ap.add_argument("--boxes-reset", action="store_true",
                    help="with --key-orders: SAVE in the multimeter empties its MAX, MEAN and MIN boxes, and so "
                         "does `fnlink.py boxes`")
    ap.add_argument("--key-watch", action="store_true",
                    help="with --key-orders: count by code the keys stock's scan finds on the keyboard, in the link's state, "
                         "which a restart does not clear (`fnlink.py keyboard`); and let a host ask that the keyboard's keys "
                         "be dropped while it works, all but the power key (`fnlink.py lock`). The lock ends by itself 3 s "
                         "after the host's last request, at a restart and when the link loses the bus")
    ap.add_argument("--generator-off-at-start", action="store_true",
                    help="restore the generator's output as off at power-on, whatever it was at power-off: the waveform, the "
                         "frequency, the duty and the amplitude are restored as stock restores them (one instruction of the "
                         "start-up code hooked; the settings page is not written)")
    ap.add_argument("--meter-stack", action="store_true",
                    help="give stock's dvom_RX task 768 bytes of stack where it has 512: with the reference of PRM on, "
                         "stock goes under its own stack (one byte of an instruction; no code)")
    ap.add_argument("--key-orders", action="store_true",
                    help="the KEY request: a host can have stock's own key scan send one of a short list of keys, "
                         "by mode (see the README before using it: it presses keys on an instrument that may be "
                         "connected to something). 4 more bytes of stock, a branch in the scan")
    ap.add_argument("--generator-real-frequency", action="store_true",
                    help="the generator's screen shows the frequency the output plays when it is not the one set: "
                         "\"4 124\" for 4116 Hz, \"697.3\" for 697 Hz (the timer's divider is a whole number). "
                         "Display only; 4 more bytes of stock, a call")
    ap.add_argument("--meter-ac-note", action="store_true",
                    help="the AC V screen draws its frequency in orange from 1000 Hz up, and \"? Hz\" for the "
                         "\"0 Hz\" it shows beside a reading. Display only; 4 more bytes of stock, a call")
    ap.add_argument("--languages", action="store_true",
                    help="also make the six languages stock still carries selectable again: OK on the "
                         "second row of Settings > Language steps through them (4 more stock bytes changed)")
    ap.add_argument("--language-menu", action="store_true",
                    help="Settings > Language lists the eight languages stock still carries, one entry each, "
                         "in two pages of four (5 stock bytes changed). Instead of --languages")
    ap.add_argument("--texts", type=Path, action="append", metavar="FILE",
                    help="replace texts of stock by those of FILE (repeatable): lines of `SLOT WAS FONT WIDTH HEIGHT TEXT`, "
                         "see texts/. Four bytes of stock data per text, no code")
    ap.add_argument("--menu-wave", action="append", metavar="LABEL=SHAPE[:ARG][@ICON]",
                    help="add an entry to the generator's own list of waveforms, after stock's thirteen (repeatable). "
                         "SHAPE is one of fnlink.py's (pulse:25 and triangle:25 take a duty, harmonics:1:1,3:0.33 a list) or a "
                         "text/CSV file with one period; ICON is the stock waveform (0-12) whose picture it borrows")
    ap.add_argument("--menu-names", action="append", metavar="LANG=NAME|NAME|...",
                    help="the names of the added entries in one language (zh en ru ja es pt de ko), in their order, "
                         "an empty one for the label; repeatable. Checked against the font and the row of the list")
    ap.add_argument("--menu-usb-wave", metavar="LABEL[@ICON]",
                    help="add a last entry that plays the waveform most recently sent with `fnlink.py wave` "
                         "(kept until power-off; stock's sine until one is sent)")
    args = ap.parse_args()
    hooks = HOOKS[:1] if args.without_scope_hook else HOOKS
    gen1hz = args.generator_1hz
    if gen1hz:
        hooks = hooks + (GEN1HZ_HOOK,)
    if args.generator_off_at_start:
        hooks = hooks + (GENOFF_HOOK,)
    calls = LANGUAGE_CALLS if args.languages else ()
    if args.generator_real_frequency:
        calls = calls + GENFREQ_CALLS
    if args.meter_ac_note:
        calls = calls + ACNOTE_CALLS
    if args.meter_trend:
        calls = calls + TREND_CALLS
    langmenu = args.language_menu
    try:
        gate = (("LINK_CAL_TWICE",) if args.calibration_twice else ()) + (("LINK_BOXES",) if args.boxes_reset else ()) + (
            ("LINK_TREND",) if args.meter_trend else ())
        if gate and not args.key_orders:
            raise BuildError("--calibration-twice, --boxes-reset and --meter-trend stand in the hook of --key-orders: give it too")
        if args.key_panels and not args.key_orders:
            raise BuildError("--key-panels is more of the list of --key-orders: give it too")
        if args.key_menu and not args.key_panels:
            raise BuildError("--key-menu is more of the list of --key-panels: give it too")
        if args.key_menu and not args.meter_stack:
            raise BuildError("--key-menu has PRM in the multimeter, with whose reference on stock's dvom_RX task runs out of its stack: "
                             "give --meter-stack too")
        if args.key_watch and not args.key_orders:
            raise BuildError("--key-watch stands in the hook of --key-orders: give it too")
        if args.reset_twice and not args.calibration_twice:
            raise BuildError("--reset-twice stands on the gate of --calibration-twice: give it too")
        if args.calibration_window != 3 and not args.calibration_twice:
            raise BuildError("--calibration-window is the window of --calibration-twice: give it too")
        if not 3 <= args.calibration_window <= 9:
            raise BuildError("--calibration-window is 3 to 9 seconds")
        more = (("LINK_KEY_PANELS",) if args.key_panels else ()) + (("LINK_KEY_MENU",) if args.key_menu else ()) + (
            ("LINK_CAL_WINDOW=%d" % args.calibration_window,) if args.calibration_window != 3 else ()) + (
            ("LINK_KEY_WATCH",) if args.key_watch else ()) + (("LINK_GEN_OFF",) if args.generator_off_at_start else ()) + (
            ("LINK_RESET_TWICE",) if args.reset_twice else ())
        if langmenu and args.languages:
            raise BuildError("--language-menu and --languages are two ways of choosing the language: give one")
        menu = parse_menu(args.menu_wave, args.menu_usb_wave)
        stock = args.stock.read_bytes()
        validate_stock(stock, hooks, calls, menu, langmenu, bool(args.texts), gen1hz, args.key_orders, args.meter_stack,
                       args.reset_twice)
        texts = parse_texts(args.texts, stock)
        if args.menu_names and not menu:
            raise BuildError("--menu-names without --menu-wave or --menu-usb-wave: there is no entry to name")
        parse_menu_names(args.menu_names, menu, stock)
        cave, syms = build_cave(find_tools(), args.vid, args.pid, calls, menu, langmenu, gen1hz, args.key_orders, gate, more)
        cave = place_texts(cave, texts)
        if len(cave) > CAVE_MAX:
            raise BuildError("cave of %d bytes with the texts: the limit is %d" % (len(cave), CAVE_MAX))
        image = assemble(stock, cave, syms, hooks, calls, menu, langmenu, texts, args.key_orders, args.meter_stack)
        diff = self_check(stock, image, cave, syms, hooks, calls, menu, langmenu, texts, args.key_orders, args.meter_stack)
    except (BuildError, OSError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    args.out.write_bytes(image)
    manifest = {
        "stock_sha256": STOCK_SHA256,
        "image_sha256": sha256(image),
        "image_len": len(image),
        "cave_addr": "%#010x" % CAVE_ADDR,
        "cave_len": len(cave),
        "cave_sha256": sha256(cave),
        "hooks": ["%#010x" % h[0] for h in hooks],
        "calls": ["%#010x" % c[0] for c in calls],
        "generator_1hz": gen1hz,
        "generator_real_frequency": bool(args.generator_real_frequency),
        "meter_ac_note": bool(args.meter_ac_note),
        "key_orders": bool(args.key_orders),
        "key_site": "%#010x" % KEY_HOOK[0] if args.key_orders else "",
        "key_list": {str(mode): list(codes) for mode, codes in key_list(args.key_panels, args.key_menu, args.meter_trend).items()} if args.key_orders else {},
        "menu": [dict({"index": e["index"], "label": e["label"], "icon": e["icon"], "source": e["source"]},
                      **({"names": e["names"]} if e.get("names") else {})) for e in menu],
        "menu_sites": (["%#010x" % MENU_BUILDER[0]] + ["%#010x" % c[0] for c in MENU_CALLS]
                       + ["%#010x" % i[0] for i in MENU_IMMEDIATES]) if menu else [],
        "language_menu": list(LANGMENU_NAMES) if langmenu else [],
        "language_menu_sites": ["%#010x" % LANGMENU_SITE[0], "%#010x" % LANGMENU_LIMIT[0]] if langmenu else [],
        "texts": [{"slot": "%#010x" % t["slot"], "was": "%#010x" % t["was"], "at": "%#010x" % t["at"], "font": t["font"],
                   "box": t["box"], "lines": t["lines"], "text": t["text"]} for t in texts],
        "changed_stock_bytes": ["%#010x" % a for a in diff],
        "usb_vid_pid": "%04x:%04x" % (args.vid, args.pid),
        "symbols": {k: "%#010x" % v for k, v in sorted(syms.items())},
    }
    if args.calibration_twice:                  # each only when asked for, as below
        manifest["calibration_twice"] = True
    if args.boxes_reset:
        manifest["boxes_reset"] = True
    if args.calibration_window != 3:
        manifest["calibration_window_s"] = args.calibration_window
    if args.key_panels:
        manifest["key_panels"] = {str(panel): {k: list(v) for k, v in rows.items()} for panel, rows in KEY_PANELS.items()}
    if args.key_menu:                           # only then, so that an image without it has the manifest it had
        manifest["key_menu"] = True
    if args.key_watch:                          # only then, so that an image without it has the manifest it had
        manifest["key_watch"] = True
    if args.reset_twice:                        # only then, so that an image without it has the manifest it had
        manifest["reset_twice"] = True
    if args.meter_trend:
        manifest["meter_trend"] = True
        manifest["meter_trend_keys"] = True         # up and down by an order, and PRM's readings kept
        manifest["meter_trend_site"] = "%#010x" % TREND_CALLS[0][0]
    if args.generator_off_at_start:
        manifest["generator_off_at_start"] = True
        manifest["generator_off_site"] = "%#010x" % GENOFF_HOOK[0]
    if args.meter_stack:                        # only then, so that an image without it has the manifest it had
        manifest["meter_stack_words"] = METER_STACK[2]
        manifest["meter_stack_site"] = "%#010x" % METER_STACK[0]
    args.out.with_suffix(".json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("stock   %s (%d bytes)" % (STOCK_SHA256, len(stock)))
    print("cave    %d bytes at %#010x (limit %d)" % (len(cave), CAVE_ADDR, CAVE_MAX))
    print("hooks   %s: %d stock bytes changed" % (", ".join("%#010x" % h[0] for h in hooks + calls), len(diff)))
    if args.key_orders:
        print("keys    %#010x in stock's key scan; the list: %s" % (KEY_HOOK[0], "; ".join(
            "mode %d: %s" % (mode, " ".join(KEY_NAMES[c] for c in codes)) for mode, codes in sorted(key_list(args.key_panels, args.key_menu, args.meter_trend).items()))))
    if args.key_menu:
        print("keys    on the list of the oscilloscope's menu: menu up down ok; inside its panels, on their rows: menu down ok, with "
              "up in the channels' and the trigger's and right in the mathematics; on the grid of the measurements: menu down right ok")
        print("keys    in the multimeter, prm in DC volts and in resistance")
    elif args.key_panels:
        print("keys    inside the panels of CH1, CH2 and the trigger: menu up down, and ok on the channel's first row and on the trigger's rows")
    if args.calibration_twice:
        print("keys    AUTO held starts the calibration only when held a second time within %d s" % args.calibration_window)
    if args.boxes_reset:
        print("keys    SAVE in the multimeter empties the MAX, MEAN and MIN boxes")
    if args.meter_trend:
        print("meter   %#010x: up puts a graph of the last readings where the three boxes are, up again slows it, down "
              "brings the boxes back; the two keys are in the multimeter's list for an order" % TREND_CALLS[0][0])
    if args.reset_twice:
        print("keys    in Settings, Factory Reset's first option resets only when the blue key is pressed a second time "
              "within %d s" % args.calibration_window)
    if args.meter_stack:
        print("meter   %#010x: the dvom_RX task is created with %d words of stack (%d bytes; stock, %d)" % (
            METER_STACK[0], METER_STACK[2], 4 * METER_STACK[2], 4 * METER_STACK[1]))
    if langmenu:
        print("language %s" % ", ".join(LANGMENU_NAMES))
    for t in texts:
        print("text    %#010x: %s (%s px in a box of %d x %d)" % (
            t["slot"], " / ".join(l.strip() for l in t["lines"]),
            " + ".join(str(text_width(stock, t["font"], l.rstrip())) for l in t["lines"]), *t["box"]))
    for e in menu:
        print("menu    %d %-17s %s, picture of waveform %d%s" % (
            e["index"], e["label"], e["source"], e["icon"],
            "".join("; %s: %s" % kv for kv in sorted(e.get("names", {}).items()))))
    print("image   %s (%d bytes) -> %s" % (manifest["image_sha256"], len(image), args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
