#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Host side of stock-link v1: talk to a FNIRSI 2C53T running the stock-link image.

    python fnlink.py info
    python fnlink.py dump-cal  cal_0x08006000.bin
    python fnlink.py verify    APP_2C53T_V1.2.0_link.bin
    python fnlink.py read      0x20001060 16
    python fnlink.py meter                      # live multimeter display, Ctrl-C to stop
    python fnlink.py scope     captures/        # save oscilloscope records, Ctrl-C to stop

Needs the hidapi bindings:  python -m pip install hidapi
The instrument must be in a measurement mode (multimeter, oscilloscope or generator) with
"USB Sharing" off; the link takes a few seconds to appear after power-on or a mode change.

Nothing here writes to the instrument's memory. One 64-byte report each way:
  request   cmd, seq, len, 0, addr(le32)
  response  cmd|0x80, seq, status, n, addr(le32), payload[n]
  event     type, seq, kind/channel, n, tick or offset(le32), payload[n]   (after `STREAM`)
"""

from __future__ import annotations

import argparse
import cmath
import hashlib
import math
import re
import struct
import sys
import threading
import time
import zlib
from collections import Counter, deque
from pathlib import Path

VID, PID = 0x1209, 0x0001
REPORT_LEN = 64
PAYLOAD_MAX = 56
CMD_INFO, CMD_READ, CMD_STREAM, CMD_WAVE, CMD_FREQ = 0x01, 0x02, 0x03, 0x04, 0x05
CMD_KEY = 0x06                          # patch 9, and only an image built with --key-orders
KEY_WORD = 0x3159454B                   # "KEY1": what a KEY request carries in its address field
EVT_METER, EVT_SCOPE_HEADER, EVT_SCOPE_DATA, EVT_STATUS = 0x90, 0xA0, 0xA1, 0xB0
EVENTS = (EVT_METER, EVT_SCOPE_HEADER, EVT_SCOPE_DATA, EVT_STATUS)
STREAM_METER, STREAM_SCOPE, STREAM_STATUS = 0x01, 0x02, 0x04
STREAM_HOLD = 0x08                      # not a stream: keep the link in modes 0 and 5 (patch 7) and 9 (patch 8)
FEATURE_STATUS = 0x01                   # INFO feature bit: the link has the status stream (patch 3)
FEATURE_WAVE = 0x02                     # INFO feature bit: the link can store the generator's table (patch 4)
FEATURE_MENU = 0x04                     # INFO feature bit: entries were added to the generator's menu (patch 5)
FEATURE_FREQ = 0x08                     # INFO feature bit: the link can set the generator's frequency (patch 7)
FEATURE_HOLD = 0x10                     # INFO feature bit: STREAM takes STREAM_HOLD (patch 7)
FEATURE_GEN_SHOWN = 0x20                # INFO feature bit: the generator's screen shows the frequency played
                                        # where it is not the one set (--generator-real-frequency)
FEATURE_AC_NOTE = 0x40                  # INFO feature bit: the AC V screen marks its frequency (--meter-ac-note)
FEATURE_KEYS = 0x80                     # INFO feature bit: the KEY request (--key-orders)
FEATURE2_CAL_TWICE = 0x01               # INFO, second byte of features: AUTO held calibrates at its second (--calibration-twice)
FEATURE2_BOXES = 0x02                   # ... SAVE in the multimeter, and `boxes`, empty MAX, MEAN and MIN (--boxes-reset)
FEATURE2_PANELS = 0x04                  # ... the second list of keys: the panels of CH1, CH2 and the trigger, the output (--key-panels)
FEATURE2_MENU = 0x08                    # ... the third list: the oscilloscope's menu and all its panels, PRM (--key-menu)
KEY_BOXES = 0x42                        # fourth byte of a KEY request for no key: empty the multimeter's boxes
KEY_LOCK, KEY_UNLOCK = 0x4C, 0x55       # ... drop the keyboard's keys for the next 3 s; stop dropping them (--key-watch)
KEY_LOCK_SECONDS = 3.0                  # how long a lock lasts with no request (link.c, LOCK_TICKS)
FEATURE3_WATCH = 0x01                   # INFO, features3: the keyboard's keys counted by code, and the lock (--key-watch)
FEATURE3_GEN_OFF = 0x02                 # ... the generator's output off at every power-on (--generator-off-at-start)
FEATURE3_RESET = 0x04                   # ... Factory Reset's first option asked for twice (--reset-twice)
RESET_WAITS = 0x80                      # KEY's byte of what waits for its second: not a mode, Factory Reset's first option
FEATURE3_TREND = 0x08                   # ... the multimeter's graph of its last readings (--meter-trend)
FEATURE3_TREND_KEYS = 0x10              # ... and its two keys, up and down, in the multimeter's list for an order
METER_SEQUENCE_AT = 53                  # in the meter's state, ms[0xF5D]: up and down are listed while it is 0 (link.c)
LINK_STATE = 0x20037000                 # the link's own RAM (link.c, LINK_RAM)
TREND_AT, TREND_WATCH_BYTES = 0xA7C, 0x20   # where the graph's fields are in it; further on with --key-watch's before them
TREND_SAMPLES, TREND_PACES = 112, ((536, "1 min"), (2679, "5 min"), (8036, "15 min"))   # ms between readings; what 112 span
METER_UNIT_CODES = {0: "mV", 1: "V", 2: "ohm", 3: "kohm", 4: "Mohm", 5: "nF", 6: "uF", 9: "C", 10: "uA", 11: "mA", 12: "A"}
# Stock's key codes (docs/stock_v120_notes.md): what its key scan sends for a key pressed, and for one held
KEY_CODE_NAMES = {1: "power", 2: "AUTO", 3: "CH1", 4: "MOVE", 5: "SELECT", 6: "TRIGGER", 7: "PRM", 8: "CH2", 9: "SAVE", 10: "MENU",
                  11: "up", 12: "down", 13: "left", 14: "right", 15: "the blue key", 16: "AUTO held", 17: "MOVE held",
                  18: "SELECT held", 19: "TRIGGER held", 20: "PRM held", 21: "SAVE held", 22: "MENU held",
                  23: "blue key held"}
# The keys an order may be: the name `press` takes, stock's code, and what the key is on the instrument.
KEYS = {"auto": (2, "AUTO"), "move": (4, "MOVE"), "select": (5, "SELECT"), "menu": (10, "MENU"),
        "up": (11, "the up arrow"), "down": (12, "the down arrow"), "left": (13, "the left arrow"),
        "right": (14, "the right arrow"), "ok": (15, "the blue key"),
        "meter": (17, "MOVE held: to the multimeter"), "scope": (18, "SELECT held: to the oscilloscope"),
        "generator": (19, "TRIGGER held: to the signal generator"),
        "ch1": (3, "CH1: the panel of channel 1"), "ch2": (8, "CH2: the panel of channel 2"),
        "trigger": (6, "TRIGGER: the trigger's panel"),
        "output": (23, "the blue key held: the generator's output off, and on again"),
        "prm": (7, "PRM: the panel of the measurements; in the multimeter, in DC volts and in resistance, the reading "
                   "relative to the one it has")}
# The list the image goes by (link.c, key_list): mode -> names. The image decides; this copy is so
# that the tool can say what a mode takes without asking.
KEY_LIST = {1: ("auto", "move", "left", "right", "ok", "scope", "generator"),
            2: ("auto", "move", "select", "up", "down", "left", "right", "ok", "meter", "generator"),
            3: ("menu", "up", "down", "left", "right", "ok", "meter", "scope"),
            9: ("menu",)}
KEY_MODE_OF = {"meter": 1, "scope": 2, "generator": 3}         # the keys that change the mode, and to which
# What an image built with --key-panels adds (INFO's FEATURE2_PANELS): by mode, and in mode 9 by the
# panel that is up, where "ok" is only for the rows whose setting an order may change.
KEY_LIST_MORE = {2: ("ch1", "ch2", "trigger"), 3: ("output",)}
KEY_PANEL_OPENERS = ("ch1", "ch2", "trigger")
PANELS = {3: ("CH1's", ("the channel on or off", "the probe's factor", "the coupling", "the FFT")),
          4: ("CH2's", ("the channel on or off", "the probe's factor", "the coupling", "the FFT")),
          5: ("the trigger's", ("its mode", "its edge", "its channel"))}


# What an image built with --key-menu adds (INFO's FEATURE2_MENU): by mode; and in mode 9 by the level
# (ms[0xF69]: 0 the list of the menu's eight entries, 1 a panel, 2 the grid of the measurements), the
# panel (the low four bits of ms[0xF6A]) and the row (ms[0xF6B]): menu_keys(). And PRM in the multimeter,
# in the two functions it was pressed in on the unit: (entry of its menu, what is measured).
KEY_LIST_MENU = {2: ("prm", "menu")}
KEY_METER_PRM = ((1, 1), (3, 5))                                # DC volts, resistance
KEY_MENU_OPENERS = ("menu", "prm")                              # in the oscilloscope: they put the menu and PRM's panel up
MENU_ENTRIES = ("the display's mode", "the cursors", "the measurements", "CH1", "CH2", "the trigger", "the persistence",
                "the mathematics")
MENU_MEASURE = 2                                                # the entry whose panel has the grid under it


def menu_keys(ui: bytes) -> tuple:
    """The names an image with the third list takes in mode 9, from stock's bytes ms[0xF60..0xF6F]."""
    if len(ui) < 12 or ui[8] != 9:
        return ("menu",)
    level, panel, row = ui[9], ui[10] & 0x0F, ui[11]
    ok = ("ok",)
    if level == 0 and panel <= 7:
        return ("menu", "up", "down", "ok")
    if level == 1 and panel in (3, 4):
        return ("menu", "up", "down") + (ok if row <= 3 else ())
    if level == 1 and panel == 5:
        return ("menu", "up", "down", "ok")
    if level == 1 and panel == 7 and row <= 8:                  # the mathematics: places 1 to 8, in two columns
        return ("menu", "down", "right") + (ok if row else ())
    if level == 1 and panel == 6 and row <= 3:                  # the persistence: rows 1 to 3 are its settings
        return ("menu", "down") + (ok if row else ())
    if level == 1 and panel in (0, 1, 2) and row <= 1:
        return ("menu", "down", "ok")
    if level == 2 and panel == MENU_MEASURE and row & 0x0F <= 1 and row >> 4 < 12:
        return ("menu", "down", "right", "ok")
    return ("menu",)


def menu_line(ui: bytes) -> str:
    """What is up in mode 9, for a line of `press`, with an image that has the third list."""
    level, panel, row = ui[9], ui[10] & 0x0F, ui[11]
    if level == 0 and panel < len(MENU_ENTRIES):
        return "menu         the oscilloscope's list, the cursor on entry %d (%s): the blue key goes into it" % (panel, MENU_ENTRIES[panel])
    if level == 1 and panel in PANELS:
        name, rows = PANELS[panel]
        return "panel        %s, the cursor on row %d (%s)" % (name, row, rows[row] if row < len(rows) else "not known")
    if level == 1 and panel < len(MENU_ENTRIES):
        return "panel        of %s (entry %d of the menu), the cursor's byte 0x%02X" % (MENU_ENTRIES[panel], panel, row)
    if level == 2 and panel == MENU_MEASURE:
        return "panel        the grid of the measurements, of CH%d, the cursor on cell %d of 12 (down is the next, right four on)" % (
            (row & 0x0F) + 1, row >> 4)
    return "panel        level %d, entry %d: not one this tool knows; MENU goes back or closes it" % (level, panel)


def panel_of(ui: bytes):
    """(panel, row) from stock's bytes ms[0xF60..0xF6F] when one of the three panels the second list knows
    is up (ms[0xF69] 1 and ms[0xF6A] 3, 4 or 5), else None: the oscilloscope's menu and PRM's panel are
    mode 9 as well."""
    if len(ui) >= 12 and ui[8] == 9 and ui[9] == 1 and ui[10] in PANELS:
        return ui[10], ui[11]
    return None


def panel_ok(panel: int, row: int) -> bool:
    """Whether the image takes the blue key on that row: the channel on or off, and every row of the trigger's."""
    return panel == 5 or row == 0


def key_names(mode: int, features2: int, ui: bytes = b"", meter: bytes = b"", features3: int = 0) -> tuple:
    """The names `press` takes in a mode: the image's list as this tool knows it. `ui` is stock's
    ms[0xF60..0xF6F], for mode 9; `meter` the multimeter's state, for PRM and for the graph's two
    keys in mode 1."""
    names = listed_names(mode, features2, ui, meter)
    if (mode == 1 and features3 & FEATURE3_TREND_KEYS and len(meter) > METER_SEQUENCE_AT
            and meter[METER_SEQUENCE_AT] == 0):
        names = names + ("up", "down")              # the graph's: stock's handlers do nothing with them there
    return names


def listed_names(mode: int, features2: int, ui: bytes = b"", meter: bytes = b"") -> tuple:
    """key_names() but for the graph's two keys."""
    names = KEY_LIST.get(mode, ())
    if not features2 & FEATURE2_PANELS:
        return names
    if features2 & FEATURE2_MENU:
        if mode == 9:
            return menu_keys(ui)
        if mode == 1 and len(meter) > 6 and (meter[5], meter[6]) in KEY_METER_PRM:
            names = names + ("prm",)
        return names + KEY_LIST_MORE.get(mode, ()) + KEY_LIST_MENU.get(mode, ())
    if mode == 9:
        at = panel_of(ui)
        if at is not None:
            names = names + ("up", "down") + (("ok",) if panel_ok(*at) else ())
        return names
    return names + KEY_LIST_MORE.get(mode, ())


def panel_line(ui: bytes) -> str:
    """What is up in mode 9, for a line of `press`."""
    at = panel_of(ui)
    if at is None:
        return "panel        not one of CH1's, CH2's or the trigger's (level %d, entry %d): MENU closes it" % (ui[9], ui[10])
    panel, row = at
    name, rows = PANELS[panel]
    return "panel        %s, the cursor on row %d (%s)%s" % (
        name, row, rows[row] if row < len(rows) else "not known",
        "" if panel_ok(panel, row) else ": the blue key is not taken here")
KEY_NONE, KEY_WAITING, KEY_SENT, KEY_NOT_LISTED, KEY_BUSY, KEY_VOLTAGE, KEY_EXPIRED, KEY_PENDING, KEY_LOOK = range(9)
KEY_RESULTS = {
    KEY_NONE: "no order so far",
    KEY_WAITING: "waiting for the instrument's key scan",
    KEY_SENT: "sent by the instrument's key scan",
    KEY_NOT_LISTED: "refused: not a key the image's list has for the mode the instrument is in",
    KEY_BUSY: "refused: the instrument is in the middle of something (AUTO's sequence, a change of mode, a save, "
              "the meter chip's calibration) and would have thrown the key away",
    KEY_VOLTAGE: "refused: the looks were there, and in the second the order had the multimeter did not show under 1 V "
                 "for 200 ms on end",
    KEY_EXPIRED: "dropped: the keyboard was in use, or the key task busy, for a second",
    KEY_PENDING: "refused: another order is still waiting",
    KEY_LOOK: "refused: this key would put the instrument's own source on the leads, or hand them to Automatic, and the "
              "multimeter has not shown under 1 V both in DC and in AC volts in the last 4 seconds",
}
# What the image's multimeter rule goes by (link.c, volts_watch and key_refusal): a look is this long
# under 1 V in one of the two voltage functions, and counts for this long.
KEY_LOOK_SECONDS, KEY_LOOK_VALID_SECONDS = 1.5, 4.0
KEY_LOOK_KEYS = (2, 13, 14)             # AUTO, left and right: the keys that want the looks in the voltage entry
VOLTS_FUNCTIONS = {1: "DC", 2: "AC"}
STOCK_WAVEFORMS = 13                    # entries 0..12 of the generator's list are stock's
# Sub-kinds of a status event: which block of stock's SRAM it carries.
STATUS_GENERATOR, STATUS_SCOPE_CH1, STATUS_SCOPE_CH2, STATUS_METER = 1, 2, 3, 4
STATUS = {0: "ok", 1: "unknown command", 2: "address range not readable", 3: "bad length"}

# The signal generator's table (code: stock plays these 100 samples through a circular DMA into the
# DAC and rewrites them at power-on and when the waveform, the duty or the amplitude is changed, not
# when the frequency is). Patch 4 stores samples there, scaled as stock scales its own.
WAVE_ADDR = 0x20000F5A                  # state[0xE62]
WAVE_POINTS = 100
WAVE_FULL_SCALE = 4094                  # top of stock's own sine table
WAVE_CHUNK = PAYLOAD_MAX // 2           # samples of 16 bits in one request
WAVE_AMPLITUDE_MAX = 30                 # tenths of a volt: stock's menu stops at 3.0 V

APP_BASE = 0x08007000
CAL_ADDR, CAL_LEN = 0x08006000, 0x1000
SCOPE_RECORD_LEN = 1024
# 0 and 9 were read on the unit, 0 with patch 7 and 9 with patch 8: 9 is the oscilloscope with one of its four
# panels up (CH1, CH2, TRIGGER, PRM) or after its MENU key. 5 is by the code alone: one key handler stores it over
# mode 2, and no key pressed on the unit so far has shown it (docs/stock_v120_notes.md, "System mode"). A link that
# is asked to stays up in 0 and 5 from patch 7 and in 9 from patch 8.
MODES = {0: "screen of the modes", 1: "multimeter", 2: "oscilloscope", 3: "signal generator", 4: "settings",
         5: "over the oscilloscope, by the code; not seen on the unit", 7: "USB Sharing",
         9: "oscilloscope with a panel or its menu up"}
PATCH_HOLDS_PANELS = 8                  # the first patch whose hold covers mode 9

# The generator's frequency (patch 7). Stock keeps whole hertz and its own keys stop at 50000; its routine
# at 0x08029D40 gives TMR7 a divider and a period so that the updates, one for each of the 100 samples,
# come at a hundred times the frequency. GENERATOR_CLOCK is the clock that arithmetic gives the 2.2033 Hz
# the unit plays when set to 1 Hz (measured: 2.2035 Hz); it is used here only to say what a setting gives.
FREQ_MIN, FREQ_MAX = 1, 50000
GENERATOR_CLOCK = 240_000_000

# Command word stock last sent to the meter chip (docs/board_revisions.md in OpenScope).
METER_FUNCTIONS = {
    0x14: "Auto", 0x0C: "DC V", 0x0D: "AC V", 0x0B: "Ohm", 0x0E: "Diode", 0x17: "Continuity",
    0x12: "Temp", 0x11: "DC mA", 0x16: "AC mA", 0x10: "DC A", 0x15: "AC A", 0x0A: "Cap",
}

# Stock's own meter state (unit, 2026-11-25: read in each of the twelve functions).
# state[5] is the entry of the function menu, state[6] what is being measured and
# state[14] the variant inside the entry: 1 or 2 (DC / AC, diode / continuity), 0 in Auto.
METER_MENU = {0: "Automatic", 1: "voltage", 2: "continuity and diode", 3: "resistance", 4: "capacitance",
              5: "temperature", 6: "small current", 7: "large current"}
METER_MEASURING = {0: "nothing yet", 1: "DC Voltage", 2: "AC Voltage", 3: "Continuity", 4: "Diode", 5: "Resistance",
                   6: "Capacitance", 7: "Temperature", 8: "Small DC current", 9: "Small AC current",
                   10: "Large DC current", 11: "Large AC current"}


def buzzer_follows_meter_chip(mode: int, state: bytes) -> bool:
    """Whether stock lets the meter chip's own buzzer tone through to the buzzer.

    Stock's EXTI3 handler (0x08009C10) turns the buzzer on at each edge of that tone only in the
    multimeter (system mode 1) and when the menu entry is 0, or when the entry and the variant
    are both 2. On the unit those are Automatic and Continuity; Diode (2, 1) is not."""
    return mode == 1 and (state[5] == 0 or (state[5] == 2 and state[14] == 2))


# Seven-segment font of the meter chip's display bytes. Segment bits, read off stock's own
# digit table: a=0x80 f=0x40 e=0x20 b=0x08 g=0x04 c=0x02 d=0x01; 0x10 is not part of the glyph.
SEG_A, SEG_F, SEG_E, SEG_B, SEG_G, SEG_C, SEG_D, SEG_EXTRA = 0x80, 0x40, 0x20, 0x08, 0x04, 0x02, 0x01, 0x10
_GLYPHS = {
    "0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg", "5": "acdfg", "6": "acdefg",
    "7": "abc", "8": "abcdefg", "9": "abcdfg", "A": "abcefg", "u": "cde", "t": "defg", "o": "cdeg",
    "L": "def", "-": "g", " ": "", "C": "adef", "P": "abefg", "E": "adefg", "r": "eg",
}
_SEG = {"a": SEG_A, "b": SEG_B, "c": SEG_C, "d": SEG_D, "e": SEG_E, "f": SEG_F, "g": SEG_G}
SEGMENT_FONT = {sum(_SEG[s] for s in segs): ch for ch, segs in _GLYPHS.items()}


class LinkError(RuntimeError):
    pass


def decode_meter_frame(frame: bytes) -> dict:
    """Display content of a 12-byte `5A A5` frame, as text.

    Bytes 2..6 carry four seven-segment digits, each split across two bytes (high nibble of
    one, low nibble of the next). Byte 2 bit 4 is the minus sign and bit 3 a leading "1".
    Bit 4 of digits 2..4 is the decimal point in front of that digit. With no explicit point,
    byte 8 bit 7 marks the lowest range, shown as x.xxxx. The unit comes from the annunciator
    bits (see frame_unit)."""
    if len(frame) < 12 or frame[0] != 0x5A or frame[1] != 0xA5:
        raise LinkError("not a meter data frame: %s" % frame.hex())
    masks = [(frame[2 + i] & 0xF0) | (frame[3 + i] & 0x0F) for i in range(4)]
    digits = [SEGMENT_FONT.get(m & ~SEG_EXTRA, "?") for m in masks]
    points = [False] + [bool(m & SEG_EXTRA) for m in masks[1:]]
    negative, leading_one = bool(frame[2] & 0x10), bool(frame[2] & 0x08)
    numeric = all(d.isdigit() for d in digits)
    body = "".join(("." if p else "") + d for d, p in zip(digits, points))
    if numeric and not any(points) and frame[8] & 0x80:
        body = ("1" if leading_one else "0") + "." + body       # lowest range: x.xxxx
    elif leading_one:
        body = "1" + body
    text = ("-" if negative else "") + body
    value = None
    if "".join(digits).strip().isdigit():               # blank leading digits are fine ("  23")
        try:
            value = float(text)
        except ValueError:
            value = None
    unit, prefix, continuity, unknown = frame_unit(frame)
    # While the range changes the display can be empty, or show its decimal point alone.
    blank = not text.strip(" .-")
    return {"text": text, "value": value, "blank": blank, "digits": "".join(digits), "masks": masks, "negative": negative,
            "leading_one": leading_one, "flags": frame[7], "range": frame[8], "tail": frame[9:12],
            "unit": unit, "prefix": prefix, "continuity": continuity, "unknown_bits": unknown}


# Annunciators of the display frame, established on a real unit (docs/formats.md): the high
# nibble of byte 6 and bytes 7 and 8. Anything else lit is reported as unknown.
_B6_KNOWN, _B7_KNOWN, _B8_KNOWN = 0xF0, 0x3D, 0xA3


def frame_unit(frame: bytes) -> tuple:
    """(unit, prefix, continuity, unknown bits lit) from a display frame's annunciators.

    Units are ASCII: "V", "A", "Ohm", "F", "degC" or "" when none is lit; the micro prefix is
    "u". Byte 6 bit 7 is lit in the diode function and carries no unit of its own (the reading
    is in volts)."""
    b6, b7, b8 = frame[6] & 0xF0, frame[7], frame[8]
    unknown = bool(b6 & ~_B6_KNOWN & 0xFF) or bool(b7 & ~_B7_KNOWN & 0xFF) or bool(b8 & ~_B8_KNOWN & 0xFF)
    unit = "V" if b8 & 0x02 else "A" if b8 & 0x01 else "Ohm" if b7 & 0x20 else "F" if b7 & 0x10 else \
        "degC" if b8 & 0x20 else ""
    prefix = "k" if b6 & 0x40 else "n" if b6 & 0x20 else "u" if b6 & 0x10 else "M" if b7 & 0x04 else \
        "m" if b7 & 0x01 else ""
    return unit, prefix, bool(b7 & 0x08), unknown


# Unit code in stock's own meter state (state[16], i.e. 0x20001030), seen on a real unit.
FIRMWARE_UNITS = {1: ("V", ""), 2: ("Ohm", ""), 3: ("Ohm", "k"), 4: ("Ohm", "M"), 5: ("F", "n"), 6: ("F", "u"),
                  9: ("degC", ""), 11: ("A", "m"), 12: ("A", "")}
PREFIX_SCALE = {"": 1.0, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6}
FUNCTION_AC_V = 0x0D
MEASURING_AC_VOLTAGE = 2    # state[6], see METER_MEASURING
DISPLAY_COUNTS = 19999      # the display holds 4 1/2 digits
# state[13]: what stock's own screen is showing
SCREEN_NUMBER, SCREEN_OVERLOAD = 0, 2


def held_screen(state: bytes):
    """What stock's screen shows while HOLD is on, from the 40 state bytes: a number or an
    overload in a known unit, as {"text", "value", "unit", "prefix", "overload", "si"}.

    HOLD does not reach the meter chip: its frames go on with the live reading while stock stops
    updating its state, and the screen keeps showing that frozen state. None when the state is
    not a plain number or an overload (a blank display, "Auto", a value the display cannot hold)."""
    if len(state) < 21 or state[16] not in FIRMWARE_UNITS or state[13] not in (SCREEN_NUMBER, SCREEN_OVERLOAD):
        return None
    unit, prefix = FIRMWARE_UNITS[state[16]]
    if state[13] == SCREEN_OVERLOAD:
        return {"text": "OL", "value": None, "unit": unit, "prefix": prefix, "overload": True, "si": None}
    decimals = state[12]
    value = struct.unpack_from("<f", state, 8)[0]
    if decimals > 4 or value != value or abs(value) * 10 ** decimals > DISPLAY_COUNTS + 0.5:
        return None
    text = "%.*f" % (decimals, value)
    return {"text": text, "value": float(text), "unit": unit, "prefix": prefix, "overload": False,
            "si": float(text) * PREFIX_SCALE[prefix]}


def decode_meter_event(frame: bytes, state: bytes, function: int | None = None) -> dict:
    """A display frame plus the 40 state bytes that travel with it, and optionally the function
    word of the same event.

    Adds:
      "si"            the reading in base units, or None
      "consistent"    the frame's annunciators and stock's own unit code agree, no unknown
                      annunciator is lit and the display is not blank. Around a change of function
                      or of range one of the two is still the old one for a frame or two; such
                      readings should not be trusted.
      "hold"          HOLD is on: the frame is the live reading, the instrument's screen is frozen
      "held"          what that frozen screen shows (see held_screen), or None
      "frequency_hz"  in AC V (function 0x0D, with the state's own byte for what is being
                      measured at 2, AC voltage) the frequency stock shows above the reading;
                      None otherwise, where the state's number is stale. The function word
                      alone is not enough: on 2026-11-30, with the menu on Automatic and a DC
                      voltage being measured, the word was 0x0D in 120 frames."""
    d = decode_meter_frame(frame)
    firmware = FIRMWARE_UNITS.get(state[16]) if len(state) > 16 else None
    d["firmware_unit_code"] = state[16] if len(state) > 16 else None
    d["consistent"] = (bool(d["unit"]) and not d["unknown_bits"] and not d["blank"]
                       and firmware == (d["unit"], d["prefix"]))
    d["si"] = d["value"] * PREFIX_SCALE[d["prefix"]] if d["value"] is not None and d["unit"] else None
    d["hold"] = len(state) > 20 and state[20] == 1
    d["held"] = held_screen(state) if d["hold"] else None
    d["frequency_hz"] = (state[18] | state[19] << 8) if (
        function == FUNCTION_AC_V and len(state) > 19 and state[6] == MEASURING_AC_VOLTAGE) else None
    return d


def meter_function_name(function: int, state: bytes = b"") -> str:
    """The name `meter` prints for a frame: that of the function word, or "Auto" while stock's
    own state has the function menu on Automatic, whatever the word is (see decode_meter_event)."""
    if len(state) > 5 and state[5] == 0:
        return METER_FUNCTIONS[0x14]
    return METER_FUNCTIONS.get(function, "func 0x%02X" % function)


# ---------------------------------------------------------------- stock's RAM, read on request
#
# Things stock keeps in RAM that the stream does not carry (docs/stock_v120_notes.md). They are
# read with READ, which the link answers from the USB interrupt: each block is one instant.

METER_STATE_ADDR, METER_STATE_LEN = 0x20001020, 56
GENERATOR_LEVEL_ADDR = 0x20001061        # the generator's screen: level, a byte, then row (low nibble) and digit
SCOPE_STATE_ADDR, SCOPE_STATE_LEN = 0x200000F8, 56
SCOPE_MEASURED_ADDR = 0x20000208            # what the screen shows; 12 words for CH1, then 12 for CH2
SCOPE_MEASURED_WORDS = 12
GENERATOR_ADDR, GENERATOR_LEN = 0x20000F50, 10
# The generator's waveform, as its position in the menu (0 to 12). Names as the menu shows them: 1 to 12
# were read on the unit one by one on 2026-11-25 (sessions/2026-11-25_generator_ch2_boxes). Index 0 is one
# step before "Square Wave" in the menu; stock builds it from a 100-point table at 0x0804D848 that is a sine,
# and its name is the first of stock's own table of thirteen waveform names per language (code). Spelled as
# in that table.
GENERATOR_WAVEFORMS = {0: "Sine Wave", 1: "Square Wave", 2: "Sawtooth wave", 3: "Half-wave", 4: "Full Wave", 5: "Step Wave",
                       6: "Reverse Step Wave", 7: "Index Up", 8: "Index Decrease", 9: "Direct current",
                       10: "Multi-audio", 11: "Sink Pulse", 12: "Lorentz waves"}
# Unit code of the MAX / MEAN / MIN boxes, state bytes 50 to 52. V and mV: by the screen and by
# MEAN = (MAX + MIN) / 2 holding only with MIN in millivolts. uA: by a photograph of the screen in Small DC
# current. nF and degC: the boxes carry the code the reading itself has in those functions (state byte 16).
STATS_UNITS = {0: "mV", 1: "V", 5: "nF", 9: "degC", 10: "uA"}


def decode_generator(block: bytes) -> dict:
    """The signal generator's settings from the 10 bytes at GENERATOR_ADDR.

    "flag0" is 0 or 1 and changes while the generator screen is being operated; what it means is not
    established."""
    if len(block) < GENERATOR_LEN:
        raise LinkError("generator block too short")
    return {"flag0": block[0], "waveform_index": block[1], "waveform": GENERATOR_WAVEFORMS.get(block[1]),
            "frequency_hz": struct.unpack_from("<I", block, 4)[0], "duty_percent": block[8],
            "amplitude_v": block[9] / 10.0}


def decode_scope_measurements(words: bytes) -> dict:
    """One channel's twelve 32-bit words of stock's own measurements, in SI units.

    Words 0 to 8 were checked for CH1 against photographs of the screen. "amp", "vrms" and
    "avg" are words 9 to 11 under the names stock prints in front of them (its code prints
    word i after label i); on 2026-11-26 stopped screens showed 316.0, 208.0 and 148.0 mV
    under those labels and the words read 316000, 208000 and 148000, though no photograph and
    reading were of the same acquisition. With the probe setting at X10 the six voltages
    already carry the factor (words 6 to 8 on 2026-11-25, 9 to 11 on 2026-11-26). "extra" is
    the same three words, as before."""
    if len(words) < 4 * SCOPE_MEASURED_WORDS:
        raise LinkError("measurement block too short")
    w = struct.unpack_from("<6I6i", words)             # the voltages are signed: Vmin goes below zero
    return {"frequency_hz": w[0], "period_s": w[1] * 1e-9, "duty_positive_percent": w[2] / 100.0,
            "duty_negative_percent": w[3] / 100.0, "width_positive_s": w[4] * 1e-9, "width_negative_s": w[5] * 1e-9,
            "vmax": w[6] * 1e-6, "vmin": w[7] * 1e-6, "vpp": w[8] * 1e-6,
            "amp": w[9] * 1e-6, "vrms": w[10] * 1e-6, "avg": w[11] * 1e-6, "extra": [x * 1e-6 for x in w[9:12]]}


FFT_POINTS = 128            # indexes of the spectrum stock keeps while a channel's "FFT:" row is on


def fft_hz_per_index(seconds_per_div: float) -> float:
    """The frequency step between two indexes of stock's FFT block at a time base.

    Read on the unit at 100, 200 and 500 us per division with the generator's 1 kHz square
    (2026-11-26): the fundamental sits at index 1, 2 and 5, and at 500 us the harmonics above
    12.5 kHz come back folded where this rule puts them. That is what 128 points two of the
    record's sample periods apart give: 25 samples to a division, so an index is
    25 / (2 * 128 * seconds per division) hertz. Not tried at other time bases."""
    return SAMPLES_PER_DIV / (2.0 * FFT_POINTS * seconds_per_div)


def decode_fft_block(block: bytes) -> dict:
    """The block a scope state's bytes 12-15 (CH1) or 16-19 (CH2) point at while that channel's
    FFT is on: 128 bytes, the height of each bar stock draws (0 to 50, the largest magnitude
    being 50), then 32-bit floats, the magnitudes those heights come from. Indexes above 64
    mirror those below. "magnitudes" has as many floats as the block read holds (the unit was
    never read past the 80th). A block read over the link while the instrument runs is several
    requests a few milliseconds apart, not one instant."""
    if len(block) < FFT_POINTS:
        raise LinkError("FFT block too short")
    n = min(FFT_POINTS, (len(block) - FFT_POINTS) // 4)
    return {"bars": list(block[:FFT_POINTS]), "magnitudes": list(struct.unpack_from("<%df" % n, block, FFT_POINTS))}


def decode_meter_stats(state: bytes) -> list:
    """The MAX, MEAN and MIN boxes from 56 bytes of meter state: [(name, value, decimals, unit code)].

    Each box scales on its own. A value that is not a number means the box is empty. The unit code is
    state byte 50 + box (STATS_UNITS). Bytes 47 to 49 are not it: they were 1 for a box in volts and 0
    for every other unit seen, and what they are is not established."""
    if len(state) < 53:
        raise LinkError("meter state too short for the statistics")
    values = struct.unpack_from("<3f", state, 32)
    return [(name, None if v != v else v, state[44 + i], state[50 + i])
            for i, (name, v) in enumerate(zip(("MAX", "MEAN", "MIN"), values))]


# ---------------------------------------------------------------- oscilloscope records

COUNTS_PER_DIV = 25         # sample counts per vertical division
SAMPLES_PER_DIV = 25        # samples per horizontal division (checked at ten time bases from 1 us to 20 ms)
_STEPS = (1, 2, 5)


def volts_per_div(index: int):
    """Input sensitivity of index 0..9: 10 mV, 20 mV, 50 mV ... 10 V. None outside."""
    return _STEPS[index % 3] * 10 ** (index // 3) * 0.01 if 0 <= index <= 9 else None


def seconds_per_div(index: int):
    """Time base of index 0..: 10 ns, 20 ns, 50 ns ... None for an absurd index."""
    return _STEPS[index % 3] * 10 ** (index // 3) * 10e-9 if 0 <= index <= 32 else None


def scope_settings(state: bytes):
    """The 56 scope state bytes of a record header decoded (docs/formats.md), or None.

    Per channel: enabled, volts per division as displayed (probe setting applied), probe
    factor, the sample value of zero volts, the coupling and whether its FFT is on. Range
    and probe bytes of both channels were checked on hardware (2026-11-25); CH2's position
    byte is assumed to mirror CH1's. The rest was read on the unit on 2026-11-26, each
    setting switched and back: the couplings are bytes 0 and 1 (1 DC, 0 AC), the FFT flags
    bytes 10 and 11, the trigger's channel byte 22 (0 CH1, 1 CH2), its mode byte 23
    (0 Normal, 1 Auto, 2 Single) and its edge byte 24 (0 rising, 1 falling). A value outside
    those gives None."""
    t = seconds_per_div(state[45])
    v = [volts_per_div(state[2]), volts_per_div(state[3])]
    if t is None or None in v:
        return None
    channels = []
    for ch in (0, 1):
        probe = 10 if state[6 + ch] == 1 else 1
        position = state[4 + ch] - 256 if state[4 + ch] > 127 else state[4 + ch]
        channels.append({"enabled": bool(state[20] & (1 << ch)), "volts_per_div": v[ch] * probe,
                         "probe": probe, "zero": 128 + position, "coupling": {0: "AC", 1: "DC"}.get(state[ch]),
                         "fft": {0: False, 1: True}.get(state[10 + ch])})
    level = int.from_bytes(state[28:30], "little", signed=True)
    return {"channels": channels, "seconds_per_div": t, "sample_period": t / SAMPLES_PER_DIV,
            "time_base_checked": 6 <= state[45] <= 16, "trigger_level": 128 + level,
            "trigger_edge": {0: "rising", 1: "falling"}.get(state[24]),
            "trigger_mode": {0: "Normal", 1: "Auto", 2: "Single"}.get(state[23]),
            "trigger_channel": {0: "CH1", 1: "CH2"}.get(state[22])}


def measure_record(settings: dict, channel: int, data: bytes) -> dict:
    """Peak-to-peak volts and frequency of a record, the way the instrument's screen reports them.

    The first sample of a record is a filler byte and is ignored. The frequency comes from the
    rising crossings of the middle level (None with fewer than two whole periods)."""
    samples = data[1:]
    lo, hi = min(samples), max(samples)
    ch = settings["channels"][channel]
    to_volts = lambda m: (m - ch["zero"]) / COUNTS_PER_DIV * ch["volts_per_div"]
    frequency = None
    if hi - lo >= 8:
        mid, hyst = (hi + lo) / 2, max(2, (hi - lo) / 8)
        rising, below = [], False
        for i, m in enumerate(samples):
            if m <= mid - hyst:
                below = True
            elif below and m >= mid + hyst:
                below = False
                rising.append(i)
        if len(rising) >= 3:
            period = (rising[-1] - rising[0]) / (len(rising) - 1)
            frequency = 1.0 / (period * settings["sample_period"])
    return {"min": to_volts(lo), "max": to_volts(hi), "vpp": to_volts(hi) - to_volts(lo),
            "frequency": frequency, "clipped": lo <= 5 or hi >= 244}


def harmonic_fit(volts, sample_period: float, f0: float, orders) -> tuple:
    """Least-squares fit of a mean and one sinusoid at each ORDER x F0 to a record.

    Returns ({order: complex amplitude}, mean, rms of what is left). The amplitude A stands for
    Re(A * exp(j 2 pi order f0 t)) with t = 0 at the first sample given. The record need not hold
    a whole number of periods."""
    n = 1 + 2 * len(orders)
    if len(volts) < 2 * n:
        raise LinkError("the record cannot tell these tones apart: too few samples")
    ata = [[0.0] * n for _ in range(n)]
    aty = [0.0] * n
    rows = []
    for i, v in enumerate(volts):
        row = [1.0]
        for k in orders:
            a = 2.0 * math.pi * k * f0 * sample_period * i
            row += (math.cos(a), math.sin(a))
        rows.append(row)
        for r in range(n):
            x = row[r]
            aty[r] += x * v
            line = ata[r]
            for c in range(r, n):
                line[c] += x * row[c]
    for r in range(n):
        for c in range(r):
            ata[r][c] = ata[c][r]
    m = [ata[r] + [aty[r]] for r in range(n)]           # Gauss-Jordan with partial pivoting
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-12:
            raise LinkError("the record cannot tell these tones apart: too few periods")
        m[col], m[pivot] = m[pivot], m[col]
        d = m[col][col]
        m[col] = [x / d for x in m[col]]
        for r in range(n):
            if r != col and m[r][col]:
                factor = m[r][col]
                m[r] = [x - factor * y for x, y in zip(m[r], m[col])]
    coef = [m[r][n] for r in range(n)]
    left = math.sqrt(sum((v - sum(x * c for x, c in zip(row, coef))) ** 2 for v, row in zip(volts, rows)) / len(rows))
    return ({k: complex(coef[1 + 2 * j], -coef[2 + 2 * j]) for j, k in enumerate(orders)}, coef[0], left)


RESPONSE_TUNE = 0.005       # how far from --f0 the fundamental is looked for


def tune_f0(volts, sample_period: float, f0: float, orders, span: float = RESPONSE_TUNE) -> float:
    """The fundamental within +-SPAN of F0 that leaves the least after the fit (golden-section search)."""
    lo, hi, g = f0 * (1 - span), f0 * (1 + span), (math.sqrt(5) - 1) / 2
    a, b = hi - g * (hi - lo), lo + g * (hi - lo)
    fa, fb = harmonic_fit(volts, sample_period, a, orders)[2], harmonic_fit(volts, sample_period, b, orders)[2]
    for _ in range(14):
        if fa < fb:
            hi, b, fb = b, a, fa
            a = hi - g * (hi - lo)
            fa = harmonic_fit(volts, sample_period, a, orders)[2]
        else:
            lo, a, fa = a, b, fb
            b = lo + g * (hi - lo)
            fb = harmonic_fit(volts, sample_period, b, orders)[2]
    return (lo + hi) / 2


def read_scope_record(path) -> dict:
    """A file saved by `scope`: its settings, its channel (0 or 1, from the name) and its samples in volts.

    A name ending in .hex is the same bytes as text, as this repository keeps records: hexadecimal
    digits, lines beginning with '#' being comments."""
    path = Path(path)
    if path.suffix == ".hex":
        try:
            blob = bytes.fromhex("".join(l for l in path.read_text().splitlines() if not l.startswith("#")))
        except ValueError:
            raise LinkError("%s is not hexadecimal text" % path.name)
    else:
        blob = path.read_bytes()
    state, data = blob[:SCOPE_STATE_LEN], blob[SCOPE_STATE_LEN:]
    settings = scope_settings(state)
    if settings is None or len(data) != SCOPE_RECORD_LEN:
        raise LinkError("%s is not a record saved by `scope`" % Path(path).name)
    channel = 1 if "_ch2_" in Path(path).name else 0
    ch = settings["channels"][channel]
    volts = [(m - ch["zero"]) / COUNTS_PER_DIV * ch["volts_per_div"] for m in data[1:]]     # sample 0 is a filler
    return {"settings": settings, "channel": channel, "volts": volts, "levels": bytes(data[1:]),
            "clipped": min(data[1:]) <= 5 or max(data[1:]) >= 244}


def record_pairs(folder) -> list:
    """The records of a folder saved by `scope`, as (CH1, CH2) pairs of one acquisition, in order."""
    # by the tick in the name, then CH1 first: a folder written to twice has two files of each number
    names = sorted((n for n in Path(folder).glob("scope_*_ch?_t*") if n.suffix in (".bin", ".hex")),
                   key=lambda n: (int(n.stem.rsplit("_t", 1)[1]), n.name))
    pairs, last = [], None
    for name in names:
        rec = read_scope_record(name)
        rec["tick"] = int(name.stem.rsplit("_t", 1)[1])
        if rec["channel"] == 0:
            last = rec
        elif last is not None and 0 <= rec["tick"] - last["tick"] <= 5:
            pairs.append((last, rec))
            last = None
    return pairs


# What a fit of the right tones leaves of CH1, as a part of its rms about the mean: 17 to 19 % in the two
# captures of 2026-12-01 (the table's steps and their images), 56 % with --f0 off by 1 % and 87 % by 3 %.
RESPONSE_LEFT_MAX = 0.5
# The tones `response` takes when none are given, and the line that puts them in the generator's table with
# the least peak for their size (each tone 0.172 of the table's span). All odd: what two of them add up to
# or differ by is even, so the products of a channel or a circuit that is not quite linear fall between the
# tones and not on them. With 1,2,3,5,8,13,21, each the sum of the two before, they fell on them (2026-12-01).
RESPONSE_ORDERS = "1,3,5,7,11,15,21"
RESPONSE_HARMONICS = "1:1:0,3:1:-165,5:1:-100,7:1:-175,11:1:-55,15:1:60,21:1:10"


def response_ratios(folder, f0: float, orders) -> tuple:
    """CH2 over CH1 at each tone, pair by pair: ([{order: complex ratio}], sample period, tuned f0s)."""
    pairs = record_pairs(folder)
    if not pairs:
        raise LinkError("no CH1 and CH2 records of one acquisition in %s: both channels must be on" % folder)
    out, tuned = [], []
    period = pairs[0][0]["settings"]["sample_period"]
    held = len(pairs[0][0]["volts"]) * period * f0
    if held < 1.0:
        raise LinkError("a record in %s is %s long and one period of %s is %s: it takes a time base of %s per division or slower" % (
            folder, _eng(len(pairs[0][0]["volts"]) * period, "s"), _eng(f0, "Hz"), _eng(1 / f0, "s"),
            _eng(SAMPLES_PER_DIV / (f0 * len(pairs[0][0]["volts"])), "s")))
    for one, two in pairs:
        if one["clipped"] or two["clipped"]:
            raise LinkError("a record in %s is clipped: lower the amplitude or raise the volts per division" % folder)
        f = tune_f0(one["volts"], period, f0, orders)
        if abs(f - f0) > 0.98 * RESPONSE_TUNE * f0:
            raise LinkError("in %s the fundamental is not within %.1f %% of %s: it is %s. Give --f0 closer to what is played" % (
                folder, 100 * RESPONSE_TUNE, _eng(f0, "Hz"), "higher" if f > f0 else "lower"))
        a1, mean, left = harmonic_fit(one["volts"], period, f, orders)
        swing = math.sqrt(sum((v - mean) ** 2 for v in one["volts"]) / len(one["volts"]))
        if swing > 0 and left > RESPONSE_LEFT_MAX * swing:
            raise LinkError("in %s the tones of %s leave %d %% of CH1 unexplained: is that the frequency being played, "
                            "and are these its tones?" % (folder, _eng(f0, "Hz"), round(100 * left / swing)))
        a2 = harmonic_fit(two["volts"], period, f, orders)[0]
        out.append({k: a2[k] / a1[k] for k in orders})
        tuned.append(f)
    return out, period, tuned


def table_images(orders, f0: float, sample_period: float, points: int = WAVE_POINTS) -> list:
    """Where the steps of the generator's table fall on a tone that is measured.

    A table of POINTS steps a period puts an image of tone k at (POINTS -+ k) x F0 and at the same
    around every multiple of POINTS; sampled, each folds down. Returns (image of, order it falls on)."""
    rate = 1.0 / sample_period
    hits = []
    for k in orders:
        for multiple in (1, 2, 3):
            for image in (multiple * points - k, multiple * points + k):
                f = (image * f0) % rate
                folded = min(f, rate - f) / f0
                for other in orders:
                    if abs(folded - other) < 0.25:
                        hits.append((k, other))
    return sorted(set(hits))


def lowpass_fit(freqs, ratios, ohms: float) -> dict:
    """The capacitor of a series-R, shunt-C low-pass that best matches the ratios, ideal and with a loss tangent."""
    def error(c, d):
        return math.sqrt(sum(abs(h - 1 / (1 + 2j * math.pi * f * ohms * c * (1 - 1j * d))) ** 2
                             for f, h in zip(freqs, ratios)) / len(freqs))

    def search(tan_free):
        c, d, step_c, step_d = 1.0 / (2 * math.pi * freqs[len(freqs) // 2] * ohms), 0.0, 4.0, 0.08
        best = error(c, d)
        for _ in range(60):                                      # coordinate search, steps shrinking
            moved = False
            for c2, d2 in ((c * step_c, d), (c / step_c, d)) + (((c, d + step_d), (c, max(0.0, d - step_d))) if tan_free else ()):
                e = error(c2, d2)
                if e < best:
                    c, d, best, moved = c2, d2, e, True
            if not moved:
                step_c, step_d = 1 + (step_c - 1) / 2, step_d / 2
        return c, d, best

    c0, _, e0 = search(False)
    c1, d1, e1 = search(True)
    return {"ideal": {"farads": c0, "rms": e0}, "lossy": {"farads": c1, "tan_delta": d1, "rms": e1}}


# ---------------------------------------------------------------- what a meter should read of a waveform
#
# `wave --show --out FILE` saves the 100 samples the generator is playing. An AC voltmeter does not see
# their mean; one that measures the RMS shows the RMS about the mean, and one that measures the average of
# the rectified signal and is scaled for a sine shows 1.1107 times that average. `shapes` gives both for
# each table, in the table's own counts and against the first table given.

def table_shape(values) -> dict:
    """{"low", "high", "mean", "rms", "average"} of a table: the RMS and the rectified average are about
    the mean, which is what an AC-coupled meter sees."""
    if len(values) < 2:
        raise LinkError("a table needs at least two samples")
    mean = sum(values) / len(values)
    return {"low": min(values), "high": max(values), "mean": mean,
            "rms": math.sqrt(sum((v - mean) ** 2 for v in values) / len(values)),
            "average": sum(abs(v - mean) for v in values) / len(values)}


def read_table(path) -> list:
    """The numbers of a file saved by `wave --show --out`, one a line."""
    try:
        return [float(x) for x in Path(path).read_text().split()]
    except ValueError:
        raise LinkError("%s is not a table of numbers" % path)


def cmd_shapes(args) -> int:
    """The RMS and the rectified average of saved tables, and both against the first one."""
    shapes = [(path, table_shape(read_table(path))) for path in args.tables]
    first = shapes[0][1]
    if first["rms"] <= 0 or first["average"] <= 0:
        raise LinkError("%s does not move: there is nothing to compare the others with" % shapes[0][0])
    print("%-28s %6s %6s %8s %8s %8s   against the first: %7s %8s %9s" % (
        "table", "low", "high", "mean", "rms", "average", "rms", "average", "the two"))
    for path, s in shapes:
        rms, average = s["rms"] / first["rms"], s["average"] / first["average"]
        print("%-28s %6.0f %6.0f %8.1f %8.2f %8.2f %21.4f %8.4f %+8.1f %%" % (
            Path(path).name[:28], s["low"], s["high"], s["mean"], s["rms"], s["average"], rms, average,
            100 * (average / rms - 1) if rms else 0.0))
    print("the two      what a meter that averages, scaled on the first table, would show over one that measures the RMS")
    return 0


# ---------------------------------------------------------------- before a current is measured
#
# An ammeter put across a source instead of in series with its load is a short circuit through the meter.
# `current-check` walks through the three readings that tell, with the meter that is going into the
# circuit, before it is switched to current: the resistance that will limit the current, the source's
# voltage, and the voltage after the resistor, which is lower when something else joins that point to
# ground. Only then does it ask for the current, and compares it. It only reads the meter.

CHECK_STEADY = 4            # readings in a row that must agree
CHECK_AGREE = 0.01          # ... within this part of their mean
CHECK_TOLERANCE = 0.05      # the current against voltage / resistance


def second_readings(poller, sleep=time.sleep):
    """The second multimeter's main display, reading after reading, as current-check takes them:
    {"base", "nature", "si", "open"}; None while nothing has arrived. Ends when the cable is lost."""
    sys.path.insert(0, str(Path(__file__).resolve().parent / "second_meter"))
    import bu86x
    while not poller.error:
        packets = poller.take()
        if not packets:
            sleep(0.05)
            yield None
            continue
        for packet in packets:
            d = bu86x.decode_packet(packet)
            main = d["main"]
            yield {"base": main["unit"], "nature": "AC" if main["ac"] else "DC" if main["dc"] else "",
                   "si": None if SECOND_NOT_LIVE & set(d["marks"]) else main["value"],
                   "open": main["overload"]}
    raise LinkError("second meter: %s" % poller.error)


def stock_readings(link: Link, timeout_ms: int = 2000):
    """The 2C53T's own multimeter, frame after frame, as current-check takes them."""
    link.stream(STREAM_METER)
    try:
        for rs in link.events(timeout_ms):
            if rs[0] != EVT_METER or rs[2] != 1:
                continue
            state = rs[24:64]
            d = decode_meter_event(rs[8:20], state, rs[20])
            live = d["consistent"] and not d["hold"]
            yield {"base": d["unit"], "nature": MEASURING_NATURE.get(state[6], ""),
                   "si": d["si"] if live else None, "open": live and "L" in d["text"]}
    finally:
        link.stream(0)


def steady_reading(readings, base: str, clock, wait: float, nature: str = None, at_least: float = 0.0, leaving: float = None):
    """Waits for CHECK_STEADY live readings in a row in the unit BASE (and of NATURE) that agree and are
    at least AT_LEAST in size, and gives their mean. With LEAVING, readings count only after one has been
    seen more than 5 % away from that value: the lead has left where it was. None when WAIT seconds pass,
    or the readings end, first."""
    run, left, limit = [], leaving is None, clock() + wait
    for r in readings:
        if clock() > limit:
            return None
        if r is None:
            continue
        if r["base"] != base or (nature and r["nature"] != nature) or r["open"] or r["si"] is None:
            run, left = [], left or (leaving is not None and r["base"] == base)
            continue
        if not left:
            left = abs(r["si"] - leaving) > 0.05 * abs(leaving)
            continue
        if abs(r["si"]) < at_least:
            run = []
            continue
        run = (run + [r["si"]])[-CHECK_STEADY:]
        mean = sum(run) / len(run)
        if len(run) == CHECK_STEADY and max(run) - min(run) <= CHECK_AGREE * abs(mean):
            return mean
    return None


def function_seen(readings, base: str, nature: str, clock, wait: float) -> bool:
    """Waits until three readings in a row are in the unit BASE and of NATURE, whatever they read: the
    meter is in that function. False when WAIT seconds pass first."""
    seen, limit = 0, clock() + wait
    for r in readings:
        if clock() > limit:
            return False
        if r is None:
            continue
        seen = seen + 1 if r["base"] == base and r["nature"] == nature else 0
        if seen >= 3:
            return True
    return False


def current_check(readings, limit_amperes: float, max_volts: float, wait: float, clock=time.monotonic, say=print) -> int:
    """The four steps of `current-check` on a stream of readings. 0 when the current was measured and was
    what the voltage and the resistance give; 1 otherwise. Every step is passed by a reading that only
    leads in contact can give, never by an open circuit, which leads in the air give too."""
    def step(n: int, text: str) -> None:
        say("step %d of 4  %s" % (n, text))

    def stop(text: str) -> int:
        say("STOP         %s" % text)
        return 1

    step(1, "Disconnect the source. Meter in ohms: one lead on the source's row, the other where the meter "
            "will join the circuit (the far end of the resistor).")
    ohms = steady_reading(readings, "Ohm", clock, wait, at_least=1e-3)
    if ohms is None:
        return stop("no steady resistance in %d s: open, or the meter is not in ohms" % wait)
    say("             %s" % _eng(ohms, "ohm"))
    if max_volts / ohms > limit_amperes:
        return stop("%s lets %s through with %.1f V, over the limit of %s: use a larger resistor" % (
            _eng(ohms, "ohm"), _eng(max_volts / ohms, "A"), max_volts, _eng(limit_amperes, "A")))
    step(2, "Take the leads off and switch the meter to DC volts.")
    if not function_seen(readings, "V", "DC", clock, wait):
        return stop("the meter did not go to DC volts in %d s" % wait)
    say("             DC volts. Now connect the source: one lead on the source's row, the other on the ground row.")
    source = steady_reading(readings, "V", clock, wait, nature="DC", at_least=0.2)
    if source is None:
        return stop("no steady DC voltage in %d s" % wait)
    say("             %.4g V, so %s through %s" % (source, _eng(abs(source) / ohms, "A"), _eng(ohms, "ohm")))
    if abs(source) > max_volts:
        return stop("more than the %.1f V this check was told to expect (--max-volts)" % max_volts)
    if abs(source) / ohms > limit_amperes:
        return stop("over the limit of %s" % _eng(limit_amperes, "A"))
    step(3, "Move the lead from the source's row to where the meter will join. The other stays on the ground row.")
    arrives = steady_reading(readings, "V", clock, wait, nature="DC", at_least=0.02 * abs(source), leaving=source)
    if arrives is None:
        return stop("no steady DC voltage there in %d s: the resistor does not reach that row" % wait)
    say("             %.4g V" % arrives)
    part = arrives / source
    if part < 1 - 2 * CHECK_AGREE:
        return stop("only %.0f %% of the source's voltage arrives: something else joins that row to ground, about %s" % (
            100 * part, _eng(ohms * part / (1 - part), "ohm")))
    if part > 1 + 2 * CHECK_AGREE:
        return stop("more than the source's voltage: the two readings were not of the same source")
    expected = abs(source) / ohms
    step(4, "Take the leads off. Lead to the mA socket, selector to DC mA. Then the same two points: where the "
            "meter joins, and the ground row.")
    if not function_seen(readings, "A", "DC", clock, wait):
        return stop("the meter did not go to DC current in %d s" % wait)
    amperes = steady_reading(readings, "A", clock, wait, nature="DC", at_least=0.02 * expected)
    if amperes is None:
        return stop("no steady DC current in %d s" % wait)
    off = abs(amperes) / expected - 1
    say("             %s, %+.1f %% against the %s expected" % (_eng(abs(amperes), "A"), 100 * off, _eng(expected, "A")))
    if off > CHECK_TOLERANCE:
        return stop("MORE than the resistor allows: take the leads off. The meter is not in series with it")
    if off < -CHECK_TOLERANCE:
        return stop("less than expected: a poor contact, or part of the current goes another way")
    say("ok           the meter is in series and the current is what the voltage and the resistor give")
    return 0


def cmd_current_check(args, transport=None) -> int:
    """Check a circuit with the meter itself before measuring a current in it."""
    if args.meter == "second":
        poller = second_meter()
        try:
            return current_check(second_readings(poller), args.limit_ma / 1000.0, args.max_volts, args.wait)
        finally:
            poller.stop()
    t = transport or HidTransport()
    try:
        return current_check(stock_readings(Link(t)), args.limit_ma / 1000.0, args.max_volts, args.wait)
    finally:
        if transport is None:
            t.close()


# ---------------------------------------------------------------- the curve of a part, from both channels
#
# The generator sweeps, a resistor limits the current, CH1 looks at the generator's side of the resistor
# and CH2 at the part: the current is (CH1 - CH2) / R. `curve` reads that out of records saved by `scope`.

CURVE_MIN_SAMPLES = 8       # a level of CH1 seen fewer times than this is left out
CURVE_MIN_LEVELS = 10       # fewer levels of CH1 than this is noise about one voltage, not a sweep
CURVE_CURRENTS = (50e-6, 100e-6, 200e-6, 500e-6, 1e-3, 2e-3, 5e-3, 10e-3)
CURVE_SLOPE_FROM = 100e-6   # below this a count of CH1 is too large a part of the current


def channel_match(folder) -> dict:
    """How CH2 follows CH1 in a folder of records taken with the same signal on both channels:
    {"gain", "offset", "left"}: the line CH2 = gain x CH1 + offset through every sample and the rms left,
    in volts; and "levels": {a level of CH1 in volts: (the mean of CH2's samples at it, how many)}.

    The line is not the whole of it. On the unit, 2026-12-01, the mean of CH2 at one level of CH1 was up
    to 54 mV away from the line and the levels are far from equally often taken (a sine of 3 V gave 466
    samples at one level and 4 at another): the levels are not equally wide. Hence the table."""
    pairs = record_pairs(folder)
    if not pairs:
        raise LinkError("no CH1 and CH2 records of one acquisition in %s: both channels must be on" % folder)
    n = sx = sy = sxx = sxy = syy = 0.0
    levels = {}
    for one, two in pairs:
        for x, y in zip(one["volts"], two["volts"]):
            n += 1
            sx += x
            sy += y
            sxx += x * x
            sxy += x * y
            syy += y * y
            level = levels.setdefault(x, [0.0, 0])
            level[0] += y
            level[1] += 1
    spread = n * sxx - sx * sx
    if spread <= 0:
        raise LinkError("CH1 does not move in %s: there is no line to fit" % folder)
    gain = (n * sxy - sx * sy) / spread
    offset = (sy - gain * sx) / n
    left = max(0.0, (syy - gain * sxy - offset * sy) / n)
    return {"gain": gain, "offset": offset, "left": math.sqrt(left),
            "levels": {x: (total / count, count) for x, (total, count) in levels.items()}}


def curve_pairs(folder) -> tuple:
    """(the pairs of a folder in which CH1 sweeps, how many in which it does not). A pair whose CH1 takes
    fewer than CURVE_MIN_LEVELS levels is a capture taken with the generator or the probe off, as when a
    folder was written to twice; it would pile its samples on one level."""
    pairs = record_pairs(folder)
    if not pairs:
        raise LinkError("no CH1 and CH2 records of one acquisition in %s: both channels must be on" % folder)
    sweeping = [pair for pair in pairs if len(set(pair[0]["volts"])) >= CURVE_MIN_LEVELS]
    return sweeping, len(pairs) - len(sweeping)


def curve_levels(folder, match=None) -> tuple:
    """Each level CH1 takes in a folder's records (a count of its converter), in the order of the level:
    ([(the level in volts, the voltage before the resistor, the voltage at CH2's point, samples)], pairs of
    records, sample period).

    CH2's samples at a level are averaged, which gives the voltage finer than a count of CH2. `match` is
    channel_match's of a capture of the same signal on both channels. With it, the voltage before the
    resistor is what CH2 itself read at that level of CH1 in that capture, and levels that capture has fewer
    than CURVE_MIN_SAMPLES of are left out; without it the two channels are taken to agree."""
    pairs, still = curve_pairs(folder)
    if not pairs:
        raise LinkError("CH1 does not sweep in any of the %d pairs of %s: there is no curve to draw" % (still, folder))
    levels = {}
    for one, two in pairs:
        if one["clipped"] or two["clipped"]:
            raise LinkError("a record in %s is clipped: lower the amplitude or raise the volts per division" % folder)
        for x, y in zip(one["volts"], two["volts"]):
            level = levels.setdefault(x, [0, 0.0])
            level[0] += 1
            level[1] += y
    out = []
    for x in sorted(levels):
        count, total = levels[x]
        if count < CURVE_MIN_SAMPLES:
            continue
        if match is None:
            across, before = total / count, x
        else:
            same, seen = match["levels"].get(x, (0.0, 0))
            if seen < CURVE_MIN_SAMPLES:
                continue
            across = (total / count - match["offset"]) / match["gain"]
            before = (same - match["offset"]) / match["gain"]
        out.append((x, before, across, count))
    if len(out) < CURVE_MIN_LEVELS:
        raise LinkError("CH1 takes %d levels in %s: there is no sweep to draw a curve from" % (len(out), folder))
    return out, len(pairs), pairs[0][0]["settings"]["sample_period"]


def curve_points(folder, ohms: float, match=None) -> tuple:
    """The curve of the part between CH2's point and ground, with OHMS between CH1's point and CH2's:
    ([(volts across the part, amperes through it, samples)], pairs of records, sample period).

    One point per level CH1 takes, as curve_levels gives them: with `match` the drop across the resistor is
    a difference of two readings of CH2. Points come in the order of CH1's level."""
    curve_pairs(folder)                 # no records at all is said before a wrong --ohms
    if ohms <= 0:
        raise LinkError("--ohms is the resistor between the two probes, in ohms")
    levels, pairs, period = curve_levels(folder, match)
    return [(across, (before - across) / ohms, count) for _, before, across, count in levels], pairs, period


def curve_smooth(points) -> list:
    """Each point with its two neighbours in the sweep, weighted by their samples: what the voltages at
    round currents are read from. The ends keep what they have."""
    out = []
    for k in range(len(points)):
        near = points[max(0, k - 1):k + 2]
        weight = sum(n for _, _, n in near)
        out.append((sum(v * n for v, _, n in near) / weight, sum(i * n for _, i, n in near) / weight, weight))
    return out


def curve_voltage_at(points, amperes: float):
    """The voltage across the part at a current: between the last two points of the sweep, smoothed, that
    the current lies between going up; None when the sweep does not reach that current."""
    found = None
    smooth = curve_smooth(points)
    for (v0, i0, _), (v1, i1, _) in zip(smooth, smooth[1:]):
        if i0 < amperes <= i1:
            found = v0 + (v1 - v0) * (amperes - i0) / (i1 - i0)
    return found


def curve_plot(points, columns: int = 64, rows: int = 14) -> list:
    """The curve drawn with characters: voltage to the right, current upwards."""
    vmax = max(max(v for v, _, _ in points), 1e-9)
    imax = max(max(i for _, i, _ in points), 1e-12)
    grid = [[" "] * columns for _ in range(rows)]
    for v, i, _ in points:
        c = min(columns - 1, max(0, int(round(v / vmax * (columns - 1)))))
        r = min(rows - 1, max(0, int(round(i / imax * (rows - 1)))))
        grid[rows - 1 - r][c] = "#"
    out = ["%8s |%s" % (_eng(imax, "A") if k == 0 else "", "".join(line).rstrip()) for k, line in enumerate(grid)]
    out.append("%8s +%s" % ("0", "-" * columns))
    out.append("%8s  0%s%s" % ("", " " * (columns - 1 - len(_eng(vmax, "V"))), _eng(vmax, "V")))
    return out


CURVE_REFERENCE_LEFT = 0.1          # volts rms: more than this left over and --base is not one signal on both channels


def cmd_curve(args) -> int:
    """The current through a part against the voltage across it, from records of both channels."""
    match = channel_match(args.base) if args.base else None
    if match and match["left"] > CURVE_REFERENCE_LEFT:
        raise LinkError("%s is not the same signal on both channels: CH2 is %s rms away from its line on CH1, where the two "
                        "channels on one point leave about 35 mV. Records of two captures in one folder?"
                        % (args.base, _eng(match["left"], "V")))
    points, pairs, period = curve_points(args.folder, args.ohms, match)
    print("records      %d pairs in %s, %s a sample, %s between the probes" % (pairs, args.folder, _eng(period, "s"), _eng(args.ohms, "ohm")))
    still = curve_pairs(args.folder)[1]
    if still:
        print("left out     %d more pairs in which CH1 does not sweep" % still)
    if match:
        print("reference    CH2 = %.4f x CH1 %+.4f V in %s, the same signal on both channels (%s rms left); taken level by level" % (
            match["gain"], match["offset"], args.base, _eng(match["left"], "V")))
    top = max(points, key=lambda p: p[1])
    print("sweep        %d levels of CH1; up to %.3f V across the part and %s through it" % (len(points), top[0], _eng(top[1], "A")))
    idle = [i for v, i, _ in points if v < 0.25 * top[0]]
    if idle:
        print("at rest      %s on average in the %d points below %.2f V (a part that does not conduct there should give zero)" % (
            _eng(sum(idle) / len(idle), "A"), len(idle), 0.25 * top[0]))
    reached = [(a, curve_voltage_at(points, a)) for a in CURVE_CURRENTS]
    reached = [(a, v) for a, v in reached if v is not None]
    for a, v in reached:
        print("at %-9s %.3f V" % (_eng(a, "A"), v))
    steep = [(a, v) for a, v in reached if a >= CURVE_SLOPE_FROM]
    if len(steep) >= 2:
        (a0, v0), (a1, v1) = steep[0], steep[-1]
        print("slope        %.0f mV for each tenfold of current, from %s to %s" % (
            1e3 * (v1 - v0) / math.log10(a1 / a0), _eng(a0, "A"), _eng(a1, "A")))
    print("\n".join(curve_plot(points)))
    if args.csv:
        with open(args.csv, "w", newline="") as f:
            f.write("volts,amperes,samples\n")
            for v, i, n in points:
                f.write("%.4f,%.7f,%d\n" % (v, i, n))
        print("csv          %d points written to %s" % (len(points), args.csv))
    return 0


# ---- `component`: what kind of part a capture of `curve`'s circuit has in it
# Volts rms between CH2's mean at a level of CH1 with the sweep going up and with it coming down, over the
# levels. A part with no memory gave 3.9 to 8.9 mV in the eleven captures of diodes, transistors, an LED and
# both probes on one point kept from 2026-12-01 and 2026-12-02 (a sine of 100 Hz).
COMPONENT_LOOP = 0.025
COMPONENT_TONE_LEFT = 0.3       # more than this part of CH1's amplitude left after one sinusoid: not one tone
COMPONENT_HELD = 0.5            # CH2's mean over CH1's less CH2's swing over CH1's: above it the part holds its voltage
COMPONENT_FLAT = 0.06           # volts: a sinusoid of CH2 smaller than a count and a half is not measured, only bounded
COMPONENT_TAU_SAMPLES = 5       # with no tone, a time constant shorter than this many samples is not fitted
# Both over the top quarter of the sweep, where a part that conducts at all conducts most:
COMPONENT_OPEN, COMPONENT_OPEN_BASE = 0.15, 0.06    # volts across the resistor at most: nothing flows that can be told
COMPONENT_LATE = 2              # ... unless `curve` reads the part at this many of its currents, 100 uA to 1 mA: a knee
COMPONENT_SHORT = 0.12          # volts across the part at most: nothing across it that can be told
COMPONENT_LINE = 0.05           # volts rms left by a straight line through the levels: a resistor (0.019 to 0.021 with
#                                 the probes on one point; 0.095 to 0.198 with the kept diodes and the LED)
COMPONENT_LINE_AT_ZERO = 0.12   # volts: where that line may cross zero and still be a resistor's
COMPONENT_KNEE = 0.2            # the current at half the top voltage over the top current: under it, a knee
# What conducts with a knee, by the voltage across it at 1 mA: (from, to, what it is). The kept parts: two
# 1N4148, a 1N4007, a 1N5408, a 6A6 and a BC547B's base and emitter in the second band (0.461 V the lowest,
# the 6A6 with no --base), a BC517 in the third, a red LED in the fourth. The first and the last have no kept
# part behind them.
COMPONENT_KNEES = ((0.12, 0.42, "a Schottky or a germanium diode"),
                   (0.42, 0.85, "a silicon junction: a diode, or two legs of a transistor"),
                   (0.85, 1.45, "two silicon junctions in series (a Darlington's base and emitter, two diodes), or an infrared LED"),
                   (1.45, 2.30, "an LED: red, orange, yellow or an older green"),
                   (2.30, 9.99, "an LED: blue, white or a newer green; or a zener of under 3 V the wrong way round"))
# Volts that each row's lower bound comes down for a tenfold less current than 1 mA, where the sweep does not reach
# 1 mA. 0.1 is what the junctions and the red and yellow LEDs kept gain for a tenfold (0.09 to 0.16); the last row's
# is what the green LED of 2026-12-14 gains, 2.15 V at 50 uA and 2.48 V at 1 mA, so that it is in its row at any of them.
COMPONENT_DECADES = (0.1, 0.1, 0.1, 0.1, 0.28)
# Currents under `curve`'s lowest that are read too where they are this many volts across the resistor: 20 uA from
# 5 kohm, 50 uA from 2 kohm. A blue, a white and a green LED behind 9.9 kohm reach 50 to 85 uA (2026-12-14).
COMPONENT_SMALL, COMPONENT_SMALL_DROP = (10e-6, 20e-6, 50e-6), 0.1
# A silicon junction's size, by its voltage at 1 mA read with --base: the kept small diodes and transistors
# (two 1N4148 in four captures, a 1N4007, a BC547B) gave 0.616 to 0.635 V, a 1N5408 (3 A) 0.569 V and a 6A6
# (6 A) 0.495 V. The limits are half way between; one part stands behind each of the two lower bands.
COMPONENT_SIZES = ((0.593, "small", "as the small diodes and the transistors kept read (1N4148, 1N4007, BC547B: 0.616 to 0.635 V)"),
                   (0.532, "medium", "under the small diodes kept: a rectifier of a few amperes reads there (a 1N5408 read 0.569 V), "
                    "and so does a fast one of 1 A (a UF4007 read 0.564 V)"),
                   (0.0, "large", "well under the small diodes kept: a large rectifier reads there (a 6A6 read 0.495 V)"))
COMPONENT_PROBE_OHMS = 1e6      # what CH2's own input puts across the part
COMPONENT_BEST = (0.3, 3.0)     # 2 pi f R C outside this: another frequency would read the capacitor better
E24 = (1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1)
TIME_BASES = [float("%de%d" % (m, e)) for e in range(-6, 1) for m in (1, 2, 5)]     # seconds per division, 1 us to 5 s


def e24_between(low: float, high: float) -> list:
    """The values of the E24 series from LOW to HIGH ohms."""
    out = []
    for decade in range(-1, 8):
        out += [round(m * 10.0 ** decade, 6) for m in E24 if low <= m * 10.0 ** decade <= high]
    return out


def capacitor_advice(hertz: float) -> tuple:
    """(whole hertz within what the generator plays, the time base in seconds per division that puts about five
    divisions to a period, as 2 ms does at 100 Hz) for a capture at about HERTZ."""
    hertz = float(min(50000, max(1, hertz)))
    digits = 10 ** max(0, len(str(int(hertz))) - 1)
    hertz = max(1, int(round(hertz / digits) * digits))
    return hertz, min(TIME_BASES, key=lambda s: abs(math.log(s * 5 * hertz)))


def sweep_direction(volts, span: int) -> list:
    """+1 where CH1 is going up, -1 where it is coming down, 0 where it turns or the record ends: the mean
    of SPAN samples after each sample against the mean of SPAN before it, a count of CH1 apart or more."""
    n, sums = len(volts), [0.0]
    for v in volts:
        sums.append(sums[-1] + v)
    out = [0] * n
    for i in range(span, n - span):
        d = (sums[i + span + 1] - sums[i + 1] - sums[i] + sums[i - span]) / span
        out[i] = 1 if d > 0.04 else -1 if d < -0.04 else 0
    return out


def _fit3(columns, values) -> list:
    """Least squares of VALUES on three columns (normal equations, Gauss-Jordan); None if they do not span."""
    m = [[sum(a * b for a, b in zip(ci, cj)) for cj in columns] + [sum(a * b for a, b in zip(ci, values))] for ci in columns]
    for c in range(3):
        pivot = max(range(c, 3), key=lambda r: abs(m[r][c]))
        if abs(m[pivot][c]) < 1e-30:
            return None
        m[c], m[pivot] = m[pivot], m[c]
        for r in range(3):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [a - f * b for a, b in zip(m[r], m[c])]
    return [m[i][3] / m[i][i] for i in range(3)]


def component_series(folder, match=None) -> tuple:
    """The pairs of a folder in which CH1 sweeps, as ([(CH1's levels in volts, the voltage before the
    resistor, the voltage across the part)], sample period): the first sample of a record, a filler, left
    out. With `match` (channel_match's of both probes on one point) the last two are both CH2's readings
    brought to volts by its line: what CH2 read at that level of CH1 in that capture, and what it reads
    now. Without it they are the two channels as they come."""
    pairs, _ = curve_pairs(folder)
    if not pairs:
        raise LinkError("CH1 does not sweep in any pair of %s: there is nothing to tell a part by" % folder)
    out = []
    for one, two in pairs:
        if one["clipped"] or two["clipped"]:
            raise LinkError("a record in %s is clipped: lower the amplitude or raise the volts per division" % folder)
        raw, v = one["volts"][1:], two["volts"][1:]
        if match is None:
            out.append((raw, raw, v))
        else:
            gain, offset, table = match["gain"], match["offset"], match["levels"]
            before = [(table[x][0] - offset) / gain if x in table and table[x][1] >= CURVE_MIN_SAMPLES else x for x in raw]
            out.append((raw, before, [(y - offset) / gain for y in v]))
    return out, pairs[0][0]["settings"]["sample_period"], pairs[0][0]["levels"]


def component_measure(folder, ohms: float, match=None) -> dict:
    """What `component` goes by, from the records of a folder:

    "tone": the frequency if CH1 is one sinusoid, else None. "loop": volts rms between the part's voltage
    with the sweep going up and coming down, level by level, and "lag" its mean (negative when the part's
    voltage runs behind the generator's). "mean" and "swing": the part's mean voltage over the generator's,
    and its rms about the mean over the generator's. With a tone, "inverse": the generator's sinusoid over
    the part's as a complex number, pair by pair (1 + R/Rp + j 2 pi f R C for a resistor Rp and a capacitor C
    side by side), and "amplitude": the part's sinusoid in volts. Without one, "tau": the time constant that
    fits each pair as a capacitor's (seconds, None where none does) and "left": what that fit leaves of the
    part's rms about its mean."""
    series, period, levels = component_series(folder, match)
    guess = record_frequency(levels, period)
    tone = None
    if guess:
        tone = tune_f0(series[0][1], period, guess[0], [1], 0.02)
        amps, _, left = harmonic_fit(series[0][1], period, tone, [1])
        if left > COMPONENT_TONE_LEFT * abs(amps[1]):
            tone = None
    span = max(2, min(16, round(1.0 / (tone * period * 16)))) if tone else 8
    up, down, inverse, amplitude, taus = {}, {}, [], [], []
    mean_u = mean_v = var_u = var_v = left_c = 0.0
    for raw, before, across in series:
        for x, y, d in zip(raw, across, sweep_direction(raw, span)):
            if d:
                cell = (up if d > 0 else down).setdefault(x, [0, 0.0])
                cell[0] += 1
                cell[1] += y
        n = len(across)
        mu, mv = sum(before) / n, sum(across) / n
        mean_u, mean_v = mean_u + mu, mean_v + mv
        var_u += sum((x - mu) ** 2 for x in before) / n
        var_v += sum((y - mv) ** 2 for y in across) / n
        if tone:
            a1 = harmonic_fit(before, period, tone, [1])[0][1]
            a2 = harmonic_fit(across, period, tone, [1])[0][1]
            amplitude.append(abs(a2))
            inverse.append(a1 / a2 if abs(a2) > 1e-6 else complex(1e6, 0))
        else:
            # a capacitor's voltage is what has flowed into it over its value: across = v0 + drift x t + sum / tau
            flowed, total = [], 0.0
            for x, y in zip(before, across):
                total += (x - y) * period
                flowed.append(total)
            fit = _fit3([[1.0] * n, [i * period for i in range(n)], flowed], across)
            if fit is None or fit[2] <= 0:
                taus.append(None)
                left_c += sum((y - mv) ** 2 for y in across) / n
            else:
                taus.append(1.0 / fit[2])
                left_c += sum((y - fit[0] - fit[1] * i * period - fit[2] * w) ** 2 for i, (y, w) in enumerate(zip(across, flowed))) / n
    both = [(up[x][1] / up[x][0] - down[x][1] / down[x][0], min(up[x][0], down[x][0])) for x in up
            if x in down and up[x][0] >= CURVE_MIN_SAMPLES and down[x][0] >= CURVE_MIN_SAMPLES]
    weight = sum(n for _, n in both)
    return {"pairs": len(series), "period": period, "tone": tone,
            "loop": math.sqrt(sum(d * d * n for d, n in both) / weight) if weight else 0.0,
            "lag": sum(d * n for d, n in both) / weight if weight else 0.0, "loop_levels": len(both),
            "mean": mean_v / mean_u if mean_u > 0 else 0.0, "swing": math.sqrt(var_v / var_u) if var_u > 0 else 0.0,
            "generator": (min(min(b) for _, b, _ in series), max(max(b) for _, b, _ in series)),
            "inverse": inverse, "amplitude": amplitude, "tau": taus,
            "left": math.sqrt(left_c / var_v) if not tone and var_v > 0 else None}


def component_line(points, ohms: float) -> tuple:
    """The straight line through a curve's points, as the part's voltage against the voltage before the
    resistor: (slope, where it crosses zero in volts, volts rms left), each point by its samples."""
    xy = [(v + i * ohms, v, n) for v, i, n in points]
    w = sum(n for _, _, n in xy)
    mx, my = sum(x * n for x, _, n in xy) / w, sum(y * n for _, y, n in xy) / w
    slope = sum((x - mx) * (y - my) * n for x, y, n in xy) / sum((x - mx) ** 2 * n for x, _, n in xy)
    zero = my - slope * mx
    return slope, zero, math.sqrt(sum((y - slope * x - zero) ** 2 * n for x, y, n in xy) / w)


def component_top(points, ohms: float) -> tuple:
    """(volts across the resistor, volts across the part, volts before the resistor), each the mean over the
    points of the top quarter of the sweep by their samples: one level that reads off does not decide."""
    by_before = sorted((v + i * ohms, v, i * ohms, n) for v, i, n in points)
    top = by_before[-max(3, len(by_before) // 4):]
    w = sum(n for _, _, _, n in top)
    return sum(d * n for _, _, d, n in top) / w, sum(v * n for _, v, _, n in top) / w, sum(b * n for b, _, _, n in top) / w


def component_current_at(points, volts: float) -> float:
    """The current of a curve at a voltage across the part, between the points on either side of it."""
    by_volts = sorted(curve_smooth(points))
    for (v0, i0, _), (v1, i1, _) in zip(by_volts, by_volts[1:]):
        if v0 <= volts <= v1 and v1 > v0:
            return i0 + (i1 - i0) * (volts - v0) / (v1 - v0)
    return by_volts[0][1] if volts < by_volts[0][0] else by_volts[-1][1]


def component_currents(ohms: float) -> list:
    """The currents a knee is read at behind `ohms`: `curve`'s from 100 uA, and the smaller ones that are
    COMPONENT_SMALL_DROP across that resistor."""
    return [a for a in COMPONENT_SMALL if a * ohms >= COMPONENT_SMALL_DROP] + [a for a in CURVE_CURRENTS if a >= CURVE_SLOPE_FROM]


def component_family(volts: float, amperes: float):
    """The row of COMPONENT_KNEES for a knee of `volts` at `amperes`, 1 mA or less: each row's bounds are its bounds
    at 1 mA less COMPONENT_DECADES for each tenfold; None under the first row."""
    tenfolds = math.log10(1e-3 / amperes)
    lows = [low - rate * tenfolds for (low, _, _), rate in zip(COMPONENT_KNEES, COMPONENT_DECADES)]
    highs = lows[1:] + [COMPONENT_KNEES[-1][1]]
    return next((k for k in range(len(lows)) if lows[k] <= volts < highs[k]), None)


def component_verdict(folder, ohms: float, match=None, probe: float = COMPONENT_PROBE_OHMS) -> dict:
    """What the part between CH2's point and ground is, with OHMS between CH1's point and CH2's.

    {"kind": "capacitor", "holds", "memory", "open", "short", "resistor", "knee" or "unknown"; "lines": what
    to print about it; and, by kind, "farads" (with "low" and "high", the least and the most of the pairs),
    "at_least" (farads), "ohms" (with "low" and "high"), "volts" and "amperes" (a knee's voltage and the
    current it was read at), "family" (the entry of COMPONENT_KNEES)}; and "measure" and "points"."""
    m = component_measure(folder, ohms, match)
    points = curve_points(folder, ohms, match)[0]
    out = {"measure": m, "points": points, "lines": []}
    say = out["lines"].append
    top_v, top_i = max(v for v, _, _ in points), max(i for _, i, _ in points)
    held = m["mean"] - m["swing"] > COMPONENT_HELD
    if m["loop"] > COMPONENT_LOOP or held:
        if m["tone"]:
            inv = sum(m["inverse"]) / len(m["inverse"])
            turn = 2 * math.pi * m["tone"] * ohms
            each = sorted(z.imag / turn for z in m["inverse"])
            if sum(m["amplitude"]) / len(m["amplitude"]) < COMPONENT_FLAT:
                least = math.sqrt(max(0.0, ((m["generator"][1] - m["generator"][0]) / 2 / COMPONENT_FLAT) ** 2 - 1)) / turn
                best, base = capacitor_advice(m["tone"] / 10)
                out.update(kind="holds", at_least=least, best_hertz=best)
                say("it holds %.2f of the generator's mean voltage while the generator sweeps, and moves less than %s with it: "
                    "a capacitor of more than %s, or something that keeps a charge, like a battery. A capture at %s would "
                    "measure a capacitor ten times that (`freq %d`, `timebase %s`)" % (
                        m["mean"], _eng(COMPONENT_FLAT, "V"), _eng(least, "F"), _eng(best, "Hz"), best, _eng(base, "s").replace(" ", "")))
            elif inv.imag <= 0:
                out.update(kind="memory")
                say("its voltage depends on which way the sweep goes, and it runs ahead of the generator's: not a capacitor. An "
                    "inductor would do that; this tool has not been tried on one and gives no value")
            else:
                out.update(kind="capacitor", farads=inv.imag / turn, low=each[0], high=each[-1])
                say("a capacitor of %s (%s to %s over the pairs, %d), from how far its voltage runs behind the generator's at %s "
                    "with %s in series" % (_eng(out["farads"], "F"), _eng(each[0], "F"), _eng(each[-1], "F"), m["pairs"],
                                           _eng(m["tone"], "Hz"), _eng(ohms, "ohm")))
                if inv.real - 1 > 0.15:
                    out.update(leak=ohms / (inv.real - 1))
                    say("and it lets a steady current through as %s across it would: a resistor beside it, or a capacitor that "
                        "leaks" % _eng(out["leak"], "ohm"))
                if not COMPONENT_BEST[0] <= inv.imag <= COMPONENT_BEST[1]:
                    best, base = capacitor_advice(m["tone"] / inv.imag)
                    out.update(best_hertz=best)
                    say("its voltage is %.2f of the generator's here; with this resistor it would be read best near %s (`freq %d`, "
                        "`timebase %s`)" % (1 / abs(inv), _eng(best, "Hz"), best, _eng(base, "s").replace(" ", "")))
        else:
            good = sorted(t for t in m["tau"] if t)
            if len(good) < len(m["tau"]) or m["left"] > 0.35:
                out.update(kind="memory")
                say("its voltage depends on which way the sweep goes, and a capacitor alone does not fit it (%d %% of its swing "
                    "left). CH1 is not one tone: with the generator's sine this tool can say more" % round(100 * m["left"]))
            elif good[len(good) // 2] < COMPONENT_TAU_SAMPLES * m["period"]:
                out.update(kind="memory")
                say("its voltage runs behind the generator's by less than %d samples (%s), too little to fit a capacitor to with a "
                    "signal that is not one tone: with the generator's sine this tool measures it" % (
                        COMPONENT_TAU_SAMPLES, _eng(COMPONENT_TAU_SAMPLES * m["period"], "s")))
            else:
                farads = good[len(good) // 2] / ohms
                out.update(kind="capacitor", farads=farads, low=good[0] / ohms, high=good[-1] / ohms)
                say("a capacitor of %s (%s to %s over the pairs, %d), from the current that flows into it sample by sample with %s "
                    "in series; the fit leaves %d %% of its swing" % (_eng(farads, "F"), _eng(out["low"], "F"), _eng(out["high"], "F"),
                                                                     m["pairs"], _eng(ohms, "ohm"), round(100 * m["left"])))
        return out
    slope, zero, left = component_line(points, ohms)
    drop, held_v, gen = component_top(points, ohms)
    limit = COMPONENT_OPEN_BASE if match else COMPONENT_OPEN
    # A knee that begins in the last levels of the sweep leaves little across the resistor over its top quarter, and
    # is a knee all the same if `curve` reads it at two of its currents: a white LED behind 330 ohm (2026-12-14).
    late = [a for a in CURVE_CURRENTS if CURVE_SLOPE_FROM <= a <= 1e-3 and curve_voltage_at(points, a) is not None]
    late_knee = len(late) >= COMPONENT_LATE and component_current_at(points, top_v / 2) <= COMPONENT_KNEE * top_i
    if drop < limit and not late_knee:
        out.update(kind="open", at_least=ohms * (gen - limit) / limit)
        say("nothing flows that this can tell: %s across the resistor at the top of the sweep. An open circuit, more than %s, or "
            "a diode or an LED the wrong way round (turn the part round and capture again)" % (_eng(drop, "V"), _eng(out["at_least"], "ohm")))
    elif held_v < COMPONENT_SHORT:
        out.update(kind="short", at_most=ohms * COMPONENT_SHORT / (gen - COMPONENT_SHORT))
        say("nothing across it that this can tell: %s at the top of the sweep. A short circuit, or less than %s" % (
            _eng(held_v, "V"), _eng(out["at_most"], "ohm")))
    elif (left < COMPONENT_LINE and abs(zero) < COMPONENT_LINE_AT_ZERO and 0 < slope < 1
          and component_current_at(points, top_v / 2) > COMPONENT_KNEE * top_i):
        def alone(k):
            """The part's own ohms from its part of the generator's voltage: CH2's input is across it."""
            seen = ohms * k / (1 - k)
            return seen / (1 - seen / probe) if probe and seen < 0.9 * probe else seen
        value, low, high = alone(slope), alone(max(slope - 0.02, 1e-3)), alone(min(slope + 0.02, 0.999))
        series = e24_between(low, high)
        out.update(kind="resistor", ohms=value, low=low, high=high, e24=series)
        say("a resistor of %s (%s to %s if the two channels differ by 2 %% of the screen): its voltage is %.3f of the generator's "
            "all along the sweep, with %s rms left by the straight line" % (_eng(value, "ohm"), _eng(low, "ohm"), _eng(high, "ohm"),
                                                                          slope, _eng(left, "V")))
        if series:
            nearest = min(series, key=lambda r: abs(math.log(r / value)))
            say("of the E24 series, %s is the nearest; %s" % (_eng(nearest, "ohm"), "it is the only one in that range" if len(series) == 1
                else "%s are in that range" % ", ".join(_eng(r, "ohm") for r in series)))
    else:
        reached = [(a, curve_voltage_at(points, a)) for a in component_currents(ohms)]
        reached = [(a, v) for a, v in reached if v is not None]
        at = [(a, v) for a, v in reached if a <= 1e-3]
        if at and component_current_at(points, top_v / 2) <= COMPONENT_KNEE * top_i:
            amperes, volts = at[-1]
            family = component_family(volts, amperes)
            out.update(kind="knee", volts=volts, amperes=amperes, family=family)
            if family is None:
                say("it conducts with a knee, %.3f V at %s, which is under any junction this tool knows" % (volts, _eng(amperes, "A")))
            else:
                say("%s, by its %.3f V at %s%s" % (COMPONENT_KNEES[family][2], volts, _eng(amperes, "A"),
                                                   "" if amperes == 1e-3 else " (the sweep does not reach 1 mA)"))
            if family == 1 and match is not None and amperes == 1e-3:
                size = next(s for s in COMPONENT_SIZES if volts >= s[0])
                out.update(size=size[1])
                say("its size: %s" % size[2])
            elif family == 1:
                say("its size is not told without --base and 1 mA: the kept diodes read 0.03 V lower with no --base")
            say("which part of that kind it is, this does not tell: `curve` has its voltage at each current")
        else:
            out.update(kind="unknown")
            say("it conducts, up to %s at %.3f V, neither as a resistor (a straight line leaves %s rms and crosses zero at %+.3f V) "
                "nor with a knee this tool knows: see `curve`" % (_eng(top_i, "A"), top_v, _eng(left, "V"), zero))
    return out


COMPONENT_ZENER_OVER = 0.3      # volts: a second knee this far over a silicon junction's is not that junction again
COMPONENT_AGREE = 0.15          # two values of one resistor or one capacitor, read both ways round, differ by less


def component_both(first: dict, second: dict) -> dict:
    """What a part is from its two verdicts, as placed and turned round: {"kind", "lines"} and what the kind
    has. A part that conducts one way only is a "diode"; a silicon junction one way and a higher knee the
    other, a "zener"; a knee both ways, "knees"; and a resistor, a capacitor, nothing or a short both ways is
    that. Anything else is "two", and the two verdicts stand as they are."""
    kinds = (first["kind"], second["kind"])
    out = {"kind": "two", "lines": []}
    say = out["lines"].append

    def about(v):
        return v["lines"][0].split(", by its ")[0]
    if kinds == ("open", "open"):
        out.update(kind="open", at_least=min(first["at_least"], second["at_least"]))
        say("nothing flows either way round: an open circuit, or more than %s. Not a diode nor an LED the wrong way round"
            % _eng(out["at_least"], "ohm"))
    elif kinds == ("short", "short"):
        out.update(kind="short", at_most=max(first["at_most"], second["at_most"]))
        say("nothing across it either way round: a short circuit, or less than %s" % _eng(out["at_most"], "ohm"))
    elif kinds == ("resistor", "resistor"):
        a, b = first["ohms"], second["ohms"]
        if abs(a - b) <= COMPONENT_AGREE * max(a, b):
            out.update(kind="resistor", ohms=(a + b) / 2)
            say("a resistor of %s: %s as placed and %s turned round" % (_eng(out["ohms"], "ohm"), _eng(a, "ohm"), _eng(b, "ohm")))
        else:
            say("it conducts both ways as a resistor would, but not the same: %s as placed and %s turned round" % (_eng(a, "ohm"), _eng(b, "ohm")))
    elif "knee" in kinds and "open" in kinds:
        knee, way = (first, "as placed") if kinds[0] == "knee" else (second, "turned round")
        out.update(kind="diode", way=way, volts=knee["volts"], amperes=knee["amperes"], family=knee["family"], size=knee.get("size"))
        say("it conducts one way only, %s: %s, by its %.3f V at %s" % (way, about(knee), knee["volts"], _eng(knee["amperes"], "A")))
        out["lines"] += [line for line in knee["lines"][1:] if line.startswith("its size")]
    elif kinds == ("knee", "knee"):
        low, high = sorted((first, second), key=lambda v: v["volts"])
        way = "as placed" if high is first else "turned round"
        if low["family"] == 1 and high["volts"] - low["volts"] > COMPONENT_ZENER_OVER:
            out.update(kind="zener", way=way, volts=high["volts"], amperes=high["amperes"], forward=low["volts"])
            say("a zener diode: a silicon junction one way (%.3f V at %s) and, %s, a knee at %.3f V at %s. Its rated voltage is "
                "given at several milliamperes and is higher than that" % (low["volts"], _eng(low["amperes"], "A"), way, high["volts"],
                                                                         _eng(high["amperes"], "A")))
        else:
            out.update(kind="knees", volts=(first["volts"], second["volts"]))
            say("it conducts both ways with a knee, %.3f V at %s as placed and %.3f V at %s turned round: two junctions back to "
                "back, or a part made to conduct both ways" % (first["volts"], _eng(first["amperes"], "A"), second["volts"],
                                                               _eng(second["amperes"], "A")))
    elif kinds == ("capacitor", "capacitor"):
        a, b = first["farads"], second["farads"]
        out.update(kind="capacitor", farads=(a + b) / 2)
        say("a capacitor of %s: %s as placed and %s turned round%s" % (
            _eng(out["farads"], "F"), _eng(a, "F"), _eng(b, "F"),
            "" if abs(a - b) <= COMPONENT_AGREE * max(a, b) else ", which is not the same"))
        leaks = [("as placed", first), ("turned round", second)]
        leaks = [(way, v["leak"]) for way, v in leaks if "leak" in v]
        if len(leaks) == 1:
            out.update(leaks=leaks[0][0])
            say("it lets a steady current through %s only, as %s across it would: a capacitor with a polarity, and that is its "
                "wrong way round" % (leaks[0][0], _eng(leaks[0][1], "ohm")))
    else:
        say("it is not the same kind of thing both ways round; the two lines above are what this tells of it")
    return out


# ---- `transistor`: a part of three legs from six captures, each pair of legs both ways round
TRANSISTOR_WAYS = ("12", "21", "13", "31", "23", "32")      # the leg on the resistor's side, then the one on the ground's
# Volts between a transistor's two junctions at one current, over which the lower is taken for the collector's.
# Two captures of one junction against one --base were up to 11 mV apart in the kept halves (docs/curve.md).
TRANSISTOR_APART = 0.015


def transistor_verdict(ways: dict) -> dict:
    """What a part of three legs is, from `component_verdict` of each of its six ways: {"12": verdict, ...},
    the first digit the leg on the resistor's side (the positive one), the second the leg on the ground's.

    {"kind": "npn", "pnp", "junction" or "unknown", "lines"}; for a transistor also "base", "darlington",
    "collector" and "emitter" (None where the two junctions are too near to say) and "volts", the two
    junctions' voltages by the other leg. A bipolar transistor is two junctions with one leg in common, the
    base: the positive leg of both in an NPN, the negative one in a PNP, and nothing between the other two
    either way. In a Darlington the emitter's side is two junctions in series. In a plain transistor the
    collector's junction is the larger and reads a little lower at one current."""
    out = {"kind": "unknown", "lines": []}
    say = out["lines"].append
    knees = {way: v for way, v in ways.items() if v["kind"] == "knee"}
    rest = {way: v["kind"] for way, v in ways.items() if v["kind"] not in ("knee", "open")}
    if rest:
        say("not told: %s. A transistor has a junction or nothing between two legs" % ", ".join(
            "legs %s and %s read as %s" % (way[0], way[1], {"resistor": "a resistor", "short": "a short", "capacitor": "a capacitor"}.get(kind, "something else"))
            for way, kind in sorted(rest.items())))
        return out
    if not knees:
        say("nothing flows between any two legs either way: not a transistor as it stands, or no contact")
        return out
    if len(knees) == 1:
        (way, v), = knees.items()
        third = "".join(sorted(set("123") - set(way)))
        out.update(kind="junction", third=third)
        say("one junction only, from leg %s to leg %s (%.3f V at %s), and leg %s conducts to neither. A bipolar transistor has "
            "two: either leg %s makes no contact, or this is a diode with a leg to spare or a MOSFET's own diode" % (
                way[0], way[1], v["volts"], _eng(v["amperes"], "A"), third, third))
        return out
    shared = None
    if len(knees) == 2:
        (a, b) = sorted(knees)
        if a[0] == b[0] and a[1] != b[1]:
            shared, kind, others = a[0], "npn", (a[1], b[1])
        elif a[1] == b[1] and a[0] != b[0]:
            shared, kind, others = a[1], "pnp", (a[0], b[0])
    if shared is None:
        say("not told: it conducts with a knee %s, which is not two junctions with one leg in common" % ", ".join(
            "from leg %s to leg %s" % (way[0], way[1]) for way in sorted(knees)))
        return out
    volts = {}
    for way, v in knees.items():
        other = way[1] if kind == "npn" else way[0]
        volts[other] = (v["volts"], v["amperes"], v["family"])
    low, high = sorted(others, key=lambda leg: volts[leg][0])
    darlington = volts[high][2] == 2 and volts[low][2] == 1
    out.update(kind=kind, base=shared, darlington=darlington, volts={leg: volts[leg][0] for leg in others}, collector=None, emitter=None)
    each = ["leg %s (%.3f V at %s)" % (leg, volts[leg][0], _eng(volts[leg][1], "A")) for leg in others]
    say("%s %s transistor, its base on leg %s: junctions %s, and nothing between legs %s and %s either way" % (
        "an" if kind == "npn" else "a", kind.upper() + (" Darlington" if darlington else ""), shared,
        "from it to %s and to %s" % tuple(each) if kind == "npn" else "to it from %s and from %s" % tuple(each), others[0], others[1]))
    apart = volts[high][0] - volts[low][0]
    same_current = volts[high][1] == volts[low][1]
    if darlington:
        out.update(collector=low, emitter=high)
        say("the emitter is leg %s, behind two junctions in series, and the collector leg %s" % (high, low))
    elif same_current and apart >= TRANSISTOR_APART:
        out.update(collector=low, emitter=high)
        say("the junction to leg %s reads %.0f mV lower: the collector's is the larger of the two, so leg %s is the "
            "collector and leg %s the emitter" % (low, 1e3 * apart, low, high))
    else:
        say("which of legs %s and %s is the collector is not told: their junctions are %.0f mV apart%s, and two captures of "
            "one junction differ by up to 11 mV" % (others[0], others[1], 1e3 * apart, "" if same_current else ", read at two currents"))
    return out


def cmd_transistor(args) -> int:
    """A part of three legs: its base, whether it is NPN or PNP, and its other two legs where that can be told."""
    match = channel_match(args.base) if args.base else None
    if match and match["left"] > CURVE_REFERENCE_LEFT:
        raise LinkError("%s is not the same signal on both channels: CH2 is %s rms away from its line on CH1" % (args.base, _eng(match["left"], "V")))
    folders = {way: Path("%s_%s" % (args.prefix, way)) for way in TRANSISTOR_WAYS}
    missing = [str(f) for f in folders.values() if not f.is_dir()]
    if missing:
        raise LinkError("it takes six captures, PREFIX_12, _21, _13, _31, _23 and _32 (the leg on the resistor's side, then the one on "
                        "the ground's); not there: %s" % ", ".join(missing))
    ways = {way: component_verdict(folder, args.ohms, match) for way, folder in folders.items()}
    print("captures     six of %s_*, %s between the probes%s" % (args.prefix, _eng(args.ohms, "ohm"),
                                                               "; CH2 against itself in %s" % args.base if match else "; no --base"))
    for way in TRANSISTOR_WAYS:
        v = ways[way]
        print("leg %s to %s   %s" % (way[0], way[1], "a knee, %.3f V at %s" % (v["volts"], _eng(v["amperes"], "A")) if v["kind"] == "knee"
                                    else "nothing flows" if v["kind"] == "open" else v["lines"][0]))
    for k, line in enumerate(transistor_verdict(ways)["lines"]):
        print("%-12s %s" % ("transistor" if k == 0 else "", line))
    return 0


# ---- `gain`: a transistor's current gain, from two captures of one circuit
# The generator goes through one resistor to the base and through another to the collector, the emitter on its
# ground (an NPN); CH1 stays on the generator's end of both, and CH2 is on the base in one capture and on the
# collector in the other. At each level of CH1 the first gives the base current and the second the collector's.
# Both legs hang from the one generator, so the collector is over the base's voltage exactly while the collector's
# current times its resistor is under the base's times its own: while the gain is under the resistors' ratio.
# Over that the transistor is saturated and only a bound is given.
GAIN_CURRENTS = (100e-6, 200e-6, 500e-6, 1e-3, 2e-3, 5e-3, 10e-3)     # collector currents the gain is given at
GAIN_BASE_DROP = 0.25           # volts across the base's resistor under which no base current is read: six counts
GAIN_COLLECTOR_DROP = 0.1       # the same for the collector's resistor, as for a part's small currents
# A resistance in the emitter's own path is said when the fit gives this many ohms or more and they make this many
# volts or more at the sweep's top. On built records the fit gave -5 to +10 ohm, under 30 mV, with 0 and with 5 ohm
# there, and 14 to 20 and 43 to 48 with 20 and with 47; a BC547B of 2026-12-14 read 43 ohm and 0.25 V.
GAIN_PATH_OHMS, GAIN_PATH = 10.0, 0.06
GAIN_OFF = (0.2, 0.45)          # volts on the generator between which a silicon transistor is off and CH2 is read well


def gain_points(on_base, on_collector, base_ohms: float, collector_ohms: float, match=None, pnp: bool = False,
                probe: float = COMPONENT_PROBE_OHMS) -> tuple:
    """([{"generator", "vbe", "ib", "vce", "ic", "base_drop", "base_resistor", "collector_drop", "samples"}],
    pairs of the two captures): one for each level of CH1 that both captures have, in the order of the level.
    The two drops are the volts across each resistor that are the transistor's own doing: with an NPN, what
    CH2's megohm on the base takes through the base's resistor is left out of the first, so that no transistor
    at all gives none. "base_resistor" is all of the volts across the base's resistor.

    An NPN has its emitter on the generator's ground and each resistor from the generator to a leg. A PNP has
    its emitter on the generator and each resistor from a leg to ground, so the resistors' drops are what CH2
    reads. Voltages and currents are given positive for both.

    The megohm of CH2 is on the collector in the capture the collector's current is read from, and takes a
    part of the resistor's current there: it is taken off (an NPN) or added (a PNP). It is not on the base in
    that capture, so the base's current there is all of its resistor's, as read in the other."""
    if base_ohms <= 0 or collector_ohms <= 0:
        raise LinkError("--rb and --rc are the two resistors, to the base and to the collector, in ohms")
    first, base_pairs, _ = curve_levels(on_base, match)
    second, collector_pairs, _ = curve_levels(on_collector, match)
    at_base = {x: across for x, _, across, _ in first}
    # An NPN that is off leaves each resistor with CH2's megohm alone after it: CH2 reads the generator less what
    # its megohm drops across that resistor, 9 % behind 100 kohm and nothing behind 330 ohm. The other way about
    # is the two folders exchanged, which would read as a gain near the resistors' ratio.
    off = [(b / before, across / before) for x, before, across, _ in second
           for b in [at_base.get(x)] if b is not None and GAIN_OFF[0] <= before <= GAIN_OFF[1]]
    gap = probe / (probe + collector_ohms) - probe / (probe + base_ohms)
    if not pnp and len(off) >= 4 and abs(gap) >= 0.03:
        follows = [sum(pair[k] for pair in off) / len(off) for k in (0, 1)]
        if (follows[1] - follows[0]) * gap < 0 and abs(follows[1] - follows[0]) > abs(gap) / 2:
            raise LinkError("the two folders look exchanged: with the transistor off, from %.2f to %.2f V on the generator, CH2 "
                            "reads %.3f of it in the first and %.3f in the second, and its own megohm leaves it %.3f behind "
                            "the base's resistor and %.3f behind the collector's" % (
                                GAIN_OFF[0], GAIN_OFF[1], follows[0], follows[1], probe / (probe + base_ohms),
                                probe / (probe + collector_ohms)))
    out = []
    for x, before, across, count in second:
        if x not in at_base:
            continue
        b = at_base[x]
        if pnp:
            vbe, base_drop, vce, collector_drop = before - b, b, before - across, across
            ic, own = across / collector_ohms + across / probe, base_drop
        else:
            vbe, base_drop, vce, collector_drop = b, before - b, across, before - across
            ic, own = (before - across) / collector_ohms - across / probe, base_drop - b * base_ohms / probe
        out.append({"generator": before, "vbe": vbe, "ib": base_drop / base_ohms, "vce": vce, "ic": ic,
                    "base_drop": own, "base_resistor": base_drop, "collector_drop": collector_drop, "samples": count})
    if len(out) < CURVE_MIN_LEVELS:
        raise LinkError("the two captures share %d levels of CH1: they are not of one sweep" % len(out))
    return out, (base_pairs, collector_pairs)


def gain_at(points: list) -> list:
    """[(collector current, collector current over base current, base current, volts on the collector, volts from
    base to emitter)] at each of GAIN_CURRENTS that these points pass going up, each point taken with its two
    neighbours weighted by their samples."""
    smooth = []
    for k in range(len(points)):
        near = points[max(0, k - 1):k + 2]
        weight = sum(p["samples"] for p in near)
        smooth.append(tuple(sum(p[key] * p["samples"] for p in near) / weight for key in ("ic", "ib", "vce", "vbe")))
    at = []
    for amperes in GAIN_CURRENTS:
        found = None
        for one, two in zip(smooth, smooth[1:]):
            if one[0] < amperes <= two[0]:
                part = (amperes - one[0]) / (two[0] - one[0])
                ib, vce, vbe = (one[k] + (two[k] - one[k]) * part for k in (1, 2, 3))
                found = (amperes, amperes / ib, ib, vce, vbe)
        if found:
            at.append(found)
    return at, smooth


def gain_path(points: list, pnp: bool = False):
    """Ohms that read as being in the emitter's own path, or None. The voltage from base to emitter is fitted, over
    the levels at which a base current is read, as a constant, a junction's logarithm of the emitter's current and
    a resistance times it. The resistance is given when it is GAIN_PATH_OHMS or more and makes GAIN_PATH volts or
    more at the sweep's top.

    The gain does not go by it: both currents are read across their own resistors. The voltages printed do.

    None for a PNP. An NPN's base is read by CH2 from ground. A PNP's is the generator's reading less CH2's, and
    that difference moves with the level by what the two channels differ: a BC557B of 2026-12-16 read 0.55 to
    0.73 V from emitter to base along the sweep with 0.7 mA through its emitter, and 0.54 to 0.73 V with 2 uA,
    5 mV apart on average level by level, and the fit made 143 ohm of the first."""
    if pnp:
        return None
    read = [p for p in points if p["base_drop"] >= GAIN_BASE_DROP and p["ic"] + p["ib"] > 0]
    if len(read) < 9:
        return None
    currents = [p["ic"] + p["ib"] for p in read]
    fit = _fit3(([1.0] * len(read), [math.log(i) for i in currents], currents), [p["vbe"] for p in read])
    if fit is None or fit[2] < GAIN_PATH_OHMS or fit[2] * max(currents) < GAIN_PATH:
        return None
    return fit[2]


def gain_verdict(points: list, base_ohms: float, collector_ohms: float) -> dict:
    """What the points of gain_points say: {"kind", "lines"} and, by kind:

    "gain": "at" [(collector current, gain, base current, volts on the collector)] for each of GAIN_CURRENTS
    the transistor reaches while its collector is not under its base, "active" (the least and the most
    collector current of that stretch), "top" (the gain at its end) and "saturates" (whether the sweep goes
    on past it). "saturated": it is saturated wherever both currents are read, "over" is the collector
    current over the base current at the sweep's top, which its gain is more than, and "at least" has that same
    ratio at each of GAIN_CURRENTS reached, with how far the collector is under the base there.
    "no base": no base current is read.
    "no collector": a base current and no collector current, and "under" what the gain is less than."""
    read = [p for p in points if p["base_drop"] >= GAIN_BASE_DROP]
    top = points[-1]
    if read:
        # Over the upper half of the sweep a junction holds its voltage and its resistor takes what the generator
        # adds. The other kind of transistor, read as this one, does the opposite. The resistor's whole drop is
        # used, not the transistor's own share of it: behind a megohm CH2's own megohm takes as much again.
        upper = [p for p in points if p["generator"] >= top["generator"] / 2]
        moved = max(p["vbe"] for p in upper) - min(p["vbe"] for p in upper)
        drop = max(p["base_resistor"] for p in upper) - min(p["base_resistor"] for p in upper)
        if moved > drop:
            return {"kind": "not a base", "lines": [
                "CH2 was not on a base that conducts: over the upper half of the sweep the voltage from base to emitter "
                "moves %s and the drop across the base's resistor %s, and a junction holds its voltage while its current "
                "grows. The other kind of transistor (--pnp is for a PNP wired as one), the legs, or the two folders "
                "exchanged" % (_eng(moved, "V"), _eng(drop, "V"))]}
    if not read:
        return {"kind": "no base", "lines": [
            "no base current that this can read: %s across the base's resistor at the top of the sweep, where it takes %s. "
            "The legs, the contacts, or the other kind of transistor (--pnp is for a PNP wired as one)"
            % (_eng(max(p["base_drop"] for p in points), "V"), _eng(GAIN_BASE_DROP, "V"))]}
    both = [p for p in read if p["collector_drop"] >= GAIN_COLLECTOR_DROP]
    if not both:
        under = GAIN_COLLECTOR_DROP / collector_ohms / read[-1]["ib"]
        return {"kind": "no collector", "under": under, "lines": [
            "%s into the base at the top of the sweep and no collector current that this can read (under %s): a gain "
            "under %.0f, or the collector's leg is not the collector" % (
                _eng(read[-1]["ib"], "A"), _eng(GAIN_COLLECTOR_DROP / collector_ohms, "A"), under)]}
    active = [p for p in both if p["vce"] >= p["vbe"]]
    if len(active) < 3:
        # the last three levels of the sweep, where both drops are largest: a saturated transistor passes less
        # collector current for its base current than its gain would
        last = both[-3:]
        ic, ib = sum(p["ic"] for p in last) / len(last), sum(p["ib"] for p in last) / len(last)
        least = [(a, ratio, b, vbe - vce) for a, ratio, b, vce, vbe in gain_at(both)[0]]
        return {"kind": "saturated", "over": ic / ib, "at least": least, "lines": [
            "saturated wherever its two currents are read: the collector is under the base's voltage from %s into the "
            "base on. Its gain is over %.0f (%s through the collector for %s into the base at the sweep's top)" % (
                _eng(both[0]["ib"], "A"), ic / ib, _eng(ic, "A"), _eng(ib, "A"))] + [
            "over %.0f at %s through the collector (%s into the base, the collector %.2f V under the base)" % (ratio, _eng(a, "A"), _eng(b, "A"), under)
            for a, ratio, b, under in least] + [
            "a gain is read only while it is under the resistor to the base over the one to the collector, %.0f here: a "
            "smaller resistor to the collector, or a larger one to the base" % (base_ohms / collector_ohms)]}
    at, smooth = gain_at(active)
    at = [found[:4] for found in at]
    low, high = smooth[0], smooth[-1]
    saturates = active[-1] is not both[-1]
    lines = ["%.0f at %s through the collector (%s into the base, %.2f V on the collector)" % (g, _eng(a, "A"), _eng(b, "A"), v)
             for a, g, b, v in at]
    if not at:
        lines.append("%.0f at %s through the collector (%s into the base, %.2f V on the collector): none of the round "
                     "currents is reached" % (high[0] / high[1], _eng(high[0], "A"), _eng(high[1], "A"), high[2]))
    if saturates:
        lines.append("read from %s to %s through the collector; over that its gain is more than the resistor to the base "
                     "over the one to the collector, %.0f, and it is saturated (the collector under the base's voltage), up "
                     "to the sweep's %s. A smaller resistor to the collector reads further" % (
                         _eng(low[0], "A"), _eng(high[0], "A"), base_ohms / collector_ohms, _eng(top["ic"], "A")))
    else:
        lines.append("read from %s to %s through the collector, the top of the sweep, with %.2f V left on the collector "
                     "there: not saturated" % (_eng(low[0], "A"), _eng(high[0], "A"), active[-1]["vce"]))
    return {"kind": "gain", "at": at, "active": (low[0], high[0]), "top": high[0] / high[1], "saturates": saturates, "lines": lines}


def cmd_gain(args) -> int:
    """A transistor's current gain from two captures of one circuit, CH2 on its base and CH2 on its collector."""
    match = channel_match(args.base) if args.base else None
    if match and match["left"] > CURVE_REFERENCE_LEFT:
        raise LinkError("%s is not the same signal on both channels: CH2 is %s rms away from its line on CH1" % (args.base, _eng(match["left"], "V")))
    points, pairs = gain_points(args.on_base, args.on_collector, args.rb, args.rc, match, args.pnp)
    print("records      %d pairs with CH2 on the base in %s, %d with CH2 on the collector in %s%s" % (
        pairs[0], args.on_base, pairs[1], args.on_collector, "; CH2 against itself in %s" % args.base if match else "; no --base"))
    print("circuit      %s: %s to the base, %s to the collector; %d levels of CH1 in both captures" % (
        "a PNP, its emitter on the generator" if args.pnp else "an NPN, its emitter on ground",
        _eng(args.rb, "ohm"), _eng(args.rc, "ohm"), len(points)))
    top = points[-1]
    print("sweep        up to %.2f V on the generator; there %s into the base with %.3f V on it, %s through the collector "
          "with %.2f V on it" % (top["generator"], _eng(top["ib"], "A"), top["vbe"], _eng(top["ic"], "A"), top["vce"]))
    verdict = gain_verdict(points, args.rb, args.rc)
    for k, line in enumerate(verdict["lines"]):
        print("%-12s %s" % ("gain" if k == 0 else "", line))
    path = gain_path(points, args.pnp) if verdict["kind"] in ("gain", "saturated") else None
    if path:
        print("emitter      from base to emitter the voltage grows with the current as with %s in the emitter's own path, "
              "more than a junction's: a contact, or a lead. The gain does not go by it; the voltages above do" % _eng(path, "ohm"))
    if args.csv:
        with open(args.csv, "w", newline="") as f:
            f.write("generator,vbe,ib,vce,ic,samples\n")
            for p in points:
                f.write("%.4f,%.4f,%.9f,%.4f,%.7f,%d\n" % (p["generator"], p["vbe"], p["ib"], p["vce"], p["ic"], p["samples"]))
        print("csv          %d levels written to %s" % (len(points), args.csv))
    return 0


def cmd_component(args) -> int:
    """What kind of part is between CH2's point and ground, from records of both channels taken as for `curve`."""
    match = channel_match(args.base) if args.base else None
    if match and match["left"] > CURVE_REFERENCE_LEFT:
        raise LinkError("%s is not the same signal on both channels: CH2 is %s rms away from its line on CH1, where the two "
                        "channels on one point leave about 35 mV. Records of two captures in one folder?"
                        % (args.base, _eng(match["left"], "V")))
    found = component_verdict(args.folder, args.ohms, match)
    m, points = found["measure"], found["points"]
    print("records      %d pair%s in %s, %s a sample, %s between the probes%s" % (
        m["pairs"], "" if m["pairs"] == 1 else "s", args.folder, _eng(m["period"], "s"), _eng(args.ohms, "ohm"),
        "; CH2 against itself in %s" % args.base if match else "; the two channels taken to agree (no --base)"))
    print("generator    %.2f to %.2f V before the resistor, %s" % (
        m["generator"][0], m["generator"][1], "one tone of %s" % _eng(m["tone"], "Hz") if m["tone"] else "not one tone"))
    print("sweep        up to %.3f V across the part; up to %s through it" % (max(v for v, _, _ in points), _eng(max(i for _, i, _ in points), "A")))
    print("up and down  %s rms between the part's voltage with the sweep going up and coming down, over %d levels (%s)" % (
        _eng(m["loop"], "V"), m["loop_levels"],
        "more than %s: it remembers" % _eng(COMPONENT_LOOP, "V") if m["loop"] > COMPONENT_LOOP
        else "a part with no memory leaves under %s" % _eng(COMPONENT_LOOP, "V")))
    if not args.reverse:
        for k, line in enumerate(found["lines"]):
            print("%-12s %s" % ("component" if k == 0 else "", line))
        return 0
    turned = component_verdict(args.reverse, args.ohms, match)
    for name, verdict in (("as placed", found), ("turned round", turned)):
        for k, line in enumerate(verdict["lines"]):
            print("%-12s %s" % (name if k == 0 else "", line))
    for k, line in enumerate(component_both(found, turned)["lines"]):
        print("%-12s %s" % ("component" if k == 0 else "", line))
    return 0


# How many levels on each side the ramp's own density is averaged over. The patterns seen on the unit repeat
# every 4, 15 and 21 or 22 levels (2026-12-09), so 23 levels hold one of the longest.
LEVELS_HALF = 11
LEVELS_EDGE = 3                     # levels left out at each end beyond that: the ramp turns round there
LEVELS_JUMP, LEVELS_JUMPS_MAX = 3, 0.01     # a sample this many levels from the one before is not a slow ramp's


def level_table(records) -> dict:
    """How wide each level of a channel is, from records of a slow, smooth ramp of that channel.

    A ramp spends in a level a time in proportion to the level's width. The ramp's own density, which is
    not flat (it slows where it turns), is taken as the counts averaged over LEVELS_HALF levels on each
    side, and a level's width is its count over that: 1.0 for a level as wide as the ones around it. The
    widths add up to where each level's centre is, and a straight line through those against the levels'
    numbers leaves "off": how far, in levels, a centre is from an even scale. {level: (samples, width, off)}
    for the levels that have the whole window inside the span, the ends left out."""
    counts = Counter()
    for r in records:
        counts.update(r["levels"])
    if not counts:
        raise LinkError("no records")
    low, high = min(counts), max(counts)
    levels = list(range(low, high + 1))
    n = [counts.get(k, 0) for k in levels]
    first, last = LEVELS_HALF + LEVELS_EDGE, len(levels) - LEVELS_HALF - LEVELS_EDGE - 1
    if last - first < 2 * LEVELS_HALF:
        raise LinkError("the records cover %d levels (%d to %d) and it takes %d: a ramp over more of the screen" % (
            len(levels), low, high, 4 * LEVELS_HALF + 2 * LEVELS_EDGE + 1))
    width = {}
    for i in range(first, last + 1):
        width[levels[i]] = n[i] * (2 * LEVELS_HALF + 1) / sum(n[i - LEVELS_HALF:i + LEVELS_HALF + 1])
    centre, at = {}, 0.0
    for k in sorted(width):
        centre[k] = at + width[k] / 2
        at += width[k]
    ks = sorted(centre)
    mk, mc = sum(ks) / len(ks), sum(centre.values()) / len(ks)
    slope = sum((k - mk) * (centre[k] - mc) for k in ks) / sum((k - mk) ** 2 for k in ks)
    return {k: (counts[k], width[k], (centre[k] - mc) / slope - (k - mk)) for k in ks}


def levels_between(pairs, tables=None) -> tuple:
    """(rms in levels, samples) of what one straight line through CH1 leaves of CH2, sample by sample, in
    these pairs; with tables (CH1's, CH2's) each level first moved by its "off". Only samples on levels both
    tables have are taken."""
    xs, ys = [], []
    for one, two in pairs:
        for a, b in zip(one["levels"], two["levels"]):
            if tables is None or (a in tables[0] and b in tables[1]):
                xs.append(a + (tables[0][a][2] if tables else 0.0))
                ys.append(b + (tables[1][b][2] if tables else 0.0))
    if len(xs) < 3:
        return 0.0, len(xs)
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    return math.sqrt(sum((y - my - slope * (x - mx)) ** 2 for x, y in zip(xs, ys)) / len(xs)), len(xs)


# A crossing counts once the samples have been this part of the record's span under the middle level: a
# sample or two of noise around the level make no second crossing.
FREQUENCY_BAND = 0.1
# Under this many levels from the lowest sample to the highest a record is taken to hold no signal.
FREQUENCY_SPAN_MIN = 8
# A record whose periods differ by more than this part of their mean is not one frequency: it is not counted.
FREQUENCY_SPREAD_MAX = 0.2


def record_frequency(levels, sample_period: float):
    """The frequency of a record from its own samples: (hertz, whole periods counted, how far the longest
    period is from the shortest as a part of their mean), or None with fewer than three rising crossings of
    the middle level, two periods. Each crossing is placed between its two samples by a straight line, and
    the periods are counted from the first crossing to the last, so the answer is not held to a period of
    whole samples as the one stock shows is (1250 / n Hz at 20 ms per division, 2026-12-04)."""
    low, high = min(levels), max(levels)
    if high - low < FREQUENCY_SPAN_MIN:
        return None
    middle, under = (low + high) / 2.0, (low + high) / 2.0 - FREQUENCY_BAND * (high - low)
    armed, crossings = False, []
    for i in range(1, len(levels)):
        a, b = levels[i - 1], levels[i]
        if a < under:
            armed = True
        if armed and a < middle <= b:
            crossings.append(i - 1 + (middle - a) / (b - a))
            armed = False
    if len(crossings) < 3:
        return None
    each = [b - a for a, b in zip(crossings, crossings[1:])]
    mean = (crossings[-1] - crossings[0]) / len(each)
    return 1.0 / (mean * sample_period), len(each), (max(each) - min(each)) / mean


def cmd_frequency(args) -> int:
    """The frequency of each channel from records saved by `scope`, counted on the samples."""
    names = sorted((n for n in Path(args.folder).glob("scope_*_ch?_t*") if n.suffix in (".bin", ".hex")),
                   key=lambda n: (int(n.stem.rsplit("_t", 1)[1]), n.name))
    records = [read_scope_record(n) for n in names]
    if not records:
        raise LinkError("no records saved by `scope` in %s" % args.folder)
    period = records[0]["settings"]["sample_period"]
    print("records      %d in %s, %s a sample, %s each" % (len(records), args.folder, _eng(period, "s"),
                                                         _eng(period * len(records[0]["levels"]), "s")))
    found = 0
    for ch in (0, 1):
        all_ = [record_frequency(r["levels"], r["settings"]["sample_period"]) for r in records if r["channel"] == ch]
        if not all_:
            continue
        got = [f for f in all_ if f is not None and f[2] <= FREQUENCY_SPREAD_MAX]
        uneven = sum(1 for f in all_ if f is not None and f[2] > FREQUENCY_SPREAD_MAX)
        if not got:
            print("CH%d          no frequency: of its %d records, %d have periods that differ by more than %d %% and %d have "
                  "no two whole periods" % (ch + 1, len(all_), uneven, round(100 * FREQUENCY_SPREAD_MAX), len(all_) - uneven))
            continue
        found += 1
        hz = [f[0] for f in got]
        mean = sum(hz) / len(hz)
        print("CH%d          %.5g Hz: the mean of %d records of %d, from %.5g to %.5g Hz, %d to %d periods in each"
              % (ch + 1, mean, len(hz), len(all_), min(hz), max(hz), min(f[1] for f in got), max(f[1] for f in got)))
        print("             one sample more or less in a period is %.3g Hz there" % (mean * mean * period))
    return 0 if found else 1


def cmd_levels(args) -> int:
    """How wide each level of the records is: `scope` records of a slow, smooth ramp on the channels."""
    names = sorted((n for n in Path(args.folder).glob("scope_*_ch?_t*") if n.suffix in (".bin", ".hex")),
                   key=lambda n: (int(n.stem.rsplit("_t", 1)[1]), n.name))
    records = [read_scope_record(n) for n in names]
    if not records:
        raise LinkError("no records saved by `scope` in %s" % args.folder)
    s = records[0]["settings"]
    by = [[r for r in records if r["channel"] == ch] for ch in (0, 1)]
    print("records      %d of CH1 and %d of CH2 in %s, %s a sample" % (len(by[0]), len(by[1]), args.folder, _eng(s["sample_period"], "s")))
    rows, tables = [], [None, None]
    for ch in (0, 1):
        if not by[ch]:
            continue
        total = sum(len(r["levels"]) for r in by[ch])
        jumps = sum(1 for r in by[ch] for a, b in zip(r["levels"], r["levels"][1:]) if abs(a - b) > LEVELS_JUMP)
        if jumps > LEVELS_JUMPS_MAX * total:
            raise LinkError("CH%d moves more than %d levels from one sample to the next in %.1f %% of them: this takes a slow, "
                            "smooth ramp (a triangle of a few hertz after a resistor and a capacitor), not a signal with steps" % (
                                ch + 1, LEVELS_JUMP, 100.0 * jumps / total))
        table = tables[ch] = level_table(by[ch])
        count = by[ch][0]["settings"]["channels"][ch]["volts_per_div"] / COUNTS_PER_DIV
        ks = sorted(table)
        widths, offs = [table[k][1] for k in ks], [table[k][2] for k in ks]
        rms = math.sqrt(sum(v * v for v in offs) / len(offs))
        print("CH%d          %d samples at %s per division; levels %d to %d measured, the %d at each end of what the ramp covers left out" % (
            ch + 1, total, _eng(count * COUNTS_PER_DIV, "V"), ks[0], ks[-1], LEVELS_HALF + LEVELS_EDGE))
        print("  widths     %.2f to %.2f of the levels around; %d of the %d under 0.70 and %d over 1.50" % (
            min(widths), max(widths), sum(1 for w in widths if w < 0.7), len(ks), sum(1 for w in widths if w > 1.5)))
        print("  centres    as far as %.2f levels (%s) from an even scale, %.2f rms (%s)" % (
            max(abs(v) for v in offs), _eng(max(abs(v) for v in offs) * count, "V"), rms, _eng(rms * count, "V")))
        if len(by[ch]) >= 4:
            a, b = level_table(by[ch][0::2]), level_table(by[ch][1::2])
            both = sorted(set(a) & set(b))
            print("  repeat     every other record against the rest: the centres differ by %.2f levels rms, %.2f at most" % (
                math.sqrt(sum((a[k][2] - b[k][2]) ** 2 for k in both) / len(both)), max(abs(a[k][2] - b[k][2]) for k in both)))
        rows += [(ch + 1, k) + table[k] for k in ks]
    pairs = record_pairs(args.folder)
    if len(pairs) >= 4:
        made = (level_table([p[0] for p in pairs[0::2]]), level_table([p[1] for p in pairs[0::2]]))
        count = pairs[0][1]["settings"]["channels"][1]["volts_per_div"] / COUNTS_PER_DIV
        # the same samples both ways: those on levels both tables have
        kept = [({"levels": bytes(a for a, b in zip(o["levels"], w["levels"]) if a in made[0] and b in made[1])},
                 {"levels": bytes(b for a, b in zip(o["levels"], w["levels"]) if a in made[0] and b in made[1])}) for o, w in pairs[1::2]]
        plain, n = levels_between(kept)
        moved, n = levels_between(kept, made)
        print("together     CH2 against one line through CH1, sample by sample in every other pair (%d samples): %.3f levels rms (%s) "
              "as recorded, %.3f (%s) with each level moved to its centre by the tables of the other pairs" % (
                  n, plain, _eng(plain * count, "V"), moved, _eng(moved * count, "V")))
    if args.csv:
        with open(args.csv, "w") as out:
            out.write("channel,level,samples,width,off_levels\n")
            for ch, k, samples, width, off in rows:
                out.write("%d,%d,%d,%.4f,%.4f\n" % (ch, k, samples, width, off))
        print("csv          %d levels written to %s" % (len(rows), args.csv))
    return 0


def cmd_response(args) -> int:
    """CH2 over CH1 at each tone of a multitone, from a folder of records saved by `scope`."""
    orders = sorted({int(x) for x in args.orders.split(",")})
    ratios, period, tuned = response_ratios(args.folder, args.f0, orders)
    base = None
    if args.base:
        b, base_period, _ = response_ratios(args.base, args.f0, orders)
        if abs(base_period - period) > 1e-12:
            raise LinkError("--base was taken at another time base: it must be the one of the measurement")
        base = {k: sum(r[k] for r in b) / len(b) for k in orders}
    found = sum(tuned) / len(tuned)             # the frequencies printed and fitted are multiples of this one
    digits = max(3, 4 - int(math.floor(math.log10(found))))
    print("records      %d pairs in %s, %s a sample, fundamental %.*f to %.*f Hz" % (
        len(ratios), args.folder, _eng(period, "s"), digits, min(tuned), digits, max(tuned)))
    if base:
        print("reference    divided by CH2/CH1 of %s, the same signal on both channels" % args.base)
    for image_of, on in table_images(orders, args.f0, period):
        print("warning      the table's steps put an image of tone %d on tone %d at this time base" % (image_of, on))
    print("     Hz     gain  (lowest..highest)        dB    phase")
    means = []
    for k in orders:
        each = [r[k] / base[k] if base else r[k] for r in ratios]
        mean = sum(each) / len(each)
        means.append(mean)
        gains = [abs(x) for x in each]
        print("%7.*f   %.4f  (%.4f..%.4f)   %+7.2f  %+7.2f deg" % (
            1 if found >= 10 else 2,
            k * found, abs(mean), min(gains), max(gains), 20 * math.log10(abs(mean)), math.degrees(cmath.phase(mean))))
    if args.lowpass:
        fit = lowpass_fit([k * found for k in orders], means, args.lowpass)
        for name in ("ideal", "lossy"):
            f = fit[name]
            print("low-pass     %s, %s: %s%s, corner %s, rms difference %.4f" % (
                _eng(args.lowpass, "ohm"), name, _eng(f["farads"], "F"),
                ", loss tangent %.3f" % f["tan_delta"] if name == "lossy" else "",
                _eng(1 / (2 * math.pi * args.lowpass * f["farads"]), "Hz"), f["rms"]))
    return 0


def _eng(value: float, unit: str) -> str:
    """1234.5 -> '1.23k', 0.0002 -> '200u' (three significant figures) followed by the unit."""
    if value == 0:
        return "0" + unit
    for scale, prefix in ((1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"), (1e-6, "u"), (1e-9, "n")):
        if abs(value) >= scale * 0.9995:
            return "%.3g%s%s" % (value / scale, prefix, unit)
    return "%.3g%s" % (value, unit)


def wave_stored(samples, amplitude: int) -> list:
    """What the instrument stores for these samples (0..4094) at an amplitude in tenths of a volt:
    stock's own scaling, sample * amplitude / 33 + 20, which the patch applies."""
    amplitude = min(amplitude, WAVE_AMPLITUDE_MAX)
    return [min(v, WAVE_FULL_SCALE) * amplitude // 33 + 20 for v in samples]


def wave_normalise(values) -> list:
    """Any 100 numbers as samples: the lowest becomes 0 and the highest 4094. A flat list stays at
    mid scale."""
    values = [float(v) for v in values]
    if len(values) != WAVE_POINTS:
        raise LinkError("a waveform is %d points, got %d" % (WAVE_POINTS, len(values)))
    if any(math.isnan(v) or math.isinf(v) for v in values):
        raise LinkError("a waveform cannot hold NaN or infinity")
    lo, hi = min(values), max(values)
    if hi == lo:
        return [WAVE_FULL_SCALE // 2] * WAVE_POINTS
    return [int(round((v - lo) / (hi - lo) * WAVE_FULL_SCALE)) for v in values]


def wave_resample(values, points: int = WAVE_POINTS) -> list:
    """One period given as any number of points (two at least), as `points` of them, by linear
    interpolation around the period: the last point is followed by the first."""
    values = [float(v) for v in values]
    n = len(values)
    if n < 2:
        raise LinkError("a waveform needs two points at least")
    if n == points:
        return values
    out = []
    for i in range(points):
        x = i * n / points
        k = int(x)
        out.append(values[k % n] + (values[(k + 1) % n] - values[k % n]) * (x - k))
    return out


def parse_wave_text(text: str) -> list:
    """Numbers from a text file: one per line or separated by commas, semicolons or spaces. `#`
    starts a comment. A line that begins with a word (a CSV header) is skipped."""
    values = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or re.match(r"[A-Za-z_]", line):
            continue
        for tok in re.split(r"[;,\s]+", line):
            if tok:
                try:
                    values.append(float(tok))
                except ValueError:
                    raise LinkError("not a number in the waveform file: %r" % tok) from None
    return values


def parse_harmonics(text: str) -> list:
    """`1:1,3:0.33,5:0.2` or `1:1:0,2:0.5:90` -> [(order, amplitude, phase in degrees)]."""
    out = []
    for item in text.split(","):
        parts = item.strip().split(":")
        try:
            order, level = int(parts[0]), float(parts[1])
            phase = float(parts[2]) if len(parts) > 2 else 0.0
        except (ValueError, IndexError):
            raise LinkError("a harmonic is ORDER:LEVEL or ORDER:LEVEL:DEGREES, got %r" % item) from None
        if not 1 <= order <= WAVE_POINTS // 4 or len(parts) > 3:
            raise LinkError("harmonic order %d: 1 to %d fit in %d points" % (order, WAVE_POINTS // 4, WAVE_POINTS))
        out.append((order, level, phase))
    return out


def wave_shape(name: str, duty: float = 50.0, harmonics=None) -> list:
    """One period of a named shape as 100 samples (0..4094). `duty` is the high part of `pulse`
    and the rising part of `triangle`, in percent."""
    n = WAVE_POINTS
    d = min(max(duty, 1.0), 99.0) / 100.0
    t = [i / n for i in range(n)]
    if name == "sine":
        v = [math.sin(2 * math.pi * x) for x in t]
    elif name == "triangle":
        v = [x / d if x < d else (1 - x) / (1 - d) for x in t]
    elif name == "ramp":
        v = t
    elif name == "ramp-down":
        v = [1 - x for x in t]
    elif name == "pulse":
        v = [1.0 if x < d else 0.0 for x in t]
    elif name == "sinc":
        v = [1.0 if x == 0.5 else math.sin(12 * math.pi * (x - 0.5)) / (12 * math.pi * (x - 0.5)) for x in t]
    elif name == "gauss":
        v = [math.exp(-((x - 0.5) / 0.12) ** 2) for x in t]
    elif name == "exp-decay":
        v = [math.exp(-5 * x) for x in t]
    elif name == "exp-rise":
        v = [1 - math.exp(-5 * x) for x in t]
    elif name == "half-sine":
        v = [max(0.0, math.sin(2 * math.pi * x)) for x in t]
    elif name == "abs-sine":
        v = [abs(math.sin(2 * math.pi * x)) for x in t]
    elif name == "stairs":
        v = [int(x * 8) / 7 for x in t]
    elif name == "burst":
        v = [math.sin(2 * math.pi * 10 * x) if x < 0.5 else 0.0 for x in t]
    elif name == "am":
        v = [(1 + 0.8 * math.sin(2 * math.pi * x)) * math.sin(2 * math.pi * 10 * x) for x in t]
    elif name == "harmonics":
        if not harmonics:
            raise LinkError("harmonics needs --harmonics, for instance 1:1,3:0.33,5:0.2")
        v = [sum(a * math.sin(2 * math.pi * k * x + math.radians(ph)) for k, a, ph in harmonics) for x in t]
    else:
        raise LinkError("unknown shape %r: one of %s" % (name, ", ".join(WAVE_SHAPES)))
    return wave_normalise(v)


WAVE_SHAPES = ("sine", "triangle", "ramp", "ramp-down", "pulse", "sinc", "gauss", "exp-decay", "exp-rise",
               "half-sine", "abs-sine", "stairs", "burst", "am", "harmonics")


class HidTransport:
    """64-byte reports over hidapi."""

    def __init__(self, vid: int = VID, pid: int = PID):
        try:
            import hid
        except ImportError as e:
            raise LinkError("hidapi bindings missing: python -m pip install hidapi") from e
        found = hid.enumerate(vid, pid)
        if not found:
            raise LinkError("no %04x:%04x device. Is the instrument in a measurement mode, with "
                            "USB Sharing off, and has it had a few seconds since the last mode change?" % (vid, pid))
        self.serial = found[0].get("serial_number") or ""
        self.dev = hid.device()
        self.dev.open_path(found[0]["path"])

    def write(self, report: bytes) -> None:
        # hidapi wants the report id first; this device has none, so it is 0.
        if self.dev.write(b"\x00" + report) < 0:
            raise LinkError("write failed: %s" % self.dev.error())

    def read(self, timeout_ms: int) -> bytes | None:
        data = bytes(self.dev.read(REPORT_LEN, timeout_ms))
        return data if len(data) == REPORT_LEN else None

    def close(self) -> None:
        self.dev.close()

    def reopen(self, seconds: float) -> None:
        """Close and open again, waiting up to `seconds` for the device to come back: stock takes
        the bus away at every change of mode and the link takes it again a second later."""
        try:
            self.dev.close()
        except OSError:
            pass
        import hid
        deadline = time.monotonic() + seconds
        while True:
            time.sleep(0.25)
            found = hid.enumerate(VID, PID)
            if found:
                try:
                    self.dev = hid.device()
                    self.dev.open_path(found[0]["path"])
                    return
                except OSError:
                    pass
            if time.monotonic() > deadline:
                raise LinkError("the instrument did not come back within %.0f s of the order" % seconds)


class Link:
    def __init__(self, transport, on_event=None):
        self.t = transport
        self.seq = 0
        self.held = 0
        self.on_event = on_event

    def _request(self, cmd: int, length: int = 0, addr: int = 0, timeout_ms: int = 1000, data: bytes = b"",
                 flag: int = 0) -> bytes:
        self.seq = (self.seq + 1) & 0xFF
        rq = bytes([cmd, self.seq, length, flag]) + struct.pack("<I", addr) + data
        if len(rq) > REPORT_LEN:
            raise LinkError("request does not fit in a report")
        self.t.write(rq + bytes(REPORT_LEN - len(rq)))
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            rs = self.t.read(timeout_ms)
            if rs is None:
                raise LinkError("no response within %d ms" % timeout_ms)
            if rs[0] in EVENTS:                     # events may arrive ahead of the response
                if self.on_event:
                    self.on_event(rs)
                if time.monotonic() > deadline:
                    raise LinkError("no response within %d ms (only events)" % timeout_ms)
                continue
            break
        if rs[0] != (cmd | 0x80) or rs[1] != self.seq:
            raise LinkError("out-of-step response: %s" % rs[:8].hex())
        if rs[2] != 0:
            raise LinkError("device refused (%s) at 0x%08X" % (STATUS.get(rs[2], rs[2]), addr))
        if struct.unpack_from("<I", rs, 4)[0] != addr:
            raise LinkError("response is for another address")
        return rs[8:8 + rs[3]]

    def info(self) -> dict:
        p = self._request(CMD_INFO)
        if len(p) < 24 or p[:8] != b"2C53LINK":
            raise LinkError("not a stock-link device: %s" % p.hex())
        ticks, links, requests = struct.unpack_from("<III", p, 12)
        d = {"protocol": p[8], "patch": p[9], "mode": p[10], "stream": p[11],
             "ticks": ticks, "links": links, "requests": requests}
        if len(p) >= 36:
            d["meter_frames"], d["scope_records"], d["scope_skipped"] = struct.unpack_from("<III", p, 24)
        d["features"] = p[36] if len(p) >= 37 else 0
        d["features2"] = p[39] if len(p) >= 40 else 0
        # patch 5: how many entries the image added to the generator's menu, which of them (if any)
        # plays what `wave` sent, and where the pointers to their names are
        d["menu_count"], d["menu_usb_index"] = (p[37], p[38]) if len(p) >= 44 else (0, 0)
        d["menu_names_addr"] = struct.unpack_from("<I", p, 40)[0] if len(p) >= 44 else 0
        # an image with --key-watch or --generator-off-at-start: which of the two, and the MCU's flash size register
        d["features3"], d["flash_kb"] = (p[44], struct.unpack_from("<H", p, 46)[0]) if len(p) >= 48 else (0, 0)
        return d

    def menu_names(self, info: dict) -> dict:
        """{index: label} of the entries the image added to the generator's menu, read from the image."""
        names = {}
        if not info.get("features", 0) & FEATURE_MENU or not info.get("menu_count"):
            return names
        pointers = struct.unpack("<%dI" % info["menu_count"], self.read(info["menu_names_addr"], 4 * info["menu_count"]))
        for k, at in enumerate(pointers):
            text = self.read(at, 24)
            names[STOCK_WAVEFORMS + k] = text.split(b"\0", 1)[0].decode("ascii", "replace")
        return names

    def read(self, addr: int, length: int, progress=None) -> bytes:
        out = bytearray()
        while len(out) < length:
            n = min(PAYLOAD_MAX, length - len(out))
            chunk = self._request(CMD_READ, n, addr + len(out))
            if len(chunk) != n:
                raise LinkError("short read at 0x%08X" % (addr + len(out)))
            out += chunk
            if progress:
                progress(len(out), length)
        return bytes(out)

    def read_twice(self, addr: int, length: int, progress=None) -> bytes:
        """Read a region two times and insist on identical data."""
        a = self.read(addr, length, progress)
        b = self.read(addr, length, progress)
        if a != b:
            raise LinkError("two reads of 0x%08X differ: not saving anything" % addr)
        return a

    def stream(self, mask: int) -> int:
        """Subscribe to these streams and to no others; 0 ends every subscription. What `hold` asked for is
        kept while a stream is subscribed and ends with the last."""
        p = self._request(CMD_STREAM, (mask | self.held) if mask else 0)
        if not mask:
            self.held = 0
        return p[0]

    def hold(self) -> bool:
        """Ask the link to stay on the bus on the screen where the mode is chosen (patch 7) and while one of the
        oscilloscope's panels or its menu is up (patch 8: patch 7 leaves the bus there). Up to patch 6, and for
        a host that does not ask, it leaves the bus in both. False if this link cannot. It lasts until
        `stream(0)` or the end of the session."""
        if not self.info().get("features", 0) & FEATURE_HOLD:
            return False
        self.held = STREAM_HOLD
        self._request(CMD_STREAM, STREAM_HOLD)
        return True

    def wave(self, samples) -> dict:
        """Store one period (100 samples, 0..4094) in the generator's table. Returns the amplitude
        the instrument scaled them by (tenths of a volt) and the waveform stock will go back to."""
        samples = [int(v) for v in samples]
        if len(samples) != WAVE_POINTS or min(samples) < 0 or max(samples) > WAVE_FULL_SCALE:
            raise LinkError("a waveform is %d samples from 0 to %d" % (WAVE_POINTS, WAVE_FULL_SCALE))
        seen = set()
        for first in range(0, WAVE_POINTS, WAVE_CHUNK):
            part = samples[first:first + WAVE_CHUNK]
            p = self._request(CMD_WAVE, len(part), first, data=struct.pack("<%dH" % len(part), *part))
            if len(p) != 2:
                raise LinkError("unexpected answer to a waveform request")
            seen.add((p[0], p[1]))
        if len(seen) != 1:
            raise LinkError("the amplitude or the waveform was changed on the instrument while the table was "
                            "being written: write it again")
        amplitude, waveform = seen.pop()
        return {"amplitude": amplitude, "waveform_index": waveform}

    def freq(self, hertz: int) -> dict:
        """Set the generator's frequency in whole hertz (patch 7). Returns the divider and the period the
        timer was given (or would be: "on" says whether the output is on) and the frequency they make."""
        hertz = int(hertz)
        if not FREQ_MIN <= hertz <= FREQ_MAX:
            raise LinkError("the generator takes %d to %d Hz" % (FREQ_MIN, FREQ_MAX))
        p = self._request(CMD_FREQ, 0, hertz)
        if len(p) != 6:
            raise LinkError("unexpected answer to a frequency request")
        divider, period = struct.unpack_from("<I", p, 0)[0], p[4]
        return {"divider": divider, "period": period, "on": bool(p[5]),
                "hertz": GENERATOR_CLOCK / ((divider + 1) * (period + 1)) / WAVE_POINTS}

    def key(self, code: int = 0, flag: int = 0) -> dict:
        """Order a key (patch 9, --key-orders), or with 0 ask how the last order ended. The answer is
        about the order "seq": its code, how it stands (KEY_*), the mode at the time of the answer
        and how many orders the instrument's scan has sent so far: since the link's state was set
        up, which is not at every power-on (the RAM can keep it through a power-off)."""
        p = self._request(CMD_KEY, int(code), KEY_WORD, flag=flag)
        if len(p) not in (16, 20, 46):
            raise LinkError("unexpected answer to a key request")
        dc, ac = struct.unpack_from("<HH", p, 8)
        # an image with --calibration-twice or --boxes-reset adds four bytes: the mode a long press
        # of AUTO is waiting for its second in (0: none), how many were kept back and let through,
        # and how many times the boxes were emptied, each since the state was set up and up to 255
        gate = {"cal_waiting": p[16], "cal_kept": p[17], "cal_let": p[18], "boxes": p[19]} if len(p) >= 20 else {}
        # an image with --key-watch adds 26: whether a host's lock on the keyboard stands, how many keys were
        # dropped under one, and how many times the scan found each code on the keyboard, each up to 255
        if len(p) == 46:
            gate.update(locked=bool(p[20]), dropped=p[21], seen=list(p[22:46]))
        # the multimeter's two looks: seconds each still counts for (0: none), the voltage function
        # being watched (1 DC, 2 AC, 0 none), and of the run under 1 V it is in: scans, frames of the
        # meter chip in them, and scans since the last frame
        return {"seq": p[0], "result": p[1], "code": p[2], "mode": p[3], "sent": struct.unpack_from("<I", p, 4)[0],
                "look_dc": dc / 100.0, "look_ac": ac / 100.0, "watching": p[12], "run": p[13], "frames": p[14], "idle": p[15],
                **gate}

    def events(self, timeout_ms: int = 500):
        """Yield event reports until the transport stays silent for timeout_ms."""
        while True:
            rs = self.t.read(timeout_ms)
            if rs is None:
                return
            if rs[0] in EVENTS:
                yield rs


class Drain:
    """A transport read in a thread of its own, into a queue without a limit.

    hidapi keeps the reports nobody has read yet in a queue of 30 and drops the oldest when one more comes
    (64 on Windows). The oscilloscope's stream is a report every millisecond in bursts of 40, so a reader
    that is away for 30 ms -- saving a file, say -- loses the start of a record. This takes the reports out
    of hidapi's queue as they come; `read` gives them in order, and `write` goes straight through."""
    POLL_MS = 20

    def __init__(self, transport):
        self.t, self.queue, self.cond = transport, deque(), threading.Condition()
        self.stopping, self.error, self.most = False, None, 0
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            while not self.stopping:
                rs = self.t.read(self.POLL_MS)
                if rs is None:
                    time.sleep(0.001)                   # a stand-in transport answers at once: do not spin
                    continue
                with self.cond:
                    self.queue.append(rs)
                    self.most = max(self.most, len(self.queue))
                    self.cond.notify()
        except Exception as e:                          # noqa: BLE001 -- handed to the reader, whatever it is
            with self.cond:
                self.error = e
                self.cond.notify()

    def read(self, timeout_ms: int):
        deadline = time.monotonic() + timeout_ms / 1000.0
        with self.cond:
            while not self.queue:
                if self.error is not None:
                    raise self.error
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                self.cond.wait(left)
            return self.queue.popleft()

    def write(self, report: bytes) -> None:
        self.t.write(report)

    def close(self):
        """Stop the thread and give the transport back; what is still queued is dropped."""
        self.stopping = True
        self.thread.join(1.0)
        return self.t


class ScopeAssembler:
    """Rebuilds 1024-sample records from header + data events. A record of which a report is missing is not
    given, and what did arrive of it is kept for `lost`."""

    def __init__(self):
        self.partial = {}
        self.turns = {}         # channel: (the last 8-bit number seen, how many times the numbers have gone round)
        self.pieces = {}        # (channel, number counted on past 255): what arrived of a record not completed
        self.done = {}          # channel: the numbers of the records given, counted on past 255

    def _number(self, ch: int, seq: int) -> int:
        """The record's 8-bit number counted on past 255: records of a channel arrive in order."""
        last, turns = self.turns.get(ch, (seq, 0))
        if seq < last - 128:
            turns += 1
        elif seq > last + 128:                          # a straggler from before the numbers went round
            return (turns - 1) * 256 + seq
        self.turns[ch] = (seq, turns)
        return turns * 256 + seq

    def feed(self, rs: bytes):
        ch, seq = rs[2], rs[1]
        key = (ch, self._number(ch, seq))
        if rs[0] == EVT_SCOPE_HEADER:
            self.partial[ch] = {"channel": ch, "seq": seq, "tick": struct.unpack_from("<I", rs, 4)[0],
                                "state": rs[8:8 + rs[3]], "data": bytearray()}
            self.pieces[key] = {"header": True, "bytes": 0, "first": None, "hole": None}
            return None
        rec = self.partial.get(ch)
        off = struct.unpack_from("<I", rs, 4)[0]
        piece = self.pieces.setdefault(key, {"header": False, "bytes": 0, "first": off, "hole": None})
        piece["bytes"] += rs[3]
        if rec is None or rec["seq"] != seq or off != len(rec["data"]):
            if rec is not None and rec["seq"] == seq and piece["hole"] is None:
                piece["hole"] = len(rec["data"])        # the report that should have come here did not
            self.partial.pop(ch, None)                  # lost a report: wait for the next header
            return None
        rec["data"] += rs[8:8 + rs[3]]
        if len(rec["data"]) < SCOPE_RECORD_LEN:
            return None
        del self.partial[ch]
        del self.pieces[key]
        self.done.setdefault(ch, []).append(key[1])
        rec["data"] = bytes(rec["data"])
        return rec

    def lost(self) -> list:
        """One line for each record that is missing between the first and the last given of its channel: its
        number, as the records' lines have it, and what arrived of it."""
        out = []
        for ch in sorted(self.done):
            numbers = self.done[ch]
            for n in sorted(set(range(numbers[0], numbers[-1] + 1)) - set(numbers)):
                piece = self.pieces.get((ch, n))
                if piece is None:
                    what = "none of its reports arrived"
                elif piece["header"]:
                    what = "its header and %d of its %d bytes arrived%s" % (
                        piece["bytes"], SCOPE_RECORD_LEN,
                        "" if piece["hole"] is None else "; the report at byte %d did not" % piece["hole"])
                else:
                    what = "%d of its %d bytes arrived, from byte %d on, without its header" % (
                        piece["bytes"], SCOPE_RECORD_LEN, piece["first"])
                out.append("CH%d %d: %s" % (ch + 1, n & 0xFF, what))
        return out


def _progress(done: int, total: int) -> None:
    if not sys.stderr.isatty():
        return
    if done == total or done % (PAYLOAD_MAX * 64) == 0:
        sys.stderr.write("\r  %d / %d bytes" % (done, total))
        if done == total:
            sys.stderr.write("\n")
        sys.stderr.flush()


def cmd_info(link: Link, args) -> int:
    i = link.info()
    print("stock-link   protocol %d, patch %d" % (i["protocol"], i["patch"]))
    print("system mode  %d (%s)" % (i["mode"], MODES.get(i["mode"], "unknown")))
    print("uptime       %.1f s" % (i["ticks"] / 1000.0))
    print("link count   %d, requests %d" % (i["links"], i["requests"]))
    if "meter_frames" in i:
        print("seen         %d meter frames, %d scope records (%d skipped)"
              % (i["meter_frames"], i["scope_records"], i["scope_skipped"]))
    print("status       %s" % ("streamed (subscribe with bit 2)" if i["features"] & FEATURE_STATUS
                               else "not streamed by this patch: read on request"))
    print("waveforms    %s" % ("the generator's table can be written (wave)" if i["features"] & FEATURE_WAVE
                               else "not with this patch: the link is read-only"))
    print("frequency    %s" % ("the generator's frequency can be set (freq)" if i["features"] & FEATURE_FREQ
                               else "not with this patch: it takes patch 7"))
    if i["features"] & FEATURE_HOLD:
        print("hold         a host that asks keeps the link on the screen of the modes%s"
              % (" and under the oscilloscope's panels and its menu" if i["patch"] >= PATCH_HOLDS_PANELS
                 else "; under the oscilloscope's panels and its menu it takes patch %d" % PATCH_HOLDS_PANELS))
    if i["features"] & FEATURE_GEN_SHOWN:
        print("screen       the generator's shows the frequency played where it is not the one set")
    if i["features"] & FEATURE_KEYS:
        print("keys         a host can order one of a short list of keys, by mode (press)")
    if i.get("features2", 0) & FEATURE2_CAL_TWICE:
        print("keys         AUTO held starts the oscilloscope's calibration only when held a second time within %d s"
              % ((i["features2"] >> 4) or 3))
    if i.get("features2", 0) & FEATURE2_BOXES:
        print("keys         SAVE in the multimeter empties its MAX, MEAN and MIN boxes, and so does `boxes`")
    if i.get("features2", 0) & FEATURE2_PANELS:
        print("keys         a second list: CH1, CH2 and TRIGGER and the inside of their panels, the generator's output (press)")
    if i.get("features2", 0) & FEATURE2_MENU:
        print("keys         a third list: MENU and PRM in the oscilloscope, its menu and all its panels, PRM in the multimeter's "
              "DC volts and resistance (press, probe, coupling, fft)")
    if i.get("features3", 0) & FEATURE3_WATCH:
        print("keys         the keyboard's keys are counted by code (keyboard), and a host can have them dropped while it works, "
              "all but the power key (lock)")
    if i.get("features3", 0) & FEATURE3_RESET:
        print("keys         in Settings, Factory Reset's first option resets only when the blue key is pressed a second time, "
              "the next key and within %d s" % ((i["features2"] >> 4) or 3))
    if i.get("features3", 0) & FEATURE3_GEN_OFF:
        print("generator    its output starts off at every power-on, whatever it was at power-off")
    if i.get("features3", 0) & FEATURE3_TREND:
        print("screen       the multimeter's: up puts a graph of the last readings where the three boxes are, up again makes it "
              "slower, down brings the boxes back (trend)%s"
              % ("; the two keys go as orders too (press up, press down)" if i["features3"] & FEATURE3_TREND_KEYS else ""))
    if i.get("features3", 0):
        print("flash        %d KB by the MCU's own register: an application of up to %d bytes" % (i["flash_kb"], i["flash_kb"] * 1024 - 0x7000))
    if i["features"] & FEATURE_AC_NOTE:
        print("screen       AC volts: the frequency in orange from 1000 Hz up, \"? Hz\" for stock's \"0 Hz\" beside a reading")
    for index, label in link.menu_names(i).items():
        print("menu         entry %d of the generator's list: %s%s" % (
            index + 1, label, " (plays what `wave` sent last)" if index == i["menu_usb_index"] else ""))
    return 0


def wave_text_plot(stored: list, rows: int = 8, cols: int = 50) -> list:
    """A small picture of one period, for the terminal."""
    lo, hi = min(stored), max(stored)
    span = max(hi - lo, 1)
    picked = [stored[i * len(stored) // cols] for i in range(cols)]
    level = [min(rows - 1, (v - lo) * rows // span) for v in picked]
    return ["  " + "".join("#" if level[c] == r else " " for c in range(cols)).rstrip() for r in range(rows - 1, -1, -1)]


def cmd_wave(link: Link, args) -> int:
    info = link.info()
    added = link.menu_names(info)
    if args.show:
        table = list(struct.unpack("<%dH" % WAVE_POINTS, link.read(WAVE_ADDR, 2 * WAVE_POINTS)))
        g = decode_generator(link.read(GENERATOR_ADDR, GENERATOR_LEN))
        print("generator    %s, %d Hz, amplitude %.1f V" % (g["waveform"] or added.get(g["waveform_index"]) or "waveform %d" % g["waveform_index"],
                                                            g["frequency_hz"], g["amplitude_v"]))
        print("table        %d samples, %d to %d" % (len(table), min(table), max(table)))
        print("\n".join(wave_text_plot(table)))
        if args.out:
            args.out.write_text("".join("%d\n" % v for v in table))
            print("saved        %s" % args.out)
        return 0
    if not info["features"] & FEATURE_WAVE:
        raise LinkError("this patch (%d) cannot write the generator's table: it takes patch 4" % info["patch"])
    if (args.shape is None) == (args.file is None):
        raise LinkError("give a shape or --file, one of the two")
    if args.file is not None:
        values = parse_wave_text(args.file.read_text())
        samples = wave_normalise(wave_resample(values))
        what = "%s (%d points)" % (args.file.name, len(values))
    else:
        samples = wave_shape(args.shape, args.duty, parse_harmonics(args.harmonics) if args.harmonics else None)
        what = args.shape
    if args.invert:
        samples = [WAVE_FULL_SCALE - v for v in samples]
    r = link.wave(samples)
    stock = GENERATOR_WAVEFORMS.get(r["waveform_index"]) or added.get(r["waveform_index"]) or "waveform %d" % r["waveform_index"]
    usb = info.get("menu_usb_index", 0)
    usb_name = added.get(usb, "?")
    # From patch 6, with a "USB" entry in the menu the playing table is only written while that entry is selected.
    if usb and info["patch"] >= 6 and r["waveform_index"] != usb:
        print("stored       %s: %d samples, kept as entry %d of the instrument's list, \"%s\", until power-off"
              % (what, WAVE_POINTS, usb + 1, usb_name))
        print("not playing  the instrument is on %s, which is left as it is. Select \"%s\" on it to play this one."
              % (stock, usb_name))
        print("\n".join(wave_text_plot(wave_stored(samples, r["amplitude"] or WAVE_AMPLITUDE_MAX))))
        return 0
    want = wave_stored(samples, r["amplitude"])
    got = list(struct.unpack("<%dH" % WAVE_POINTS, link.read(WAVE_ADDR, 2 * WAVE_POINTS)))
    if got != want:
        raise LinkError("the table read back differs from what was sent in %d of %d samples: a generator setting "
                        "may have been changed meanwhile" % (sum(a != b for a, b in zip(got, want)), WAVE_POINTS))
    print("written      %s: %d samples, read back identical (%d to %d in the table)" % (what, WAVE_POINTS, min(got), max(got)))
    print("amplitude    %.1f V, the one set on the instrument" % (r["amplitude"] / 10.0))
    if r["amplitude"] == 0:
        print("             at 0 V the output is flat: raise the amplitude on the instrument and write again")
    if usb and r["waveform_index"] == usb:
        print("until        another one is sent or the instrument is switched off: it is entry %d of its list, \"%s\", "
              "which is the one selected." % (usb + 1, usb_name))
    else:
        print("until        the waveform, the duty or the amplitude is changed on the instrument, or it is switched "
              "off: then it plays %s again. Its screen keeps showing %s meanwhile." % (stock, stock))
        if usb:
            print("in the menu  entry %d of the instrument's list, \"%s\", plays it from now until power-off."
                  % (usb + 1, usb_name))
    print("\n".join(wave_text_plot(got)))
    return 0


def cmd_read(link: Link, args) -> int:
    data = link.read(args.addr, args.length)
    for off in range(0, len(data), 16):
        row = data[off:off + 16]
        print("%08X  %-47s  %s" % (args.addr + off, row.hex(" "),
                                   "".join(chr(c) if 32 <= c < 127 else "." for c in row)))
    return 0


# ---- tasks: stock's FreeRTOS tasks and how much of each stack was ever used --------------------
#
# Stock V1.2.0 creates its tasks once, at start-up, from a heap that starts zeroed: each task's
# stack is allocated just before its control block, and the part of a stack that was never
# reached is still zero. Reading the heap therefore says how close each task has come to the
# end of its stack since power-on, which is the question to ask after adding code that runs
# in one of them.

TASK_HEAP = (0x20006000, 0x2400)        # V1.2.0: every stack and control block is in here (the heap ends at
                                        # 0x20008338; with --meter-stack the last control block is past 0x20008000)
TCB_PRIORITY, TCB_STACK, TCB_NAME, TCB_NAME_LEN = 0x2C, 0x30, 0x34, 16
HEAP_BLOCK_HEADER = 8                   # heap_4: between the end of the stack and the control block


def find_tasks(block: bytes, base: int) -> list:
    """The FreeRTOS control blocks in a block of RAM read at `base`: the saved top of stack
    first, then, at fixed offsets, the priority, the start of the stack and the name."""
    tasks = []
    for off in range(0, len(block) - TCB_NAME - TCB_NAME_LEN, 4):
        top, = struct.unpack_from("<I", block, off)
        priority, stack = struct.unpack_from("<II", block, off + TCB_PRIORITY)
        name = block[off + TCB_NAME:off + TCB_NAME + TCB_NAME_LEN]
        text = name.split(b"\0")[0]
        end = base + off - HEAP_BLOCK_HEADER
        if not (base <= stack < top <= end and priority < 32 and len(text) >= 2
                and all(0x20 <= c < 0x7F for c in text) and text.strip() == text and len(text) < TCB_NAME_LEN):
            continue
        untouched = 0                   # zeros from the bottom up, but never into what is in use now
        while stack + untouched < top and block[stack - base + untouched] == 0:
            untouched += 1
        tasks.append({"name": text.decode("ascii"), "priority": priority, "tcb": base + off, "stack": stack,
                      "size": end - stack, "in_use": end - top, "untouched": untouched})
    return tasks


def cmd_tasks(link: Link, args) -> int:
    base, length = TASK_HEAP
    tasks = find_tasks(link.read(base, length), base)
    if not tasks:
        print("no task found in 0x%08X..0x%08X: not stock V1.2.0's heap?" % (base, base + length))
        return 1
    print("task          prio  stack at    size  in use now  deepest ever  never reached")
    for t in tasks:
        print("%-12s  %4d  0x%08X  %4d  %10d  %12d  %13d" % (
            t["name"], t["priority"], t["stack"], t["size"], t["in_use"], t["size"] - t["untouched"], t["untouched"]))
    print("bytes; 'never reached' counts the zeros left at the bottom of each stack since power-on")
    return 0


# ---- snapshot and watch: stock's RAM for someone else to read ---------------------------------
#
# Both exist to answer questions about stock that otherwise need a debug probe on an opened unit:
# `snapshot` saves a labelled set of RAM blocks at one moment (one per step of a procedure), `watch`
# follows one small block and says when it changes. Their output is meant to be passed on, so they
# refuse the two places that hold a unit's calibration unless told otherwise.

RAM_START, RAM_END = 0x20000000, 0x20038000
# (name, first address, end) of what is not to be shared: the settings/calibration page with the
# bootloader's flag page, and the RAM tables stock loads the calibration into and saves it from.
# The RAM tables are the ones stock's settings saver reads (0x20000358-0x2000044A). The bytes
# right after them are not calibration: 0x2000044C says what the arrow keys do (ARROWS_ADDR) and
# the display arrays start at 0x2000044E.
PRIVATE_REGIONS = (("the settings/calibration page in flash", CAL_ADDR, CAL_ADDR + CAL_LEN),
                   ("stock's calibration tables in RAM", 0x20000358, 0x2000044B))


def parse_range(text: str) -> tuple:
    """'ADDR:LEN' -> (addr, length), both as Python writes numbers (0x2000013D:1)."""
    try:
        addr, length = (int(x, 0) for x in text.split(":"))
    except ValueError:
        raise LinkError("a range is ADDR:LEN, for example 0x200000F8:56 (got %r)" % text) from None
    if length < 1 or addr < 0:
        raise LinkError("a range needs a length of at least 1 (got %r)" % text)
    return addr, length


def private_region(addr: int, length: int):
    """Name of the calibration region a block overlaps, or None."""
    for name, start, end in PRIVATE_REGIONS:
        if addr < end and addr + length > start:
            return name
    return None


def _shareable(addr: int, length: int, allow: bool) -> None:
    name = private_region(addr, length)
    if name and not allow:
        raise LinkError("0x%08X:%d overlaps %s, which is this unit's own and not for sharing; "
                        "--allow-calibration reads it anyway" % (addr, length, name))


def _block_line(addr: int, data: bytes) -> str:
    return "%08X %4d  %s" % (addr, len(data), data.hex())


def snapshot_lines(link: Link, label: str, ranges: list, follows: list, allow: bool = False) -> list:
    """The text of one snapshot. `ranges` are (addr, length); `follows` are (addr, before, after):
    the 32-bit pointer at addr is read and, if it points into RAM, so are `before` bytes ahead of
    its target and `after` from it (a heap block with its header, for one)."""
    for addr, length in ranges:
        _shareable(addr, length, allow)
    for addr, _, _ in follows:
        _shareable(addr, 4, allow)
    info = link.info()
    out = ["snapshot  %s" % label,
           "host      %s" % time.strftime("%Y-%m-%dT%H:%M:%S"),
           "link      patch %d, mode %d (%s), tick %d" % (info["patch"], info["mode"], MODES.get(info["mode"], "unknown"), info["ticks"])]
    for addr, length in ranges:
        out.append(_block_line(addr, link.read(addr, length)))
    for addr, before, after in follows:
        target = struct.unpack("<I", link.read(addr, 4))[0]
        if RAM_START + before <= target and target + after <= RAM_END:
            _shareable(target - before, before + after, allow)
            out.append("follow    %08X -> %08X, %d bytes before it and %d from it" % (addr, target, before, after))
            out.append(_block_line(target - before, link.read(target - before, before + after)))
        else:
            out.append("follow    %08X -> %08X, not a RAM address: nothing read" % (addr, target))
    out.append("")
    return out


def cmd_snapshot(link: Link, args) -> int:
    follows = []
    for text in args.follow or []:
        try:
            follows.append(tuple(int(x, 0) for x in text.split(":")))
            if len(follows[-1]) != 3 or min(follows[-1]) < 0:
                raise ValueError
        except ValueError:
            raise LinkError("--follow takes ADDR:BEFORE:AFTER, for example 0x20000EF4:8:64 (got %r)" % text) from None
    lines = snapshot_lines(link, args.label, [parse_range(r) for r in args.ranges], follows, args.allow_calibration)
    if args.out:
        with args.out.open("a") as f:
            f.write("\n".join(lines) + "\n")
        blocks = sum(1 for x in lines if len(x) > 9 and x[8] == " " and all(c in "0123456789ABCDEF" for c in x[:8]))
        print("snapshot %r: %d blocks added to %s" % (args.label, blocks, args.out))
    else:
        print("\n".join(lines))
    return 0


def watch_summary(samples: list, reads: int, elapsed: float, length: int) -> list:
    """What `watch` says at the end. `samples` are (seconds, bytes), one per change, the first being
    the value found at the start."""
    out = ["reads     %d in %.2f s (%.2f ms each: no change shorter than that is seen)" % (reads, elapsed, 1000.0 * elapsed / max(reads, 1)),
           "changes   %d" % (len(samples) - 1)]
    if len(samples) > 2:
        gaps = sorted(1000.0 * (b[0] - a[0]) for a, b in zip(samples[1:], samples[2:]))
        out.append("interval  median %.1f ms, shortest %.1f, longest %.1f (between one change and the next)" % (
            gaps[len(gaps) // 2], gaps[0], gaps[-1]))
        span = samples[-1][0] - samples[1][0]
        out.append("rate      %d changes in %.3f s: one every %.2f ms if none was missed" % (len(samples) - 2, span, 1000.0 * span / (len(samples) - 2)))
    if length <= 4 and len(samples) > 1:
        values = [int.from_bytes(v, "little") for _, v in samples]
        ones = sum(1 for a, b in zip(values, values[1:]) if b - a == 1)
        out.append("steps     %d of +1, %d other (as an unsigned little-endian number)" % (ones, len(values) - 1 - ones))
        span = samples[-1][0] - samples[1][0]
        if ones >= 2 and ones == len(values) - 1 and span > 0:
            out.append("counter   +%d in %.3f s: one count every %.2f ms" % (ones - 1, span, 1000.0 * span / (ones - 1)))
    return out


def cmd_watch(link: Link, args) -> int:
    """Read one block of at most 56 bytes over and over, as fast as the link answers, and report
    every change with the host's clock."""
    addr, length = parse_range(args.range)
    if length > PAYLOAD_MAX:
        raise LinkError("watch follows at most %d bytes (one report)" % PAYLOAD_MAX)
    _shareable(addr, length, args.allow_calibration)
    lines, samples, reads = [], [], 0
    held = link.hold()                                      # patch 7: also through the screen of the modes; patch 8: the panels and MENU
    start = time.monotonic()
    last = None
    try:
        while True:
            value = link.read(addr, length)
            now = time.monotonic() - start
            reads += 1
            if value != last:
                samples.append((now, value))
                lines.append("%10.1f ms  %s%s" % (1000.0 * now, value.hex(), "  = %d" % int.from_bytes(value, "little") if length <= 4 else ""))
                if not args.out:
                    print(lines[-1], flush=True)
                last = value
            if (args.reads and reads >= args.reads) or (not args.reads and now >= args.seconds):
                break
    except KeyboardInterrupt:
        pass
    if held:
        try:
            link.stream(0)
        except (LinkError, OSError, ValueError):
            pass
    summary = ["watch     0x%08X:%d" % (addr, length)] + watch_summary(samples, reads, time.monotonic() - start, length)
    if args.out:
        with args.out.open("a") as f:
            f.write("\n".join(["watch     0x%08X:%d  %s  %s" % (addr, length, args.label, time.strftime("%Y-%m-%dT%H:%M:%S"))]
                              + lines + summary[1:] + [""]) + "\n")
        print("%d changes added to %s" % (len(samples) - 1, args.out))
    print("\n".join(summary))
    return 0


# What the arrow keys do in the oscilloscope: the low nibble of one byte of stock's state, which
# the SELECT key steps through (code: its handler, entry 4 of the key table at 0x08046548, adds one;
# unit: SELECT took it 0, 1, 2, 0). 0, 1 and 2 were watched on the unit one key at a time, with
# CH1 alone (sessions/2026-11-26_keys/guided_oscilloscope.txt); 3 with the cursors on (guided_cursors.txt,
# where bit 7 was the second cursor of each pair). Bit 7 is
# the channel up/down act on when both are shown (code; unit: MOVE switches it, and with it set the
# range and the position that changed were CH2's, guided_oscilloscope_ch2.txt). In mode 1 up/down change the channel's
# position and ms[0x1C] with it; in mode 2 they change ms[0x1C] alone, which OpenScope-2C53T's map
# of the structure calls the trigger level.
ARROWS_ADDR = 0x2000044C
ARROWS = {0: "scale: left/right change the time base, up/down the volts per division",
          1: "position: left/right move the trace sideways, up/down the channel's trace up and down",
          2: "move: left/right move the trace sideways, up/down the trigger level",
          3: "cursors: left/right move a time cursor, up/down a voltage cursor"}


def arrows_text(value: int) -> str:
    mode = value & 0x0F
    which = "" if not value & 0x80 else ", the second of each pair" if mode == 3 else ", acting on CH2"
    return "%s%s (byte 0x%02X; SELECT changes it)" % (ARROWS.get(mode, "mode %d (unknown)" % mode), which, value)


# ---- keys: what the instrument's state does while its keys are pressed ------------------------
# Nothing here presses a key: the tool reads a few small blocks of stock's RAM over and over and
# prints what changed, so that someone working the instrument by hand gets the whole sequence in
# one file. A line typed on the computer goes into the log as a note, between the changes; with
# --guide the tool itself says which key to press next and writes that down, so nothing is typed.
UI_ADDR, UI_LEN = 0x20001058, 16        # ms[0xF60..0xF6F]: language, sound, system mode (0xF68), the menus' cursors
KEYS_METER_BYTES = (5, 6, 14, 20)       # menu entry, function, variant, HOLD: the rest of the meter state moves with the reading
KEYS_UI_BYTES = tuple(range(12))        # ms[0xF6F] moves about once a second with no key pressed (seen on the unit)
# The oscilloscope's cursors (unit, sessions/2026-11-26_keys/guided_cursors.txt, both kinds on):
# ms[0x23A] is which are on, 3 with both and 0 with none; ms[0x232] and ms[0x234] are the two time
# cursors and ms[0x236] and ms[0x238] the two voltage ones, signed 16 bits in counts of 25 a division;
# the floats from ms[0x23C] are their readings (each time, the difference, each voltage, the
# difference, and at ms[0x254] one over the time difference). The block ends where stock's copy of the
# calibration tables begins (ms[0x260]) and holds none of it. Its first two bytes, ms[0x230] and
# ms[0x231], count round with no key pressed (every log of 2026-11-30), so they are read and left out.
CURSORS_ADDR, CURSORS_LEN = 0x20000328, 48      # ms[0x230..0x25F]
KEYS_CURSOR_BYTES = tuple(range(2, CURSORS_LEN))
# Past the 56 bytes of a record's header, ms[0x38..0x4F]: where stock's handlers for the oscilloscope's menu,
# run in emulation, keep the persistence (0x3C) and the measurements chosen for each channel (0x4C to 0x4F),
# and where PRM's byte is (0x48, unit). Of the eleven RAM dumps there are of the unit, ms[0x3D] has a
# different value in each and ms[0x45] ten different ones, and the bytes from ms[0x50] on differ too:
# those are left out, as the reading is in the meter's block.
KEYS_SCOPE_MORE = (0x38, 0x50)
KEYS_SCOPE_MORE_BYTES = tuple(o - KEYS_SCOPE_MORE[0] for o in range(*KEYS_SCOPE_MORE) if o not in (0x3D, 0x45))
KEYS_BLOCKS = (("generator", GENERATOR_ADDR, GENERATOR_LEN, None, 0),
               ("meter", METER_STATE_ADDR, METER_STATE_LEN, KEYS_METER_BYTES, 0),
               ("ui", UI_ADDR, UI_LEN, KEYS_UI_BYTES, 0xF60),
               ("arrows", ARROWS_ADDR, 1, None, 0),
               ("scope", SCOPE_STATE_ADDR, 56, None, 0),
               ("scope+", SCOPE_STATE_ADDR + KEYS_SCOPE_MORE[0], KEYS_SCOPE_MORE[1] - KEYS_SCOPE_MORE[0], KEYS_SCOPE_MORE_BYTES, KEYS_SCOPE_MORE[0]),
               ("cursors", CURSORS_ADDR, CURSORS_LEN, KEYS_CURSOR_BYTES, 0x230))


def keys_changes(name: str, old: bytes, new: bytes, only, base: int) -> list:
    """[(offset as written, old byte, new byte)] of the bytes of one block that changed; `only`
    limits it to some offsets, `base` is added to the offset written (the ui block is given as
    offsets into stock's state structure)."""
    return [(base + i, old[i], new[i]) for i in range(min(len(old), len(new)))
            if old[i] != new[i] and (only is None or i in only)]


def keys_line(now: float, name: str, changed: list, block: bytes) -> str:
    """One line of the log for the changes of one block, with what the block says when it is known."""
    text = " ".join("[%s] %02x>%02x" % ("0x%X" % o if o > 99 else str(o), a, b) for o, a, b in changed)
    if name == "generator":
        g = decode_generator(block)
        text += "   %s (index %d), %s, duty %d %%, %.1f V" % (g["waveform"] or "?", g["waveform_index"],
                                                             _eng(g["frequency_hz"], "Hz"), g["duty_percent"], g["amplitude_v"])
    elif name == "ui" and any(o == 0xF68 for o, _, _ in changed):
        text += "   system mode %d (%s)" % (block[8], MODES.get(block[8], "unknown"))
    elif name == "arrows":
        text += "   " + arrows_text(block[0])
    return "%9.3f s  %-9s %s" % (now, name, text)


def _typed_line():
    """A line typed on the keyboard since the last call, without waiting; None when there is none."""
    try:
        import select
        if select.select([sys.stdin], [], [], 0)[0]:
            line = sys.stdin.readline()
            return line.strip() if line else None
    except (OSError, ValueError, ImportError):
        pass
    return None


def cmd_keys(link: Link, args) -> int:
    """Log every change of the generator's settings, the meter's menu bytes, the menus' cursors,
    the arrows' mode, the scope state, the bytes after it that its menu sets and the scope's cursors
    while the instrument is worked by hand."""
    out = []

    def say(line: str) -> None:
        out.append(line.replace("\a", ""))
        print(line, flush=True)

    def read_all() -> dict:
        return {name: link.read(addr, length) for name, addr, length, _, _ in KEYS_BLOCKS}

    say("keys      %s  %s" % (time.strftime("%Y-%m-%dT%H:%M:%S"), args.label))
    if link.hold():
        patch = link.info()["patch"]
        say("            the link is asked to stay on the screen of the modes and under a menu or a panel (%s)"
            % ("patch %d" % patch if patch >= PATCH_HOLDS_PANELS
               else "patch 7: it leaves the bus under a panel of the oscilloscope and after its MENU key"))
    last = read_all()
    for name, addr, length, _, _ in KEYS_BLOCKS:
        say("%08X  %3d  %s" % (addr, length, last[name].hex()))
    guide = [k.strip() for k in (args.guide or "").split(",") if k.strip()]
    if guide:
        say("            %d keys, one every %g s: press each one once when its line appears; it ends by itself" % (len(guide), args.step))
    else:
        say("            a line typed here and Enter is kept as a note; Ctrl-C ends")
    start, polls, asked = time.monotonic(), 0, [0]

    def guide_done() -> bool:
        """Ask for the keys that are due; True once the last one has had its time."""
        elapsed = time.monotonic() - start
        while asked[0] < len(guide) and elapsed >= asked[0] * args.step:
            say("%9.3f s  press     %s\a" % (elapsed, guide[asked[0]]))          # the bell is for the terminal only
            asked[0] += 1
        return bool(guide) and asked[0] == len(guide) and elapsed >= len(guide) * args.step

    try:
        while not (args.polls and polls >= args.polls) and not (args.seconds and time.monotonic() - start >= args.seconds):
            if guide_done():
                break
            note = _typed_line()
            if note:
                say("%9.3f s  note      %s" % (time.monotonic() - start, note))
            try:
                now_blocks = read_all()
            except (LinkError, OSError, ValueError) as e:
                if not isinstance(link.t, HidTransport):
                    raise
                say("%9.3f s  link      lost (%s)" % (time.monotonic() - start, e))
                now_blocks = None
                while now_blocks is None:                # the link goes away while a menu or the mode screen is up
                    time.sleep(0.5)
                    if guide_done():                     # the keys go on being asked for meanwhile: one of them closes that screen
                        break
                    try:
                        try:
                            link.t.close()
                        except (OSError, ValueError):
                            pass
                        link.t = HidTransport()
                        link.hold()
                        now_blocks = read_all()
                    except (LinkError, OSError, ValueError):
                        now_blocks = None
                if now_blocks is None:
                    break
                say("%9.3f s  link      back" % (time.monotonic() - start))
            polls += 1
            now = time.monotonic() - start
            for name, _, _, only, base in KEYS_BLOCKS:
                changed = keys_changes(name, last[name], now_blocks[name], only, base)
                if changed:
                    say(keys_line(now, name, changed, now_blocks[name]))
            last = now_blocks
            if args.interval:
                time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    say("end       %.1f s, %d reads of the %d blocks" % (time.monotonic() - start, polls, len(KEYS_BLOCKS)))
    if args.out:
        with args.out.open("a") as f:
            f.write("\n".join(out) + "\n\n")
        print("added to %s" % args.out)
    return 0


def status_lines(mode: int, meter: bytes, scope: bytes, measured: bytes, generator: bytes, arrows: int | None = None,
                 added: dict | None = None) -> list:
    """What `status` prints, from the four RAM blocks (and the arrow keys' mode, when given).
    Stock only updates a block in its own mode: the others show what was there when the instrument
    last left that mode. `added` names the entries an image added to the generator's list."""
    out = ["system mode  %d (%s)" % (mode, MODES.get(mode, "unknown"))]
    g = decode_generator(generator)
    out.append("generator    %s (index %d), %s, duty %d %%, %.1f V, byte0 %d   raw %s" % (
        g["waveform"] or (added or {}).get(g["waveform_index"]) or "?", g["waveform_index"],
        _eng(g["frequency_hz"], "Hz"), g["duty_percent"], g["amplitude_v"], g["flag0"], generator.hex()))
    s = scope_settings(scope)
    out.append("scope        %s, %s%s" % (
        "RUN" if scope[46] == 1 else "STOP" if scope[46] == 0 else "run byte %d" % scope[46],
        "settings not understood" if s is None else "%s/div, CH1 %s/div X%d %s, CH2 %s/div X%d %s, channels %s%s, trigger %s %s %s" % (
            _eng(s["seconds_per_div"], "s"), _eng(s["channels"][0]["volts_per_div"], "V"), s["channels"][0]["probe"],
            s["channels"][0]["coupling"] or "coupling byte %d" % scope[0],
            _eng(s["channels"][1]["volts_per_div"], "V"), s["channels"][1]["probe"],
            s["channels"][1]["coupling"] or "coupling byte %d" % scope[1],
            "+".join("CH%d" % (i + 1) for i, c in enumerate(s["channels"]) if c["enabled"]) or "none",
            "".join(", FFT CH%d" % (i + 1) for i, c in enumerate(s["channels"]) if c["fft"]),
            s["trigger_mode"] or "mode byte %d" % scope[23], s["trigger_edge"] or "edge byte %d" % scope[24],
            s["trigger_channel"] or "channel byte %d" % scope[22]),
        "   state %s" % scope.hex()))
    if arrows is not None:
        out.append("  arrows     %s" % arrows_text(arrows))
    for ch in (0, 1):
        block = measured[48 * ch:48 * ch + 48]
        m = decode_scope_measurements(block)
        out.append("  CH%d shown   %s, period %s, duty +%.2f %% / -%.2f %%, width +%s / -%s, Vmax %s, Vmin %s, Vpp %s, Amp %s, Vrms %s, Avg %s" % (
            ch + 1, _eng(m["frequency_hz"], "Hz"), _eng(m["period_s"], "s"), m["duty_positive_percent"],
            m["duty_negative_percent"], _eng(m["width_positive_s"], "s"), _eng(m["width_negative_s"], "s"),
            _eng(m["vmax"], "V"), _eng(m["vmin"], "V"), _eng(m["vpp"], "V"),
            _eng(m["amp"], "V"), _eng(m["vrms"], "V"), _eng(m["avg"], "V")))
        out.append("     words    %s" % " ".join(str(x) for x in struct.unpack_from("<6I6i", block)))
    held = held_screen(meter)
    out.append("meter        menu %d (%s), measuring %d (%s), variant %d, screen byte %d, unit code %d, HOLD %s%s" % (
        meter[5], METER_MENU.get(meter[5], "not known"), meter[6], METER_MEASURING.get(meter[6], "not known"),
        meter[14], meter[13], meter[16],
        ("on" if meter[20] == 1 else "off") + (", REF on (PRM: the number is the reading less its reference)" if meter[21] == 1 else ""),
        "" if held is None else ", state value %s %s%s" % (held["text"], held["prefix"], held["unit"])))
    out.append("  buzzer     the meter chip's tone %s (stock's gate on menu and variant)" % (
        "reaches the buzzer" if buzzer_follows_meter_chip(mode, meter) else "does not reach the buzzer"))
    out.append("  boxes      %s" % ", ".join(
        "%s %s (unit code %d%s)" % (name, "empty" if v is None else "%.*f" % (min(dec, 6), v), code,
                                    ": " + STATS_UNITS[code] if code in STATS_UNITS else "")
        for name, v, dec, code in decode_meter_stats(meter)))
    out.append("     state    %s" % meter.hex())
    return out


def status_from_events(link: Link, mode: int, timeout_ms: int) -> dict:
    """One status event of each kind the link sends in this mode, by sub-kind.

    The generator and scope kinds come in the scope mode, the generator alone in the generator
    mode, the meter kind in the meter mode."""
    wanted = {1: {STATUS_METER}, 2: {STATUS_GENERATOR, STATUS_SCOPE_CH1, STATUS_SCOPE_CH2},
              3: {STATUS_GENERATOR}}.get(mode, set())
    got = {}
    link.stream(STREAM_STATUS)
    try:
        deadline = time.monotonic() + timeout_ms / 1000.0
        for rs in link.events(timeout_ms):
            if rs[0] == EVT_STATUS:
                got[rs[2]] = rs[8:8 + rs[3]]
            if wanted <= set(got) or time.monotonic() > deadline:
                break
    finally:
        link.stream(0)
    return got


def cmd_status(link: Link, args) -> int:
    """Read and print the generator's settings, the scope's own measurements and the meter's
    statistics boxes: the things stock keeps in RAM and neither stream carries. With --events it
    takes what it can from the status stream (patch 3) instead of reading it on request."""
    shown = None
    if args.events:
        info = link.info()
        if not info["features"] & FEATURE_STATUS:
            raise LinkError("this patch (%d) has no status stream: run without --events" % info["patch"])
        ev = status_from_events(link, info["mode"], 2000)
        for kind, name in ((STATUS_GENERATOR, "generator"), (STATUS_SCOPE_CH1, "scope CH1"),
                           (STATUS_SCOPE_CH2, "scope CH2"), (STATUS_METER, "meter state 40..55")):
            if kind in ev:
                print("status event %d  %-18s %s" % (kind, name, ev[kind].hex()))
        if STATUS_GENERATOR in ev:
            g = decode_generator(ev[STATUS_GENERATOR])
            print("generator    %s (index %d), %s, duty %d %%, %.1f V" % (
                g["waveform"] or link.menu_names(info).get(g["waveform_index"]) or "?", g["waveform_index"],
                _eng(g["frequency_hz"], "Hz"), g["duty_percent"], g["amplitude_v"]))
        for ch, kind in ((1, STATUS_SCOPE_CH1), (2, STATUS_SCOPE_CH2)):
            if kind in ev:
                m = decode_scope_measurements(ev[kind])
                print("  CH%d shown   %s, duty +%.2f %%, Vmax %s, Vmin %s, Vpp %s, %s" % (
                    ch, _eng(m["frequency_hz"], "Hz"), m["duty_positive_percent"], _eng(m["vmax"], "V"),
                    _eng(m["vmin"], "V"), _eng(m["vpp"], "V"), "RUN" if ev[kind][48] == 1 else "STOP"))
        return 0 if ev else 1
    added = link.menu_names(link.info())
    try:
        while True:
            mode = link.info()["mode"]
            lines = status_lines(mode, link.read(METER_STATE_ADDR, METER_STATE_LEN),
                                 link.read(SCOPE_STATE_ADDR, SCOPE_STATE_LEN),
                                 link.read(SCOPE_MEASURED_ADDR, 96), link.read(GENERATOR_ADDR, GENERATOR_LEN),
                                 link.read(ARROWS_ADDR, 1)[0], added)
            if lines != shown:
                if shown is not None:
                    print()
                print("\n".join(lines))
                sys.stdout.flush()
                shown = lines
            if not args.watch:
                return 0
            time.sleep(args.watch)
    except KeyboardInterrupt:
        return 0


# The 4 KB that dump-cal saves, by what stock keeps where (docs/stock_v120_notes.md). Only the
# calibration table is the unit's own and constant: stock rewrites the settings whenever it saves
# them, and programs 512 bytes each time although its structure is 304, so what follows the table
# is whatever its scratch buffer held.
CAL_REGIONS = (("settings", 0x000, 0x038), ("calibration table", 0x038, 0x130), ("scratch after the table", 0x130, 0x200),
               ("never programmed", 0x200, 0x800), ("bootloader flag page", 0x800, 0x1000))
CAL_TABLE = slice(0x038, 0x130)


def cal_table_sha256(page: bytes) -> str:
    """sha256 of the calibration table alone: the fingerprint to compare two dumps of one unit by.

    The sha256 of the whole page changes every time stock saves a setting."""
    if len(page) != CAL_LEN:
        raise LinkError("a settings/calibration page is %d bytes, this is %d" % (CAL_LEN, len(page)))
    return hashlib.sha256(page[CAL_TABLE]).hexdigest()


def cal_differences(a: bytes, b: bytes) -> list:
    """[(region name, bytes that differ)] for two dumps of the page, regions with a difference only."""
    if len(a) != CAL_LEN or len(b) != CAL_LEN:
        raise LinkError("a settings/calibration page is %d bytes" % CAL_LEN)
    out = []
    for name, start, end in CAL_REGIONS:
        n = sum(1 for i in range(start, end) if a[i] != b[i])
        if n:
            out.append((name, n))
    return out


def _cal_summary(page: bytes) -> bool:
    """Print what identifies a dump; False when the calibration table reads as erased."""
    table = page[CAL_TABLE]
    blank = all(x == 0xFF for x in table)
    print("crc32    %08X" % zlib.crc32(page))
    print("sha256   %s  (whole page: changes whenever stock saves a setting)" % hashlib.sha256(page).hexdigest())
    print("table    %s  (calibration table alone, 0x038-0x12F: compare dumps by this)" % cal_table_sha256(page))
    print("non-FF   %d bytes in the page, %d of %d in the table, first byte 0x%02X" % (
        sum(1 for x in page if x != 0xFF), sum(1 for x in table if x != 0xFF), len(table), page[0]))
    if blank:
        print("WARNING  the calibration table reads as erased: this is not a usable calibration backup")
    return not blank


def cmd_dump_cal(link: Link, args) -> int:
    if args.out.exists():
        raise LinkError("%s already exists: refusing to overwrite a calibration backup" % args.out)
    page = link.read_twice(CAL_ADDR, CAL_LEN, _progress)
    args.out.write_bytes(page)
    print("saved    %s (%d bytes)" % (args.out, len(page)))
    return 0 if _cal_summary(page) else 1


def cmd_cal_info(args) -> int:
    """Describe a saved dump of the page or, given two, say where they differ. No device needed."""
    pages = [p.read_bytes() for p in args.files]
    for path, page in zip(args.files, pages):
        print(path)
        if len(page) != CAL_LEN:
            raise LinkError("%s is %d bytes, not a %d-byte page" % (path, len(page), CAL_LEN))
        _cal_summary(page)
    if len(pages) == 1:
        return 0
    if len(pages) != 2:
        raise LinkError("give one dump to describe or two to compare")
    differences = cal_differences(pages[0], pages[1])
    same_table = all(name != "calibration table" for name, _ in differences)
    for name, n in differences:
        print("differ   %-24s %d bytes" % (name, n))
    if not differences:
        print("SAME     the two dumps are identical")
    elif same_table:
        print("SAME     the calibration table is identical in both; what differs is outside it")
    else:
        print("DIFFERS  the calibration tables are not the same")
    return 0 if same_table else 1


# The calibration table as OpenScope-2C53T lays it out (its factory_cal notes and the discussion of
# its PR #70; not checked here against stock's code): 60 words from 0x038, CH1 in the low half of
# each word and CH2 in the high half, words 0-29 the baselines and 30-59 the uppers, each three
# banks of ten ranges. Stock's copy in RAM, by the same notes: CH1's 60 values and then CH2's.
# These commands answer what that discussion asks of a unit and never print a value of the table.
CAL_WORDS, CAL_BANKS, CAL_RANGES = 60, 3, 10
CAL_RAM_ADDR = 0x20000358


def cal_halves(page: bytes) -> tuple:
    """([CH1's 60 values], [CH2's 60 values]) of a dump of the page."""
    if len(page) != CAL_LEN:
        raise LinkError("a settings/calibration page is %d bytes, this is %d" % (CAL_LEN, len(page)))
    words = struct.unpack_from("<%dI" % CAL_WORDS, page, CAL_TABLE.start)
    return [w & 0xFFFF for w in words], [w >> 16 for w in words]


def _cal_place(i: int) -> str:
    return "%s bank %d range %d" % ("baseline" if i < 30 else "upper", (i % 30) // CAL_RANGES, i % CAL_RANGES)


def cal_check_lines(page: bytes) -> list:
    """What can be said of a dump's table without giving any of it: counts and places only."""
    ch1, ch2 = cal_halves(page)
    lines = ["signature    0x%02X (first byte of the page)" % page[0],
             "last word    CH2's half is %s" % ("0" if ch2[-1] == 0 else "0xFFFF" if ch2[-1] == 0xFFFF else "neither 0 nor 0xFFFF")]
    for name, values in (("CH1", ch1), ("CH2", ch2)):
        kinds = (("0", [i for i, v in enumerate(values) if v == 0]),
                 ("0xFFFF", [i for i, v in enumerate(values) if v == 0xFFFF]),
                 ("above 4095", [i for i, v in enumerate(values) if 4095 < v < 0xFFFF]))
        bad = sum(len(where) for _, where in kinds)
        lines.append("%s          %d of %d values are 1 to 4095" % (name, CAL_WORDS - bad, CAL_WORDS))
        for kind, where in kinds:
            if where:
                lines.append("  %-10s %d: %s" % (kind, len(where), "; ".join(_cal_place(i) for i in where)))
        low = [i for i in range(30) if values[30 + i] <= values[i]]
        lines.append("  upper above its baseline in %d of 30 pairs%s" % (
            30 - len(low), "" if not low else "; not in: " + "; ".join("bank %d range %d" % (i // CAL_RANGES, i % CAL_RANGES) for i in low)))
    tail = page[CAL_TABLE.start + 4 * CAL_WORDS:CAL_TABLE.stop]
    lines.append("after them   %d of the %d bytes at 0x%03X-0x%03X are not 0xFF" % (
        sum(1 for x in tail if x != 0xFF), len(tail), CAL_TABLE.start + 4 * CAL_WORDS, CAL_TABLE.stop - 1))
    return lines


def cal_ram_lines(page: bytes, ram: bytes) -> list:
    """How stock's copy of the table in RAM compares with a dump of the page: counts and places only."""
    if len(ram) != 4 * CAL_WORDS:
        raise LinkError("stock's copy is %d bytes, this is %d" % (4 * CAL_WORDS, len(ram)))
    copy = struct.unpack("<%dH" % (2 * CAL_WORDS), ram)
    lines = []
    for name, values, mirror in zip(("CH1", "CH2"), cal_halves(page), (copy[:CAL_WORDS], copy[CAL_WORDS:])):
        same = [i for i in range(CAL_WORDS) if mirror[i] == values[i]]
        low12 = [i for i in range(CAL_WORDS) if mirror[i] != values[i] and mirror[i] == values[i] & 0x0FFF]
        other = [i for i in range(CAL_WORDS) if i not in same and i not in low12]
        lines.append("%s          %d of %d values in RAM are the page's" % (name, len(same), CAL_WORDS))
        for kind, where in (("its low 12 bits", low12), ("something else", other)):
            if where:
                lines.append("  %-15s %d: %s" % (kind, len(where), "; ".join(_cal_place(i) for i in where)))
    return lines


def cmd_cal_check(args) -> int:
    """Answer, for a saved dump, what OpenScope-2C53T's calibration work asks of a unit. No device needed."""
    print(args.file)
    print("\n".join(cal_check_lines(args.file.read_bytes())))
    print("             (counts and places; no value of the table is printed)")
    return 0


def cmd_cal_ram(link: Link, args) -> int:
    """Compare stock's copy of the table in RAM, as it is now, with a saved dump of the page."""
    page = args.file.read_bytes()
    cal_halves(page)
    ram = link.read_twice(CAL_RAM_ADDR, 4 * CAL_WORDS)
    print("read         %d bytes from 0x%08X, twice, the same both times" % (len(ram), CAL_RAM_ADDR))
    print("\n".join(cal_ram_lines(page, ram)))
    print("             (counts and places; no value of the table is printed)")
    return 0


def cmd_verify(link: Link, args) -> int:
    image = args.image.read_bytes()
    t0 = time.time()
    flash = link.read(APP_BASE, len(image), _progress)
    print("read     %d bytes in %.0f s" % (len(flash), time.time() - t0))
    print("image    %s" % hashlib.sha256(image).hexdigest())
    print("flash    %s" % hashlib.sha256(flash).hexdigest())
    if flash == image:
        print("MATCH    the application area of the MCU flash is exactly this image")
        return 0
    bad = [i for i in range(len(image)) if image[i] != flash[i]]
    print("DIFFERS  %d bytes, first at 0x%08X" % (len(bad), APP_BASE + bad[0]))
    return 1


def meter_text(d: dict) -> str:
    """One reading of decode_meter_event as text: "1.811 V", "2.349 V 49Hz", "0.0003 V HOLD:-0.0005V".

    A trailing '~' marks a reading that is not consistent (see decode_meter_event)."""
    unit = (d["prefix"] + d["unit"]) if d["unit"] else ""
    out = d["text"].strip() + (" " + unit if unit else "")
    if d["frequency_hz"] is not None:
        out += " %dHz" % d["frequency_hz"]
    if d["hold"]:
        h = d["held"]
        out += " HOLD:" + (h["text"] + h["prefix"] + h["unit"] if h else "?")
    if unit and not d["consistent"]:
        out += " ~"
    return out


def second_meter():
    """The second multimeter's poller (a Brymen BM869s through its BU-86X cable), already running."""
    sys.path.insert(0, str(Path(__file__).resolve().parent / "second_meter"))
    import bu86x
    try:
        return bu86x.Poller(bu86x.HidCable()).start()
    except bu86x.CableError as e:
        raise LinkError("second meter: %s" % e) from e


def second_meter_lines(second) -> list:
    """What the second multimeter has sent since the last call, as lines for the log."""
    import bu86x
    lines = [bu86x.second_meter_line(packet) for packet in second.take()]
    if second.error:
        lines.append("%12s second    lost: %s" % ("", second.error))
        second.error = None
    return lines


def cmd_meter(link: Link, args, second=None) -> int:
    """Print every meter frame: the display digits, the function and the raw bytes.

    With --second-meter, what a second multimeter sends meanwhile is printed too, each of its packets on
    a line of its own before the frame that arrived after it: such a line has no tick and none of the
    words a frame's line is recognised by, so what reads the frames skips it."""
    if second is None and getattr(args, "second_meter", False):
        second = second_meter()
    link.stream(STREAM_METER)
    count = 0
    seconds, began = getattr(args, "seconds", 0), None
    try:
        for rs in link.events(args.timeout):
            if rs[0] != EVT_METER:
                continue
            if second is not None:
                for line in second_meter_lines(second):
                    print(line)
            frame, func = rs[8:20], rs[20]
            tick = struct.unpack_from("<I", rs, 4)[0]
            began = tick if began is None else began
            if rs[2] == 1:
                d = decode_meter_event(frame, rs[24:64], func)
                print("%9.3f s  %-14s %-10s raw %s  state %s" % (
                    tick / 1000.0, meter_text(d), meter_function_name(func, rs[24:64]),
                    frame.hex(" "), rs[24:64].hex()))
            else:
                print("%9.3f s  echo    %-10s raw %s" % (
                    tick / 1000.0, METER_FUNCTIONS.get(func, "func 0x%02X" % func), frame[:10].hex(" ")))
            count += 1
            sys.stdout.flush()                              # a long log is not lost with the terminal
            if args.count and count >= args.count:
                break
            if seconds and (tick - began) % 2 ** 32 >= seconds * 1000:      # by the instrument's own clock
                break
    except KeyboardInterrupt:
        pass
    finally:
        link.stream(0)
        if second is not None:
            second.stop()
    return 0 if count else 1


# ---------------------------------------------------------------- a log of `meter`, summed up
#
# `meter` writes one line per frame and, with --second-meter, one per packet of the second
# multimeter. `pairs` reads such a log back from its bytes (not from the text beside them) and
# says what each meter read and by how much they differ.

METER_LOG_FRAME = re.compile(r"^\s*([\d.]+) s\s+(.*?)\s+raw ((?:[0-9a-f]{2} ){11}[0-9a-f]{2})\s+state ([0-9a-f]{80})\s*$")
METER_LOG_SECOND = re.compile(r"^\s+second\s.*\sbm869s ((?:[0-9a-f]{2} ){23}[0-9a-f]{2})\s*$")
MEASURING_NATURE = {1: "DC", 8: "DC", 10: "DC", 2: "AC", 9: "AC", 11: "AC"}     # state[6], see METER_MEASURING
SECOND_NOT_LIVE = {"HOLD", "REL", "REC", "CREST", "MAX", "MIN", "AVG"}


def _decimals(text: str) -> int:
    return len(text.split(".", 1)[1]) if "." in text else 0


def read_meter_log(path) -> tuple:
    """The readings of a log written by `meter`: (readings, frames, packets, seconds from the first
    frame to the last).

    A reading is {"meter": "2C53T" or "second", "seconds", "kind", "nature" ("AC", "DC", "AC+DC" or ""),
    "unit" (as displayed, with its prefix), "base" (the unit alone), "value" (as displayed), "si",
    "decimals", "extra"}; "value" is None for a frame or a packet that is not a live number (the display
    and stock's unit not agreeing, an overload, HOLD, a blank). "extra" is the frequency stock shows in AC V,
    or the text of the second meter's other display. A packet of the second meter has no time of its own in
    the log: it takes that of the frame written after it."""
    sys.path.insert(0, str(Path(__file__).resolve().parent / "second_meter"))
    import bu86x
    words = {name: word for word, name in METER_FUNCTIONS.items()}
    readings, waiting, first, last, frames, packets = [], [], None, None, 0, 0
    for line in Path(path).read_text().splitlines():
        m = METER_LOG_FRAME.match(line)
        if m:
            frames += 1
            tick, head, state = float(m.group(1)), m.group(2), bytes.fromhex(m.group(4))
            first = tick if first is None else first
            last = tick
            word = next((words[n] for n in sorted(words, key=len, reverse=True) if head.endswith(n)), None)
            d = decode_meter_event(bytes.fromhex(m.group(3)), state, word)
            live = d["consistent"] and d["value"] is not None and not d["hold"]
            kind = METER_MEASURING.get(state[6], "measuring %d" % state[6]) + (" (menu on Automatic)" if state[5] == 0 else "")
            for r in waiting:
                r["seconds"] = tick - first
            waiting = []
            readings.append({"meter": "2C53T", "seconds": tick - first, "kind": kind, "nature": MEASURING_NATURE.get(state[6], ""),
                             "unit": d["prefix"] + d["unit"], "base": d["unit"], "value": d["value"] if live else None,
                             "si": d["si"] if live else None, "decimals": _decimals(d["text"]),
                             "extra": None if d["frequency_hz"] is None else "%d Hz" % d["frequency_hz"]})
            continue
        m = METER_LOG_SECOND.match(line)
        if m and bu86x.packet_valid(bytes.fromhex(m.group(1))):
            packets += 1
            d = bu86x.decode_packet(bytes.fromhex(m.group(1)))
            main = d["main"]
            live = main["value"] is not None and not SECOND_NOT_LIVE & set(d["marks"])
            nature = "AC+DC" if main["ac"] and main["dc"] else "AC" if main["ac"] else "DC" if main["dc"] else ""
            unit = main["prefix"] + main["unit"]
            r = {"meter": "second", "seconds": None, "kind": (unit + " " + nature).strip() + "".join(" [%s]" % x for x in d["marks"]),
                 "nature": nature, "unit": unit, "base": main["unit"],
                 "value": float(main["text"]) if live else None, "si": main["value"] if live else None,
                 "decimals": _decimals(main["text"]),
                 "extra": bu86x.reading_text(bytes.fromhex(m.group(1))).split(" | ")[1].split(" [")[0] if d["second"] else None}
            readings.append(r)
            waiting.append(r)
    for r in waiting:                                       # packets after the last frame
        r["seconds"] = (last - first) if frames else 0.0
    return readings, frames, packets, (last - first) if frames else 0.0


def pair_groups(readings) -> list:
    """The live readings of a log, grouped by meter, kind and displayed unit, in order of first appearance:
    {"meter", "kind", "nature", "unit", "base", "decimals", "values", "si", "extras", "skipped"}."""
    groups = {}
    for r in readings:
        g = groups.setdefault((r["meter"], r["kind"], r["unit"]), {
            "meter": r["meter"], "kind": r["kind"], "nature": r["nature"], "unit": r["unit"], "base": r["base"],
            "decimals": 0, "values": [], "si": [], "extras": [], "skipped": 0})
        if r["value"] is None:
            g["skipped"] += 1
            continue
        g["values"].append(r["value"])
        g["si"].append(r["si"])
        g["decimals"] = max(g["decimals"], r["decimals"])
        if r["extra"] is not None:
            g["extras"].append(r["extra"])
    return list(groups.values())


def pair_differences(groups) -> list:
    """The 2C53T against the second meter wherever both have live readings of one unit and nature:
    (2C53T's group, the second meter's, lowest percent, highest percent, percent between the means). The lowest
    is the 2C53T's lowest reading against the second meter's highest, and the highest the other way round."""
    out = []
    for a in groups:
        for b in groups:
            if (a["meter"], b["meter"]) != ("2C53T", "second") or not a["si"] or not b["si"]:
                continue
            if (a["base"], a["nature"]) != (b["base"], b["nature"]) or min(b["si"]) <= 0 or min(a["si"]) <= 0:
                continue
            mean = (sum(a["si"]) / len(a["si"])) / (sum(b["si"]) / len(b["si"]))
            out.append((a, b, (min(a["si"]) / max(b["si"]) - 1) * 100, (max(a["si"]) / min(b["si"]) - 1) * 100, (mean - 1) * 100))
    return out


def pair_lines(path) -> list:
    """What `pairs` prints for one log."""
    readings, frames, packets, seconds = read_meter_log(path)
    if not frames and not packets:
        raise LinkError("%s has no line written by `meter`" % path)
    out = ["log          %s: %d frames in %.1f s, %d packets of the second meter" % (path, frames, seconds, packets)]
    groups = pair_groups(readings)
    for g in groups:
        name = "%-12s %s" % (g["meter"], g["kind"])
        if not g["values"]:
            out.append("%s: no live reading in %d %s" % (name, g["skipped"], "frames" if g["meter"] == "2C53T" else "packets"))
            continue
        v, dec, unit = g["values"], g["decimals"], (" " + g["unit"] if g["unit"] else "")
        line = "%s: %d readings, %.*f to %.*f%s (first %.*f, last %.*f, mean %.*f)" % (
            name, len(v), dec, min(v), dec, max(v), unit, dec, v[0], dec, v[-1], dec + 1, sum(v) / len(v))
        if g["extras"]:
            kinds = []
            for x in g["extras"]:
                if x not in kinds:
                    kinds.append(x)
            what = "frequency" if g["meter"] == "2C53T" else "other display"
            line += "; %s %s" % (what, kinds[0] if len(kinds) == 1 else
                                 ", ".join("%s in %d" % (x, g["extras"].count(x)) for x in kinds) if len(kinds) <= 4 else
                                 "%s first, %s last, %d different" % (kinds[0], g["extras"][-1], len(kinds)))
        if g["skipped"]:
            line += "; %d more without a live reading" % g["skipped"]
        out.append(line)
    for a, b, low, high, mean in pair_differences(groups):
        out.append("difference   2C53T against the second meter, %s %s: %+.2f %% to %+.2f %%, between the means %+.2f %%" % (
            a["nature"], a["base"], low, high, mean))
    return out


# A log taken while the source steps from level to level, as bench/staircase does: each level the 2C53T
# stays on is a step, and the second meter's readings in the same seconds are what it is compared with.

STEP_MIN_SECONDS = 5.0      # a level held for less is the passage from one to the next
STEP_SETTLE = 2.0           # seconds left out at the start of each level ...
STEP_LEAVE = 1.5            # ... and at its end: the other meter may show the next step first
STEP_COUNTS = 4             # readings within this many counts of the level's middle reading belong to it ...
STEP_PART = 0.003           # ... or within this part of it, whichever is more


def log_steps(readings) -> list:
    """The levels a log's 2C53T readings stay on, each with the second meter's readings of the same time:
    {"from", "to" (seconds), "unit", "base", "nature", "decimals", "stock" [values in SI], "second" [the
    same]}. Readings in the first STEP_SETTLE seconds of a level and in its last STEP_LEAVE are left out, and
    so are levels shorter than STEP_MIN_SECONDS."""
    stock = [r for r in readings if r["meter"] == "2C53T" and r["value"] is not None]
    second = [r for r in readings if r["meter"] == "second" and r["value"] is not None]
    runs, run = [], []
    for r in stock:
        if run:
            first = run[0]
            # against the middle reading of the level so far, not its first, which may still be arriving
            middle = sorted(x["si"] for x in run)[len(run) // 2]
            count = PREFIX_SCALE.get(first["unit"][:-len(first["base"])] if first["base"] else "", 1.0) * 10 ** -first["decimals"]
            near = max(STEP_COUNTS * count, STEP_PART * abs(middle))
            if (r["base"], r["nature"]) != (first["base"], first["nature"]) or abs(r["si"] - middle) > near:
                runs.append(run)
                run = []
        run.append(r)
    if run:
        runs.append(run)
    steps = []
    for run in runs:
        start, end = run[0]["seconds"], run[-1]["seconds"]
        if end - start < STEP_MIN_SECONDS:
            continue
        kept = [r for r in run if start + STEP_SETTLE <= r["seconds"] <= end - STEP_LEAVE]
        beside = [r for r in second if start + STEP_SETTLE <= r["seconds"] <= end - STEP_LEAVE
                  and (r["base"], r["nature"]) == (run[0]["base"], run[0]["nature"])]
        steps.append({"from": start, "to": end, "unit": run[0]["unit"], "base": run[0]["base"], "nature": run[0]["nature"],
                      "decimals": max(r["decimals"] for r in kept), "stock": [r["si"] for r in kept],
                      "second": [r["si"] for r in beside]})
    return steps


def cmd_steps(args) -> int:
    """The levels of a log taken while the source steps, the 2C53T against the second meter at each."""
    readings, frames, packets, seconds = read_meter_log(args.log)
    if not frames:
        raise LinkError("%s has no line written by `meter`" % args.log)
    steps = log_steps(readings)
    if not steps:
        raise LinkError("the 2C53T does not stay %.0f s on any level in %s" % (STEP_MIN_SECONDS, args.log))
    print("log          %s: %d frames in %.1f s, %d packets of the second meter, %d level%s"
          % (args.log, frames, seconds, packets, len(steps), "" if len(steps) == 1 else "s"))
    print("%8s %7s  %-24s %-26s %s" % ("from s", "for s", "2C53T (frames)", "second meter (packets)", "2C53T against it"))
    rows, offs = [], []
    for st in steps:
        a = sum(st["stock"]) / len(st["stock"])
        scale = PREFIX_SCALE.get(st["unit"][:-len(st["base"])] if st["base"] else "", 1.0)
        mine = "%.*f %s (%d)" % (st["decimals"], a / scale, st["unit"], len(st["stock"]))
        if st["second"]:
            b = sum(st["second"]) / len(st["second"])
            other = "%.*f %s (%d)" % (st["decimals"] + 1, b / scale, st["unit"], len(st["second"]))
            apart = "%+.*f %s" % (st["decimals"] + 1, (a - b) / scale, st["unit"])
            if abs(b) > 20 * scale * 10 ** -st["decimals"]:
                apart += ", %+.2f %%" % (100 * (a / b - 1))
                offs.append(100 * (a / b - 1))
        else:
            b, other, apart = None, "none", ""
        print("%8.1f %7.1f  %-24s %-26s %s" % (st["from"], st["to"] - st["from"], mine, other, apart))
        rows.append((st, a, b))
    if offs:
        print("difference   %+.2f %% to %+.2f %% over the %d level%s above twenty counts with both meters"
              % (min(offs), max(offs), len(offs), "" if len(offs) == 1 else "s"))
    if args.csv:
        with open(args.csv, "w", newline="") as f:
            f.write("from_s,to_s,unit,stock,stock_frames,second,second_packets\n")
            for st, a, b in rows:
                f.write("%.3f,%.3f,%s%s,%r,%d,%s,%d\n" % (st["from"], st["to"], st["base"], " " + st["nature"] if st["nature"] else "",
                                                          a, len(st["stock"]), "" if b is None else repr(b), len(st["second"])))
        print("csv          %d levels written to %s" % (len(rows), args.csv))
    return 0


def cmd_pairs(args) -> int:
    """Sum up logs written by `meter`: what each meter read, and the 2C53T against the second meter."""
    if args.csv and len(args.logs) != 1:
        raise LinkError("--csv takes one log")
    for n, path in enumerate(args.logs):
        if n:
            print()
        print("\n".join(pair_lines(path)))
    if args.csv:
        readings = [r for r in read_meter_log(args.logs[0])[0] if r["value"] is not None]
        with open(args.csv, "w", newline="") as f:
            f.write("seconds,meter,kind,value,unit,si\n")
            for r in readings:
                f.write("%.3f,%s,%s,%.*f,%s,%r\n" % (r["seconds"], r["meter"], r["kind"], r["decimals"], r["value"], r["unit"], r["si"]))
        print("csv          %d readings written to %s" % (len(readings), args.csv))
    return 0


# ---------------------------------------------------------------- the generator as a source that is told what to give
#
# The generator's table is the one thing the link writes, so the instrument can step its own output while
# its multimeter and a second one are logged: `sweep` stores a table, waits, and stores the next. A flat
# table is a DC voltage; a sine at a part of the full scale is an AC voltage of that part; a pulse of a
# few samples has a known RMS and a high crest factor. The log is the one `meter` writes, with a line
# before each step that says what the table held, and `sweep-read` sums it up without the instrument.

SWEEP_KEEP = 2.5            # seconds at the end of each step whose readings are kept
SWEEP_STILL = (4, 0.002)    # ... and a meter is still in them if they span no more than 4 counts or 0.2 %
SWEEP_COUNT_VOLTS = 0.0008  # a count of the table at the output (a Brymen BM869s on the sine, 2026-12-01)
SWEEP_KINDS = ("dc", "amplitude", "crest", "tones", "frequency")
SWEEP_HERTZ = (20, 10000)               # a frequency sweep by default: where the meters were compared tone by tone
SWEEP_PULSES = (50, 20, 10, 5, 3, 2, 1)         # samples high out of 100
SWEEP_TONES = (1, 2, 3, 4, 5, 7, 10)            # periods of a sine in the table
SWEEP_HEAD = re.compile(r"^\s+sweep\s+(dc|amplitude|crest|tones|frequency): (.*)$")
SWEEP_AT_HERTZ = re.compile(r"^sine at (\d+) Hz$")
SWEEP_MARK = re.compile(r"^\s+sweep\s+step (\d+) of (\d+): (.*?); table (\d+) to (\d+), mean ([\d.]+), rms ([\d.]+)\s*$")


def sweep_tables(kind: str, amplitude: int, points: int = 0, low: float = None, high: float = None, back: bool = False) -> list:
    """The steps of a sweep as (label, samples): what `Link.wave` takes, 100 samples from 0 to 4094.

    dc         flat tables from LOW to HIGH volts (by SWEEP_COUNT_VOLTS a count; default the whole reach)
    amplitude  a sine about mid scale at 1/POINTS, 2/POINTS ... of the full scale
    crest      a sine, then pulses of 50, 20, 10, 5, 3, 2 and 1 samples whose height keeps the sine's RMS,
               then the sine again
    tones      a full-scale sine of 1, 2, 3, 4, 5, 7 and 10 periods in the table, then of 1 again: that many
               times the generator's frequency, all of one RMS
    frequency  one full-scale sine in the table, played at POINTS frequencies from LOW to HIGH hertz, evenly
               apart on a logarithmic axis, and at the first again; each step is (label, samples, hertz) and
               takes patch 7's FREQ request
    BACK adds the same steps in reverse after the last (dc and amplitude)."""
    if kind not in SWEEP_KINDS:
        raise LinkError("a sweep is one of: %s" % ", ".join(SWEEP_KINDS))
    amplitude = min(amplitude, WAVE_AMPLITUDE_MAX)
    if amplitude <= 0:
        raise LinkError("the generator's amplitude is 0 V: raise it on the instrument")
    if kind == "dc":
        points = points or 61
        reach = (20 * SWEEP_COUNT_VOLTS, (WAVE_FULL_SCALE * amplitude // 33 + 20) * SWEEP_COUNT_VOLTS)
        low = reach[0] if low is None else low
        high = reach[1] if high is None else high
        if points < 2 or not reach[0] - 1e-9 <= low < high <= reach[1] + 1e-9:
            raise LinkError("a DC sweep goes from %.3f to %.3f V at this amplitude, in two steps or more" % reach)
        steps = []
        for k in range(points):
            volts = low + (high - low) * k / (points - 1)
            sample = int(round((volts / SWEEP_COUNT_VOLTS - 20) * 33 / amplitude))
            steps.append(("flat", [min(max(sample, 0), WAVE_FULL_SCALE)] * WAVE_POINTS))
    elif kind == "amplitude":
        points = points or 10
        if points < 2:
            raise LinkError("an amplitude sweep takes two steps or more")
        half = WAVE_FULL_SCALE / 2
        steps = [("sine at %d %%" % round(100 * k / points),
                  [int(round(half + half * k / points * math.sin(2 * math.pi * i / WAVE_POINTS))) for i in range(WAVE_POINTS)])
                 for k in range(1, points + 1)]
    elif kind == "frequency":
        points = points or 15
        low = SWEEP_HERTZ[0] if low is None else low
        high = SWEEP_HERTZ[1] if high is None else high
        if points < 2 or low != int(low) or high != int(high) or not FREQ_MIN <= low < high <= FREQ_MAX:
            raise LinkError("a frequency sweep goes between whole hertz from %d to %d, in two steps or more" % (FREQ_MIN, FREQ_MAX))
        hertz = []
        for k in range(points):
            f = int(round(low * (high / low) ** (k / (points - 1))))
            if not hertz or f != hertz[-1]:
                hertz.append(f)
        half = WAVE_FULL_SCALE / 2
        sine = [int(round(half + half * math.sin(2 * math.pi * i / WAVE_POINTS))) for i in range(WAVE_POINTS)]
        steps = [("sine at %d Hz" % f, sine, f) for f in hertz + hertz[:1]]
    elif kind == "tones":
        half = WAVE_FULL_SCALE / 2
        steps = [("sine, %d period%s" % (n, "" if n == 1 else "s"),
                  [int(round(half + half * math.sin(2 * math.pi * n * i / WAVE_POINTS))) for i in range(WAVE_POINTS)])
                 for n in SWEEP_TONES + (1,)]
    else:
        rms = WAVE_FULL_SCALE * math.sqrt(0.01 * 0.99)             # of one sample at full scale
        a = rms * math.sqrt(2)
        sine = ("sine", [int(round(a + a * math.sin(2 * math.pi * i / WAVE_POINTS))) for i in range(WAVE_POINTS)])
        steps = [sine]
        for wide in SWEEP_PULSES:
            d = wide / WAVE_POINTS
            high_ = min(int(round(rms / math.sqrt(d * (1 - d)))), WAVE_FULL_SCALE)
            steps.append(("pulse of %d sample%s" % (wide, "" if wide == 1 else "s"), [high_] * wide + [0] * (WAVE_POINTS - wide)))
        steps.append(sine)
    if back and kind in ("dc", "amplitude"):
        steps += steps[-2::-1]
    return steps


def run_sweep(link: Link, kind: str, tables: list, amplitude: int, dwell: float, write, second=None, timeout_ms: int = 3000,
              say=print) -> int:
    """Play TABLES one after another at the generator's AMPLITUDE (tenths of a volt), DWELL seconds each by
    the instrument's clock, writing through WRITE the lines `meter` would and one before each step. Returns
    the number of frames written."""
    wanted = MEASURING_AC_VOLTAGE if kind != "dc" else 1
    seen = {"tick": None, "frames": 0, "measuring": None, "text": ""}

    def handle(rs) -> None:
        if rs[0] != EVT_METER or rs[2] != 1:
            return
        if second is not None:
            for line in second_meter_lines(second):
                write(line)
        frame, func, state = rs[8:20], rs[20], rs[24:64]
        d = decode_meter_event(frame, state, func)
        seen["tick"] = struct.unpack_from("<I", rs, 4)[0]
        seen["frames"] += 1
        seen["measuring"] = state[6]
        seen["text"] = meter_text(d)
        write("%9.3f s  %-14s %-10s raw %s  state %s" % (seen["tick"] / 1000.0, seen["text"], meter_function_name(func, state),
                                                         frame.hex(" "), state.hex()))

    def frames_for(seconds: float) -> None:
        began, had = seen["tick"], seen["frames"]
        for rs in link.events(timeout_ms):
            handle(rs)
            if seen["frames"] > had and (began is None or (seen["tick"] - began) % 2 ** 32 >= seconds * 1000):
                return
        raise LinkError("the multimeter's frames stopped: is the instrument on its multimeter?")

    link.on_event = handle
    link.stream(STREAM_METER)
    try:
        frames_for(0)
        if seen["measuring"] != wanted:
            raise LinkError("the 2C53T's multimeter is measuring %s: this sweep takes %s"
                            % (METER_MEASURING.get(seen["measuring"], "something else"), METER_MEASURING[wanted]))
        # the first table is played once before it counts, so that step 1 is come to from itself and not
        # from whatever the generator held: a meter still arriving would be taken for its reading
        link.wave(tables[0][1])
        if len(tables[0]) > 2:
            link.freq(tables[0][2])
        frames_for(dwell)
        for n, step in enumerate(tables, 1):
            label, samples = step[0], step[1]
            # the line goes before the table: a frame that arrives while it is being stored is the new step's
            want = wave_stored(samples, amplitude)
            shape = table_shape(want)
            write("%12s sweep     step %d of %d: %s; table %d to %d, mean %.2f, rms %.2f"
                  % ("", n, len(tables), label, shape["low"], shape["high"], shape["mean"], shape["rms"]))
            r = link.wave(samples)
            got = list(struct.unpack("<%dH" % WAVE_POINTS, link.read(WAVE_ADDR, 2 * WAVE_POINTS)))
            if r["amplitude"] != amplitude or got != want:
                raise LinkError("step %d: the table read back is not the one sent. The generator has to stay on the entry "
                                "of its list that plays what the link sends, at the same amplitude, and be left alone "
                                "meanwhile" % n)
            if len(step) > 2:                               # a step with a frequency of its own (patch 7)
                made = link.freq(step[2])
                if not made["on"]:
                    raise LinkError("step %d: the generator's output is off: switch it on at the instrument" % n)
            frames_for(dwell)
            say("step %3d of %d  %-20s table %4d to %4d   2C53T %s" % (n, len(tables), label, shape["low"], shape["high"], seen["text"]))
    finally:
        link.on_event = None
        link.stream(0)
    return seen["frames"]


def read_sweep_log(path) -> tuple:
    """(kind, head, steps) of a log written by `sweep`. A step is {"n", "of", "label", "low", "high", "mean",
    "rms" (of the table, in its counts), "seconds" (it lasted), "stock" and "second" (the live readings of
    its last SWEEP_KEEP seconds, as read_meter_log gives them)}."""
    kind = head = None
    marks, frames = [], 0
    for line in Path(path).read_text().splitlines():
        if METER_LOG_FRAME.match(line):
            frames += 1
            continue
        m = SWEEP_HEAD.match(line)
        if m:
            kind, head = m.group(1), m.group(2)
            continue
        m = SWEEP_MARK.match(line)
        if m:
            marks.append({"n": int(m.group(1)), "of": int(m.group(2)), "label": m.group(3), "low": int(m.group(4)),
                          "high": int(m.group(5)), "mean": float(m.group(6)), "rms": float(m.group(7)), "at": frames})
    if kind is None or not marks:
        raise LinkError("%s has no step written by `sweep`" % path)
    readings, _, _, _ = read_meter_log(path)
    nature = "DC" if kind == "dc" else "AC"
    at, times, placed = 0, [], []
    for r in readings:                                      # each reading with the count of frames before it
        placed.append((at, r))
        if r["meter"] == "2C53T":
            times.append(r["seconds"])
            at += 1
    for k, mark in enumerate(marks):
        last = marks[k + 1]["at"] if k + 1 < len(marks) else frames
        if last <= mark["at"]:
            mark.update(seconds=0.0, stock=[], second=[])
            continue
        begins, ends = times[mark["at"]], times[last - 1]
        kept = [r for where, r in placed if mark["at"] <= where < last and r["seconds"] > ends - SWEEP_KEEP
                and r["value"] is not None and r["base"] == "V" and r["nature"] == nature]
        mark.update(seconds=ends - begins, stock=[r for r in kept if r["meter"] == "2C53T"],
                    second=[r for r in kept if r["meter"] == "second"])
    return kind, head, marks


def _volts_decimals(readings, default=None):
    """The decimals of these readings' display once it is put in volts: 105.27 mV has five."""
    found = [r["decimals"] - int(round(math.log10(PREFIX_SCALE.get(r["unit"][:len(r["unit"]) - len(r["base"])], 1.0)))) for r in readings]
    return max(found, default=default)


def _moving(readings) -> bool:
    """These readings of one meter at one step do not stay still: a lead that lost its contact for a
    moment, or a meter that had not arrived yet."""
    if not readings:
        return False
    values = [r["si"] for r in readings]
    count = 10.0 ** -_volts_decimals(readings)
    return max(values) - min(values) > max(SWEEP_STILL[0] * count, SWEEP_STILL[1] * abs(sum(values) / len(values)))


def sweep_lines(kind: str, head: str, steps: list) -> tuple:
    """(lines, rows) of what a sweep says: a line per step and what follows from them; a row per step for a
    file, (n, label, low, high, mean, rms, stock, frames, second, packets, moving). A step in which a meter's
    kept readings do not stay still is marked with `~` after that meter and takes no part in what follows
    from the steps; "moving" names the meter, or "both"."""
    lines = ["sweep        %s: %s" % (kind, head)]
    rows, both, still = [], [], []
    for st in steps:
        a = sum(r["si"] for r in st["stock"]) / len(st["stock"]) if st["stock"] else None
        b = sum(r["si"] for r in st["second"]) / len(st["second"]) if st["second"] else None
        moves = (_moving(st["stock"]), _moving(st["second"]))
        rows.append((st["n"], st["label"], st["low"], st["high"], st["mean"], st["rms"], a, len(st["stock"]), b, len(st["second"]),
                     {(True, True): "both", (True, False): "2C53T", (False, True): "second"}.get(moves, "")))
        still.append(not any(moves))
    if kind == "dc":
        lines.append("%5s %6s  %-20s %-24s %s" % ("step", "table", "2C53T (frames)", "second meter (packets)", "2C53T against it"))
    else:
        lines.append("%5s %-20s %6s %8s  %-22s %-24s %-21s %s" % ("step", "table", "crest", "rms", "2C53T (frames)",
                                                                  "second meter (packets)", "2C53T against it", "shown"))
    for st, row, quiet in zip(steps, rows, still):
        n, label, low, high, mean, rms, a, na, b, nb, moving = row
        decimals = _volts_decimals(st["stock"], 4)
        mine = "none" if a is None else "%.*f V (%d)%s" % (decimals, a, na, " ~" if moving in ("2C53T", "both") else "")
        other = "none" if b is None else "%.*f V (%d)%s" % (decimals + 1, b, nb, " ~" if moving in ("second", "both") else "")
        apart = ""
        if a is not None and b is not None and quiet:
            apart = "%+.*f V" % (decimals + 1, a - b)
            if abs(b) > 20 * 10 ** -decimals:
                apart += ", %+.2f %%" % (100 * (a / b - 1))
                both.append((st, 100 * (a / b - 1)))
        if kind == "dc":
            lines.append(("%5d %6.0f  %-20s %-24s %s" % (n, mean, mine, other, apart)).rstrip())
        else:
            crest = max(high - mean, mean - low) / rms if rms else 0.0
            shown = Counter(r["extra"] for r in st["stock"] if r["extra"]).most_common(1)
            lines.append(("%5d %-20s %6.2f %8.2f  %-22s %-24s %-21s %s" % (n, label, crest, rms, mine, other, apart,
                                                                          shown[0][0] if shown else "")).rstrip())
    if not all(still):
        names = [str(row[0]) for row, quiet in zip(rows, still) if not quiet]
        if len(names) > 12:
            by = ["the %s in %d" % (name, sum(1 for row in rows if row[10] in (key, "both")))
                  for name, key in (("2C53T", "2C53T"), ("second meter", "second"))]
            lines.append("moving       ~ a meter's readings did not stay still in what is kept of %d of the %d steps (%s): left out of "
                         "what follows" % (len(names), len(rows), ", ".join(by)))
        else:
            lines.append("moving       ~ a meter's readings did not stay still in what is kept of step%s %s: left out of what follows"
                         % ("" if len(names) == 1 else "s", ", ".join(names)))
    if both:
        offs = [o for _, o in both]
        lines.append("difference   %+.2f %% to %+.2f %% over the %d step%s above twenty counts with both meters"
                     % (min(offs), max(offs), len(offs), "" if len(offs) == 1 else "s"))
    every = rows
    steps = [st for st, quiet in zip(steps, still) if quiet]
    rows = [row for row, quiet in zip(rows, still) if quiet]
    if kind == "dc":
        pts = [(row[4], row[8]) for row in rows if row[8] is not None]
        name = "second meter"
        if len(pts) < 3:
            pts, name = [(row[4], row[6]) for row in rows if row[6] is not None], "2C53T"
        if len(pts) >= 3:
            n = len(pts)
            mx, my = sum(x for x, _ in pts) / n, sum(y for _, y in pts) / n
            sxx = sum((x - mx) ** 2 for x, _ in pts)
            if sxx > 0:
                slope = sum((x - mx) * (y - my) for x, y in pts) / sxx
                worst = max(abs(y - (my + slope * (x - mx))) for x, y in pts)
                lines.append("the output   by the %s, %.4f mV a count of the table and %+.2f mV at none; no step further than "
                             "%.2f mV from that line" % (name, 1000 * slope, 1000 * (my - slope * mx), 1000 * worst))
        for (s0, r0), (s1, r1) in zip(zip(steps, rows), zip(steps[1:], rows[1:])):
            d0, d1 = _volts_decimals(s0["stock"]), _volts_decimals(s1["stock"])
            if None not in (d0, d1, r0[6], r1[6]) and d0 != d1 and r1[0] == r0[0] + 1:
                lines.append("range        %d decimals at %.*f V, %d at %.*f V, going %s"
                             % (d0, d0, r0[6], d1, d1, r1[6], "up" if r1[4] > r0[4] else "down"))
    else:
        sines = [(row, st) for st, row in zip(steps, rows) if row[1].startswith("sine") and row[5] > 0]
        if sines:
            most = max(row[5] for row, _ in sines)
            ref = next(row for row, _ in sines if row[5] >= 0.999 * most)       # the first of the largest
            for name, col in (("2C53T", 6), ("second meter", 8)):
                if ref[col] is None:
                    continue
                per = ref[col] / ref[5]
                parts = ["%d: %+.2f %%" % (row[0], 100 * (row[col] / row[5] / per - 1))
                         for row in rows if row[col] is not None and row[5] > 0 and row is not ref]
                lines.append("%-12s %.4f mV for a count of rms at step %d; the others against that, %s"
                             % (name, 1000 * per, ref[0], ", ".join(parts)))
        if kind == "frequency":
            # the 2C53T over the second meter at each frequency, against that at the first; where it goes under 70.7 %
            at = [(int(SWEEP_AT_HERTZ.match(row[1]).group(1)), row[6] / row[8]) for row in rows
                  if SWEEP_AT_HERTZ.match(row[1]) and row[6] and row[8]]
            if len(at) >= 2:
                first = at[0][1]
                lines.append("response     the 2C53T over the second meter, against that at %d Hz: %s"
                             % (at[0][0], ", ".join("%d Hz %+.2f %%" % (f, 100 * (r / first - 1)) for f, r in at[1:])))
                half = first / math.sqrt(2)
                for (f0, r0), (f1, r1) in zip(at, at[1:]):
                    if f1 > f0 and r0 >= half > r1:
                        x = math.log(f0) + (math.log(half) - math.log(r0)) * (math.log(f1) - math.log(f0)) / (math.log(r1) - math.log(r0))
                        lines.append("half power   70.7 %% of that is crossed between %d and %d Hz: %.0f Hz on a straight line in "
                                     "logarithmic axes" % (f0, f1, math.exp(x)))
                        break
    return lines, every


# ---- a junction from a DC sweep: the second meter across the part, the generator through a resistor
#
# `curve` reads the part's voltage with the oscilloscope, 40 mV a count at 1 V a division. A multimeter on
# the part while `sweep dc` steps the generator reads it to 0.1 mV, and the current follows from what the
# generator gives at each table, the resistor and the generator's own output resistance.

JUNCTION_COUNT_VOLTS = 0.0008010    # the generator's open output for a count of the table (Brymen BM869s, 2026-12-02)
JUNCTION_OFFSET_VOLTS = -0.00073    # ... and at none, when the sweep's own first step does not give it
JUNCTION_SOURCE_OHMS = 52.0         # the generator's output resistance (2026-12-01 and 2026-12-02)
JUNCTION_METER_OHMS = 10e6          # the second meter across the part
JUNCTION_KT_Q = 0.025693            # volts at 25 degC
JUNCTION_CURRENTS = (1e-4, 5e-4, 1e-3, 2e-3)
JUNCTION_LEFT = 0.003               # volts rms: a fit that leaves more is not a junction


def junction_points(steps: list, ohms: float, source_ohms: float = JUNCTION_SOURCE_OHMS, meter_ohms: float = JUNCTION_METER_OHMS) -> tuple:
    """(points, offset) of a `sweep dc` log with the second meter across the part: (amperes, volts, table) per
    step, and the generator's open output at no count, in volts.

    The part's voltage is the mean of the second meter's last three readings of each step: on small steps
    that meter is still arriving at the end of a short one. The offset is taken from the first step when
    its table is under 0.1 V, where no junction conducts and the meter reads the open output itself."""
    seen = [(st["mean"], [r["si"] for r in st["second"]][-3:]) for st in steps]
    seen = [(count, sum(v) / len(v)) for count, v in seen if v]
    if len(seen) < 5:
        raise LinkError("a junction takes a `sweep dc` log with the second meter in DC volts across the part")
    offset = JUNCTION_OFFSET_VOLTS
    if seen[0][0] * JUNCTION_COUNT_VOLTS < 0.1:
        offset = seen[0][1] - seen[0][0] * JUNCTION_COUNT_VOLTS
    points = []
    for count, volts in seen:
        given = count * JUNCTION_COUNT_VOLTS + offset
        points.append(((given - volts) / (ohms + source_ohms) - volts / meter_ohms, volts, count))
    return points, offset


def _solve(rows: list, values: list) -> list:
    """The least-squares coefficients of VALUES on the columns of ROWS (normal equations, by elimination)."""
    n = len(rows[0])
    a = [[sum(r[i] * r[j] for r in rows) for j in range(n)] + [sum(r[i] * v for r, v in zip(rows, values))] for i in range(n)]
    for i in range(n):
        pivot = max(range(i, n), key=lambda k: abs(a[k][i]))
        a[i], a[pivot] = a[pivot], a[i]
        for k in range(i + 1, n):
            f = a[k][i] / a[i][i]
            a[k] = [x - f * y for x, y in zip(a[k], a[i])]
    out = [0.0] * n
    for i in reversed(range(n)):
        out[i] = (a[i][n] - sum(a[i][j] * out[j] for j in range(i + 1, n))) / a[i][i]
    return out


def junction_fit(points: list, low: float, high: float) -> dict:
    """V = slope x ln(I) + level + ohms x I through the points with LOW <= I <= HIGH: a junction with a
    resistance in series. {"points", "low", "high" (amperes, of those used), "decade" (volts for a tenfold of
    current), "n" (at 25 degC), "saturation" (amperes), "ohms", "left", "worst" (volts)}."""
    used = [(i, v) for i, v, _ in points if low <= i <= high]
    if len(used) < 6 or max(i for i, _ in used) < 3 * min(i for i, _ in used):
        raise LinkError("no junction to fit: %d points between %s and %s" % (len(used), _eng(low, "A"), _eng(high, "A")))
    rows = [[math.log(i), 1.0, i] for i, _ in used]
    slope, level, ohms = _solve(rows, [v for _, v in used])
    if slope <= 0:
        raise LinkError("the voltage does not rise with the current: is the second meter across the part?")
    away = [v - (slope * math.log(i) + level + ohms * i) for i, v in used]
    return {"points": len(used), "low": min(i for i, _ in used), "high": max(i for i, _ in used), "decade": slope * math.log(10),
            "n": slope / JUNCTION_KT_Q, "saturation": math.exp(-level / slope), "ohms": ohms,
            "left": math.sqrt(sum(x * x for x in away) / len(away)), "worst": max(abs(x) for x in away)}


def junction_voltage_at(points: list, amperes: float):
    """The part's voltage at a current, between the two points around it on a logarithmic axis; None outside them."""
    live = sorted((i, v) for i, v, _ in points if i > 0)
    for (i0, v0), (i1, v1) in zip(live, live[1:]):
        if i0 <= amperes <= i1:
            return v0 + (v1 - v0) * (math.log(amperes) - math.log(i0)) / (math.log(i1) - math.log(i0))
    return None


def cmd_junction(args) -> int:
    """A part's current against its voltage from a DC sweep with the second meter across it, and the junction that fits."""
    kind, head, steps = read_sweep_log(args.log)
    if kind != "dc":
        raise LinkError("%s is a %s sweep: a junction takes `sweep dc`" % (args.log, kind))
    top = max(range(len(steps)), key=lambda k: steps[k]["mean"])
    back = steps[top:][::-1] if 0 < top < len(steps) - 1 and steps[-1]["mean"] < steps[top]["mean"] else []
    if back:
        steps = steps[:top + 1]
    points, offset = junction_points(steps, args.ohms, args.source_ohms, args.meter_ohms)
    top = max(points, key=lambda p: p[0])
    print("sweep        %s: %d steps; %s in series, %s in the generator, %s across the part"
          % (args.log, len(points), _eng(args.ohms, "ohm"), _eng(args.source_ohms, "ohm"), _eng(args.meter_ohms, "ohm")))
    print("the source   %.4f mV a count of the table and %+.2f mV at none" % (1000 * JUNCTION_COUNT_VOLTS, 1000 * offset))
    print("reached      %.4f V across the part and %s through it" % (top[1], _eng(top[0], "A")))
    for amperes in JUNCTION_CURRENTS:
        volts = junction_voltage_at(points, amperes)
        if volts is not None:
            print("%-12s %.4f V" % ("at " + _eng(amperes, "A"), volts))
    fit = junction_fit(points, args.low, args.high)
    if fit["left"] > JUNCTION_LEFT:
        raise LinkError("this is not a junction with a resistance in series: the best one leaves %.1f mV rms. Is the second "
                        "meter across the part?" % (1000 * fit["left"]))
    print("junction     %.1f mV for each tenfold of current: n = %.2f at 25 degC, %s of saturation current, %.1f ohm in series"
          % (1000 * fit["decade"], fit["n"], _eng(fit["saturation"], "A"), fit["ohms"]))
    print("fit          %d points from %s to %s; %.2f mV rms left, none over %.2f mV"
          % (fit["points"], _eng(fit["low"], "A"), _eng(fit["high"], "A"), 1000 * fit["left"], 1000 * fit["worst"]))
    returning = []
    if back:
        # the sweep came back down through the same tables: a second curve, and what the part did meanwhile
        returning, _ = junction_points(back, args.ohms, args.source_ohms, args.meter_ohms)
        again = junction_fit(returning, args.low, args.high)
        print("coming down  %.1f mV for each tenfold of current: n = %.2f, %.1f ohm in series; %.2f mV rms left"
              % (1000 * again["decade"], again["n"], again["ohms"], 1000 * again["left"]))
        apart = sorted(1000 * (down[1] - up[1]) for up, down in zip(points, returning) if up[2] == down[2] and up[0] >= args.low)
        if apart:
            print("the two      at the same table the part has %+.2f mV coming down against going up (the middle one of %d; "
                  "%+.2f to %+.2f)" % (apart[len(apart) // 2], len(apart), apart[0], apart[-1]))
    if args.csv:
        with open(args.csv, "w", newline="") as f:
            f.write("table,volts,amperes,way\n")
            for way, some in (("up", points), ("down", returning)):
                for amperes, volts, count in some:
                    f.write("%.2f,%r,%r,%s\n" % (count, volts, amperes, way))
        print("csv          %d points written to %s" % (len(points) + len(returning), args.csv))
    return 0


def cmd_freq(link: Link, args) -> int:
    """Set the generator's frequency, or show it."""
    info = link.info()
    g = decode_generator(link.read(GENERATOR_ADDR, GENERATOR_LEN))
    if args.hertz is None:
        print("generator    %d Hz, output %s" % (g["frequency_hz"], "on" if g["flag0"] else "off"))
        return 0
    if not info["features"] & FEATURE_FREQ:
        raise LinkError("this patch (%d) cannot set the generator's frequency: it takes patch 7" % info["patch"])
    r = link.freq(args.hertz)
    now = decode_generator(link.read(GENERATOR_ADDR, GENERATOR_LEN))
    if now["frequency_hz"] != args.hertz:
        raise LinkError("the instrument has %d Hz after the request" % now["frequency_hz"])
    print("generator    %d Hz (it had %d): divider %d, period %d, which a clock of %d MHz makes %.6g Hz"
          % (args.hertz, g["frequency_hz"], r["divider"], r["period"], GENERATOR_CLOCK // 1000000, r["hertz"]))
    if not r["on"]:
        print("output       off: the timer was not touched; stock programs it from this frequency when the output is switched on")
    print("screen       the instrument's own screen keeps the number it drew last until it draws the generator again")
    return 0


def looks_line(st: dict) -> str:
    """The multimeter's two looks, as a KEY answer has them."""
    if st["watching"] not in VOLTS_FUNCTIONS:
        return "none: the multimeter is not in its voltage entry"
    look = lambda seconds: "counts for %.1f s more" % seconds if seconds else "not made"
    return "DC %s, AC %s; now in %s volts, under 1 V for %.2f s with %d frame%s" % (
        look(st["look_dc"]), look(st["look_ac"]), VOLTS_FUNCTIONS[st["watching"]], st["run"] / 100.0, st["frames"],
        "" if st["frames"] == 1 else "s")


def follow_order(link: Link, order: dict, seconds: float = 2.5):
    """Ask after an order until it is no longer waiting: (its last answer, whether the link went away)."""
    seq = order["seq"]
    deadline = time.monotonic() + seconds
    while order["result"] == KEY_WAITING and order["seq"] == seq and time.monotonic() < deadline:
        time.sleep(0.03)
        try:
            order = link.key(0)
        except (LinkError, OSError):
            return order, True                      # a change of mode takes the bus away for a second
    return order, False


def make_looks(link: Link) -> bool:
    """Have the multimeter, in its voltage entry, look at the leads in DC and in AC volts, with MOVE
    between the two, until the image has both looks. False if it does not get them: the screen is
    not under 1 V in one of the two, or is held, or the multimeter left the entry."""
    def wait(function: int) -> bool:
        """Until the look of `function` is there, while that is the function being watched."""
        deadline = time.monotonic() + KEY_LOOK_SECONDS + KEY_LOOK_VALID_SECONDS
        while time.monotonic() < deadline:
            st = link.key(0)
            if st["watching"] != function:
                return False
            if st["look_dc" if function == 1 else "look_ac"] > 0:
                return True
            time.sleep(0.1)
        return False

    def why() -> str:
        """What stock's own state says of a screen that may read under 1 V and still be no look."""
        state = link.read(METER_STATE_ADDR, 24)
        if state[20] == 1:
            return " (HOLD is on: the screen is not a reading)"
        if state[21] == 1:
            return " (the reference of PRM is on: the screen is the reading less another, not what is on the leads)"
        return ""

    reason = why()
    if reason:                                      # no number on that screen will make a look
        print("look         no look can be made%s: nothing was sent" % reason)
        return False
    for attempt in range(3):
        st = link.key(0)
        here = st["watching"]
        if here not in VOLTS_FUNCTIONS:
            print("look         the multimeter is not in its voltage entry")
            return False
        if st["look_dc"] > 0 and st["look_ac"] > 0:
            return True
        other = 3 - here
        if st["look_dc" if other == 1 else "look_ac"] > 0:
            here, other = other, here               # only the function it is on is missing
        else:
            if not wait(here):
                print("look         in %s volts the multimeter does not stay under 1 V for %.1f s: nothing was sent%s"
                      % (VOLTS_FUNCTIONS[here], KEY_LOOK_SECONDS, why()))
                return False
            print("look         %s volts: under 1 V" % VOLTS_FUNCTIONS[here])
            order, lost = follow_order(link, link.key(KEYS["move"][0]))
            if lost or order["result"] != KEY_SENT:
                print("look         MOVE, to go to %s volts: %s" % (VOLTS_FUNCTIONS[other], KEY_RESULTS.get(order["result"], order["result"])))
                return False
            deadline = time.monotonic() + 2.0       # the key task, the meter chip and its first frame
            while link.key(0)["watching"] != other and time.monotonic() < deadline:
                time.sleep(0.05)
        if not wait(other):
            print("look         in %s volts the multimeter does not stay under 1 V for %.1f s: nothing more was sent, and it "
                  "is left in %s volts%s" % (VOLTS_FUNCTIONS[other], KEY_LOOK_SECONDS, VOLTS_FUNCTIONS[other], why()))
            return False
        print("look         %s volts: under 1 V" % VOLTS_FUNCTIONS[other])
    st = link.key(0)
    return st["look_dc"] > 0 and st["look_ac"] > 0


def cmd_boxes(link: Link, args) -> int:
    """Empty the multimeter's MAX, MEAN and MIN boxes, as SAVE does on an image with --boxes-reset."""
    info = link.info()
    if not info.get("features2", 0) & FEATURE2_BOXES:
        raise LinkError("this image does not empty the boxes: it needs --key-orders with --boxes-reset")
    if info["mode"] != 1:
        print("mode         %d (%s): the boxes are the multimeter's, nothing was done" % (info["mode"], MODES.get(info["mode"], "unknown")))
        return 1
    before = link.key(0)["boxes"]
    after = link.key(0, flag=KEY_BOXES)["boxes"]
    if after == before and before != 255:
        print("boxes        not emptied: the instrument left the multimeter between the two requests")
        return 1
    print("boxes        MAX, MEAN and MIN emptied (%d so far)" % after)
    return 0


# The generator's screen as stock keeps it (docs/stock_v120_notes.md): ms[0xF69] is 0 with the list of
# waveforms open, 1 with the cursor on one of the rows under it and 2 while that row's value is being
# changed; the low nibble of ms[0xF6B] is the row (0 the frequency, 1 the duty where the waveform has
# one, 2 the amplitude) and its high nibble the digit that up and down change.
GEN_ROWS = {0: "the frequency", 1: "the duty", 2: "the amplitude"}
GEN_ROW_AMPLITUDE = 2
GEN_AMPLITUDE_TENTHS = (1, 30)          # what stock's own keys keep it within: 0.1 to 3.0 V


def cmd_amplitude(link: Link, args) -> int:
    """Set the signal generator's amplitude with the instrument's own keys, ordered one at a time: to
    the amplitude's row, into it, up or down a tenth of a volt at a time, out again, and back to where
    the cursor was. After each key stock's own bytes are read, and the next is only given if they say
    what that key does; so the amplitude is changed by stock's handler, which rebuilds the table of
    samples, draws the number and keeps it within 0.1 and 3.0 V."""
    info = link.info()
    gen = link.read(GENERATOR_ADDR, GENERATOR_LEN)
    if args.volts is None:
        print("amplitude    %.1f V" % (gen[9] / 10))
        return 0
    if not info["features"] & FEATURE_KEYS:
        raise LinkError("this image takes no key orders (it needs --key-orders): set the amplitude with the instrument's keys")
    tenths = round(args.volts * 10)
    if abs(args.volts * 10 - tenths) > 1e-6 or not GEN_AMPLITUDE_TENTHS[0] <= tenths <= GEN_AMPLITUDE_TENTHS[1]:
        raise LinkError("the amplitude is %.1f to %.1f V in steps of 0.1 V. Nothing was sent"
                        % (GEN_AMPLITUDE_TENTHS[0] / 10, GEN_AMPLITUDE_TENTHS[1] / 10))
    if info["mode"] != 3:
        raise LinkError("mode %d (%s): the amplitude is the signal generator's (`press generator` goes there). Nothing was sent"
                        % (info["mode"], MODES.get(info["mode"], "unknown")))

    def state():
        ui, block = link.read(UI_ADDR, UI_LEN), link.read(GENERATOR_ADDR, GENERATOR_LEN)
        return {"mode": ui[8], "level": ui[9], "row": ui[11] & 0x0F, "digit": ui[11] >> 4, "tenths": block[9]}

    keys = []

    def tap(name: str, want, meaning: str) -> dict:
        """Order one key and read the screen's bytes until they are what the key does, or half a second has gone."""
        order, lost = follow_order(link, link.key(KEYS[name][0]))
        if lost or order["result"] != KEY_SENT:
            raise LinkError("after %d keys, `%s` was not sent (%s). The screen is where those keys left it"
                            % (len(keys), name, "the link went away" if lost else KEY_RESULTS.get(order["result"], order["result"])))
        keys.append(name)
        deadline = time.monotonic() + 0.5
        while True:
            now = state()
            if want(now) or time.monotonic() > deadline:
                break
            time.sleep(0.03)
        if not want(now):
            raise LinkError("after `%s` (key %d of this command) the generator's screen is not %s: level %d, row %d, digit %d, "
                            "%.1f V. Stopped there; nothing more was sent"
                            % (name, len(keys), meaning, now["level"], now["row"], now["digit"], now["tenths"] / 10))
        return now

    at = start = state()
    if start["mode"] != 3 or start["level"] not in (0, 1, 2) or start["row"] not in GEN_ROWS:
        raise LinkError("the generator's screen is not in a state this command knows (level %d, row %d). Nothing was sent"
                        % (start["level"], start["row"]))
    print("amplitude    %.1f V, to be %.1f V" % (start["tenths"] / 10, tenths / 10))
    if start["tenths"] == tenths:
        print("keys         none: it is that already")
        return 0
    if at["level"] != 1:                            # out of the list of waveforms, or out of a value being changed
        at = tap("ok", lambda s: s["level"] == 1, "on a row")
    for _ in range(3):
        if at["row"] == GEN_ROW_AMPLITUDE:
            break
        row = at["row"]
        at = tap("down", lambda s: s["level"] == 1 and s["row"] > row, "on a row further down")
    if at["row"] != GEN_ROW_AMPLITUDE:
        raise LinkError("the cursor did not reach the amplitude's row (it is on row %d). Stopped there" % at["row"])
    at = tap("ok", lambda s: s["level"] == 2 and s["row"] == GEN_ROW_AMPLITUDE, "changing the amplitude")
    if at["digit"] != 0:                            # stock enters a row on its lowest digit
        raise LinkError("the cursor is not on the digit of the tenths (digit %d). Stopped there, in the amplitude's row" % at["digit"])
    while at["tenths"] != tenths:
        step = 1 if at["tenths"] < tenths else -1
        expected = at["tenths"] + step
        at = tap("up" if step > 0 else "down", lambda s: s["level"] == 2 and s["tenths"] == expected, "at %.1f V" % (expected / 10))
    at = tap("ok", lambda s: s["level"] == 1, "back on the amplitude's row")
    for _ in range(3):                              # and the cursor back where it was
        if at["row"] == start["row"]:
            break
        row = at["row"]
        at = tap("up", lambda s: s["level"] == 1 and s["row"] < row, "on a row further up")
    if start["level"] == 0:
        at = tap("menu", lambda s: s["level"] == 0, "on the list of waveforms")
    elif start["level"] == 2:
        at = tap("ok", lambda s: s["level"] == 2, "changing %s again" % GEN_ROWS[start["row"]])
    print("keys         %d of the instrument's own: %s" % (len(keys), " ".join(keys)))
    print("amplitude    %.1f V" % (at["tenths"] / 10))
    for line in status_lines(3, link.read(METER_STATE_ADDR, METER_STATE_LEN), link.read(SCOPE_STATE_ADDR, SCOPE_STATE_LEN),
                             link.read(SCOPE_MEASURED_ADDR, 96), link.read(GENERATOR_ADDR, GENERATOR_LEN),
                             link.read(ARROWS_ADDR, 1)[0], link.menu_names(info)):
        if line.startswith("generator"):
            print(line)
    return 0 if at["tenths"] == tenths and (at["level"], at["row"]) == (start["level"], start["row"]) else 1


# ---- named orders: a setting asked for by its value, reached with stock's own keys -------------
# `timebase`, `volts`, `waveform`, `duty` and `function` do what `amplitude` does: read stock's
# bytes, order one key (a KEY request, which the image's own rules take or refuse), read the bytes
# again, and order the next only if they say what that key does. What changes the setting is stock's
# handler for the key, as when a person presses it; the tool writes nothing. What each key does is
# from the unit's guided logs (docs/stock_v120_notes.md, "What each key did on the unit") and, for
# the ends of each scale and the cases nobody pressed, from stock's own handlers run in emulation
# (test/test_link_emu.py).
TIMEBASE_LAST = 28                      # where stock's keys stop: 20 s per division; index 0 is 10 ns
VOLTS_LAST = 9                          # 10 V per division at X1; index 0 is 10 mV
GEN_DUTY = (0, 100)                     # what stock's own keys keep the duty within, in percent
GEN_DUTY_WAVEFORMS = (1, 2)             # the waveforms whose screen has the duty's row: square and sawtooth
GEN_ROW_DUTY = 1
METER_SOURCE_ENTRIES = (2, 3, 4)        # continuity and diode, resistance, capacitance: the instrument's own source on the leads
METER_ENTRY_TEMPERATURE = 5             # where the image always refuses left (link.c, key_refusal)
# The multimeter's functions by the name `function` takes: the entry of its menu and what stock's byte
# of "what is being measured" says there (None in Automatic, where the meter chip decides).
METER_NAMES = {"auto": (0, None), "dcv": (1, 1), "acv": (1, 2), "continuity": (2, 3), "diode": (2, 4), "ohm": (3, 5),
               "cap": (4, 6), "temp": (5, 7), "dcma": (6, 8), "acma": (6, 9), "dca": (7, 10), "aca": (7, 11)}
# What stock's byte says in each entry once its handler is through: the first is where left and right arrive.
METER_ENTRY_MEASURES = {1: (1, 2), 2: (3, 4), 3: (5,), 4: (6,), 5: (7,), 6: (8, 9), 7: (10, 11)}
KEY_BUSY_SECONDS = 2.0                  # how long an order refused as "busy" is given again for


class Taps:
    """Keys ordered one at a time for a named order, each checked against stock's own bytes afterwards.
    `state()` reads those bytes into a dict and `where(state)` says them in words, for the message of
    a key that did not do what it does."""

    def __init__(self, link: Link, state, where, seconds: float = 0.5):
        self.link, self.state, self.where, self.seconds = link, state, where, seconds
        self.keys, self.busy = [], 0

    def tap(self, name: str, want, meaning: str, looks: bool = False) -> dict:
        code = KEYS[name][0]
        order, lost = follow_order(self.link, self.link.key(code))
        deadline = time.monotonic() + KEY_BUSY_SECONDS
        while not lost and order["result"] == KEY_BUSY and time.monotonic() < deadline:
            # the instrument was in the middle of something (the key before, as a rule): the order
            # ended there and nothing was sent, so it is given again
            self.busy += 1
            time.sleep(0.2)
            order, lost = follow_order(self.link, self.link.key(code))
        if looks and not lost and order["result"] == KEY_LOOK and code in KEY_LOOK_KEYS:
            # the image wants to have seen under 1 V in DC and in AC before this key. It watches the
            # voltage entry from the first scan the multimeter is in it, 10 ms after the key that got
            # there; an order given sooner is answered before that
            deadline = time.monotonic() + 0.5
            while order["watching"] not in VOLTS_FUNCTIONS and time.monotonic() < deadline:
                time.sleep(0.05)
                order = self.link.key(0)
        if looks and not lost and order["result"] == KEY_LOOK and code in KEY_LOOK_KEYS and order["watching"] in VOLTS_FUNCTIONS:
            print("look         `%s` in the voltage entry: %s" % (name, looks_line(order)))
            if not make_looks(self.link):
                raise LinkError("after %d keys, `%s` was not sent: the multimeter did not get its two looks. It is where "
                                "those keys and the looks left it" % (len(self.keys), name))
            order, lost = follow_order(self.link, self.link.key(code))
        if lost or order["result"] != KEY_SENT:
            raise LinkError("after %d keys, `%s` was not sent (%s). The instrument is where those keys left it"
                            % (len(self.keys), name, "the link went away" if lost else KEY_RESULTS.get(order["result"], order["result"])))
        self.keys.append(name)
        deadline = time.monotonic() + self.seconds
        while True:
            now = self.state()
            if want(now) or time.monotonic() > deadline:
                break
            time.sleep(0.03)
        if not want(now):
            raise LinkError("after `%s` (key %d of this command) the instrument is not %s: %s. Stopped there; nothing more was sent"
                            % (name, len(self.keys), meaning, self.where(now)))
        return now

    def lines(self) -> list:
        out = ["keys         %d of the instrument's own: %s" % (len(self.keys), " ".join(self.keys))]
        if self.busy:
            out.append("busy         %d order%s refused while the instrument was in the middle of something, and given again"
                       % (self.busy, "" if self.busy == 1 else "s"))
        return out


def named_order(link: Link, mode: int, what: str, go: str) -> dict:
    """INFO, for a named order that is about to send keys: the image has to take orders and the
    instrument be in the mode the setting belongs to."""
    info = link.info()
    if not info["features"] & FEATURE_KEYS:
        raise LinkError("this image takes no key orders (it needs --key-orders): set %s with the instrument's keys" % what)
    if info["mode"] != mode:
        raise LinkError("mode %d (%s): %s is the %s's (%s). Nothing was sent"
                        % (info["mode"], MODES.get(info["mode"], "unknown"), what, MODES[mode], go))
    return info


def status_line(link: Link, info: dict, starts: tuple) -> list:
    """The lines of `status` that start with one of `starts`, read now."""
    lines = status_lines(link.info()["mode"], link.read(METER_STATE_ADDR, METER_STATE_LEN), link.read(SCOPE_STATE_ADDR, SCOPE_STATE_LEN),
                         link.read(SCOPE_MEASURED_ADDR, 96), link.read(GENERATOR_ADDR, GENERATOR_LEN),
                         link.read(ARROWS_ADDR, 1)[0], link.menu_names(info))
    return [line for line in lines if line.lstrip().startswith(starts)]


def parse_quantity(text: str, units: dict, what: str, example: str) -> float:
    """`2ms`, `50 us`, `0.5V`: a number and one of `units` (lower case -> factor)."""
    m = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?|\.[0-9]+)\s*([a-zµμ]+)\s*", text.lower())
    if m is None or m.group(2) not in units:
        raise LinkError("%s is a number with its unit, like %s. Nothing was sent" % (what, example))
    return float(m.group(1)) * units[m.group(2)]


SECONDS_UNITS = {"ns": 1e-9, "us": 1e-6, "µs": 1e-6, "μs": 1e-6, "ms": 1e-3, "s": 1.0}      # both letters mu
VOLTS_UNITS = {"mv": 1e-3, "v": 1.0}


def scope_keys_state(link: Link) -> dict:
    scope, ui = link.read(SCOPE_STATE_ADDR, SCOPE_STATE_LEN), link.read(UI_ADDR, UI_LEN)
    return {"mode": ui[8], "timebase": scope[45], "volts": (scope[2], scope[3]), "probe": (10 if scope[6] == 1 else 1, 10 if scope[7] == 1 else 1),
            "on": scope[20] & 3, "arrows": link.read(ARROWS_ADDR, 1)[0]}


def scope_keys_where(s: dict) -> str:
    return "mode %d, %s per division, CH1 at index %d and CH2 at index %d of the ranges, channels %s, arrows' byte 0x%02X" % (
        s["mode"], _eng(seconds_per_div(s["timebase"]) or 0, "s"), s["volts"][0], s["volts"][1],
        "+".join("CH%d" % (i + 1) for i in (0, 1) if s["on"] & (1 << i)) or "none", s["arrows"])


def scope_arrows_to(taps: Taps, at: dict, mode: int) -> dict:
    """SELECT until the arrows are in `mode` (0 the scales, 1 the position, 2 the trigger level, 3 the
    cursors when they are on): each press is the next mode, or back to 0 after the last, and leaves
    the channel's bit as it is."""
    for _ in range(4):
        if at["arrows"] & 0x0F == mode:
            return at
        before = at["arrows"]
        at = taps.tap("select", lambda s: s["mode"] == 2 and s["arrows"] & 0x80 == before & 0x80
                      and s["arrows"] & 0x0F in ((before & 0x0F) + 1, 0) and s["arrows"] != before, "with the arrows in their next mode")
    if at["arrows"] & 0x0F != mode:
        raise LinkError("four presses of SELECT did not bring the arrows to mode %d (byte 0x%02X). Stopped there" % (mode, at["arrows"]))
    return at


def scope_arrows_channel(taps: Taps, at: dict, channel: int) -> dict:
    """MOVE if up and down are not acting on `channel` (0 or 1): bit 7 of the arrows' byte."""
    if (at["arrows"] >> 7) == channel:
        return at
    before = at["arrows"]
    return taps.tap("move", lambda s: s["mode"] == 2 and s["arrows"] == before ^ 0x80,
                    "with up and down acting on CH%d" % (channel + 1))


def scope_arrows_back(taps: Taps, at: dict, start: dict) -> dict:
    """The arrows' byte as it was found: the channel's bit, then the mode."""
    if at["on"] == 3 and (at["arrows"] ^ start["arrows"]) & 0x80:
        at = scope_arrows_channel(taps, at, start["arrows"] >> 7)
    return scope_arrows_to(taps, at, start["arrows"] & 0x0F)


def cmd_timebase(link: Link, args) -> int:
    """Set the oscilloscope's time base with the instrument's own keys: SELECT until the arrows change
    the scales, right for a faster one or left for a slower one, a step at a time, and SELECT again
    until the arrows are in the mode they were in."""
    scales = [_eng(seconds_per_div(i), "s") for i in range(TIMEBASE_LAST + 1)]
    if args.value is None:
        index = link.read(SCOPE_STATE_ADDR, SCOPE_STATE_LEN)[45]
        print("timebase     %s per division (index %d)" % (_eng(seconds_per_div(index) or 0, "s"), index))
        return 0
    seconds = parse_quantity(args.value, SECONDS_UNITS, "the time base", "2ms, 50us or 1s")
    wanted = next((i for i in range(TIMEBASE_LAST + 1) if abs(seconds_per_div(i) - seconds) <= 1e-6 * seconds), None)
    if wanted is None:
        raise LinkError("the time base goes %s, %s, %s ... %s per division, in steps of 1, 2 and 5. Nothing was sent"
                        % (scales[0], scales[1], scales[2], scales[-1]))
    info = named_order(link, 2, "the time base", "`press scope` goes there; with a panel or the menu up, `press menu` closes it")
    taps = Taps(link, lambda: scope_keys_state(link), scope_keys_where)
    at = start = taps.state()
    if start["timebase"] > TIMEBASE_LAST or start["arrows"] & 0x0F > 3:
        raise LinkError("the oscilloscope is not in a state this command knows (%s). Nothing was sent" % scope_keys_where(start))
    print("timebase     %s per division, to be %s" % (_eng(seconds_per_div(start["timebase"]), "s"), scales[wanted]))
    if start["timebase"] == wanted:
        print("keys         none: it is that already")
        return 0
    at = scope_arrows_to(taps, at, 0)
    while at["timebase"] != wanted:
        step = 1 if at["timebase"] < wanted else -1
        expected, volts = at["timebase"] + step, at["volts"]
        at = taps.tap("left" if step > 0 else "right", lambda s: s["mode"] == 2 and s["timebase"] == expected and s["volts"] == volts,
                      "at %s per division" % scales[expected])
    at = scope_arrows_back(taps, at, start)
    print("\n".join(taps.lines()))
    print("timebase     %s per division" % _eng(seconds_per_div(at["timebase"]), "s"))
    print("\n".join(status_line(link, info, ("scope", "arrows"))))
    return 0 if at["timebase"] == wanted and at["arrows"] == start["arrows"] else 1


def cmd_volts(link: Link, args) -> int:
    """Set a channel's volts per division with the instrument's own keys: SELECT until the arrows
    change the scales, MOVE if up and down are acting on the other channel, up for a larger range or
    down for a smaller one, a step at a time, and the arrows back as they were."""
    ch = {"ch1": 0, "1": 0, "ch2": 1, "2": 1}[args.channel.lower()]
    if args.value is None:
        s = scope_keys_state(link)
        print("volts        CH%d %s per division (index %d, probe X%d)%s" % (
            ch + 1, _eng((volts_per_div(s["volts"][ch]) or 0) * s["probe"][ch], "V"), s["volts"][ch], s["probe"][ch],
            "" if s["on"] & (1 << ch) else "; the channel is off"))
        return 0
    volts = parse_quantity(args.value, VOLTS_UNITS, "the volts per division", "500mV or 2V")
    info = named_order(link, 2, "the volts per division", "`press scope` goes there; with a panel or the menu up, `press menu` closes it")
    taps = Taps(link, lambda: scope_keys_state(link), scope_keys_where)
    at = start = taps.state()
    if max(start["volts"]) > VOLTS_LAST or start["arrows"] & 0x0F > 3 or start["timebase"] > TIMEBASE_LAST:
        raise LinkError("the oscilloscope is not in a state this command knows (%s). Nothing was sent" % scope_keys_where(start))
    probe = start["probe"][ch]
    ranges = [_eng(volts_per_div(i) * probe, "V") for i in range(VOLTS_LAST + 1)]
    wanted = next((i for i in range(VOLTS_LAST + 1) if abs(volts_per_div(i) * probe - volts) <= 1e-6 * volts), None)
    if wanted is None:
        raise LinkError("with its probe at X%d, CH%d goes %s, %s, %s ... %s per division, in steps of 1, 2 and 5. Nothing was sent"
                        % (probe, ch + 1, ranges[0], ranges[1], ranges[2], ranges[-1]))
    if not start["on"] & (1 << ch):
        raise LinkError("CH%d is off: its panel switches it on (`press ch%d`, `press ok` on the first row, `press menu`). Nothing was sent"
                        % (ch + 1, ch + 1))
    print("volts        CH%d %s per division, to be %s" % (ch + 1, ranges[start["volts"][ch]], ranges[wanted]))
    if start["volts"][ch] == wanted:
        print("keys         none: it is that already")
        return 0
    if start["on"] != 3 and (start["arrows"] >> 7) != ch:
        # stock's handlers go by the bit whatever is on (emulation), and its MOVE changes the bit only
        # with both channels on (emulation; on the unit MOVE did nothing with CH1 alone)
        raise LinkError("CH%d is the only channel on and up and down are acting on CH%d (the arrows' byte is 0x%02X), which MOVE "
                        "only changes with both channels on. Switch the other on (`press ch%d`, `press ok` on the first row, "
                        "`press menu`) and ask again. Nothing was sent" % (ch + 1, 2 - ch, start["arrows"], 2 - ch))
    at = scope_arrows_to(taps, at, 0)
    at = scope_arrows_channel(taps, at, ch)
    while at["volts"][ch] != wanted:
        step = 1 if at["volts"][ch] < wanted else -1
        expected, other, timebase = at["volts"][ch] + step, at["volts"][1 - ch], at["timebase"]
        at = taps.tap("up" if step > 0 else "down",
                      lambda s: s["mode"] == 2 and s["volts"][ch] == expected and s["volts"][1 - ch] == other and s["timebase"] == timebase,
                      "with CH%d at %s per division and the other channel as it was" % (ch + 1, ranges[expected]))
    at = scope_arrows_back(taps, at, start)
    print("\n".join(taps.lines()))
    print("volts        CH%d %s per division" % (ch + 1, ranges[at["volts"][ch]]))
    print("\n".join(status_line(link, info, ("scope", "arrows"))))
    return 0 if at["volts"][ch] == wanted and at["arrows"] == start["arrows"] else 1


def generator_keys_state(link: Link) -> dict:
    ui, block = link.read(UI_ADDR, UI_LEN), link.read(GENERATOR_ADDR, GENERATOR_LEN)
    return {"mode": ui[8], "level": ui[9], "row": ui[11] & 0x0F, "digit": ui[11] >> 4, "waveform": block[1], "duty": block[8]}


def generator_keys_where(s: dict) -> str:
    return "mode %d, level %d, row %d, digit %d, waveform %d, duty %d %%" % (s["mode"], s["level"], s["row"], s["digit"], s["waveform"], s["duty"])


def generator_rows(waveform: int) -> tuple:
    """The rows under a waveform: the frequency, the duty where it has one, the amplitude."""
    return (0, 1, 2) if waveform in GEN_DUTY_WAVEFORMS else (0, 2)


def generator_to_row(taps: Taps, at: dict, row: int) -> dict:
    """From the list of waveforms, a row or a value being changed, to the cursor on `row`."""
    if at["level"] != 1:                            # the blue key: in from the list, out of a value
        at = taps.tap("ok", lambda s: s["mode"] == 3 and s["level"] == 1, "on a row")
    for _ in range(3):
        if at["row"] == row:
            return at
        before = at["row"]
        if before < row:
            at = taps.tap("down", lambda s: s["level"] == 1 and before < s["row"] <= row, "on a row further down")
        else:
            at = taps.tap("up", lambda s: s["level"] == 1 and row <= s["row"] < before, "on a row further up")
    if at["row"] != row:
        raise LinkError("the cursor did not reach %s's row (it is on row %d). Stopped there" % (GEN_ROWS[row], at["row"]))
    return at


def generator_back(taps: Taps, at: dict, start: dict) -> tuple:
    """The cursor back on the level and the row it was found on, from a row; and what could not be put
    back, when the waveform no longer has that row."""
    note = ""
    if start["level"] == 0:
        return taps.tap("menu", lambda s: s["mode"] == 3 and s["level"] == 0, "on the list of waveforms"), note
    row = start["row"]
    if row not in generator_rows(at["waveform"]):
        row, note = 0, "this waveform has no row for %s: the cursor is left on the frequency's" % GEN_ROWS[start["row"]]
    at = generator_to_row(taps, at, row)
    if start["level"] == 2 and not note:
        at = taps.tap("ok", lambda s: s["mode"] == 3 and s["level"] == 2, "changing %s again" % GEN_ROWS[row])
    return at, note


def waveform_names(link: Link, info: dict) -> dict:
    names = dict(GENERATOR_WAVEFORMS)
    names.update(link.menu_names(info))
    return names


def waveform_index(text: str, names: dict) -> int:
    """The index of a waveform asked for by its number in the list or by its name, or the start or a
    part of its name when that is one waveform's alone."""
    if text.strip().isdigit():
        if int(text) not in names:
            raise LinkError("the list has waveforms 0 to %d. Nothing was sent" % max(names))
        return int(text)
    asked = text.strip().lower()
    for rule in (lambda n: n == asked, lambda n: n.startswith(asked), lambda n: asked in n):
        found = [i for i, name in sorted(names.items()) if rule(name.lower())]
        if len(found) == 1:
            return found[0]
        if found:
            raise LinkError("\"%s\" is %s. Nothing was sent" % (text, " and ".join("%d (%s)" % (i, names[i]) for i in found)))
    raise LinkError("no waveform of the list is called \"%s\": it has %s. Nothing was sent"
                    % (text, ", ".join("%d %s" % (i, name) for i, name in sorted(names.items()))))


def cmd_waveform(link: Link, args) -> int:
    """Choose the signal generator's waveform with the instrument's own keys: MENU to the list of
    waveforms, up or down an entry at a time, and the cursor back to the row and the level it was on."""
    info = link.info()
    names = waveform_names(link, info)
    asked = " ".join(args.name) if args.name else None
    if asked is None:
        now = link.read(GENERATOR_ADDR, GENERATOR_LEN)[1]
        print("waveform     %d (%s)" % (now, names.get(now, "not known")))
        for i, name in sorted(names.items()):
            print("  %2d  %s" % (i, name))
        return 0
    wanted = waveform_index(asked, names)
    named_order(link, 3, "the waveform", "`press generator` goes there")
    taps = Taps(link, lambda: generator_keys_state(link), generator_keys_where)
    at = start = taps.state()
    if start["level"] not in (0, 1, 2) or start["row"] not in GEN_ROWS or start["waveform"] not in names:
        raise LinkError("the generator's screen is not in a state this command knows (%s). Nothing was sent" % generator_keys_where(start))
    print("waveform     %d (%s), to be %d (%s)" % (start["waveform"], names[start["waveform"]], wanted, names[wanted]))
    if start["waveform"] == wanted:
        print("keys         none: it is that already")
        return 0
    if at["level"] == 2:
        at = taps.tap("menu", lambda s: s["mode"] == 3 and s["level"] == 1, "on a row")
    if at["level"] == 1:
        at = taps.tap("menu", lambda s: s["mode"] == 3 and s["level"] == 0, "on the list of waveforms")
    while at["waveform"] != wanted:
        step = 1 if at["waveform"] < wanted else -1
        expected = at["waveform"] + step
        at = taps.tap("down" if step > 0 else "up", lambda s: s["mode"] == 3 and s["level"] == 0 and s["waveform"] == expected,
                      "on waveform %d (%s)" % (expected, names[expected]))
    note = ""
    if start["level"] != 0:
        at, note = generator_back(taps, at, start)
    print("\n".join(taps.lines()))
    print("waveform     %d (%s)" % (at["waveform"], names.get(at["waveform"], "not known")))
    if note:
        print("cursor       %s" % note)
    print("\n".join(status_line(link, info, ("generator",))))
    return 0 if at["waveform"] == wanted else 1


def cmd_duty(link: Link, args) -> int:
    """Set the duty of the generator's square or sawtooth with the instrument's own keys: to the
    duty's row, into it, up or down one percent at a time, left to the tens and up or down ten at a
    time, out again, and the cursor back to where it was."""
    info = link.info()
    if args.percent is None:
        g = link.read(GENERATOR_ADDR, GENERATOR_LEN)
        print("duty         %d %%%s" % (g[8], "" if g[1] in GEN_DUTY_WAVEFORMS else
                                        ", which this waveform (%d) does not use: the square and the sawtooth do" % g[1]))
        return 0
    if not GEN_DUTY[0] <= args.percent <= GEN_DUTY[1]:
        raise LinkError("the duty is %d to %d %%, in whole percent. Nothing was sent" % GEN_DUTY)
    named_order(link, 3, "the duty", "`press generator` goes there")
    names = waveform_names(link, info)
    taps = Taps(link, lambda: generator_keys_state(link), generator_keys_where)
    at = start = taps.state()
    if start["level"] not in (0, 1, 2) or start["row"] not in GEN_ROWS or not GEN_DUTY[0] <= start["duty"] <= GEN_DUTY[1]:
        raise LinkError("the generator's screen is not in a state this command knows (%s). Nothing was sent" % generator_keys_where(start))
    if start["waveform"] not in GEN_DUTY_WAVEFORMS:
        raise LinkError("the duty is the square's and the sawtooth's (`waveform 1`, `waveform 2`): the generator is on waveform %d (%s), "
                        "whose screen has no row for it. Nothing was sent" % (start["waveform"], names.get(start["waveform"], "not known")))
    print("duty         %d %%, to be %d %%" % (start["duty"], args.percent))
    if start["duty"] == args.percent:
        print("keys         none: it is that already")
        return 0
    at = generator_to_row(taps, at, GEN_ROW_DUTY)
    at = taps.tap("ok", lambda s: s["level"] == 2 and s["row"] == GEN_ROW_DUTY, "changing the duty")
    if at["digit"] != 0:                            # stock enters a row on its lowest digit
        raise LinkError("the cursor is not on the digit of the units (digit %d). Stopped there, in the duty's row" % at["digit"])
    # the units first, then the tens: every step is towards the duty asked for, so none meets stock's ends
    tens = int((args.percent - at["duty"]) / 10)
    units = args.percent - at["duty"] - 10 * tens
    for digit, steps, size in ((0, units, 1), (1, tens, 10)):
        if not steps:
            continue
        if at["digit"] != digit:
            at = taps.tap("left", lambda s: s["level"] == 2 and s["row"] == GEN_ROW_DUTY and s["digit"] == digit, "on the digit of the tens")
        for _ in range(abs(steps)):
            expected = at["duty"] + (size if steps > 0 else -size)
            at = taps.tap("up" if steps > 0 else "down", lambda s: s["level"] == 2 and s["duty"] == expected, "at %d %%" % expected)
    at = taps.tap("ok", lambda s: s["level"] == 1 and s["row"] == GEN_ROW_DUTY, "back on the duty's row")
    at, _ = generator_back(taps, at, start)         # the waveform is the one it was: its rows too
    print("\n".join(taps.lines()))
    print("duty         %d %%" % at["duty"])
    print("\n".join(status_line(link, info, ("generator",))))
    return 0 if at["duty"] == args.percent and at["level"] == start["level"] and (at["level"] == 0 or at["row"] == start["row"]) else 1


def meter_route(entry: int, target: int) -> tuple:
    """The key that goes from one entry of the multimeter's menu to another, and how many times: right
    to the next entry or left to the one before, round the eight. Of the two ways, not the one that
    presses left in the temperature entry, which the image always refuses; then not the one that goes
    through the three entries where the instrument puts its own source on the leads on its way from
    one outside them to another; then the shorter, and right when they are as long."""
    ways = []
    for name, step in (("right", 1), ("left", -1)):
        pressed_in = [(entry + step * i) % 8 for i in range((step * (target - entry)) % 8)]
        if name == "left" and METER_ENTRY_TEMPERATURE in pressed_in:
            continue
        crosses = (entry not in METER_SOURCE_ENTRIES and target not in METER_SOURCE_ENTRIES
                   and any(e in METER_SOURCE_ENTRIES for e in pressed_in[1:]))
        ways.append((1 if crosses else 0, len(pressed_in), step < 0, name))
    crosses, presses, _, name = min(ways)
    return name, presses


def cmd_function(link: Link, args) -> int:
    """Choose the multimeter's function with the instrument's own keys: AUTO for Automatic, left or
    right round its menu for the others, and MOVE for the second function of an entry (AC, diode).
    The image's rules for those keys are `press`'s: in the voltage entry, left, right and AUTO want
    the multimeter to have shown under 1 V in DC and in AC, and the tool has it look."""
    def state():
        meter = link.read(METER_STATE_ADDR, 24)
        return {"mode": link.read(UI_ADDR, UI_LEN)[8], "entry": meter[5], "measuring": meter[6]}

    def where(s):
        return "mode %d, entry %d of the menu (%s), measuring %d (%s)" % (
            s["mode"], s["entry"], METER_MENU.get(s["entry"], "not known"), s["measuring"], METER_MEASURING.get(s["measuring"], "not known"))

    if args.name is None:
        s = state()
        print("function     %s" % where(s))
        print("names        %s" % ", ".join(sorted(METER_NAMES, key=lambda n: (METER_NAMES[n][0], METER_NAMES[n][1] or 0))))
        return 0
    entry, measuring = METER_NAMES[args.name]
    info = named_order(link, 1, "the function", "`press meter` goes there")
    taps = Taps(link, state, where, seconds=1.0)
    at = start = taps.state()
    if start["entry"] > 7:
        raise LinkError("the multimeter is not in a state this command knows (%s). Nothing was sent" % where(start))
    print("function     %s, to be %s" % (where(start).split(", ", 1)[1], args.name))
    if start["entry"] == entry and measuring in (None, start["measuring"]):
        print("keys         none: it is that already")
        return 0
    if at["entry"] != entry:
        if entry == 0:
            at = taps.tap("auto", lambda s: s["mode"] == 1 and s["entry"] == 0, "in Automatic", looks=True)
        else:
            name, presses = meter_route(at["entry"], entry)
            for _ in range(presses):
                expected = (at["entry"] + (1 if name == "right" else -1)) % 8
                at = taps.tap(name, lambda s: s["mode"] == 1 and s["entry"] == expected
                              and (expected == 0 or s["measuring"] in METER_ENTRY_MEASURES[expected]),
                              "on entry %d of the menu (%s)" % (expected, METER_MENU[expected]), looks=True)
    if measuring is not None:
        time.sleep(0.1)                             # stock's handler through, whatever instant the last reading was of
        at = taps.state()
    if measuring is not None and at["measuring"] != measuring:
        at = taps.tap("move", lambda s: s["mode"] == 1 and s["entry"] == entry and s["measuring"] == measuring,
                      "measuring %s" % METER_MEASURING[measuring])
    print("\n".join(taps.lines()))
    print("function     %s" % where(at).split(", ", 1)[1])
    print("\n".join(status_line(link, info, ("meter",))))
    return 0 if at["entry"] == entry and measuring in (None, at["measuring"]) else 1


# The rows of a channel's panel under its first: the row, the channel's byte in the oscilloscope's
# settings (CH1's; CH2's is the next), what it is, and the words for its two values.
CHANNEL_ROWS = {"probe": (1, 6, "the probe's factor", {"x1": 0, "x10": 1}),
                "coupling": (2, 0, "the coupling", {"ac": 0, "dc": 1}),
                "fft": (3, 10, "the FFT", {"off": 0, "on": 1})}


def channel_rows_state(link: Link) -> dict:
    scope, ui = link.read(SCOPE_STATE_ADDR, SCOPE_STATE_LEN), link.read(UI_ADDR, UI_LEN)
    return {"mode": ui[8], "level": ui[9], "panel": ui[10], "row": ui[11], "settings": bytes(scope[:12]), "on": scope[20] & 3}


def channel_rows_where(s: dict) -> str:
    return "mode %d, the menu's bytes %d, 0x%02X and 0x%02X (level, panel, row), the channels' twelve bytes %s" % (
        s["mode"], s["level"], s["panel"], s["row"], s["settings"].hex())


def cmd_channel_row(link: Link, args) -> int:
    """Set a channel's probe factor, its coupling or its FFT with the instrument's own keys: the
    channel's key puts its panel up, down or up bring the cursor to the row, the blue key changes
    the setting, which has two values, and MENU closes the panel."""
    row, offset, what, words = CHANNEL_ROWS[args.setting]
    ch = {"ch1": 0, "1": 0, "ch2": 1, "2": 1}[args.channel.lower()]
    said = {v: k.upper() if args.setting != "fft" else k for k, v in words.items()}
    if args.value is None:
        s = channel_rows_state(link)
        value = s["settings"][offset + ch]
        print("%-12s CH%d %s%s" % (args.setting, ch + 1, said.get(value, "byte %d, which this tool does not know" % value),
                                   "" if s["on"] & (1 << ch) else "; the channel is off"))
        return 0
    wanted = words[args.value.lower()]
    info = named_order(link, 2, what, "`press scope` goes there; with a panel or the menu up, `press menu` closes it")
    if not info.get("features2", 0) & FEATURE2_MENU:
        raise LinkError("this image does not take the blue key on that row of the panel: it needs --key-menu. Nothing was sent")
    taps = Taps(link, lambda: channel_rows_state(link), channel_rows_where)
    at = start = taps.state()
    now = start["settings"][offset + ch]
    if now not in said:
        raise LinkError("CH%d's byte for %s is %d, which this tool does not know. Nothing was sent" % (ch + 1, what, now))
    print("%-12s CH%d %s, to be %s" % (args.setting, ch + 1, said[now], said[wanted]))
    if now == wanted:
        print("keys         none: it is that already")
        return 0
    if not start["on"] & (1 << ch):
        # with the channel off stock's down does not leave the panel's first row (on the unit, 2026-12-04, and in emulation)
        raise LinkError("CH%d is off, and its panel then stays on its first row, which switches it on (`press ch%d`, `press ok`, "
                        "`press menu`). Nothing was sent" % (ch + 1, ch + 1))
    link.hold()                                     # a panel is mode 9, where the link stays only for a host that asks
    panel, settings = 3 + ch, start["settings"]
    after = settings[:offset + ch] + bytes([wanted]) + settings[offset + ch + 1:]
    try:
        at = taps.tap("ch%d" % (ch + 1), lambda s: (s["mode"], s["level"], s["panel"] & 0x0F) == (9, 1, panel) and s["row"] <= 3
                      and s["settings"] == settings, "with CH%d's panel up and nothing changed" % (ch + 1))
        while at["row"] != row:
            expected = at["row"] + (1 if at["row"] < row else -1)
            at = taps.tap("down" if at["row"] < row else "up",
                          lambda s: (s["mode"], s["level"], s["panel"] & 0x0F, s["row"]) == (9, 1, panel, expected)
                          and s["settings"] == settings, "with the cursor on row %d of the panel and nothing changed" % expected)
        at = taps.tap("ok", lambda s: (s["mode"], s["level"], s["panel"] & 0x0F, s["row"]) == (9, 1, panel, row)
                      and s["settings"] == after, "with %s of CH%d changed, and nothing else of the two channels" % (what, ch + 1))
        at = taps.tap("menu", lambda s: s["mode"] == 2 and s["settings"] == after, "back in the oscilloscope with the panel closed")
    except LinkError as error:
        if link.info()["mode"] == 9:
            raise LinkError("%s. A panel is up: `press menu` closes it" % str(error).rstrip(".")) from None
        raise
    print("\n".join(taps.lines()))
    print("%-12s CH%d %s" % (args.setting, ch + 1, said[at["settings"][offset + ch]]))
    print("\n".join(status_line(link, info, ("scope",))))
    return 0 if at["settings"] == after else 1


# The oscilloscope's display mode, the first entry of its menu: stock's byte ms[0x34] and its two values
# (on the unit, 2026-12-10: 1 with the screen drawing CH2 against CH1).
DISPLAY_OFFSET, DISPLAY_MODES = 0x34, {"yt": 0, "xy": 1}


def display_state(link: Link) -> dict:
    scope, ui = link.read(SCOPE_STATE_ADDR, SCOPE_STATE_LEN), link.read(UI_ADDR, UI_LEN)
    return {"mode": ui[8], "level": ui[9], "panel": ui[10], "row": ui[11], "display": scope[DISPLAY_OFFSET], "settings": bytes(scope[:12])}


def display_where(s: dict) -> str:
    return "mode %d, the menu's bytes %d, 0x%02X and 0x%02X (level, panel, row), the display's byte %d, the channels' twelve bytes %s" % (
        s["mode"], s["level"], s["panel"], s["row"], s["display"], s["settings"].hex())


def cmd_display(link: Link, args) -> int:
    """Set the oscilloscope's screen to Y-T (the channels against time) or X-Y (CH2 against CH1) with the
    instrument's own keys: MENU puts the menu's list up, the blue key goes into its first entry, the blue
    key again changes the mode, which has two values, and MENU twice closes the panel and the list."""
    said = {0: "Y-T", 1: "X-Y"}
    if args.value is None:
        now = display_state(link)["display"]
        print("display      %s" % said.get(now, "byte %d, which this tool does not know" % now))
        return 0
    wanted = DISPLAY_MODES[args.value.lower()]
    info = named_order(link, 2, "the display's mode", "`press scope` goes there; with a panel or the menu up, `press menu` closes it")
    if not info.get("features2", 0) & FEATURE2_MENU:
        raise LinkError("this image does not take MENU in the oscilloscope: it needs --key-menu. Nothing was sent")
    taps = Taps(link, lambda: display_state(link), display_where)
    at = start = taps.state()
    now, settings = start["display"], start["settings"]
    if now not in said:
        raise LinkError("the display's byte is %d, which this tool does not know. Nothing was sent" % now)
    print("display      %s, to be %s" % (said[now], said[wanted]))
    if now == wanted:
        print("keys         none: it is that already")
        return 0
    link.hold()                                     # the menu is mode 9, where the link stays only for a host that asks

    def up(level, entry, display):
        return lambda s: ((s["mode"], s["level"], s["panel"] & 0x0F) == (9, level, entry) and s["display"] == display
                          and s["settings"] == settings)
    try:
        at = taps.tap("menu", lambda s: (s["mode"], s["level"]) == (9, 0) and s["panel"] & 0x0F <= 7 and s["display"] == now
                      and s["settings"] == settings, "with the menu's list up and nothing changed")
        while at["panel"] & 0x0F:
            entry = (at["panel"] & 0x0F) - 1
            at = taps.tap("up", up(0, entry, now), "with the list's cursor on entry %d and nothing changed" % entry)
        at = taps.tap("ok", up(1, 0, now), "in the panel of the display's mode with nothing changed")
        at = taps.tap("ok", up(1, 0, wanted), "with the display's mode changed, and nothing of the two channels")
        at = taps.tap("menu", up(0, 0, wanted), "back on the menu's list")
        at = taps.tap("menu", lambda s: s["mode"] == 2 and s["display"] == wanted and s["settings"] == settings,
                      "back in the oscilloscope with the menu closed")
    except LinkError as error:
        if link.info()["mode"] == 9:
            raise LinkError("%s. The menu or a panel is up: `press menu` closes it" % str(error).rstrip(".")) from None
        raise
    print("\n".join(taps.lines()))
    print("display      %s" % said[at["display"]])
    print("\n".join(status_line(link, info, ("scope",))))
    return 0 if at["display"] == wanted else 1


def cmd_press(link: Link, args) -> int:
    """Have the instrument's own key scan send one key, or list what it would take."""
    info = link.info()
    if not info["features"] & FEATURE_KEYS:
        raise LinkError("this image takes no key orders: it needs patch 9 built with --key-orders (this is patch %d)" % info["patch"])
    mode = info["mode"]
    features2 = info.get("features2", 0)
    ui = link.read(UI_ADDR, UI_LEN) if mode == 9 else b""
    features3 = info.get("features3", 0)
    meter = (link.read(METER_STATE_ADDR, METER_STATE_LEN)
             if mode == 1 and (features2 & FEATURE2_MENU or features3 & FEATURE3_TREND_KEYS) else b"")
    names = key_names(mode, features2, ui, meter, features3)
    if args.name is None and args.code is None:
        last = link.key(0)
        print("mode         %d (%s)" % (mode, MODES.get(mode, "unknown")))
        if mode == 9 and features2 & FEATURE2_PANELS:
            print(menu_line(ui) if features2 & FEATURE2_MENU else panel_line(ui))
        print("keys         %s" % (", ".join(names) if names else "none in this mode"))
        for name in names:
            print("  %-10s %s" % (name, KEYS[name][1]))
        if mode == 1:
            print("looks        %s" % looks_line(last))
        print("last order   %s" % ("none so far" if last["result"] == KEY_NONE else "number %d, code %d: %s" % (
            last["seq"], last["code"], KEY_RESULTS.get(last["result"], "result %d" % last["result"]))))
        print("sent         %d so far" % last["sent"])
        if "cal_kept" in last:
            if info.get("features3", 0) & FEATURE3_RESET:
                # one count for the two keys that are asked for twice: the image keeps one
                print("asked twice  AUTO held and Factory Reset's first option: kept back %d, let through %d so far; %s" % (
                    last["cal_kept"], last["cal_let"],
                    "Factory Reset's is waiting for its second" if last["cal_waiting"] == RESET_WAITS
                    else "an AUTO held is waiting for its second, in mode %d" % last["cal_waiting"] if last["cal_waiting"]
                    else "none waiting for a second"))
            elif info.get("features2", 0) & FEATURE2_CAL_TWICE:
                print("AUTO held    kept back %d, let through %d so far; %s" % (
                    last["cal_kept"], last["cal_let"], "one is waiting for its second, in mode %d" % last["cal_waiting"]
                    if last["cal_waiting"] else "none waiting for a second"))
            if info.get("features2", 0) & FEATURE2_BOXES:
                print("boxes        emptied %d so far" % last["boxes"])
        if "seen" in last:
            print("\n".join(keyboard_lines(last)))
        return 0
    if args.code is not None:
        # for testing the image's own refusals: the tool's copy of the list is not consulted, and
        # the tool makes no look for it
        if args.name is not None or not 1 <= args.code <= 255:
            raise LinkError("--code takes a number from 1 to 255, and no name with it")
        code, what, name = args.code, "by its number, whatever the tool's list says", {c: n for n, (c, _) in KEYS.items()}.get(args.code)
    else:
        name = args.name
        code, what = KEYS[name]
        if name not in names:
            raise LinkError("%s is not a key the list has for mode %d (%s): there it has %s. Nothing was sent"
                            % (name, mode, MODES.get(mode, "unknown"), ", ".join(names) if names else "none"))
    if mode == 9 or name in KEY_PANEL_OPENERS or (mode == 2 and name in KEY_MENU_OPENERS):
        link.hold()                                 # a panel is mode 9, where the link stays only for a host that asks
    before = link.key(0)["seq"]
    try:
        order = link.key(code)
    except (LinkError, OSError):
        # a key that changes the mode can take the bus away before the answer to its own order is read
        if name not in KEY_MODE_OF:
            raise
        order, seq, lost = None, (before + 1) & 0xFF, True
        print("order        %s (code %d), in mode %d (%s): the link went away before the answer" % (what, code, mode, MODES.get(mode, "unknown")))
    else:
        seq = order["seq"]
        print("order        number %d: %s (code %d), in mode %d (%s)" % (seq, what, code, mode, MODES.get(mode, "unknown")))
        order, lost = follow_order(link, order)
    if (not lost and order["result"] == KEY_LOOK and args.code is None and mode == 1 and code in KEY_LOOK_KEYS
            and order["watching"] in VOLTS_FUNCTIONS):
        # the image wants to have seen under 1 V in DC and in AC before this key: have it look
        print("result       %s" % KEY_RESULTS[KEY_LOOK])
        print("look         %s" % looks_line(order))
        if not make_looks(link):
            return 1
        order = link.key(code)
        seq = order["seq"]
        print("order        number %d: %s (code %d), again" % (seq, what, code))
        order, lost = follow_order(link, order)
    if lost or (name in KEY_MODE_OF and order["result"] == KEY_SENT):
        reopen = getattr(link.t, "reopen", None)
        if reopen is None:
            raise LinkError("the link was lost after the order and this transport cannot open it again")
        reopen(10.0)
        order = link.key(0)
    if order["seq"] != seq or order["code"] != code:
        raise LinkError("the instrument now reports order %d, of code %d, not %d of code %d" % (order["seq"], order["code"], seq, code))
    print("result       %s" % KEY_RESULTS.get(order["result"], "result %d" % order["result"]))
    if order["result"] != KEY_SENT:
        if mode == 1:
            print("looks        %s" % looks_line(order))
        return 1
    time.sleep(0.3)                                 # the key task and the screen
    now = link.info()["mode"]
    print("mode         %d (%s)%s" % (now, MODES.get(now, "unknown"), "" if now == mode else ", from %d" % mode))
    if now == 9 and features2 & FEATURE2_PANELS:
        ui = link.read(UI_ADDR, UI_LEN)
        print(menu_line(ui) if features2 & FEATURE2_MENU else panel_line(ui))
    if name in KEY_MODE_OF and now != KEY_MODE_OF[name]:
        print("warning      the key was sent and the mode is not %d" % KEY_MODE_OF[name])
        return 1
    lines = status_lines(now, link.read(METER_STATE_ADDR, METER_STATE_LEN), link.read(SCOPE_STATE_ADDR, SCOPE_STATE_LEN),
                         link.read(SCOPE_MEASURED_ADDR, 96), link.read(GENERATOR_ADDR, GENERATOR_LEN),
                         link.read(ARROWS_ADDR, 1)[0], link.menu_names(info))
    wanted = {1: ("meter",), 2: ("scope", "arrows", "CH"), 3: ("generator",), 9: ("scope",)}.get(now, ())
    for line in lines:
        if line.lstrip().startswith(wanted):
            print(line)
    if mode == 1 and now == 1 and code == KEYS["prm"][0] and len(meter) > 21:
        # stock's handler takes PRM only while the screen has a number: right after a change of
        # function, or with OL up, the key is sent and nothing comes of it
        if link.read(METER_STATE_ADDR, METER_STATE_LEN)[21] == meter[21]:
            print("reference    not changed, still %s: stock takes PRM only while the screen has a number, and its byte read %d "
                  "before the order (0 is a number). Order it again once a reading is up"
                  % ("on" if meter[21] == 1 else "off", meter[13]))
            return 1
    if now == 3:
        level, _, cursor = link.read(GENERATOR_LEVEL_ADDR, 3)
        print("  rows       level %d (%s), row %d, digit %d" % (
            level, {0: "the list of waveforms", 1: "a row chosen", 2: "a row's digits being set"}.get(level, "?"), cursor & 0x0F, cursor >> 4))
    return 0


def keyboard_lines(last: dict) -> list:
    """What an image with --key-watch says of the keyboard, from the answer to a key request for no key."""
    seen = [(code, n) for code, n in enumerate(last["seen"]) if n]
    out = ["keyboard     %s" % ("no key found on it since the link's state was set up" if not seen else
                              "%d keys found on it by stock's scan since the link's state was set up (each count stops at 255)"
                              % sum(n for _, n in seen))]
    out += ["  %-13s %3d   (code %d)" % (KEY_CODE_NAMES.get(code, "code %d" % code), n, code) for code, n in seen]
    out.append("lock         %s; %d keys dropped under a lock so far" % (
        "a host's lock stands: the keyboard's keys are dropped, all but power" if last["locked"] else "none: the keyboard's keys go through",
        last["dropped"]))
    return out


def watch_answer(link: Link, flag: int = 0) -> dict:
    info = link.info()
    if not info.get("features3", 0) & FEATURE3_WATCH:
        raise LinkError("this image does not count the keyboard's keys: it takes patch 9 built with --key-watch")
    return link.key(0, flag=flag)


def cmd_keyboard(link: Link, args) -> int:
    """The keys stock's scan has found on the keyboard, by code, and whether a host's lock stands."""
    print("\n".join(keyboard_lines(watch_answer(link))))
    return 0


def trend_state(link: Link, info: dict) -> dict:
    """The fields of the multimeter's graph, read from the link's own RAM."""
    at = LINK_STATE + TREND_AT + (TREND_WATCH_BYTES if info.get("features3", 0) & FEATURE3_WATCH else 0)
    raw = link.read(at, 16 + 2 * TREND_SAMPLES)
    magic, on, speed, kind, n, _, paints, due = struct.unpack_from("<HBBIBBHI", raw, 0)
    if magic != 0x5254:
        return {"set_up": False}
    decimals = (kind >> 16) & 0xFF
    return {"set_up": True, "on": on, "speed": speed, "measuring": kind & 0xFF, "unit": (kind >> 8) & 0xFF, "decimals": decimals,
            "reference": kind >> 24, "n": n, "due": due, "paints": paints,
            "counts": list(struct.unpack_from("<%dh" % min(n, TREND_SAMPLES), raw, 16))}


def trend_lines(s: dict) -> list:
    if not s["set_up"]:
        return ["graph        its fields are not set up yet: the multimeter's screen has not been painted since the link's state was"]
    scale = 10 ** s["decimals"] if s["decimals"] <= 4 else 1
    unit = METER_UNIT_CODES.get(s["unit"], "unit code %d" % s["unit"])
    period, span = TREND_PACES[s["speed"]] if s["speed"] < len(TREND_PACES) else TREND_PACES[0]
    lines = ["graph        %s; a reading every %.3f s, %d of them %s; %d kept of %d; %d paints so far (modulo 65536)" % (
        "on the screen" if s["on"] else "not on the screen: the boxes are",
        period / 1000.0, TREND_SAMPLES, span, s["n"], TREND_SAMPLES, s["paints"])]
    lines.append("of           %s%s, in %s with %d decimals" % (METER_MEASURING.get(s["measuring"], "function %d" % s["measuring"]),
                                                            ", less PRM's reference" if s["reference"] else "", unit, s["decimals"]))
    if s["counts"]:
        values = [c / scale for c in s["counts"]]
        lines.append("from         %.*f to %.*f; the last %.*f" % (s["decimals"], min(values), s["decimals"], max(values),
                                                                s["decimals"], values[-1]))
        for k in range(0, len(values), 16):
            lines.append("  " + " ".join("%.*f" % (s["decimals"], v) for v in values[k:k + 16]))
    return lines


def cmd_trend(link: Link, args) -> int:
    """The multimeter's graph as the image keeps it: whether it is on, its pace and its readings."""
    info = link.info()
    if not info.get("features3", 0) & FEATURE3_TREND:
        raise LinkError("this image does not keep the multimeter's readings for a graph: it takes one built with --meter-trend")
    first = trend_state(link, info)
    print("\n".join(trend_lines(first)))
    if args.seconds:
        if not 1 <= args.seconds <= 600:
            raise LinkError("--seconds takes 1 to 600")
        t0 = time.time()
        time.sleep(args.seconds)
        last = trend_state(link, info)
        took = time.time() - t0
        if first["set_up"] and last["set_up"]:
            print("paints       %d in %.1f s: %.2f a second" % ((last["paints"] - first["paints"]) % 65536, took,
                                                             ((last["paints"] - first["paints"]) % 65536) / took))
    return 0


def cmd_lock(link: Link, args) -> int:
    """Have the image drop the keyboard's keys, all but power, for some seconds; or take a lock off."""
    if args.off:
        last = watch_answer(link, KEY_UNLOCK)
        print("\n".join(keyboard_lines(last)[-1:]))
        return 0
    if not 1 <= args.seconds <= 3600:
        raise LinkError("--seconds takes 1 to 3600")
    before = watch_answer(link, KEY_LOCK)
    print("lock         the keyboard's keys are dropped for %g s, all but power; it ends by itself %g s after this stops asking"
          % (args.seconds, KEY_LOCK_SECONDS))
    end = time.time() + args.seconds
    try:
        while time.time() < end:
            time.sleep(min(1.0, max(0.0, end - time.time())))
            link.key(0, flag=KEY_LOCK)                  # asked again every second: it lasts three
    except KeyboardInterrupt:
        print("stopped")
    finally:
        last = link.key(0, flag=KEY_UNLOCK)
    print("lock         taken off; %d keys were dropped under it" % ((last["dropped"] - before["dropped"]) % 256))
    seen = [(code, n - m) for code, (m, n) in enumerate(zip(before["seen"], last["seen"])) if n != m]
    for code, n in seen:
        print("  %-13s %3d   (code %d)" % (KEY_CODE_NAMES.get(code, "code %d" % code), n, code))
    return 0


def cmd_sweep_read(args) -> int:
    """What a log of `sweep` says, without the instrument."""
    kind, head, steps = read_sweep_log(args.log)
    lines, rows = sweep_lines(kind, head, steps)
    print("\n".join(lines))
    if args.csv:
        with open(args.csv, "w", newline="") as f:
            f.write("step,table,low,high,mean,rms,stock_volts,stock_frames,second_volts,second_packets,moving\n")
            for n, label, low, high, mean, rms, a, na, b, nb, moving in rows:
                f.write("%d,%s,%d,%d,%.2f,%.2f,%s,%d,%s,%d,%s\n" % (n, label, low, high, mean, rms, "" if a is None else repr(a), na,
                                                                  "" if b is None else repr(b), nb, moving))
        print("csv          %d steps written to %s" % (len(rows), args.csv))
    return 0


def cmd_sweep(link: Link, args, second=None) -> int:
    """Step the generator's output through a set of tables while the multimeter, and a second one, are logged."""
    info = link.info()
    if not info["features"] & FEATURE_WAVE:
        raise LinkError("this patch (%d) cannot write the generator's table: it takes patch 4" % info["patch"])
    if info["mode"] != 1:
        raise LinkError("the instrument is on its %s: put it on its multimeter" % MODES.get(info["mode"], "mode %d" % info["mode"]))
    g = decode_generator(link.read(GENERATOR_ADDR, GENERATOR_LEN))
    added = link.menu_names(info)
    usb = info.get("menu_usb_index", 0)
    playing = g["waveform"] or added.get(g["waveform_index"]) or "waveform %d" % g["waveform_index"]
    if usb and info["patch"] >= 6 and g["waveform_index"] != usb:
        raise LinkError("the generator is on %s: select \"%s\" on it, the entry that plays what the link sends"
                        % (playing, added.get(usb, "entry %d" % (usb + 1))))
    amplitude = min(int(round(g["amplitude_v"] * 10)), WAVE_AMPLITUDE_MAX)
    if args.kind == "frequency" and not info["features"] & FEATURE_FREQ:
        raise LinkError("this patch (%d) cannot set the generator's frequency: a frequency sweep takes patch 7; `sweep tones` "
                        "goes with the frequency set on the instrument" % info["patch"])
    tables = sweep_tables(args.kind, amplitude, args.points, args.low, args.high, args.back)
    dwell = args.dwell or (6.0 if args.kind == "dc" else 8.0)
    if dwell < SWEEP_KEEP + 1:
        raise LinkError("a step takes %.1f s at least: the last %.1f s of each are the ones kept" % (SWEEP_KEEP + 1, SWEEP_KEEP))
    if second is None and args.second_meter:
        second = second_meter()
    print("sweep        %s: %d steps of %g s after one to settle, about %d min; the log goes to %s"
          % (args.kind, len(tables), dwell, math.ceil((len(tables) + 1) * dwell / 60), args.out))
    try:
        with open(args.out, "w") as f:
            def write(line: str) -> None:
                f.write(line + "\n")
                f.flush()
            write("%12s sweep     %s: %d steps of %g s; generator on %s, %d Hz, %.1f V"
                  % ("", args.kind, len(tables), dwell, playing, g["frequency_hz"], g["amplitude_v"]))
            run_sweep(link, args.kind, tables, amplitude, dwell, write, second, args.timeout)
    except KeyboardInterrupt:
        print("stopped      the log has the steps played so far")
    finally:
        if second is not None:
            second.stop()
        if args.kind == "frequency":                        # the frequency is the owner's setting: put it back
            try:
                link.freq(g["frequency_hz"])
                print("frequency    back at the %d Hz the generator had" % g["frequency_hz"])
            except LinkError as e:
                print("frequency    NOT put back to the %d Hz the generator had: %s" % (g["frequency_hz"], e))
    print("left         the last table stays in the generator until another is sent or the instrument is switched off")
    kind, head, steps = read_sweep_log(args.out)
    print("\n".join(sweep_lines(kind, head, steps)[0]))
    return 0


def cmd_scope(link: Link, args) -> int:
    """Save oscilloscope records as raw files: 56 bytes of scope state, then 1024 samples."""
    args.outdir.mkdir(parents=True, exist_ok=True)
    asm = ScopeAssembler()
    before = link.info()
    drain = link.t = Drain(link.t)                      # from here to its close, the reports are read as they come
    link.stream(STREAM_SCOPE)
    count, saved, slowest = 0, [0, 0], 0.0
    try:
        for rs in link.events(args.timeout):
            if rs[0] not in (EVT_SCOPE_HEADER, EVT_SCOPE_DATA):
                continue
            rec = asm.feed(rs)
            if rec is None:
                continue
            began = time.monotonic()
            name = args.outdir / ("scope_%06d_ch%d_t%d.bin" % (count, rec["channel"] + 1, rec["tick"]))
            name.write_bytes(rec["state"] + rec["data"])
            d = rec["data"]
            s = scope_settings(rec["state"])
            if s is None:
                summary = "settings not understood"
            else:
                m, ch = measure_record(s, rec["channel"], d), s["channels"][rec["channel"]]
                summary = "%s/div X%d  %s/div  Vpp %s%s%s" % (
                    _eng(ch["volts_per_div"], "V"), ch["probe"], _eng(s["seconds_per_div"], "s"), _eng(m["vpp"], "V"),
                    "  " + _eng(m["frequency"], "Hz") if m["frequency"] else "", "  CLIPPED" if m["clipped"] else "")
            print("%9.3f s  CH%d  seq %3d  min %3d  max %3d  %s  -> %s" % (
                rec["tick"] / 1000.0, rec["channel"] + 1, rec["seq"], min(d[1:]), max(d[1:]), summary, name.name))
            count += 1
            saved[rec["channel"]] += 1
            slowest = max(slowest, time.monotonic() - began)
            if args.count and count >= args.count:
                break
    except KeyboardInterrupt:
        pass
    finally:
        try:
            link.stream(0)
        finally:
            link.t = drain.close()
    # What the instrument copied against what is in the files. A record is numbered by the link as it copies
    # it, so a number missing among the files is a record that was copied and did not get here whole.
    after = link.info()
    print("saved        %d records: %d of CH1, %d of CH2" % (count, saved[0], saved[1]))
    if "scope_records" in before and "scope_records" in after:
        print("link         %d copied and %d skipped while this ran (%d and %d in the link's count); it can copy one or two after the last saved"
              % (after["scope_records"] - before["scope_records"], after["scope_skipped"] - before["scope_skipped"],
                 after["scope_records"], after["scope_skipped"]))
    print("host         saving and printing a record took %d ms at most; %d reports waited at most for the main loop"
          % (round(slowest * 1000), drain.most))
    lost = asm.lost()
    for line in lost:
        print("lost         %s" % line)
    if not lost:
        print("lost         none between the first and the last record of each channel")
    return 0 if count else 1


def main(argv=None, transport=None) -> int:
    ap = argparse.ArgumentParser(description="FNIRSI 2C53T stock-link host tool.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="identify the device and show its mode").set_defaults(fn=cmd_info)
    p = sub.add_parser("read", help="hex dump of MCU flash or SRAM")
    p.add_argument("addr", type=lambda s: int(s, 0))
    p.add_argument("length", type=lambda s: int(s, 0))
    p.set_defaults(fn=cmd_read)
    sub.add_parser("tasks", help="stock's tasks and how much of each stack was ever used since power-on (read-only)"
                   ).set_defaults(fn=cmd_tasks)
    p = sub.add_parser("wave", help="store one period of a waveform in the signal generator's table (patch 4), or show the table")
    p.add_argument("shape", nargs="?", choices=WAVE_SHAPES, help="a built-in shape")
    p.add_argument("--file", type=Path, help="one period as numbers in a text or CSV file (any count from 2: resampled to 100, "
                                             "lowest to highest stretched over the full amplitude)")
    p.add_argument("--duty", type=float, default=50.0, help="pulse: high part; triangle: rising part; in percent (default 50)")
    p.add_argument("--harmonics", help="for the shape `harmonics`: ORDER:LEVEL[:DEGREES],... for instance 1:1,3:0.33,5:0.2")
    p.add_argument("--invert", action="store_true", help="upside down")
    p.add_argument("--show", action="store_true", help="read the table that is being played and draw it; writes nothing")
    p.add_argument("--out", type=Path, help="with --show: save the 100 values to this file")
    p.set_defaults(fn=cmd_wave)
    p = sub.add_parser("status", help="generator settings, the scope's own measurements and the meter's "
                                      "MAX/MEAN/MIN, read from stock's RAM")
    p.add_argument("--watch", type=float, default=0, metavar="SECONDS",
                   help="keep reading at this interval and print again whenever something changes")
    p.add_argument("--events", action="store_true",
                   help="take the blocks from the link's status stream (patch 3) instead of reading them")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("snapshot", help="save a labelled set of memory blocks, to pass on (one per step of a procedure)")
    p.add_argument("label")
    p.add_argument("ranges", nargs="+", metavar="ADDR:LEN")
    p.add_argument("--follow", action="append", metavar="ADDR:BEFORE:AFTER",
                   help="read the pointer at ADDR and, if it points into RAM, BEFORE bytes ahead of its target and AFTER from it")
    p.add_argument("--out", type=Path, help="add the snapshot to this text file instead of printing it")
    p.add_argument("--allow-calibration", action="store_true", help="do not refuse the blocks that hold this unit's calibration")
    p.set_defaults(fn=cmd_snapshot)
    p = sub.add_parser("watch", help="read one small block over and over and report every change with its time")
    p.add_argument("range", metavar="ADDR:LEN")
    p.add_argument("--seconds", type=float, default=10.0, help="how long (default 10)")
    p.add_argument("--reads", type=int, default=0, help="stop after this many reads instead")
    p.add_argument("--label", default="", help="a word about what was being done, for the file")
    p.add_argument("--out", type=Path, help="add every change to this text file and print only the summary")
    p.add_argument("--allow-calibration", action="store_true", help="do not refuse the blocks that hold this unit's calibration")
    p.set_defaults(fn=cmd_watch)
    p = sub.add_parser("keys", help="log what stock's state does while the instrument's keys are pressed by hand "
                                    "(read-only); lines typed meanwhile are kept as notes")
    p.add_argument("--label", default="", help="a word about what is being done, for the first line")
    p.add_argument("--out", type=Path, help="add the log to this text file as well")
    p.add_argument("--interval", type=float, default=0.05, help="seconds between reads (default 0.05)")
    p.add_argument("--seconds", type=float, default=0, help="stop after this long (default: until Ctrl-C)")
    p.add_argument("--polls", type=int, default=0, help="stop after this many reads")
    p.add_argument("--guide", metavar="KEY,KEY,...", help="say which key to press next, one after another, and write it in the log")
    p.add_argument("--step", type=float, default=5.0, help="with --guide: seconds given to each key (default 5)")
    p.set_defaults(fn=cmd_keys)
    p = sub.add_parser("dump-cal", help="save the 4 KB settings/calibration page (0x08006000)")
    p.add_argument("out", type=Path)
    p.set_defaults(fn=cmd_dump_cal)
    p = sub.add_parser("shapes", help="the RMS and the rectified average of tables saved by `wave --show --out`, against the first (no device needed)")
    p.add_argument("tables", type=Path, nargs="+", metavar="TABLE")
    p.set_defaults(fn=cmd_shapes, offline=True)
    p = sub.add_parser("current-check", help="check a circuit with the meter itself before measuring a current in it: the resistance, the voltage before and after it, then the current")
    p.add_argument("--meter", choices=("second", "2c53t"), default="second",
                   help="the meter going into the circuit: a Brymen BM869s through its cable (default) or the 2C53T's own")
    p.add_argument("--limit-ma", type=float, default=20.0, help="the most current the check lets through (default 20 mA)")
    p.add_argument("--max-volts", type=float, default=5.5, help="the most the source can give (default 5.5 V)")
    p.add_argument("--wait", type=float, default=120.0, help="seconds each step waits for a steady reading (default 120)")
    p.set_defaults(fn=cmd_current_check, offline=True)
    p = sub.add_parser("curve", help="the current through a part against the voltage across it, from records saved by `scope` (no device needed)")
    p.add_argument("folder", type=Path, help="records of both channels: CH1 before the series resistor, CH2 across the part")
    p.add_argument("--ohms", type=float, required=True, help="the resistor between the two probes")
    p.add_argument("--base", type=Path, help="records of the same signal on both channels, to put CH2 on CH1's scale")
    p.add_argument("--csv", type=Path, metavar="OUT", help="also write the points: volts, amperes, samples")
    p.set_defaults(fn=cmd_curve, offline=True)
    p = sub.add_parser("component", help="what kind of part a capture taken as for `curve` has in it: a resistor, a capacitor, a "
                                          "diode, an LED, nothing or a short, with its value (no device needed)")
    p.add_argument("folder", help="folder written by `scope` with both channels on: CH1 on the generator's side of the resistor, CH2 on the part")
    p.add_argument("--ohms", type=float, required=True, help="the resistor between the two probes, in ohms")
    p.add_argument("--base", metavar="FOLDER", help="folder taken with both probes on one point, as for `curve`")
    p.add_argument("--reverse", metavar="FOLDER", help="folder taken the same way with the part turned round: the two are told as one part")
    p.set_defaults(fn=cmd_component, offline=True)
    p = sub.add_parser("transistor", help="a part of three legs from six captures taken as for `component`, each pair of legs both "
                                           "ways round: its base, NPN or PNP, and its other legs where that can be told (no device needed)")
    p.add_argument("prefix", help="what the six folders' names begin with: PREFIX_12 has leg 1 on the resistor's side and leg 2 on the "
                                  "ground's, and so on for _21, _13, _31, _23 and _32")
    p.add_argument("--ohms", type=float, required=True, help="the resistor between the two probes, in ohms")
    p.add_argument("--base", metavar="FOLDER", help="folder taken with no part, as for `component`")
    p.set_defaults(fn=cmd_transistor, offline=True)
    p = sub.add_parser("gain", help="a transistor's current gain from two captures of one circuit: the generator through one "
                                     "resistor to the base and through another to the collector, CH1 on the generator, CH2 on "
                                     "the base and then on the collector (no device needed)")
    p.add_argument("on_base", help="folder written by `scope` with CH2 on the transistor's base")
    p.add_argument("on_collector", help="folder written by `scope` with CH2 on its collector, nothing else changed")
    p.add_argument("--rb", type=float, required=True, help="the resistor to the base, in ohms")
    p.add_argument("--rc", type=float, required=True, help="the resistor to the collector, in ohms")
    p.add_argument("--pnp", action="store_true", help="a PNP: its emitter on the generator, each resistor from a leg to ground")
    p.add_argument("--base", metavar="FOLDER", help="folder taken with both probes on one point, as for `curve`")
    p.add_argument("--csv", type=Path, metavar="OUT", help="also write each level: generator, vbe, ib, vce, ic, samples")
    p.set_defaults(fn=cmd_gain, offline=True)
    p = sub.add_parser("levels", help="how wide each level of the records is, from records saved by `scope` of a slow smooth ramp (no device needed)")
    p.add_argument("folder", type=Path, help="records of a triangle of a few hertz after a resistor and a capacitor, on one channel or both")
    p.add_argument("--csv", type=Path, metavar="OUT", help="also write a row per level: channel, level, samples, width, how far its centre is from an even scale")
    p.set_defaults(fn=cmd_levels, offline=True)
    p = sub.add_parser("frequency", help="the frequency of each channel counted on the samples of records saved by `scope`, "
                                         "not held to a period of whole samples as the one on the screen is (no device needed)")
    p.add_argument("folder", help="the folder `scope` wrote its records to")
    p.set_defaults(fn=cmd_frequency, offline=True)
    p = sub.add_parser("steps", help="the levels of a log of `meter` taken while the source steps, the 2C53T against the second meter at each (no device needed)")
    p.add_argument("log", type=Path, metavar="LOG")
    p.add_argument("--csv", type=Path, metavar="OUT", help="also write a row per level: seconds, unit, both meters' means in SI")
    p.set_defaults(fn=cmd_steps, offline=True)
    p = sub.add_parser("press", help="have the instrument's own key scan send one key of a short list (patch 9 built with "
                                   "--key-orders), or with no name show the keys the mode takes and how the last order ended")
    p.add_argument("name", nargs="?", choices=sorted(KEYS))
    p.add_argument("--code", type=int, metavar="N", help="send stock's key code N instead of a name, without consulting the tool's "
                                                         "copy of the list: for testing that the image refuses what its list does not have")
    p.set_defaults(fn=cmd_press)
    p = sub.add_parser("keyboard", help="the keys stock's scan has found on the keyboard, by code, since the link's state was "
                                      "set up, which a restart does not clear (an image built with --key-watch)")
    p.set_defaults(fn=cmd_keyboard)
    p = sub.add_parser("trend", help="the multimeter's graph of its last readings as the image keeps it: on or off, its pace, "
                                   "the readings (an image built with --meter-trend); up and down on the instrument turn it on and off")
    p.add_argument("--seconds", type=float, default=0.0, metavar="S",
                   help="then wait that long and say how many times a second the screen painted the graph's place")
    p.set_defaults(fn=cmd_trend)
    p = sub.add_parser("lock", help="have the image drop the keyboard's keys, all but the power key, while this runs (an image "
                                  "built with --key-watch); the lock ends by itself 3 s after this stops, and at a restart")
    p.add_argument("--seconds", type=float, default=30.0, metavar="S", help="how long, 1 to 3600 (default 30)")
    p.add_argument("--off", action="store_true", help="take off a lock that another host left, and say how many keys it dropped")
    p.set_defaults(fn=cmd_lock)
    p = sub.add_parser("boxes", help="empty the multimeter's MAX, MEAN and MIN boxes (an image built with --boxes-reset)")
    p.set_defaults(fn=cmd_boxes)
    p = sub.add_parser("amplitude", help="set the signal generator's amplitude, 0.1 to 3.0 V, with the instrument's own keys ordered one "
                                         "by one (an image built with --key-orders), or show it")
    p.add_argument("volts", nargs="?", type=float)
    p.set_defaults(fn=cmd_amplitude)
    p = sub.add_parser("waveform", help="choose the signal generator's waveform by its number in the list or its name (sine, square, "
                                        "sawtooth ...), with the instrument's own keys (--key-orders); alone, it shows the list")
    p.add_argument("name", nargs="*", metavar="NAME")
    p.set_defaults(fn=cmd_waveform)
    p = sub.add_parser("duty", help="set the duty of the generator's square or sawtooth, 0 to 100 percent, with the instrument's own "
                                    "keys (--key-orders), or show it")
    p.add_argument("percent", nargs="?", type=int)
    p.set_defaults(fn=cmd_duty)
    p = sub.add_parser("timebase", help="set the oscilloscope's time base, 10ns to 20s per division (like 2ms or 50us), with the "
                                        "instrument's own keys (--key-orders), or show it")
    p.add_argument("value", nargs="?", metavar="TIME")
    p.set_defaults(fn=cmd_timebase)
    p = sub.add_parser("volts", help="set a channel's volts per division as the screen shows them (like 500mV or 2V), with the "
                                     "instrument's own keys (--key-orders), or show them")
    p.add_argument("channel", choices=("ch1", "ch2", "1", "2"), type=str.lower)
    p.add_argument("value", nargs="?", metavar="VOLTS")
    p.set_defaults(fn=cmd_volts)
    for setting, values, words in (("probe", ("x1", "x10"), "a channel's probe factor, x1 or x10"),
                                   ("coupling", ("dc", "ac"), "a channel's coupling, dc or ac"),
                                   ("fft", ("on", "off"), "a channel's FFT on or off")):
        p = sub.add_parser(setting, help="set %s, in its panel with the instrument's own keys (an image built with --key-menu), "
                                         "or show it" % words)
        p.add_argument("channel", choices=("ch1", "ch2", "1", "2"), type=str.lower)
        p.add_argument("value", nargs="?", choices=values, type=str.lower)
        p.set_defaults(fn=cmd_channel_row, setting=setting)
    p = sub.add_parser("display", help="set the oscilloscope's screen to yt (the channels against time) or xy (CH2 against CH1), in its "
                                        "menu with the instrument's own keys (an image built with --key-menu), or show which it is")
    p.add_argument("value", nargs="?", choices=("yt", "xy"), type=str.lower)
    p.set_defaults(fn=cmd_display)
    p = sub.add_parser("function", help="choose the multimeter's function with the instrument's own keys (--key-orders), under the "
                                        "rules of `press`; alone, it shows it")
    p.add_argument("name", nargs="?", choices=sorted(METER_NAMES))
    p.set_defaults(fn=cmd_function)
    p = sub.add_parser("freq", help="set the signal generator's frequency in whole hertz, 1 to 50000 (patch 7), or show it")
    p.add_argument("hertz", nargs="?", type=int)
    p.set_defaults(fn=cmd_freq)
    p = sub.add_parser("sweep", help="step the generator's own output (a DC level, a sine's amplitude, pulses of one RMS, tones, "
                                     "or a sine's frequency with patch 7) while the multimeter and a second one are logged (patch 4)")
    p.add_argument("kind", choices=SWEEP_KINDS)
    p.add_argument("--out", type=Path, required=True, help="the log: `meter`'s lines and one before each step")
    p.add_argument("--second-meter", action="store_true", help="also log a Brymen BM869s read through its BU-86X cable")
    p.add_argument("--points", type=int, default=0, help="dc: levels (default 61); amplitude: steps up to the full scale (default 10); "
                                                         "frequency: frequencies (default 15)")
    p.add_argument("--from", dest="low", type=float, metavar="VOLTS", help="dc: the first level (default the lowest, 0.016 V); "
                                                                           "frequency: the first, in hertz (default 20)")
    p.add_argument("--to", dest="high", type=float, metavar="VOLTS", help="dc: the last level (default the highest at the amplitude set); "
                                                                          "frequency: the last, in hertz (default 10000)")
    p.add_argument("--back", action="store_true", help="dc and amplitude: come back down through the same steps")
    p.add_argument("--dwell", type=float, default=0, help="seconds at each step (default 6 for dc, 8 for the others)")
    p.add_argument("--timeout", type=int, default=3000, help="give up after this many ms without a frame")
    p.set_defaults(fn=cmd_sweep)
    p = sub.add_parser("junction", help="a part's current against its voltage from a `sweep dc` log with the second meter across it, "
                                        "and the junction that fits: volts a decade, n, series resistance (no device needed)")
    p.add_argument("log", type=Path, metavar="LOG")
    p.add_argument("--ohms", type=float, required=True, help="the resistor between the generator and the part")
    p.add_argument("--source-ohms", type=float, default=JUNCTION_SOURCE_OHMS, help="the generator's output resistance (default 52)")
    p.add_argument("--meter-ohms", type=float, default=JUNCTION_METER_OHMS, help="the second meter's input resistance (default 10e6)")
    p.add_argument("--from", dest="low", type=float, default=20e-6, metavar="AMPERES", help="fit from this current (default 20e-6)")
    p.add_argument("--to", dest="high", type=float, default=1.0, metavar="AMPERES", help="fit up to this current (default all there is)")
    p.add_argument("--csv", type=Path, metavar="OUT", help="also write the points: table, volts, amperes")
    p.set_defaults(fn=cmd_junction, offline=True)
    p = sub.add_parser("sweep-read", help="what a log of `sweep` says: each step on both meters, the output's line, the ranges (no device needed)")
    p.add_argument("log", type=Path, metavar="LOG")
    p.add_argument("--csv", type=Path, metavar="OUT", help="also write a row per step")
    p.set_defaults(fn=cmd_sweep_read, offline=True)
    p = sub.add_parser("pairs", help="sum up logs written by `meter`: each meter's readings and their difference (no device needed)")
    p.add_argument("logs", type=Path, nargs="+", metavar="LOG")
    p.add_argument("--csv", type=Path, metavar="OUT", help="also write every live reading of the log as a row: seconds, meter, kind, value, unit, SI value")
    p.set_defaults(fn=cmd_pairs, offline=True)
    p = sub.add_parser("response", help="CH2 over CH1 at each tone of a multitone, from records saved by `scope` (no device needed)")
    p.add_argument("folder", type=Path, help="records of both channels: CH1 on the input, CH2 on the output")
    p.add_argument("--f0", type=float, required=True, help="the generator's frequency, in Hz")
    p.add_argument("--orders", default=RESPONSE_ORDERS, help="the tones, as multiples of --f0 (default %s)" % RESPONSE_ORDERS)
    p.add_argument("--base", type=Path, help="records of the same signal on both channels, to divide by")
    p.add_argument("--lowpass", type=float, metavar="OHMS", help="fit the capacitor of a series-R, shunt-C low-pass with this R")
    p.set_defaults(fn=cmd_response, offline=True)
    p = sub.add_parser("cal-info", help="describe a saved dump-cal file, or compare two (no device needed)")
    p.add_argument("files", type=Path, nargs="+", metavar="FILE")
    p.set_defaults(fn=cmd_cal_info, offline=True)
    p = sub.add_parser("cal-check", help="for a saved dump-cal file: the signature and how many values of the table are out of "
                                         "range, with their places and without the values (no device needed)")
    p.add_argument("file", type=Path, metavar="FILE")
    p.set_defaults(fn=cmd_cal_check, offline=True)
    p = sub.add_parser("cal-ram", help="compare stock's copy of the calibration table in RAM with a saved dump-cal file; "
                                       "prints counts, not values")
    p.add_argument("file", type=Path, metavar="FILE")
    p.set_defaults(fn=cmd_cal_ram)
    p = sub.add_parser("verify", help="compare the MCU flash with an image file")
    p.add_argument("image", type=Path)
    p.set_defaults(fn=cmd_verify)
    for name, fn, text in (("meter", cmd_meter, "print multimeter frames as they arrive"),
                           ("scope", cmd_scope, "save oscilloscope records as they arrive")):
        p = sub.add_parser(name, help=text)
        if name == "scope":
            p.add_argument("outdir", type=Path)
        else:
            p.add_argument("--second-meter", action="store_true",
                           help="also log a Brymen BM869s read through its BU-86X cable (second_meter/bu86x.py)")
            p.add_argument("--seconds", type=float, default=0, help="stop after this long by the instrument's clock (default: until Ctrl-C)")
        p.add_argument("--count", type=int, default=0, help="stop after this many (default: until Ctrl-C)")
        p.add_argument("--timeout", type=int, default=2000, help="give up after this many ms of silence")
        p.set_defaults(fn=fn)
    args = ap.parse_args(argv)
    try:
        if getattr(args, "offline", False):
            return args.fn(args)
        t = transport or HidTransport()
        try:
            return args.fn(Link(t), args)
        finally:
            if transport is None:
                t.close()
    except (LinkError, OSError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
