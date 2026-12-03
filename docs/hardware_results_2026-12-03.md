# Patch 8 on the unit, 2026-12-03

Same unit, the morning after patch 7 ([`hardware_results_2026-12-02.md`](hardware_results_2026-12-02.md)).
Patch 8 is patch 7 with one more mode in which the link stays for a host that asks, mode 9.
It was flashed with the same options as the image before it and `--generator-1hz`
(`bd325d14…fe31`, 756952 bytes, as in
`reference/APP_2C53T_V1.2.0_link_patch8_menu_langmenu_es_english_rows_generator_1hz.json`),
the unit's nineteenth update.

| | |
|---|---|
| `fnlink.py info` before, with patch 7 | `stock-link   protocol 1, patch 7` |
| `fnlink.py info` after | `stock-link   protocol 1, patch 8` |
| `fnlink.py verify` | `MATCH    the application area of the MCU flash is exactly this image` |
| Settings and calibration page | against a dump taken just before flashing: the calibration table is identical (`9cbf9bf5…ff00d`); 206 bytes of the scratch area differ |

Host: the owner's Mac. One unit.

## The link under the oscilloscope's panels and its menu

In the oscilloscope, with nothing up, `fnlink.py watch 0x20001060:4 --seconds 120`, which
asks the link to hold and reads the mode and the three bytes after it every 2 ms, while
the owner pressed ten keys a few seconds apart. Every change it printed:

```
       2.0 ms  02000000  = 2
    5292.0 ms  09010300  = 196873
   10151.2 ms  02000000  = 2
   13201.1 ms  09010400  = 262409
   18740.2 ms  02000000  = 2
   22641.1 ms  09010500  = 327945
   28080.2 ms  02000000  = 2
   30630.2 ms  09010200  = 131337
   36339.2 ms  02000000  = 2
   41359.2 ms  09000000  = 9
   47168.2 ms  02000000  = 2
reads     59334 in 120.00 s (2.02 ms each: no change shorter than that is seen)
changes   10
```

| Key | The four bytes from `0x20001060` |
|---|---|
| (the oscilloscope, nothing up) | `02 00 00 00` |
| CH1 | `09 01 03 00` |
| MENU | `02 00 00 00` |
| CH2 | `09 01 04 00` |
| MENU | `02 00 00 00` |
| TRIGGER | `09 01 05 00` |
| MENU | `02 00 00 00` |
| PRM | `09 01 02 00` |
| MENU | `02 00 00 00` |
| MENU, with nothing up | `09 00 00 00` |
| MENU | `02 00 00 00` |

- The link stayed through all ten: 59334 reads in 120 s over one open device, no error.
  With patch 7 the first of these keys ended it.
- A panel is mode 9, read on the unit for the first time, and the bytes are those of the
  four word stores in the code (`0x000N0109`: the mode 9, then 1, then N). Which key is
  which N is new: CH1 3, CH2 4, TRIGGER 5, PRM 2. With the code's N for each handler that
  makes entry 2 of the key table at `0x08046548` CH1's, entry 7 CH2's, entry 5 TRIGGER's
  and entry 6 PRM's.
- MENU with nothing up is mode 9 too, and not 5 as the notes and `fnlink.py info` said the
  day before. Its bytes are `09 00 00 00`: the mode alone changed, which is what the one
  byte store of 9 does (`0x0800A01E`, in entry 9's handler), and not one of the word stores.
  So the link that was lost once at MENU on 2026-11-30 was lost to mode 9, and patch 7
  would have lost it there as well.
- Mode 5 has still not been seen on the unit. The store is in the code (`0x0800E638`,
  entry 20 of the key table); which key that entry is, is not known.
- MENU closes whatever is up: the four bytes are `02 00 00 00` after each.

What the screen showed at each step was not noted.

## What this leaves

- Mode 5: the key that stores it.
- Modes 6, 8, 10, 11 and 12, and the mode with bit 7 set: the link leaves the bus in them,
  as before.
- A second unit.
