#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Do the tests of the key orders notice when a condition is taken out?

Each "mutant" below is the code of the key orders (link.c, keys.S) with one thing wrong: one
of the conditions an order has to meet removed, or one of the limits moved by one. For each,
a copy of this repository is made in a temporary directory, the change applied, the image
built with --key-orders, and the key-order section of test_link_emu.py run on it up to its
first failed check. A mutant the tests fail on is "killed". One they pass on has "survived",
and is a condition nothing tests: this script then exits with 1.

    python3 test/test_key_mutants.py --stock APP_2C53T_V1.2.0_251015.bin [--jobs 2] [name ...]

It needs what the builder and test_link_emu.py need (arm-none-eabi-gcc, unicorn), builds
and runs once per mutant, and takes about an hour on two cores.

GATE_MUTANTS are the same for --calibration-twice and --boxes-reset: built with --key-orders
and those two, after the code as it is built the same way. A window of the calibration's
second moved by less than a scan, 3001 ticks for 3000, is not among them: the scans these
tests run are 10 ticks apart. The last five are for the first long press forgotten at a
restart: not forgotten, forgotten one tick short or one tick long, at every tick, or only
in the link's modes.

The last eight of MUTANTS are for an order and the multimeter's looks at a restart: the boot
never said young to the scan, said so one tick short or one long, at every tick or only in
the link's modes, the scan not taking what it was told, and the order or the looks left
standing.

MORE_MUTANTS are for --key-panels and --calibration-window: built with --key-orders, the two
above, the second list and a window of 5 s, after the code as it is built that way.

MENU_MUTANTS are for --key-menu: built with all of that, --meter-stack and the third list,
after the code as it is built that way. A key more or a key less on the menu's list, in a
panel or on the grid of the measurements, a row or a cell more, PRM in a function of the
multimeter it is not for.

WATCH_MUTANTS are for --key-watch: built with --key-orders, the gate's two options and
--key-watch, after the code as it is built that way. The power key dropped too, the lock
with no end or a tick short, the bus not looked at, a restart that leaves it, a count on
the wrong code, the keyboard not looked at while an order waits, the two flags, the fields not set up, the answer.

RESET_MUTANTS are for --reset-twice: built with --key-orders, the gate's two options and
--reset-twice, after the code as it is built that way. The level, the setting or the option
not looked at, the setting with its high bits, the wrong setting, mode or key, the queue or
the key task not looked at, another key that does not start it over, the mark, the bit in
INFO; and AUTO held, which goes through the same lines in such an image: every mutant of
GATE_MUTANTS for the calibration is run again built this way, but the one whose line that
build does not compile, which has its own here.

TREND_MUTANTS are for --meter-trend: built with --key-orders and it, after the code as it is
built that way. The key in another mode or another key, down that does not take it off, the
pace, the state not looked at, what is kept that should not be, the rounding, the sign, each
of the four things whose change starts the readings over, the oldest reading, each side of
the band not looked at, the place not cleared, the scale, the line not joined, the frame, the
numbers, stock's routine called with the graph on or not called with it off.

Changes that are not in the list because no test can tell them from the code as it is:
  - taking watch_setup() out of key_watch(): state_check(), which every tick and every
    request runs first, has set the fields up before any scan of these tests;
  - the saturation of the two counts at 255: it takes 255 presses in one run;
  - a lock one tick long, 3001 for 3000: the scans of these tests are 10 ticks apart;
  - the fields set up without clearing the lock: the set-up puts the lock's tick at 0, so
    a lock left in those bytes by another image could stand only in a boot's first 3000
    ticks, and the first scan of a boot clears it as a restart's;
  - taking `physical != 0u` out of the scan's wait: a key in the scan has already put the
    count of quiet scans to 0 two lines above, and that makes the order wait too;
  - raising the bound on the code from 23 to 31: the list has no bit set from 24 up, so
    those codes are refused all the same. The bound is there for 32 and over, where the
    shift by the code would be undefined in C.
And one that does not build: the stub without its call, because the builder asks for the
symbol of the function it calls.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# (what is wrong, the text as it is, the text of the mutant, the file)
MUTANTS = [
    ('gap: never',
     'if (boot != 0u || (uint32_t)(now - S->volts_tick) > VOLTS_GAP_TICKS) {',
     'if (boot != 0u) {', 'link.c'),
    ('gap: 101 ticks',
     '#define VOLTS_GAP_TICKS      100u',
     '#define VOLTS_GAP_TICKS      101u', 'link.c'),
    ('idle: not looked at',
     ' || S->volts_idle > VOLTS_IDLE_SCANS) {',
     ') {', 'link.c'),
    ('idle: 51 scans',
     '#define VOLTS_IDLE_SCANS     50u',
     '#define VOLTS_IDLE_SCANS     51u', 'link.c'),
    ('idle: never reset to stale after a gap',
     '        S->volts_idle = 0xFFu;\n',
     '', 'link.c'),
    ('dc look never ages',
     '        S->volts_dc = (uint16_t)(S->volts_dc - 1u);',
     '        S->volts_dc = (uint16_t)(S->volts_dc);', 'link.c'),
    ('ac look never ages',
     '        S->volts_ac = (uint16_t)(S->volts_ac - 1u);',
     '        S->volts_ac = (uint16_t)(S->volts_ac);', 'link.c'),
    ('looks kept out of the voltage entry',
     'if (SYSTEM_MODE != MODE_METER || METER_POSITION != METER_ENTRY_VOLTAGE || (measured != 1u && measured != 2u)) {',
     'if (SYSTEM_MODE != MODE_METER || (measured != 1u && measured != 2u)) {', 'link.c'),
    ('looks kept out of the multimeter',
     'if (SYSTEM_MODE != MODE_METER || METER_POSITION != METER_ENTRY_VOLTAGE || (measured != 1u && measured != 2u)) {',
     'if (METER_POSITION != METER_ENTRY_VOLTAGE || (measured != 1u && measured != 2u)) {', 'link.c'),
    ('looks kept when not measuring volts',
     'if (SYSTEM_MODE != MODE_METER || METER_POSITION != METER_ENTRY_VOLTAGE || (measured != 1u && measured != 2u)) {',
     'if (SYSTEM_MODE != MODE_METER || METER_POSITION != METER_ENTRY_VOLTAGE) {', 'link.c'),
    ('out of the entry: dc look kept',
     '        S->volts_dc = 0u;\n        S->volts_ac = 0u;\n        S->volts_fn = 0u;\n        S->volts_run = 0u;\n        S->volts_got = 0u;\n        return;',
     '        S->volts_ac = 0u;\n        S->volts_fn = 0u;\n        S->volts_run = 0u;\n        S->volts_got = 0u;\n        return;', 'link.c'),
    ('out of the entry: ac look kept',
     '        S->volts_dc = 0u;\n        S->volts_ac = 0u;\n        S->volts_fn = 0u;\n        S->volts_run = 0u;\n        S->volts_got = 0u;\n        return;',
     '        S->volts_dc = 0u;\n        S->volts_fn = 0u;\n        S->volts_run = 0u;\n        S->volts_got = 0u;\n        return;', 'link.c'),
    ('change of function keeps the run',
     '        S->volts_fn = (uint8_t)measured;\n        S->volts_run = 0u;\n        S->volts_got = 0u;',
     '        S->volts_fn = (uint8_t)measured;', 'link.c'),
    ('change of function keeps the frames',
     '        S->volts_fn = (uint8_t)measured;\n        S->volts_run = 0u;\n        S->volts_got = 0u;',
     '        S->volts_fn = (uint8_t)measured;\n        S->volts_run = 0u;', 'link.c'),
    ('special screen counts as quiet',
     'if (METER_SHOWN_SPECIAL != 0u || METER_HOLD != 0u || METER_RELATIVE',
     'if (METER_HOLD != 0u || METER_RELATIVE', 'link.c'),
    ('HOLD counts as quiet',
     'if (METER_SHOWN_SPECIAL != 0u || METER_HOLD != 0u || METER_RELATIVE != 0u',
     'if (METER_SHOWN_SPECIAL != 0u || METER_RELATIVE != 0u', 'link.c'),
    ('any unit counts as quiet',
     ' || METER_RELATIVE != 0u || METER_UNIT != 1u\n',
     ' || METER_RELATIVE != 0u\n', 'link.c'),
    ('1 V exactly is quiet',
     '|| (METER_SHOWN_VALUE & 0x7FFFFFFFu) >= KEY_VOLTS_BITS',
     '|| (METER_SHOWN_VALUE & 0x7FFFFFFFu) > KEY_VOLTS_BITS', 'link.c'),
    ('negative volts are quiet',
     '|| (METER_SHOWN_VALUE & 0x7FFFFFFFu) >= KEY_VOLTS_BITS',
     '|| ((int32_t)METER_SHOWN_VALUE >= (int32_t)KEY_VOLTS_BITS)', 'link.c'),
    ('a loud scan keeps the run',
     '        || (METER_SHOWN_VALUE & 0x7FFFFFFFu) >= KEY_VOLTS_BITS || S->volts_idle > VOLTS_IDLE_SCANS) {\n        S->volts_run = 0u;\n        S->volts_got = 0u;\n        return;',
     '        || (METER_SHOWN_VALUE & 0x7FFFFFFFu) >= KEY_VOLTS_BITS || S->volts_idle > VOLTS_IDLE_SCANS) {\n        return;', 'link.c'),
    ('a loud scan keeps the frames',
     '        || (METER_SHOWN_VALUE & 0x7FFFFFFFu) >= KEY_VOLTS_BITS || S->volts_idle > VOLTS_IDLE_SCANS) {\n        S->volts_run = 0u;\n        S->volts_got = 0u;\n        return;',
     '        || (METER_SHOWN_VALUE & 0x7FFFFFFFu) >= KEY_VOLTS_BITS || S->volts_idle > VOLTS_IDLE_SCANS) {\n        S->volts_run = 0u;\n        return;', 'link.c'),
    ('look: 149 scans',
     '#define VOLTS_LOOK_SCANS     150u',
     '#define VOLTS_LOOK_SCANS     149u', 'link.c'),
    ('look: 5 frames',
     '#define VOLTS_LOOK_FRAMES    6u',
     '#define VOLTS_LOOK_FRAMES    5u', 'link.c'),
    ('look: frames not asked',
     'if (S->volts_run >= VOLTS_LOOK_SCANS && S->volts_got >= VOLTS_LOOK_FRAMES) {',
     'if (S->volts_run >= VOLTS_LOOK_SCANS) {', 'link.c'),
    ('look: scans not asked',
     'if (S->volts_run >= VOLTS_LOOK_SCANS && S->volts_got >= VOLTS_LOOK_FRAMES) {',
     'if (S->volts_got >= VOLTS_LOOK_FRAMES) {', 'link.c'),
    ('frames counted from the first scan',
     '    if (S->volts_run != 0u) {                       /* the frames of a run come after its start */',
     '    if (1) {', 'link.c'),
    ('look: 401 scans valid',
     '#define VOLTS_VALID_SCANS    400u',
     '#define VOLTS_VALID_SCANS    401u', 'link.c'),
    ('look marked for the other function',
     '        if (measured == 1u) {\n            S->volts_dc = VOLTS_VALID_SCANS;',
     '        if (measured != 1u) {\n            S->volts_dc = VOLTS_VALID_SCANS;', 'link.c'),
    ('a look marks both',
     '            S->volts_dc = VOLTS_VALID_SCANS;\n        } else {',
     '            S->volts_dc = VOLTS_VALID_SCANS;\n            S->volts_ac = VOLTS_VALID_SCANS;\n        } else {', 'link.c'),
    ('echo frames counted',
     '    if (kind == METER_KIND_DATA) {\n        S->volts_frames',
     '    if (1) {\n        S->volts_frames', 'link.c'),
    ('one look is enough',
     'if (S->volts_dc == 0u || S->volts_ac == 0u) {',
     'if (S->volts_dc == 0u && S->volts_ac == 0u) {', 'link.c'),
    ('dc look not asked',
     'if (S->volts_dc == 0u || S->volts_ac == 0u) {',
     'if (S->volts_ac == 0u) {', 'link.c'),
    ('ac look not asked',
     'if (S->volts_dc == 0u || S->volts_ac == 0u) {',
     'if (S->volts_dc == 0u) {', 'link.c'),
    ('right not guarded',
     '(code == KEY_AUTO || code == KEY_LEFT || code == KEY_RIGHT)) {',
     '(code == KEY_AUTO || code == KEY_LEFT)) {', 'link.c'),
    ('left not guarded',
     '(code == KEY_AUTO || code == KEY_LEFT || code == KEY_RIGHT)) {',
     '(code == KEY_AUTO || code == KEY_RIGHT)) {', 'link.c'),
    ('AUTO not guarded',
     '(code == KEY_AUTO || code == KEY_LEFT || code == KEY_RIGHT)) {',
     '(code == KEY_LEFT || code == KEY_RIGHT)) {', 'link.c'),
    ('guard in the wrong entry',
     'if (position == METER_ENTRY_VOLTAGE && (code == KEY_AUTO',
     'if (position == 0u && (code == KEY_AUTO', 'link.c'),
    ('temperature: left goes',
     'if (position == METER_ENTRY_TEMPERATURE && code == KEY_LEFT) {',
     'if (0) {', 'link.c'),
    ('temperature: the rule on right',
     'if (position == METER_ENTRY_TEMPERATURE && code == KEY_LEFT) {',
     'if (position == METER_ENTRY_TEMPERATURE && code == KEY_RIGHT) {', 'link.c'),
    ('entry 8 goes',
     'if (position > METER_LAST_ENTRY) {',
     'if (0) {', 'link.c'),
    ('now: run not asked',
     'if (S->volts_fn != METER_MEASURED || S->volts_run < VOLTS_NOW_SCANS || S->volts_got == 0u) {',
     'if (S->volts_fn != METER_MEASURED || S->volts_got == 0u) {', 'link.c'),
    ('now: 19 scans',
     '#define VOLTS_NOW_SCANS      20u',
     '#define VOLTS_NOW_SCANS      19u', 'link.c'),
    ('now: frame not asked',
     'if (S->volts_fn != METER_MEASURED || S->volts_run < VOLTS_NOW_SCANS || S->volts_got == 0u) {',
     'if (S->volts_fn != METER_MEASURED || S->volts_run < VOLTS_NOW_SCANS) {', 'link.c'),
    ('now: function not asked',
     'if (S->volts_fn != METER_MEASURED || S->volts_run < VOLTS_NOW_SCANS || S->volts_got == 0u) {',
     'if (S->volts_run < VOLTS_NOW_SCANS || S->volts_got == 0u) {', 'link.c'),
    ('now: not yet goes',
     '                return KEY_WAITING;\n            }\n        }\n    }\n    return 0u;',
     '                return 0u;\n            }\n        }\n    }\n    return 0u;', 'link.c'),
    ('multimeter rule in no mode',
     '    if (mode == MODE_METER) {\n        position = METER_POSITION;',
     '    if (mode == MODE_SCOPE) {\n        position = METER_POSITION;', 'link.c'),
    ('busy: flag 0x2Fu not looked at',
     'STOCK_STATE(0x2Fu) | ',
     '', 'link.c'),
    ('busy: flag 0x30u not looked at',
     'STOCK_STATE(0x30u) | ',
     '', 'link.c'),
    ('busy: flag 0x33u not looked at',
     'STOCK_STATE(0x33u) | ',
     '', 'link.c'),
    ('busy: flag 0xF2Cu not looked at',
     'STOCK_STATE(0xF2Cu) | ',
     '', 'link.c'),
    ('busy: flag 0xE10u not looked at',
     ' | STOCK_STATE(0xE10u)',
     '', 'link.c'),
    ('list: the power key in the oscilloscope',
     '        return KEY_BIT(KEY_AUTO) | KEY_BIT(KEY_MOVE) | KEY_BIT(KEY_SELECT)',
     '        return 2u | KEY_BIT(KEY_AUTO) | KEY_BIT(KEY_MOVE) | KEY_BIT(KEY_SELECT)', 'link.c'),
    ('list: SAVE in the generator',
     '    case MODE_GENERATOR:\n        return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP)',
     '    case MODE_GENERATOR:\n        return KEY_BIT(9u) | KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP)', 'link.c'),
    ('list: AUTO held in the multimeter',
     '        return KEY_BIT(KEY_AUTO) | KEY_BIT(KEY_MOVE) | KEY_BIT(KEY_LEFT)',
     '        return KEY_BIT(16u) | KEY_BIT(KEY_AUTO) | KEY_BIT(KEY_MOVE) | KEY_BIT(KEY_LEFT)', 'link.c'),
    ('list: MENU in every mode',
     '    default:\n        return 0u;\n    }\n}\n\n/* What the multimeter',
     '    default:\n        return KEY_BIT(KEY_MENU);\n    }\n}\n\n/* What the multimeter', 'link.c'),
    ('scan: no magic asked',
     '    uint32_t code, queue, reason, boot;\n\n    if (S->magic != LINK_MAGIC) {',
     '    uint32_t code, queue, reason, boot;\n\n    if (0) {', 'link.c'),
    ('scan: complement not checked',
     'if (boot != 0u || ((code ^ S->key_check) & 0xFFu) != 0xFFu || UDEV_CLASS',
     'if (boot != 0u || UDEV_CLASS', 'link.c'),
    ('scan: any bus',
     ' || UDEV_CLASS != (uint32_t)link_class_table) {\n        reason = KEY_EXPIRED;',
     ') {\n        reason = KEY_EXPIRED;', 'link.c'),
    ('scan: orders never expire',
     'if ((uint32_t)(X_TICK_COUNT - S->key_tick) > KEY_TTL_TICKS) {',
     'if (0) {', 'link.c'),
    ('scan: 1001 ticks',
     'if ((uint32_t)(X_TICK_COUNT - S->key_tick) > KEY_TTL_TICKS) {',
     'if ((uint32_t)(X_TICK_COUNT - S->key_tick) > KEY_TTL_TICKS + 1u) {', 'link.c'),
    ('scan: not yet is sent',
     '            if (reason != 0u || physical != 0u || S->key_quiet',
     '            if (physical != 0u || S->key_quiet', 'link.c'),
    ('scan: not yet is sent, and counted as sent',
     '            if (reason != 0u || physical != 0u || S->key_quiet',
     '            reason = 0u;\n            if (physical != 0u || S->key_quiet', 'link.c'),
    ('scan: quiet scans not asked',
     ' || S->key_quiet < KEY_QUIET_SCANS\n',
     '\n', 'link.c'),
    ('scan: queue not looked at',
     '                || QUEUE_MESSAGES(queue) != 0u || QUEUE_RECEIVERS(queue) != 1u) {',
     '                || QUEUE_RECEIVERS(queue) != 1u) {', 'link.c'),
    ('scan: key task not looked at',
     '                || QUEUE_MESSAGES(queue) != 0u || QUEUE_RECEIVERS(queue) != 1u) {',
     '                || QUEUE_MESSAGES(queue) != 0u) {', 'link.c'),
    ('scan: a key down does not restart the quiet scans',
     '    if (physical != 0u || KEY_BITMAP != 0u) {\n        S->key_quiet = 0u;',
     '    if (physical != 0u) {\n        S->key_quiet = 0u;', 'link.c'),
    ('scan: sent twice',
     '    S->key_check = 0u;                              /* a new order only once the code is 0   */\n    S->key_code = 0u;',
     '    S->key_check = 0u;                              /* a new order only once the code is 0   */', 'link.c'),
    ('scan: the look runs only with an order',
     '    volts_watch(boot);\n    if (physical != 0u || KEY_BITMAP != 0u) {',
     '    if (S->key_code != 0u) {\n        volts_watch(boot);\n    }\n    if (physical != 0u || KEY_BITMAP != 0u) {', 'link.c'),
    ('request: no word asked',
     '        if (addr != KEY_WORD) {',
     '        if (0) {', 'link.c'),
    ('request: stored whatever the refusal',
     '                if (result == 0u || result == KEY_WAITING) {\n                    result = KEY_WAITING;',
     '                if (1) {\n                    result = KEY_WAITING;', 'link.c'),
    ('request: a second order replaces the first',
     '            } else if (S->key_code != 0u) {\n                result = KEY_PENDING;',
     '            } else if (0) {\n                result = KEY_PENDING;', 'link.c'),
    ('request: no complement stored',
     '                    S->key_check = (uint8_t)~code;',
     '                    S->key_check = (uint8_t)code;', 'link.c'),
    ('relative reading counts as quiet',
     'if (METER_SHOWN_SPECIAL != 0u || METER_HOLD != 0u || METER_RELATIVE != 0u || METER_UNIT != 1u',
     'if (METER_SHOWN_SPECIAL != 0u || METER_HOLD != 0u || METER_UNIT != 1u', 'link.c'),
    ('scan: only a wait is looked at again',
     '        reason = key_refusal(code);\n        if ((uint32_t)(X_TICK_COUNT - S->key_tick)',
     '        reason = key_refusal(code);\n        if (reason != KEY_WAITING) {\n            reason = 0u;\n        }\n        if ((uint32_t)(X_TICK_COUNT - S->key_tick)', 'link.c'),
    ('scan: 29 quiet scans',
     '#define KEY_QUIET_SCANS      30u',
     '#define KEY_QUIET_SCANS      29u', 'link.c'),
    ('scan: an expired wait is sent',
     '            reason = (reason == KEY_WAITING) ? KEY_VOLTAGE : KEY_EXPIRED;',
     '            reason = (reason == KEY_WAITING) ? 0u : KEY_EXPIRED;', 'link.c'),
    ("stub: the code not put in the scan's frame",
     '    strb.w  r0, [sp, #(10 + 24)]\n',
     '', 'keys.S'),
    ('stub: the code put one byte off',
     '    strb.w  r0, [sp, #(10 + 24)]',
     '    strb.w  r0, [sp, #(11 + 24)]', 'keys.S'),
    ('stub: r12 not put back',
     '    push    {r0, r1, r2, r3, r12, lr}\n    bl      link_key_scan\n',
     '    push    {r0, r1, r2, r3, r4, lr}\n    bl      link_key_scan\n#define r12 r4\n', 'keys.S'),
]


# The same for --calibration-twice and --boxes-reset, which are built with those two options.
GATE = ("--calibration-twice", "--boxes-reset")
GATE_MUTANTS = [
    ('gate, calibration: the first goes',
     '            S->n_cal_kept = (uint8_t)(S->n_cal_kept + 1u);\n        }\n        return 0u;',
     '            S->n_cal_kept = (uint8_t)(S->n_cal_kept + 1u);\n        }\n        return code;', 'link.c'),
    ('gate, calibration: the mode not looked at',
     'if (S->cal_mode != 0u && S->cal_mode == mode && ',
     'if (S->cal_mode != 0u && ', 'link.c'),
    ('gate, calibration: no limit of time',
     ' && (uint32_t)(now - S->cal_tick) <= CAL_TWICE_TICKS) {',
     ') {', 'link.c'),
    ('gate, calibration: 3010 ticks',
     '#define CAL_TWICE_TICKS      (1000u * LINK_CAL_WINDOW) ',
     '#define CAL_TWICE_TICKS      (1000u * LINK_CAL_WINDOW + 10u) ', 'link.c'),
    ('gate, calibration: 2990 ticks',
     '#define CAL_TWICE_TICKS      (1000u * LINK_CAL_WINDOW) ',
     '#define CAL_TWICE_TICKS      (1000u * LINK_CAL_WINDOW - 10u) ', 'link.c'),
    ('gate, calibration: the second leaves one waiting',
     '            S->cal_mode = 0u;                       /* the second: a third starts over          */\n',
     '', 'link.c'),
    ('gate, calibration: the state not looked at',
     '        if (S->magic != LINK_MAGIC) {\n            return 0u;                              /* nowhere to remember the first: none goes */\n        }\n',
     '', 'link.c'),
    ('gate, calibration: MOVE held is kept back too',
     '    if (code == KEY_AUTO_HELD) {',
     '    if (code == KEY_AUTO_HELD || code == KEY_TO_METER) {', 'link.c'),
    ('gate, calibration: the first is not remembered',
     '        S->cal_mode = (uint8_t)mode;\n',
     '', 'link.c'),
    ('gate, boxes: emptied in any mode',
     '    if (code == KEY_SAVE && SYSTEM_MODE == MODE_METER) {',
     '    if (code == KEY_SAVE) {', 'link.c'),
    ('gate, boxes: SAVE is not sent',
     '        boxes_empty();                              /* and the key goes on: stock\'s handler does\n',
     '        boxes_empty(); return 0u;                   /* and the key goes on: stock\'s handler does\n', 'link.c'),
    ('gate, boxes: two of the three',
     '    METER_BOX(2) = BOX_EMPTY;\n',
     '', 'link.c'),
    ('gate, boxes: the request in any mode',
     '                if (rq[3] == KEY_BOXES && SYSTEM_MODE == MODE_METER) {',
     '                if (rq[3] == KEY_BOXES) {', 'link.c'),
    ('gate, boxes: the request without its byte',
     '                if (rq[3] == KEY_BOXES && SYSTEM_MODE == MODE_METER) {',
     '                if (SYSTEM_MODE == MODE_METER) {', 'link.c'),
    ('gate, boxes: not counted',
     '        S->n_boxes = (uint8_t)(S->n_boxes + 1u);',
     '        S->n_boxes = (uint8_t)(S->n_boxes);', 'link.c'),
]


# And for --key-panels and --calibration-window, built with every option of the keys and a window of 5 s.
# The first long press must not wait across a restart (link_tick).
# It is forgotten inside the `if` that says a boot is young to the scan (YOUNG, below): these change the
# forgetting alone.
FORGET = '        S->cal_mode = 0u;\n#endif\n    }\n#endif\n\n    if (!link_mode(mode)) {'
AFTER = '#endif\n    }\n#ifdef LINK_CAL_TWICE\n    %s\n#endif\n#endif\n\n    if (!link_mode(mode)) {'
GATE_MUTANTS += [
    ('gate, calibration: a restart forgets nothing',
     FORGET, FORGET.replace('        S->cal_mode = 0u;\n', ''), 'link.c'),
    ('gate, calibration: forgotten under 2999 ticks',
     FORGET, FORGET.replace('        S->cal_mode = 0u;', '        if (X_TICK_COUNT < LINK_BOOT_HOLDOFF - 1u) { S->cal_mode = 0u; }'), 'link.c'),
    ('gate, calibration: forgotten at 3000 ticks too',
     FORGET, AFTER % 'if (X_TICK_COUNT <= LINK_BOOT_HOLDOFF) { S->cal_mode = 0u; }', 'link.c'),
    ('gate, calibration: forgotten at every tick',
     FORGET, AFTER % 'S->cal_mode = 0u;', 'link.c'),
    ("gate, calibration: forgotten only in the link's modes",
     FORGET, FORGET.replace('        S->cal_mode = 0u;', '        if (link_mode(mode)) { S->cal_mode = 0u; }'), 'link.c'),
]

# An order and the multimeter's two looks must not outlive a restart: link_tick says that a boot is young and
# the first scan to find it said forgets them. With --key-orders alone, as MUTANTS.
YOUNG = '    if (X_TICK_COUNT < LINK_BOOT_HOLDOFF) {\n        S->key_boot = 1u;\n'
MUTANTS += [
    ('restart: the boot is never said young',
     YOUNG, '    if (X_TICK_COUNT < LINK_BOOT_HOLDOFF) {\n', 'link.c'),
    ('restart: young under 2999 ticks',
     YOUNG, YOUNG.replace('LINK_BOOT_HOLDOFF', 'LINK_BOOT_HOLDOFF - 1u'), 'link.c'),
    ('restart: young at 3000 ticks too',
     YOUNG, YOUNG.replace(' < ', ' <= '), 'link.c'),
    ('restart: young at every tick',
     YOUNG, YOUNG.replace('X_TICK_COUNT < LINK_BOOT_HOLDOFF', '1'), 'link.c'),
    ("restart: young only in the link's modes",
     YOUNG, YOUNG.replace('LINK_BOOT_HOLDOFF)', 'LINK_BOOT_HOLDOFF && link_mode(mode))'), 'link.c'),
    ('restart: the scan leaves the boot young',
     '    boot = S->key_boot;\n    S->key_boot = 0u;\n',
     '    boot = S->key_boot;\n', 'link.c'),
    ('restart: the order outlives it',
     'if (boot != 0u || ((code ^ S->key_check) & 0xFFu) != 0xFFu || UDEV_CLASS',
     'if (((code ^ S->key_check) & 0xFFu) != 0xFFu || UDEV_CLASS', 'link.c'),
    ('restart: the looks outlive it',
     'if (boot != 0u || (uint32_t)(now - S->volts_tick) > VOLTS_GAP_TICKS) {',
     'if ((void)boot, (uint32_t)(now - S->volts_tick) > VOLTS_GAP_TICKS) {', 'link.c'),
]

MORE = GATE + ("--calibration-window", "5", "--key-panels")
MORE_MUTANTS = [
    ('panels: the blue key on every row of a channel',
     '(PANEL_ROW == 0u ? KEY_BIT(KEY_OK) : 0u)', 'KEY_BIT(KEY_OK)', 'link.c'),
    ('panels: row 1 for row 0',
     '(PANEL_ROW == 0u ? KEY_BIT(KEY_OK) : 0u)', '(PANEL_ROW == 1u ? KEY_BIT(KEY_OK) : 0u)', 'link.c'),
    ('panels: the level not looked at',
     '        if (PANEL_LEVEL == 1u) {', '        if (PANEL_LEVEL <= 255u) {', 'link.c'),
    ('panels: level 2 as well',
     '        if (PANEL_LEVEL == 1u) {', '        if (PANEL_LEVEL == 1u || PANEL_LEVEL == 2u) {', 'link.c'),
    ("panels: PRM's panel as a channel's",
     'if (which == PANEL_CH1 || which == PANEL_CH2) {', 'if (which == 2u || which == PANEL_CH1 || which == PANEL_CH2) {', 'link.c'),
    ("panels: entry 6 as the trigger's",
     'if (which == PANEL_TRIGGER) {', 'if (which == PANEL_TRIGGER || which == 6u) {', 'link.c'),
    ("panels: no blue key in the trigger's",
     'if (which == PANEL_TRIGGER) {\n                return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_OK);',
     'if (which == PANEL_TRIGGER) {\n                return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN);', 'link.c'),
    ("panels: no arrows in a channel's",
     'return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) | (PANEL_ROW == 0u',
     'return KEY_BIT(KEY_MENU) | (PANEL_ROW == 0u', 'link.c'),
    ('panels: CH1 with the menu up',
     '#endif\n        return KEY_BIT(KEY_MENU);', '#endif\n        return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_CH1);', 'link.c'),
    ('panels: the blue key held in the oscilloscope',
     '             | KEY_BIT(KEY_CH1) | KEY_BIT(KEY_CH2) | KEY_BIT(KEY_TRIGGER)\n',
     '             | KEY_BIT(KEY_CH1) | KEY_BIT(KEY_CH2) | KEY_BIT(KEY_TRIGGER) | KEY_BIT(KEY_OK_HELD)\n', 'link.c'),
    ('panels: PRM opens its panel too',
     '             | KEY_BIT(KEY_CH1) | KEY_BIT(KEY_CH2) | KEY_BIT(KEY_TRIGGER)\n',
     '             | KEY_BIT(KEY_CH1) | KEY_BIT(KEY_CH2) | KEY_BIT(KEY_TRIGGER) | KEY_BIT(7u)\n', 'link.c'),
    ('panels: CH1 in the multimeter',
     '             | KEY_BIT(KEY_TO_SCOPE) | KEY_BIT(KEY_TO_GENERATOR)\n#ifdef LINK_KEY_MENU\n',
     '             | KEY_BIT(KEY_TO_SCOPE) | KEY_BIT(KEY_TO_GENERATOR) | KEY_BIT(KEY_CH1)\n#ifdef LINK_KEY_MENU\n', 'link.c'),
    ('panels: no key for the output',
     '             | KEY_BIT(KEY_OK_HELD)\n', '\n', 'link.c'),
    ('window: 3 s whatever was asked',
     '#define CAL_TWICE_TICKS      (1000u * LINK_CAL_WINDOW) ', '#define CAL_TWICE_TICKS      3000u ', 'link.c'),
    ('window: not said in INFO',
     '#define LINK_FEATURE2_WINDOW ((uint32_t)LINK_CAL_WINDOW << 4)', '#define LINK_FEATURE2_WINDOW 0u', 'link.c'),
    ('panels: not said in INFO',
     '#define LINK_FEATURE2_PANELS 0x04u ', '#define LINK_FEATURE2_PANELS 0u ', 'link.c'),
]


# And for --key-menu, built with every option of the keys, a window of 5 s and --meter-stack.
MENU = MORE + ("--meter-stack", "--key-menu")
LIST_ROW = ('            if (level == 0u && panel <= PANEL_MATHEMATICS) {\n'
            '                return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_OK);')
CHANNEL_ROW = 'return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) | (row <= PANEL_CHANNEL_ROWS ? KEY_BIT(KEY_OK) : 0u);'
TRIGGER_ROW = ('                if (panel == PANEL_TRIGGER) {\n'
               '                    return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_OK);')
MATHS_ROW = 'return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_RIGHT) | (row != 0u ? KEY_BIT(KEY_OK) : 0u);'
PERSISTENCE_ROW = 'return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_DOWN) | (row != 0u ? KEY_BIT(KEY_OK) : 0u);'
TWO_ROWS = ('                if ((panel == PANEL_DISPLAY || panel == PANEL_CURSORS || panel == PANEL_MEASURE) && row <= 1u) {\n'
            '                    return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_OK);')
GRID_IF = 'if (level == 2u && panel == PANEL_MEASURE && (row & 0x0Fu) <= 1u && (row >> 4) < PANEL_GRID_CELLS) {'
GRID_ROW = GRID_IF + '\n                return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_RIGHT) | KEY_BIT(KEY_OK);'
PRM_DC = '(METER_POSITION == METER_ENTRY_VOLTAGE && METER_MEASURED == METER_DC_VOLTS)'
PRM_OHM = '\n                 || (METER_POSITION == METER_ENTRY_RESISTANCE && METER_MEASURED == METER_RESISTANCE)'
MENU_MUTANTS = [
    ('menu: not said in INFO',
     '#define LINK_FEATURE2_MENU   0x08u ', '#define LINK_FEATURE2_MENU   0u ', 'link.c'),
    ('menu: no MENU in the oscilloscope',
     '             | KEY_BIT(KEY_MENU) | KEY_BIT(KEY_PRM)\n', '             | KEY_BIT(KEY_PRM)\n', 'link.c'),
    ('menu: no PRM in the oscilloscope',
     '             | KEY_BIT(KEY_MENU) | KEY_BIT(KEY_PRM)\n', '             | KEY_BIT(KEY_MENU)\n', 'link.c'),
    ('menu: PRM with the menu or a panel up',
     '            return KEY_BIT(KEY_MENU);\n        }\n#elif defined(LINK_KEY_PANELS)',
     '            return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_PRM);\n        }\n#elif defined(LINK_KEY_PANELS)', 'link.c'),
    ('menu: PRM in every function of the multimeter', PRM_DC, '1', 'link.c'),
    ('menu: PRM in AC volts too', PRM_DC, PRM_DC.replace('METER_MEASURED == METER_DC_VOLTS', 'METER_MEASURED <= 2u'), 'link.c'),
    ('menu: PRM in the voltage entry whatever is measured', PRM_DC, '(METER_POSITION == METER_ENTRY_VOLTAGE)', 'link.c'),
    ('menu: PRM in DC volts of any entry', PRM_DC, '(METER_MEASURED == METER_DC_VOLTS)', 'link.c'),
    ('menu: PRM not in resistance', PRM_OHM, '', 'link.c'),
    ('menu: PRM in the resistance entry whatever is measured', PRM_OHM, PRM_OHM.replace(' && METER_MEASURED == METER_RESISTANCE', ''), 'link.c'),
    ('menu: the panel by the whole byte',
     'uint32_t panel = PANEL_WHICH & 0x0Fu;', 'uint32_t panel = PANEL_WHICH;', 'link.c'),
    ('menu: the list at an entry it has not',
     'if (level == 0u && panel <= PANEL_MATHEMATICS) {', 'if (level == 0u) {', 'link.c'),
    ('menu: the list without up', LIST_ROW, LIST_ROW.replace(' | KEY_BIT(KEY_UP)', ''), 'link.c'),
    ('menu: the list without the blue key', LIST_ROW, LIST_ROW.replace(' | KEY_BIT(KEY_OK)', ''), 'link.c'),
    ('menu: the list with right', LIST_ROW, LIST_ROW.replace('KEY_BIT(KEY_OK)', 'KEY_BIT(KEY_OK) | KEY_BIT(KEY_RIGHT)'), 'link.c'),
    ('menu: the rules of a panel at any level but the list',
     '            if (level == 1u) {\n                if (panel == PANEL_CH1 || panel == PANEL_CH2) {',
     '            if (level != 0u) {\n                if (panel == PANEL_CH1 || panel == PANEL_CH2) {', 'link.c'),
    ("menu: the blue key on a channel's first row alone", CHANNEL_ROW, CHANNEL_ROW.replace('row <= PANEL_CHANNEL_ROWS', 'row == 0u'), 'link.c'),
    ("menu: the blue key on a fifth row of a channel's", CHANNEL_ROW, CHANNEL_ROW.replace('row <= PANEL_CHANNEL_ROWS', 'row <= PANEL_CHANNEL_ROWS + 1u'), 'link.c'),
    ("menu: a channel's panel without up", CHANNEL_ROW, CHANNEL_ROW.replace(' | KEY_BIT(KEY_UP)', ''), 'link.c'),
    ("menu: the trigger's panel without the blue key", TRIGGER_ROW, TRIGGER_ROW.replace(' | KEY_BIT(KEY_OK)', ''), 'link.c'),
    ('menu: the mathematics at a ninth place',
     '#define PANEL_MATHEMATICS_PLACES 8u ', '#define PANEL_MATHEMATICS_PLACES 9u ', 'link.c'),
    ('menu: the mathematics, the blue key at place 0', MATHS_ROW, MATHS_ROW.replace('(row != 0u ? KEY_BIT(KEY_OK) : 0u)', 'KEY_BIT(KEY_OK)'), 'link.c'),
    ('menu: the mathematics without right', MATHS_ROW, MATHS_ROW.replace(' | KEY_BIT(KEY_RIGHT)', ''), 'link.c'),
    ('menu: the mathematics with up', MATHS_ROW, MATHS_ROW.replace('KEY_BIT(KEY_DOWN)', 'KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_UP)'), 'link.c'),
    ('menu: the persistence on a fifth row',
     '#define PANEL_PERSISTENCE_ROWS 3u ', '#define PANEL_PERSISTENCE_ROWS 4u ', 'link.c'),
    ('menu: the persistence, the blue key on row 0',
     PERSISTENCE_ROW, PERSISTENCE_ROW.replace('(row != 0u ? KEY_BIT(KEY_OK) : 0u)', 'KEY_BIT(KEY_OK)'), 'link.c'),
    ('menu: the persistence with right', PERSISTENCE_ROW, PERSISTENCE_ROW.replace('KEY_BIT(KEY_DOWN)', 'KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_RIGHT)'), 'link.c'),
    ('menu: the panels of two rows on a third', TWO_ROWS, TWO_ROWS.replace('row <= 1u', 'row <= 2u'), 'link.c'),
    ('menu: the cursors not taken', TWO_ROWS, TWO_ROWS.replace(' || panel == PANEL_CURSORS', ''), 'link.c'),
    ('menu: the panels of two rows with up', TWO_ROWS, TWO_ROWS.replace('KEY_BIT(KEY_DOWN)', 'KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_UP)'), 'link.c'),
    ('menu: the panels of two rows without the blue key', TWO_ROWS, TWO_ROWS.replace(' | KEY_BIT(KEY_OK)', ''), 'link.c'),
    ('grid: at level 2 of any panel', GRID_IF, GRID_IF.replace(' && panel == PANEL_MEASURE', ''), 'link.c'),
    ('grid: on a row that is no channel', GRID_IF, GRID_IF.replace(' && (row & 0x0Fu) <= 1u', ''), 'link.c'),
    ('grid: a thirteenth cell', '#define PANEL_GRID_CELLS     12u ', '#define PANEL_GRID_CELLS     13u ', 'link.c'),
    ('grid: with up', GRID_ROW, GRID_ROW.replace('KEY_BIT(KEY_DOWN)', 'KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_UP)'), 'link.c'),
    ('grid: without right', GRID_ROW, GRID_ROW.replace(' | KEY_BIT(KEY_RIGHT)', ''), 'link.c'),
    ('grid: without the blue key', GRID_ROW, GRID_ROW.replace(' | KEY_BIT(KEY_OK)', ''), 'link.c'),
]


WATCH = GATE + ("--key-watch",)
WATCH_MUTANTS = [
    ('watch: not said in INFO',
     '#define LINK_FEATURE3_WATCH  0x01u ', '#define LINK_FEATURE3_WATCH  0u ', 'link.c'),
    ('watch: the power key is dropped too',
     '    if (S->lock != 0u && physical != KEY_POWER) {', '    if (S->lock != 0u) {', 'link.c'),
    ('watch: the wrong key is the one never dropped',
     '#define KEY_POWER            1u', '#define KEY_POWER            2u', 'link.c'),
    ('watch: the lock has no end',
     '        if ((uint32_t)(X_TICK_COUNT - S->lock_tick) <= LOCK_TICKS && UDEV_CLASS == (uint32_t)link_class_table) {',
     '        if (UDEV_CLASS == (uint32_t)link_class_table) {', 'link.c'),
    ('watch: the lock ends 100 ticks early',
     '#define LOCK_TICKS           3000u', '#define LOCK_TICKS           2900u', 'link.c'),
    ('watch: the lock lasts 100 ticks more',
     '#define LOCK_TICKS           3000u', '#define LOCK_TICKS           3100u', 'link.c'),
    ('watch: the bus is not looked at',
     '        if ((uint32_t)(X_TICK_COUNT - S->lock_tick) <= LOCK_TICKS && UDEV_CLASS == (uint32_t)link_class_table) {',
     '        if ((uint32_t)(X_TICK_COUNT - S->lock_tick) <= LOCK_TICKS) {', 'link.c'),
    ('watch: a restart leaves the lock',
     '    watch_setup();\n    if (boot != 0u) {\n', '    watch_setup();\n    if (boot > 0xFFu) {\n', 'link.c'),
    ('watch: the lock is cleared at every scan',
     '    watch_setup();\n    if (boot != 0u) {\n', '    watch_setup();\n    if (boot < 0x100u) {\n', 'link.c'),
    ('watch: a lock that has run out is not cleared',
     '            return 0u;\n        }\n        S->lock = 0u;\n    }\n    return physical;',
     '            return 0u;\n        }\n    }\n    return physical;', 'link.c'),
    ('watch: a key under the lock is sent all the same',
     '                S->n_locked = (uint8_t)(S->n_locked + 1u);\n            }\n            return 0u;',
     '                S->n_locked = (uint8_t)(S->n_locked + 1u);\n            }\n            return physical;', 'link.c'),
    ('watch: keys dropped are not counted',
     '                S->n_locked = (uint8_t)(S->n_locked + 1u);', '                S->n_locked = S->n_locked;', 'link.c'),
    ('watch: keys found are not counted',
     '        S->n_seen[physical] = (uint8_t)(S->n_seen[physical] + 1u);', '        S->n_seen[physical] = S->n_seen[physical];', 'link.c'),
    ('watch: counted under the code before',
     '        S->n_seen[physical] = (uint8_t)(S->n_seen[physical] + 1u);',
     '        S->n_seen[physical - 1u] = (uint8_t)(S->n_seen[physical - 1u] + 1u);', 'link.c'),
    ('watch: codes from 16 up are not counted',
     '    if (physical < KEY_COUNTS && S->n_seen[physical] < 0xFFu) {', '    if (physical < 16u && S->n_seen[physical] < 0xFFu) {', 'link.c'),
    ('watch: a key under the lock is not counted as found',
     '    if (physical == 0u) {\n        return 0u;\n    }\n    if (physical < KEY_COUNTS',
     '    if (physical == 0u || S->lock != 0u) {\n        return S->lock != 0u && physical != KEY_POWER ? 0u : physical;\n    }\n    if (physical < KEY_COUNTS', 'link.c'),
    ('watch: the keyboard not looked at while an order waits',
     '#ifdef LINK_KEY_WATCH\n    physical = key_watch(physical, boot);\n#endif\n    code = S->key_code;\n    if (code == 0u) {\n        return physical;',
     '    code = S->key_code;\n    if (code == 0u) {\n        return key_watch(physical, boot);', 'link.c'),
    ('watch: the scan does not call it',
     '#ifdef LINK_KEY_WATCH\n    physical = key_watch(physical, boot);\n#endif\n', '    (void)key_watch;\n', 'link.c'),
    ('watch: the lock\'s flag is another byte',
     '#define KEY_LOCK             0x4Cu', '#define KEY_LOCK             0x4Du', 'link.c'),
    ('watch: the flag that takes it off is another byte',
     '#define KEY_UNLOCK           0x55u', '#define KEY_UNLOCK           0x54u', 'link.c'),
    ('watch: any fourth byte locks',
     '                if (rq[3] == KEY_LOCK) {', '                if (rq[3] != KEY_UNLOCK) {', 'link.c'),
    ('watch: a request for the lock does not store its tick',
     '                    S->lock_tick = X_TICK_COUNT;\n', '', 'link.c'),
    ('watch: a request for it does not lock',
     '                    S->lock = 1u;                   /* last: the scan goes by it */', '                    S->lock = 0u;', 'link.c'),
    ('watch: 0x55 does not take it off',
     '                } else if (rq[3] == KEY_UNLOCK) {\n                    S->lock = 0u;', '                } else if (rq[3] == KEY_UNLOCK) {\n                    S->lock = 1u;', 'link.c'),
    ('watch: the fields are never set up',
     '    if (S->watch_magic != WATCH_MAGIC) {\n        S->lock = 0u;\n        S->n_locked = 0u;',
     '    if (0) {\n        S->lock = 0u;\n        S->n_locked = 0u;', 'link.c'),
    ('watch: set up without clearing the count of keys dropped',
     '        S->n_locked = 0u;\n        S->lock_tick = 0u;', '        S->lock_tick = 0u;', 'link.c'),
    ('watch: set up without clearing the counts of keys found',
     '        for (i = 0; i < KEY_COUNTS; ++i) {\n            S->n_seen[i] = 0u;\n        }\n        S->watch_magic = WATCH_MAGIC;',
     '        (void)i;\n        S->watch_magic = WATCH_MAGIC;', 'link.c'),
    ('watch: set up at every call',
     '        S->watch_magic = WATCH_MAGIC;\n    }\n}', '        S->watch_magic = 0u;\n    }\n}', 'link.c'),
    ('watch: the answer says a lock that has run out still stands',
     '                rs[28] = (uint8_t)(S->lock != 0u && (uint32_t)(X_TICK_COUNT - S->lock_tick) <= LOCK_TICKS);',
     '                rs[28] = (uint8_t)(S->lock != 0u);', 'link.c'),
    ('watch: the answer never says a lock',
     '                rs[28] = (uint8_t)(S->lock != 0u && (uint32_t)(X_TICK_COUNT - S->lock_tick) <= LOCK_TICKS);',
     '                rs[28] = 0u;', 'link.c'),
    ('watch: the answer has the count of keys found for the dropped ones',
     '                rs[29] = S->n_locked;', '                rs[29] = S->n_seen[4];', 'link.c'),
    ('watch: the answer\'s counts start one code late',
     '                    rs[30u + i] = S->n_seen[i];', '                    rs[31u + i] = S->n_seen[i];', 'link.c'),
    ('watch: the answer is the gate\'s 20 bytes',
     '            n = 46u;\n#endif', '            n = 20u;\n#endif', 'link.c'),
    ('watch: INFO without the flash\'s size',
     '        rs[54] = (uint8_t)FLASH_SIZE_KB; ', '        rs[54] = 0u; ', 'link.c'),
    ('watch: INFO with the size\'s two bytes the other way round',
     '        rs[55] = (uint8_t)(FLASH_SIZE_KB >> 8);', '        rs[55] = (uint8_t)FLASH_SIZE_KB;', 'link.c'),
]

RESET = GATE + ("--reset-twice",)
RESET_MUTANTS = [
    ('reset: not said in INFO',
     '#define LINK_FEATURE3_RESET  0x04u ', '#define LINK_FEATURE3_RESET  0u ', 'link.c'),
    ('reset: the level not looked at',
     '(SETTINGS_LEVEL == 1u && (SETTINGS_WHICH', '((SETTINGS_WHICH', 'link.c'),
    ('reset: the option not looked at',
     ' == SETTINGS_RESET && SETTINGS_OPTION == 0u)) {', ' == SETTINGS_RESET)) {', 'link.c'),
    ('reset: the setting not looked at',
     '(SETTINGS_LEVEL == 1u && (SETTINGS_WHICH & 0x0Fu) == SETTINGS_RESET && SETTINGS_OPTION == 0u)',
     '(SETTINGS_LEVEL == 1u && SETTINGS_OPTION == 0u)', 'link.c'),
    ('reset: the setting with its high bits',
     '(SETTINGS_WHICH & 0x0Fu) == SETTINGS_RESET', 'SETTINGS_WHICH == SETTINGS_RESET', 'link.c'),
    ('reset: the sixth setting',
     '#define SETTINGS_RESET       6u', '#define SETTINGS_RESET       5u', 'link.c'),
    ('reset: in any mode',
     '} else if (code == KEY_OK && mark == MODE_SETTINGS) {', '} else if (code == KEY_OK) {', 'link.c'),
    ('reset: in the panels of the oscilloscope',
     '#define MODE_SETTINGS        4u', '#define MODE_SETTINGS        9u', 'link.c'),
    ('reset: the wrong key',
     '} else if (code == KEY_OK && mark == MODE_SETTINGS) {', '} else if (code == KEY_MENU && mark == MODE_SETTINGS) {', 'link.c'),
    ('reset: the queue not looked at',
     'if (QUEUE_MESSAGES(queue) != 0u || QUEUE_RECEIVERS(queue) != 1u\n            || (SETTINGS_LEVEL',
     'if (QUEUE_RECEIVERS(queue) != 1u\n            || (SETTINGS_LEVEL', 'link.c'),
    ('reset: the key task not looked at',
     'if (QUEUE_MESSAGES(queue) != 0u || QUEUE_RECEIVERS(queue) != 1u\n            || (SETTINGS_LEVEL',
     'if (QUEUE_MESSAGES(queue) != 0u\n            || (SETTINGS_LEVEL', 'link.c'),
    ('reset: another key does not start it over',
     '    if (code != 0u && S->cal_mode == RESET_WAITS) {', '    if (code > 0xFFu && S->cal_mode == RESET_WAITS) {', 'link.c'),
    ('reset: no key starts it over',
     '    if (code != 0u && S->cal_mode == RESET_WAITS) {', '    if (S->cal_mode == RESET_WAITS) {', 'link.c'),
    ('reset: waits as the mode does',
     '            mark = RESET_WAITS;\n', '', 'link.c'),
    ('reset: the mark is a mode',
     '#define RESET_WAITS          0x80u', '#define RESET_WAITS          4u', 'link.c'),
    ('reset build: AUTO held is not asked for',
     '    if (KEY_AUTO_HELD == code) {', '    if (0u == code + 1u) {', 'link.c'),
    ('reset build: MOVE held is kept back too',
     '    if (KEY_AUTO_HELD == code) {', '    if (KEY_AUTO_HELD == code || code == 17u) {', 'link.c'),
] + [(m[0].replace("gate, calibration:", "reset build, calibration:"),) + tuple(m[1:]) for m in GATE_MUTANTS
     if m[0].startswith("gate, calibration:") and m[0] != "gate, calibration: MOVE held is kept back too"]

TREND = ("--meter-trend",)
TREND_MUTANTS = [
    ('trend: not said in INFO',
     '#define LINK_FEATURE3_TREND  0x08u ', '#define LINK_FEATURE3_TREND  0u ', 'link.c'),
    ('trend: the keys in any mode',
     '(code == KEY_UP || code == KEY_DOWN) && SYSTEM_MODE == MODE_METER && S->magic == LINK_MAGIC',
     '(code == KEY_UP || code == KEY_DOWN) && S->magic == LINK_MAGIC', 'link.c'),
    ('trend: left is taken for up',
     '    if ((code == KEY_UP || code == KEY_DOWN) && SYSTEM_MODE == MODE_METER',
     '    if ((code == KEY_UP || code == KEY_DOWN || code == KEY_LEFT) && SYSTEM_MODE == MODE_METER', 'link.c'),
    ('trend: the key without the state',
     '(code == KEY_UP || code == KEY_DOWN) && SYSTEM_MODE == MODE_METER && S->magic == LINK_MAGIC',
     '(code == KEY_UP || code == KEY_DOWN) && SYSTEM_MODE == MODE_METER', 'link.c'),
    ('trend: down does not take it off',
     '        if (code == KEY_DOWN) {\n            S->trend_on = 0u;', '        if (code == KEY_DOWN) {\n            S->trend_on = S->trend_on;', 'link.c'),
    ('trend: up a second time does nothing',
     '        } else if (S->trend_on == 0u) {\n            S->trend_on = 1u;\n        } else {', '        } else if (S->trend_on == 0u) {\n            S->trend_on = 1u;\n        } else if (0) {', 'link.c'),
    ('trend: a fourth pace',
     'S->trend_speed + 1u < TREND_SPEEDS ? S->trend_speed + 1u : 0u', 'S->trend_speed + 1u <= TREND_SPEEDS ? S->trend_speed + 1u : 0u', 'link.c'),
    ('trend: a new pace keeps the readings',
     '            S->trend_n = 0u;                        /* readings at another pace', '            S->trend_n = S->trend_n;                /* readings at another pace', 'link.c'),
    ('trend: the paint without the state',
     '    if (S->magic == LINK_MAGIC) {\n        trend_sample();', '    if (S->magic != 0x12345678u) {\n        trend_sample();', 'link.c'),
    ('trend: with the graph on, the boxes over it',
     '            trend_draw();\n            return;\n', '            trend_draw();\n', 'link.c'),
    ('trend: the graph when it is off',
     '        if (S->trend_on != 0u) {\n            trend_draw();', '        if (S->trend_on == 0u) {\n            trend_draw();', 'link.c'),
    ('trend: fields left by another image are used',
     '    if (S->trend_magic != TREND_MAGIC) {\n        S->trend_on = 0u;', '    if (S->trend_magic == 0u) {\n        S->trend_on = 0u;', 'link.c'),
    ('trend: HOLD\'s reading is kept',
     '    if (METER_SHOWN_SPECIAL != 0u || METER_HOLD != 0u || decimals > 4u) {', '    if (METER_SHOWN_SPECIAL != 0u || decimals > 4u) {', 'link.c'),
    ('trend: a text on the screen is kept',
     '    if (METER_SHOWN_SPECIAL != 0u || METER_HOLD != 0u || decimals > 4u) {', '    if (METER_HOLD != 0u || decimals > 4u) {', 'link.c'),
    ('trend: five decimals are kept',
     '    if (METER_SHOWN_SPECIAL != 0u || METER_HOLD != 0u || decimals > 4u) {', '    if (METER_SHOWN_SPECIAL != 0u || METER_HOLD != 0u || decimals > 5u) {', 'link.c'),
    ('trend: rounded down',
     '    q = ((q >> down) + 1u) >> 1;', '    q = (q >> down) >> 1;', 'link.c'),
    ('trend: 32768 counts are kept',
     '    if (q > 32767u) {', '    if (q > 32768u) {', 'link.c'),
    ('trend: the sign is lost',
     '    return (bits >> 31) != 0u ? -(int32_t)q : (int32_t)q;', '    return (int32_t)q;', 'link.c'),
    ('trend: three decimals in one product',
     '    if (decimals <= 2u) {\n        q = mantissa', '    if (decimals <= 3u) {\n        q = mantissa', 'link.c'),
    ('trend: 2^23 is taken',
     '    if (exponent >= 150u) {', '    if (exponent >= 151u) {', 'link.c'),
    ('trend: another function, the same readings',
     '    uint32_t kind = METER_MEASURING | ((uint32_t)METER_UNIT << 8)', '    uint32_t kind = ((uint32_t)METER_UNIT << 8)', 'link.c'),
    ('trend: another unit, the same readings',
     '    uint32_t kind = METER_MEASURING | ((uint32_t)METER_UNIT << 8)', '    uint32_t kind = METER_MEASURING', 'link.c'),
    ('trend: PRM\'s reference, the same readings',
     ' | (decimals << 16) | (reference << 24);', ' | (decimals << 16);', 'link.c'),
    ('trend: other decimals, the same readings',
     '        && !(reference != 0u && S->trend_n != 0u && ((kind ^ S->trend_kind) & 0xFF00FFFFu) == 0u)) {',
     '        && !(S->trend_n != 0u && ((kind ^ S->trend_kind) & 0xFF00FFFFu) == 0u)) {', 'link.c'),
    ('trend: the oldest reading stays',
     '            S->trend[i - 1u] = S->trend[i];', '            S->trend[i] = S->trend[i];', 'link.c'),
    ('trend: one reading more than fits',
     '    if (n >= TREND_SAMPLES) {\n        for (i = 1u;', '    if (n > TREND_SAMPLES) {\n        for (i = 1u;', 'link.c'),
    ('trend: a minute of 50 s',
     '{ 536u, 2679u, 8036u }', '{ 446u, 2679u, 8036u }', 'link.c'),
    ('trend: five minutes of four',
     '{ 536u, 2679u, 8036u }', '{ 536u, 2143u, 8036u }', 'link.c'),
    ('trend: fifteen minutes of twelve',
     '{ 536u, 2679u, 8036u }', '{ 536u, 2679u, 6429u }', 'link.c'),
    ('trend: a reading at every paint',
     '    if (n != 0u && late >= 0x80000000u) {\n        return;', '    if (n != 0u && late >= 0xFFFFFFFFu) {\n        return;', 'link.c'),
    ('trend: the times go by the paints',
     '    S->trend_due = (n == 0u || late >= period) ? now + period : S->trend_due + period;', '    S->trend_due = now + period;', 'link.c'),
    ('trend: the times do not start over after a gap',
     '    S->trend_due = (n == 0u || late >= period) ? now + period : S->trend_due + period;',
     '    S->trend_due = (n == 0u) ? now + period : S->trend_due + period;', 'link.c'),
    ('trend: the tick count compared as it is',
     '    if (n != 0u && late >= 0x80000000u) {', '    if (n != 0u && now < S->trend_due) {', 'link.c'),
    ('trend: the band\'s left side not looked at',
     '    if (x < bx) {\n        x = bx;\n    }\n', '', 'link.c'),
    ('trend: the band\'s top not looked at',
     '    if (y < by) {\n        y = by;\n    }\n', '', 'link.c'),
    ('trend: the band\'s right side not looked at',
     '    if (x1 > bx + bw) {\n        x1 = bx + bw;\n    }\n', '', 'link.c'),
    ('trend: the band\'s bottom not looked at',
     '    if (y1 > by + bh) {\n        y1 = by + bh;\n    }\n', '    if (y1 > by + bh + 4096u) {\n        y1 = by + bh;\n    }\n', 'link.c'),
    ('trend: the place is not cleared',
     '    band_fill(TREND_X, TREND_Y, TREND_W, TREND_H, 0u);\n', '', 'link.c'),
    ('trend: the frame without its bottom',
     '    band_fill(TREND_X, TREND_Y + TREND_H - 1u, TREND_W, 1u, TREND_FRAME);\n', '', 'link.c'),
    ('trend: the frame without its right side',
     '    band_fill(TREND_X + TREND_W - 1u, TREND_Y + 2u, 1u, TREND_H - 2u, TREND_FRAME);\n', '', 'link.c'),
    ('trend: a scale of two counts',
     '#define TREND_LEAST_SPAN     8 ', '#define TREND_LEAST_SPAN     2 ', 'link.c'),
    ('trend: a row too far down',
     '(int32_t)(PLOT_ROWS - 1u) / span);', '(int32_t)PLOT_ROWS / span);', 'link.c'),
    ('trend: rising readings are not joined',
     '            band_fill(PLOT_X + 2u * i, row, 1u, before - row + 1u, TREND_LINE);', '            band_fill(PLOT_X + 2u * i, row, 1u, 1u, TREND_LINE);', 'link.c'),
    ('trend: falling readings are not joined',
     '            band_fill(PLOT_X + 2u * i, before, 1u, row - before + 1u, TREND_LINE);', '            band_fill(PLOT_X + 2u * i, row, 1u, 1u, TREND_LINE);', 'link.c'),
    ('trend: the join up two columns wide',
     '            band_fill(PLOT_X + 2u * i, row, 1u, before - row + 1u, TREND_LINE);', '            band_fill(PLOT_X + 2u * i, row, 2u, before - row + 1u, TREND_LINE);', 'link.c'),
    ('trend: the join down two columns wide',
     '            band_fill(PLOT_X + 2u * i, before, 1u, row - before + 1u, TREND_LINE);', '            band_fill(PLOT_X + 2u * i, before, 2u, row - before + 1u, TREND_LINE);', 'link.c'),
    ('trend: the reading one column wide',
     '        band_fill(PLOT_X + 2u * i + 1u, row, 1u, 1u, TREND_LINE);\n', '', 'link.c'),
    ('trend: the lowest reading on top',
     '        trend_number(TREND_Y + 5u, high, decimals);', '        trend_number(TREND_Y + 5u, low, decimals);', 'link.c'),
    ('trend: the numbers without their point',
     '    if (decimals != 0u) {\n        *p++ = \'.\';', '    if (decimals > 9u) {\n        *p++ = \'.\';', 'link.c'),
    ('trend: the numbers without their sign',
     '    if (counts < 0) {\n        *p++ = \'-\';\n    }\n', '', 'link.c'),
    ('trend: numbers with no reading kept',
     '    if (decimals <= 4u && n != 0u) {', '    if (decimals <= 4u) {', 'link.c'),
    ('trend, PRM: other decimals start the readings over',
     '        && !(reference != 0u && S->trend_n != 0u && ((kind ^ S->trend_kind) & 0xFF00FFFFu) == 0u)) {',
     '        ) {', 'link.c'),
    ('trend, PRM: with none kept the decimals stay those of before',
     '!(reference != 0u && S->trend_n != 0u && ((kind', '!(reference != 0u && ((kind', 'link.c'),
    ('trend, PRM: another unit, the same readings',
     '((kind ^ S->trend_kind) & 0xFF00FFFFu) == 0u)) {', '((kind ^ S->trend_kind) & 0xFF0000FFu) == 0u)) {', 'link.c'),
    ('trend, PRM: another function, the same readings',
     '((kind ^ S->trend_kind) & 0xFF00FFFFu) == 0u)) {', '((kind ^ S->trend_kind) & 0xFF00FF00u) == 0u)) {', 'link.c'),
    ('trend, PRM: too many counts are not kept at fewer decimals',
     '    while (reference != 0u && counts == TREND_NONE && scale != 0u) {',
     '    while (0u != 0u && counts == TREND_NONE && scale != 0u) {', 'link.c'),
    ('trend: too many counts kept at fewer decimals with PRM off',
     '    while (reference != 0u && counts == TREND_NONE && scale != 0u) {',
     '    while (counts == TREND_NONE && scale != 0u) {', 'link.c'),
    ('trend, PRM: the last decimal is given up too',
     '    while (reference != 0u && counts == TREND_NONE && scale != 0u) {',
     '    while (reference != 0u && counts == TREND_NONE && scale > 1u) {', 'link.c'),
    ('trend, PRM: the readings kept stay at their decimals',
     '        trend_coarser(kept - scale);                /* only', '        trend_coarser(0u);                          /* only', 'link.c'),
    ('trend, PRM: the decimals of the readings kept are not written down',
     '        S->trend_kind = (S->trend_kind & 0xFF00FFFFu) | (scale << 16);', '        ;', 'link.c'),
    ('trend, PRM: a reading of more decimals kept at its own',
     '    scale = decimals < kept ? decimals : kept; ', '    scale = decimals; ', 'link.c'),
    ('trend, PRM: a count made coarser is cut, not rounded',
     '(v + by / 2) / by);', 'v / by);', 'link.c'),
    ('trend, PRM: a negative count made coarser is cut, not rounded',
     '-((by / 2 - v) / by)', '-((0 - v) / by)', 'link.c'),
    ('trend, PRM: one decimal less whatever the difference',
     '    while (fewer-- != 0u) {\n        by *= 10;', '    if (fewer-- != 0u) {\n        by *= 10;', 'link.c'),
    ('trend, PRM: only the first reading kept is made coarser',
     '    for (i = 0u; i < S->trend_n; ++i) {\n        v = S->trend[i];', '    for (i = 0u; i < 1u; ++i) {\n        v = S->trend[i];', 'link.c'),
    ('trend keys: up and down listed whatever ms[0xF5D] has',
     '(METER_SEQUENCE == 0u ? KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) : 0u)', '(KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN))', 'link.c'),
    ('trend keys: listed by the high half of ms[0xF5D] alone',
     '(METER_SEQUENCE == 0u ? KEY_BIT(KEY_UP)', '((METER_SEQUENCE & 0xF0u) == 0u ? KEY_BIT(KEY_UP)', 'link.c'),
    ('trend keys: down is not in the list',
     '(METER_SEQUENCE == 0u ? KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) : 0u)', '(METER_SEQUENCE == 0u ? KEY_BIT(KEY_UP) : 0u)', 'link.c'),
    ('trend keys: up is not in the list',
     '(METER_SEQUENCE == 0u ? KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) : 0u)', '(METER_SEQUENCE == 0u ? KEY_BIT(KEY_DOWN) : 0u)', 'link.c'),
    ('trend keys: another byte looked at',
     '#define METER_SEQUENCE       (*(volatile uint8_t *)0x20001055u)', '#define METER_SEQUENCE       (*(volatile uint8_t *)0x20001054u)', 'link.c'),
    ('trend keys: not said in INFO',
     '#define LINK_FEATURE3_TREND_KEYS 0x10u ', '#define LINK_FEATURE3_TREND_KEYS 0u ', 'link.c'),
    ('trend keys, fnlink: named whatever ms[0xF5D] has',
     "            and meter[METER_SEQUENCE_AT] == 0):", "            ):", 'fnlink.py'),
    ('trend keys, fnlink: named without the image saying so',
     "    if (mode == 1 and features3 & FEATURE3_TREND_KEYS and len(meter)", "    if (mode == 1 and len(meter)", 'fnlink.py'),
    ('trend keys, fnlink: another byte of the state looked at',
     "METER_SEQUENCE_AT = 53 ", "METER_SEQUENCE_AT = 52 ", 'fnlink.py'),
]


def key_section(test_source: str) -> str:
    """test_link_emu.py with everything between the start of main() and the key orders cut out,
    but for what that section uses from it, and a check() that ends the run at the first failure."""
    lines = test_source.split("\n")

    def at(prefix, start=0):
        return next(i for i in range(start, len(lines)) if lines[i].startswith(prefix))

    head_end = at("    # ---- the emulator itself")
    transport = at("    class EmuTransport:")
    transport_end = at("    e.w8(SYSTEM_MODE, 2)", transport)
    core = at("    allowed_core = {")
    core_end = at("    bad = []", core)
    keys = at("    # ---- key orders (--key-orders)")
    out = "\n".join(lines[:head_end] + ["    from unicorn import arm_const as A", "    import random"]
                    + lines[transport:transport_end] + lines[core:core_end] + lines[keys:])
    mark = "def main() -> int:"
    assert out.count(mark) == 1
    return out.replace(mark, "_check = check\n\n\ndef check(name, cond, detail=\"\"):\n    _check(name, cond, detail)\n"
                             "    if not cond:\n        sys.stdout.flush()\n        import os\n        os._exit(3)\n\n\n" + mark)


def run_one(item, stock: Path, work: Path):
    name, old, new, file, *flags = item
    d = work / "".join(c if c.isalnum() else "_" for c in name)[:60]
    shutil.copytree(REPO, d, ignore=shutil.ignore_patterns(".git", "__pycache__", "sessions", "reference", "docs"))
    if old is not None:
        source = (d / file).read_text(encoding="utf-8")
        if source.count(old) != 1:
            return name, "DOES NOT APPLY", "the text is %d times in %s" % (source.count(old), file), 0.0
        (d / file).write_text(source.replace(old, new), encoding="utf-8")
    t0 = time.time()
    built = subprocess.run([sys.executable, "build_link_image.py", "--stock", str(stock), "--out", str(d / "out.bin"), "--key-orders", *flags],
                           cwd=d, capture_output=True, text=True)
    if built.returncode != 0:
        return name, "DOES NOT BUILD", ((built.stderr or built.stdout).strip().splitlines() or ["?"])[-1][:160], time.time() - t0
    test = d / "test" / "_key_section.py"
    test.write_text(key_section((d / "test" / "test_link_emu.py").read_text(encoding="utf-8")), encoding="utf-8")
    ran = subprocess.run([sys.executable, str(test), "--stock", str(stock), "--image", str(d / "out.bin")], cwd=d, capture_output=True, text=True)
    took = time.time() - t0
    said = ran.stdout.strip().splitlines()
    shutil.rmtree(d, ignore_errors=True)
    if ran.returncode == 3:
        return name, "FAILS" if old is None else "killed", next((line[6:] for line in reversed(said) if line.startswith("FAIL")), "?")[:110], took
    if ran.returncode == 0:
        return name, "passes" if old is None else "SURVIVED", said[-1] if said else "", took
    return name, "ERROR", ((ran.stderr.strip().splitlines() or ["?"])[-1])[:160], took


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stock", required=True, type=Path)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--list", action="store_true", help="the names, and nothing else")
    ap.add_argument("names", nargs="*", help="only these")
    args = ap.parse_args()
    if args.list:
        print("\n".join(m[0] for m in MUTANTS + GATE_MUTANTS + MORE_MUTANTS + MENU_MUTANTS + WATCH_MUTANTS + RESET_MUTANTS + TREND_MUTANTS))
        return 0
    unknown = [n for n in args.names
               if n not in {m[0] for m in MUTANTS + GATE_MUTANTS + MORE_MUTANTS + MENU_MUTANTS + WATCH_MUTANTS + RESET_MUTANTS
                            + TREND_MUTANTS}]
    if unknown:
        ap.error("no such mutant: %s" % ", ".join(unknown))
    # the code as it is goes first: it has to pass, or a "killed" would mean nothing
    todo = [("the code as it is", None, None, "link.c")] + [m for m in MUTANTS if not args.names or m[0] in args.names]
    gate = [m + GATE for m in GATE_MUTANTS if not args.names or m[0] in args.names]
    if gate:                                    # with their own baseline, built as they are
        todo += [("the code as it is, with the two options", None, None, "link.c") + GATE] + gate
    more = [m + MORE for m in MORE_MUTANTS if not args.names or m[0] in args.names]
    if more:
        todo += [("the code as it is, with the second list and a window of 5 s", None, None, "link.c") + MORE] + more
    menu = [m + MENU for m in MENU_MUTANTS if not args.names or m[0] in args.names]
    if menu:
        todo += [("the code as it is, with the third list too", None, None, "link.c") + MENU] + menu
    watch = [m + WATCH for m in WATCH_MUTANTS if not args.names or m[0] in args.names]
    if watch:
        todo += [("the code as it is, with the keys counted and the lock", None, None, "link.c") + WATCH] + watch
    reset = [m + RESET for m in RESET_MUTANTS if not args.names or m[0] in args.names]
    if reset:
        todo += [("the code as it is, with Factory Reset asked for twice", None, None, "link.c") + RESET] + reset
    trend = [m + TREND for m in TREND_MUTANTS if not args.names or m[0] in args.names]
    if trend:
        todo += [("the code as it is, with the multimeter's graph", None, None, "link.c") + TREND] + trend
    stock = args.stock.resolve()
    counts = {}
    with tempfile.TemporaryDirectory() as tmp:
        with ThreadPoolExecutor(args.jobs) as pool:
            for name, verdict, detail, took in pool.map(lambda m: run_one(m, stock, Path(tmp)), todo):
                counts[verdict] = counts.get(verdict, 0) + 1
                print("%-50s %-14s %4.0f s  %s" % (name, verdict, took, detail), flush=True)
    baselines = sum(1 for m in todo if m[1] is None)
    print("\n%d mutants: %s" % (len(todo) - baselines, ", ".join("%d %s" % (n, v) for v, n in sorted(counts.items()) if v != "passes")))
    return 0 if counts == {"passes": baselines, "killed": len(todo) - baselines} else 1


if __name__ == "__main__":
    sys.exit(main())
