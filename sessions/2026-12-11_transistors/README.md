# 2026-12-11: four transistors, each pair of legs both ways round

Records saved by `fnlink.py scope --count 12` on the owner's unit, kept as hexadecimal
text under the names `scope` gave them, for `fnlink.py transistor`. The generator, the
oscilloscope, the resistor marked 2 kohm and the breadboard are those of
[`../2026-12-11_component`](../2026-12-11_component/README.md), the same afternoon.
Written up in [`docs/component.md`](../../docs/component.md#a-part-of-three-legs).

The part had its three legs in three neighbouring rows of the breadboard, and the owner
was asked to put it with its flat face towards one side; leg 1, 2 and 3 are the rows in
their order. A jumper from the resistor's far end went to one leg and a jumper from the
generator's ground to another, the third leg left alone; the folder's last two digits
are those two legs, the resistor's first.

| Folders | The part |
|---|---|
| `same_signal/` | none, both jumpers in the air: the `--base` of the others |
| `bc547b_12/` to `bc547b_32/` | a BC547B |
| `bc557b_12/` to `bc557b_32/` | a BC557B |
| `bc517_12/` to `bc517_32/` | a BC517 |
| `bc516_12/` to `bc516_32/` | a BC516 |
| `bc547b_no_contact_12/` to `_32/` | the BC547B in a first try: the four ways with leg 3 in them all read nothing. The owner put it in again and the six above are the second try |
| `status.txt` | the `generator` and `scope` lines of `status` and stock's own measurements of both channels, with no part, before the first capture |

Not kept: four captures of the BC557B from a first try that the owner stopped for a
mistake of his own.

`test/test_component.py` holds the figures of the write-up against these files.
