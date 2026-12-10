# 2026-12-10: the bootloader's code and the flash behind the image, read over the link

Read-only. The unit with the image of that day (`5904cb71...9f74`, 759100 bytes, which ends
at `0x080C053C`) and `fnlink.py read ADDRESS LENGTH`, whose hex dump went through a pipe
into a few lines of Python that printed counts and nothing of the contents; the dumps were
not kept. The files are what those lines printed, in Spanish as they were written for the
owner: `distintos de FF` is not `FF`, `paginas` pages of 2048 bytes, `ceros` zeros,
`empieza` starts with, `repetida` the same as another page, `cadenas` strings, `ultimo
byte con datos` the last byte that is not `FF`. What they say is in
[`docs/hardware_results_2026-12-10.md`](../../docs/hardware_results_2026-12-10.md#the-bootloaders-code-and-the-flash-behind-the-image).

- [`iap_code.txt`](iap_code.txt): `read 0x08000000 24576`, the twelve pages of the
  bootloader's code. The SHA-256 of each page, its first twelve hexadecimal digits, was
  compared with that of the same page of `archive/factory_iap_bootloader_2C53T.bin` of
  [OpenScope-2C53T](https://github.com/DavidClawson/OpenScope-2C53T): `a690399e800c`,
  `a34ccbe15c90`, `7b4f2105a0b4`, `bf871a96c180`, `161681e1135e`, `fb0d30916051`,
  `044d541cec10`, `5926d52d7f52`, `8e6d488d3d00`, `9db070c034be`, `2eca58bb2379`,
  `b51c44a448fc`. `CODIGO-IAP-IGUAL` is printed when the twelve are equal.
- [`behind_count.txt`](behind_count.txt): `read 0x080C0800 260096`, from the first page
  after the image's last to the end of the flash: how many bytes are not `FF`.
- [`behind_map.txt`](behind_map.txt): `read 0x080C0000 262144`: the pages that hold a byte
  that is not `FF`, as runs. The first page of the run has the end of the image, 1340
  bytes of it.
- [`behind_words.txt`](behind_words.txt): `read 0x080C0800 16384`, the eight pages after
  that one: the last byte that is not `FF`, how many aligned 32-bit words are an address of
  the flash's application or of the SRAM, and any word that is an address inside those
  pages followed by one of the SRAM, as stock's start-up table has at the end of its image
  (none was printed).
- [`behind_kind.txt`](behind_kind.txt): the same eight pages: counts of zeros, of `FF` and
  of printable ASCII, the first twelve bytes of each page, and how many runs of eight or
  more printable characters there are. The lines also showed the first twelve of those
  runs. They are left out of the file: `.`, `..`, and ten short names of the kind
  `COMxxx~1.yyy`, the 8.3 names of folders named after applications' packages, which are
  the owner's tablet's.

Not kept: a first run of the first check, which read 28672 bytes and so hashed the settings
page at `0x08006000` and the flag page after it with the code. It could only differ, and
its figure has that unit's settings in it.
