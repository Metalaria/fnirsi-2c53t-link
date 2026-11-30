# The second multimeter: a Brymen BM869s through its BU-86X cable

The comparisons in this repository have a second multimeter in the circuit, a Brymen
BM869s, and until now its figures were read off its display by the owner ("as the owner
read it" in `test/data` and in `docs/hardware_results_2026-11-25.md`). `bu86x.py` reads
them from the meter's USB cable instead and keeps the raw packets.

It only reads. The one thing it sends is the three-byte request that every program for
this cable sends; nothing in the meter can be changed through the cable.

```
python bu86x.py info                                      # find the cable, ask for one packet
python bu86x.py read --count 10                           # packets as they come, each with its reading
python bu86x.py guide bm869s_guide.txt --out brymen.txt   # step by step, keeping each step's packets
python ../fnlink.py meter --second-meter                  # the 2C53T's frames with this meter's readings between them
```

With `--second-meter`, `fnlink.py meter` asks this meter for packets from a thread of its own
and prints each one on a line before the frame of the 2C53T that arrived after it:

```
             second    5.0466 V DC | 0.026 V AC             bm869s 00 11 00 7c bf e4 7e 7e 01 20 be bf da 7e 08 00 86 86 86 86 00 00 00 00
```

The line has the reading as the tool decodes it and the 24 bytes it comes from, no tick, and
none of the words a frame's line is recognised by, so whatever reads the frames skips it. A
reading belongs with the frames after it, up to the next such line; the meter sends between
thirteen packets a second and one, depending on its function.

The option was first run with both instruments on 2026-11-30, from a Mac, and four
comparisons were logged with it that day:
[`sessions/2026-11-30_two_meters/`](../sessions/2026-11-30_two_meters/README.md). Where a
display has a point and no digit the tool prints `no digits` in place of a reading.

It needs the same `hidapi` binding as `fnlink.py`. While it runs nothing else may have
the cable open (the application, a browser tab, sigrok).

## Where what it does comes from

Nothing in it had been measured when it was written: the cable's exchange and the packet's
layout are those of libsigrok (`src/serial_hid_bu86x.c`, `src/dmm/bm86x.c`) and of
Brymen's own protocol sheet for the BM860 series, as
[electronica-app](https://github.com/Metalaria/electronica-app) already uses them to read
this meter. The file's header lists them. The checks in `test/test_bu86x.py` build their
packets from that layout; they say the tool does what the layout says, not that the meter
does.

So the first logs are the measurement. `bm869s_guide.txt` goes through the meter function
by function: each position of the selector with each press of SELECT, the buttons, and a
few readings with the leads. The log has, for each step, six packets as 24 bytes and,
beside them, the characters of the two displays as the tool reads them: a convenience for
whoever is at the meter, to be held against what the display really shows.

The first log is [`sessions/2026-11-30_brymen/`](../sessions/2026-11-30_brymen/README.md):
the exchange worked as published and all 492 packets have the published layout. What they
say, bit by bit, is in [`docs/brymen_bm869s_packets.md`](../docs/brymen_bm869s_packets.md).
