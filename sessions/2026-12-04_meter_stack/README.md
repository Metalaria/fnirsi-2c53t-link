# 2026-12-04: what is under the stack of stock's `dvom_RX`

The unit, with patch 9 as flashed that morning
([`../2026-12-04_key_orders`](../2026-12-04_key_orders)). Read-only: `fnlink.py read` of the
24 bytes that end at the task's stack (`0x20007838`), which are the end of the control
block of `dvom_TX` and the header of the stack's heap block, and `fnlink.py tasks`. PRM was
pressed by hand. Nothing was connected to the leads but a 10 kOhm resistor, in resistance.

[`readings.txt`](readings.txt) is the log. What it has:

- At the first reading the task's line was the one of the end of the morning's session
  (511 deepest, 332 in use) and the size in the header, `0x20007834`, read `0x3FF00000`.
  The 12 bytes under it were zero. Whether the unit had been switched off and on before
  that reading was not noted; that line says it had not.
- Nine readings 20 s apart with the reference on in DC volts, and nine in resistance: the
  same 24 bytes each time. The reference's flag was not read during them.
- After switching the unit off and on: `0x80000208`, the 520 bytes of the block.

What it means is in [`docs/stock_v120_notes.md`](../../docs/stock_v120_notes.md), under the
multimeter's task.
