/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * stock-link -- a PC/tablet link that rides inside FNIRSI 2C53T stock firmware V1.2.0.
 *
 * Built by build_link_image.py into a code cave appended to the user's own stock APP image
 * and entered from TWO hooks:
 *   link_tick()       from the FreeRTOS SysTick handler (0x0802A994), every tick;
 *   link_fpga_tail()  from the tail of the `fpga` task's command loop (0x0803E49A), once per
 *                     SPI3 command, in task context.
 *
 * How it works
 *   Stock keeps the USB device peripheral initialised from boot but disconnected, and only
 *   connects it in "USB Sharing" (system mode 7) with a mass-storage class. Its USB core is
 *   the Artery usbd core, which reaches the class and the descriptors through two pointers in
 *   the core structure (0x20002B28 / 0x20002B2C).
 *
 *   link_tick() watches the system mode. While the instrument is in a measurement mode (1..3)
 *   and stock has left the bus disconnected for LINK_SETTLE_TICKS, it points the core at the
 *   HID class below and connects. As soon as the mode is anything else it disconnects and puts
 *   stock's pointers back, so USB Sharing behaves exactly as before.
 *   (From patch 7 a host can ask the link to hold the bus on the screen where the mode is
 *   chosen, mode 0, and in mode 5, which one key handler stores over mode 2, with a bit of
 *   STREAM's mask; from patch 8 also with one of the oscilloscope's panels or its menu up,
 *   mode 9: see link_mode() below. Stock's only connect is in mode 7 and the only way there is
 *   through mode 4, where the link has already let go. A host that does not ask sees what it
 *   saw.)
 *
 *   The HID class carries 64-byte reports:
 *     requests   INFO, READ (MCU flash / SRAM, read-only, range checked), STREAM (subscribe),
 *                WAVE (patch 4: the generator's table of samples, and nothing else),
 *                FREQ (patch 7: the generator's frequency, 1 to 50000 Hz);
 *     events     meter frames, oscilloscope records and status blocks, only after the host
 *                subscribed to each.
 *
 *   Meter: the class's SOF callback (1 kHz while a host is attached) watches stock's USART2
 *   receive index. When it wraps after a complete frame, the 12 bytes are still untouched --
 *   the next frame is 160 ms away -- and are copied out. No stock code is hooked for this.
 *
 *   Scope: stock's `fpga` task reads each channel into a 1024-byte buffer (SPI3 commands
 *   0x04 / 0x05) and corrects it in place. link_fpga_tail() runs in that same task right
 *   after a command finishes, so a copy taken there is a complete record by construction.
 *   It only copies while the host is subscribed.
 *
 *   Status (patch 3): a few things stock keeps in SRAM and shows on its screen but that are in
 *   neither stream -- the generator's settings, the scope's own measurements with its
 *   run/stop flag, the rest of the meter's state. Every STATUS_PERIOD_TICKS the SOF callback
 *   queues the next block that applies to the current mode; it is copied when the report is
 *   built, in the USB interrupt, so each block is one instant. Nothing is hooked for this.
 *
 *   (From patch 6, in an image whose menu has a "USB" entry, WAVE stores into the playing
 *   table only while that entry is selected; see "Menu" below.)
 *
 *   Generator (patch 4): stock plays a table of 100 samples in SRAM through a circular DMA into
 *   the DAC, and rewrites it only when a generator setting changes. WAVE stores samples there,
 *   scaled the way stock scales its own (sample * amplitude / 33 + 20, the amplitude being the
 *   one set on the instrument), so the output stays inside the range stock itself uses. The
 *   host gives a position inside the table, never an address.
 *
 *   Frequency (patch 7): stock keeps the generator's frequency as 32 bits of hertz and, when
 *   a key changes it, programs TMR7 from it (0x08029D40) so that the timer's updates, which
 *   clock the DAC's DMA, come a hundred to the period. FREQ stores a frequency in the same
 *   word and, if the output is on, programs the timer with the same two numbers stock would,
 *   worked out in integers. One case differs on purpose: at 1 Hz stock's divider does not fit
 *   the timer's 16 bits and the output is 2.2 Hz; here the period is doubled until it fits.
 *
 *   Menu (patch 5, only in an image built with --menu-wave / --menu-usb-wave): entries added to
 *   the generator's own list of waveforms, after stock's thirteen. Stock already copes with a
 *   longer list everywhere but in five kinds of places, and each is patched or hooked by the
 *   builder: the bound of the "next waveform" key, the first row shown when the list opens, the
 *   builder of the table (link_wave_build() below fills it for the added entries), the six
 *   loads of a row's name (link_wave_name()) and the three places that pick a waveform's
 *   picture (link_wave_icon()). The samples of the added entries are constants in the cave; the
 *   last entry can be "the waveform last received by WAVE", kept in the link's own SRAM until
 *   power-off.
 *
 * What it writes
 *   - its own SRAM block at LINK_RAM (above stock's stack top, below the IAP RAM magic);
 *   - the two core pointers named above, and the endpoint bookkeeping fields the stock class
 *     itself writes when it arms an endpoint;
 *   - USB device registers (connect/disconnect, endpoint status);
 *   - on a WAVE request, the 200 bytes of the generator's table (state[0xE62..0xF29]);
 *   - on a FREQ request, the four bytes of the generator's frequency (state[0xE5C]) and, with
 *     the output on, four registers of TMR7 (enable, period, divider, update), as stock does.
 *   - with --generator-real-frequency, the text of the generator screen's frequency, in the
 *     buffer where stock's own sprintf writes it (0x20008360);
 *   Nothing else in stock's SRAM, and never the flash.
 *
 * No .data/.bss, no libc, integer registers only (the linker script and -mgeneral-regs-only
 * enforce it). Every address below is a V1.2.0 fact, verified against the binary whose
 * sha256 the builder pins.
 */
#include <stdint.h>

/* ---- stock V1.2.0 facts ------------------------------------------------------------------ */

#define UDEV                 ((uint8_t *)0x20002B24u)      /* usbd_core_type                  */
#define UDEV_CLASS           (*(volatile uint32_t *)0x20002B28u)
#define UDEV_DESC            (*(volatile uint32_t *)0x20002B2Cu)
#define STOCK_CLASS_TABLE    0x20000030u                   /* stock MSC usbd_class_handler    */
#define STOCK_DESC_TABLE     0x20000058u                   /* stock usbd_desc_handler         */

#define STATE_BASE           0x200000F8u                   /* stock's big state structure     */
#define SYSTEM_MODE          (*(volatile uint8_t *)0x20001060u)   /* state[0xF68]              */
#define X_TICK_COUNT         (*(volatile uint32_t *)0x200062D4u)  /* FreeRTOS xTickCount       */

#define METER_RX_INDEX       (*(volatile uint8_t *)0x20004E10u)   /* USART2 ISR write index    */
#define METER_RX_BUF         ((const volatile uint8_t *)0x20004E11u)   /* 12-byte frame        */
#define METER_TX_FUNCTION    (*(volatile uint8_t *)0x20000008u)   /* last command word sent    */
#define METER_STATE          ((const volatile uint8_t *)0x20001020u)   /* state[0xF28..]       */
#define METER_FRAME_LEN      12u
#define METER_STATE_LEN      40u

#define SCOPE_CH1_BUF        ((const volatile uint8_t *)0x200006A8u)   /* state[0x5B0]         */
#define SCOPE_CH2_BUF        ((const volatile uint8_t *)0x20000AA8u)   /* state[0x9B0]         */
#define SCOPE_RECORD_LEN     1024u
#define SCOPE_HDR_LEN        56u                           /* state[0x00..0x37]               */
#define SCOPE_RUN_FLAG       (*(volatile uint8_t *)0x20000126u)   /* state[0x2E]: 1 run, 0 stop */
#define SCOPE_MEASURED       ((const volatile uint8_t *)0x20000208u)  /* shown: CH1 then CH2     */
#define SCOPE_MEASURED_LEN   48u                           /* twelve words per channel        */
#define GENERATOR_STATE      ((const volatile uint8_t *)0x20000F50u)  /* state[0xE58]            */
#define GENERATOR_STATE_LEN  10u                           /* wave, frequency, duty, amplitude */
#define GENERATOR_ON         (*(volatile uint8_t *)0x20000F50u)   /* state[0xE58]: output on   */
#define GENERATOR_WAVEFORM   (*(volatile uint8_t *)0x20000F51u)   /* state[0xE59]: 0..12       */
#define GENERATOR_FREQUENCY  (*(volatile uint32_t *)0x20000F54u)  /* state[0xE5C]: hertz       */
#define GENERATOR_FREQ_MAX   50000u                        /* stock's up key stops here (0x0800A45A) */
#define GENERATOR_AMPLITUDE  (*(volatile uint8_t *)0x20000F59u)   /* state[0xE61]: tenths of V */
#define GENERATOR_TABLE      ((volatile uint16_t *)0x20000F5Au)   /* state[0xE62]: what the DMA plays */
#define GENERATOR_POINTS     100u
#define GENERATOR_SAMPLE_MAX 4094u                         /* top of stock's own sine table    */
#define GENERATOR_AMPL_MAX   30u                           /* stock's menu stops at 3.0 V      */
#define GENERATOR_DIVISOR    33u                           /* stock: sample * amplitude / 33   */
#define GENERATOR_FLOOR      20u                           /* ... + 20                         */
#define STOCK_WAVEFORMS      13u                           /* entries 0..12 of stock's list    */
#define STOCK_SINE_TABLE     ((const uint16_t *)0x0804D848u)   /* 100 samples, 0..4094         */
#define STOCK_WAVE_NAMES     0x0804C61Cu                   /* 13 pointers per language         */
#define STOCK_NAMES_STRIDE   (4u * STOCK_WAVEFORMS)
#define LANGUAGE             (*(volatile uint8_t *)0x20001058u)   /* state[0xF60]: 1..8        */
#define GENERATOR_LEVEL      (*(volatile uint8_t *)0x20001061u)   /* state[0xF69]: 2 = a row's
                                                                     digits are being set       */
#define GENERATOR_CURSOR     (*(volatile uint8_t *)0x20001063u)   /* state[0xF6B]: row in the
                                                                     low nibble (0 frequency)   */
#define METER_SHOWN_VALUE    (*(volatile uint32_t *)0x20001028u)  /* state[0xF30]: the reading
                                                                     on screen, a float's bits  */
#define METER_SHOWN_DECIMALS (*(volatile uint8_t *)0x2000102Cu)   /* state[0xF34]              */
#define METER_SHOWN_SPECIAL  (*(volatile uint8_t *)0x2000102Du)   /* state[0xF35]: 0 = a number
                                                                     is on screen; else a text
                                                                     (".OL", blank, "CAL"...)   */
#define METER_SHOWN_HERTZ    (*(volatile uint16_t *)0x20001032u)  /* state[0xF3A]: what the AC V
                                                                     screen prints as "%d Hz"   */
#define METER_POSITION       (*(volatile uint8_t *)0x20001025u)   /* state[0xF2D]: the entry of
                                                                     the list of functions; 1
                                                                     is voltage                 */
#define METER_MEASURED       (*(volatile uint8_t *)0x20001026u)   /* state[0xF2E]: 1 DC V and
                                                                     2 AC V                     */
#define METER_UNIT           (*(volatile uint8_t *)0x20001030u)   /* state[0xF38]: 1 is V      */
#define METER_HOLD           (*(volatile uint8_t *)0x20001034u)   /* state[0xF3C]              */
#define METER_RELATIVE       (*(volatile uint8_t *)0x20001035u)   /* state[0xF3D]: 1 after PRM,
                                                                     when the number shown is the
                                                                     reading less the one it had
                                                                     at the key ("REF")        */
#define STOCK_STATE(offset)  (*(volatile uint8_t *)(0x200000F8u + (offset)))
#define KEY_QUEUE            (*(volatile uint32_t *)0x20002D70u)  /* handle of the keys' queue */
#define KEY_BITMAP           (*(volatile uint16_t *)0x20002D56u)  /* the keys the scan in
                                                                     course has found down      */
#define QUEUE_RECEIVERS(q)   (*(volatile uint32_t *)((q) + 0x24u))   /* tasks waiting on it    */
#define QUEUE_MESSAGES(q)    (*(volatile uint32_t *)((q) + 0x38u))   /* items waiting in it    */
#define FPGA_OP_READ_CH1     4u
#define FPGA_OP_READ_CH2     5u

/* TMR7 clocks the DMA that plays the generator's table. Stock programs it at 0x08029D40. */
#define TMR7_CTRL1           (*(volatile uint32_t *)0x40001400u)
#define TMR7_SWEVT           (*(volatile uint32_t *)0x40001414u)
#define TMR7_DIV             (*(volatile uint32_t *)0x40001428u)
#define TMR7_PR              (*(volatile uint32_t *)0x4000142Cu)
#define TMR7_DIV_LIMIT       65536u                        /* the divider register is 16 bits  */

#define USB_EPR(n)           (*(volatile uint32_t *)(0x40005C00u + 4u * (n)))
#define USB_CTRL             (*(volatile uint32_t *)0x40005C40u)
#define USB_INTSTS           (*(volatile uint32_t *)0x40005C44u)
#define USB_CFG              (*(volatile uint32_t *)0x40005C60u)
#define USB_CTRL_DISUSB      0x2u
#define USB_CFG_PUO          0x2u

/* stock functions (Thumb) */
typedef void (*ept_open_fn)(void *udev, uint32_t ept_addr, uint32_t ept_type);
typedef void (*ept_close_fn)(void *udev, uint32_t ept_addr);
typedef void (*ept_send_fn)(void *udev, uint32_t ept_addr, const uint8_t *buf, uint32_t len);
#define stock_ept_open       ((ept_open_fn)0x08040B25u)    /* maxpacket fixed at 64           */
#define stock_ept_close      ((ept_close_fn)0x08040875u)
#define stock_ept_send       ((ept_send_fn)0x08040EB5u)
#define STOCK_SERIAL_STRING  0x08036DB5u                   /* desc handler: serial from UID   */
typedef void (*clocks_fn)(uint32_t *five_words);
#define stock_clocks_get     ((clocks_fn)0x08031431u)      /* the system clock in the first:
                                                              reads CRM registers, integers
                                                              only, called by 0x08029D40      */
#define EPT_TYPE_INT         2u                            /* this build: 0 ctl 1 bulk 2 int  */
typedef int (*sprintf_fn)(char *buf, const char *format, ...);
#define stock_sprintf        ((sprintf_fn)0x080073B5u)     /* what the screens format with    */
typedef uint32_t (*text_fn)(uint32_t x, uint32_t y, uint32_t w, uint32_t h,
                            const char *text, const void *font, uint32_t colour, uint32_t align);
#define stock_text           ((text_fn)0x0800F155u)        /* a text in a box of the band      */

/* usbd_core_type offsets (ept_in[] at 0x0C, ept_out[] at 0x10C, 0x20 bytes per endpoint) */
#define U8(off)              (*(volatile uint8_t *)(UDEV + (off)))
#define U16(off)             (*(volatile uint16_t *)(UDEV + (off)))
#define U32(off)             (*(volatile uint32_t *)(UDEV + (off)))
#define IN0_EPTN             0x00Cu
#define IN0_STALL            0x017u
#define IN0_REM0_LEN         0x026u
#define IN0_EPT0_SLEN        0x028u
#define OUT0_EPTN            0x10Cu
#define OUT0_STALL           0x117u
#define OUT1_EPTN            0x12Cu
#define OUT1_TOTAL_LEN       0x13Au
#define OUT1_TRANS_LEN       0x13Cu
#define OUT1_TRANS_BUF       0x140u
#define EPT0_STS             0x220u
#define EPT0_STS_DATA_IN     2u

/* ---- link parameters --------------------------------------------------------------------- */

#define LINK_RAM             0x20037000u
#define LINK_RAM_LIMIT       0x20037FE0u                   /* factory IAP keeps a magic here   */
#define LINK_MAGIC           0x4B4E4C33u                   /* "3LNK"                           */
#define LINK_PROTO_VERSION   1u                            /* v1 requests and events unchanged */
#define LINK_PATCH_VERSION   9u
#ifdef LINK_MENU
#include "menu_waves.h"                                    /* written by build_link_image.py   */
#define LINK_FEATURES_LINK   0x1Fu                         /* ... bit 2 = entries added to the
                                                              generator's menu                 */
#else
#define LINK_FEATURES_LINK   0x1Bu                         /* INFO: bit 0 = the status stream,
                                                              bit 1 = the WAVE request,
                                                              bit 3 = the FREQ request,
                                                              bit 4 = STREAM's bit 3 (hold)    */
#define MENU_EXTRA           0u
#define MENU_USB_INDEX       0u
#endif
#ifdef LINK_GEN_SHOWN
#define LINK_FEATURE_GEN     0x20u                         /* bit 5 = the generator's screen
                                                              shows the frequency played       */
#else
#define LINK_FEATURE_GEN     0u
#endif
#ifdef LINK_AC_NOTE
#define LINK_FEATURE_AC      0x40u                         /* bit 6 = the AC V screen marks a
                                                              frequency it does not have, or
                                                              one from AC_NOTE_HERTZ up        */
#else
#define LINK_FEATURE_AC      0u
#endif
#ifdef LINK_KEYS
#define LINK_FEATURE_KEYS    0x80u                         /* bit 7 = the KEY request (patch 9,
                                                              and only an image built for it)  */
#else
#define LINK_FEATURE_KEYS    0u
#endif
#define LINK_FEATURES        (LINK_FEATURES_LINK | LINK_FEATURE_GEN | LINK_FEATURE_AC | LINK_FEATURE_KEYS)
/* Two things an image with the key orders can be built with, each on request. Both stand at
 * the same place, between stock's key scan and what it sends, and act on the keys of the
 * keyboard: an image without them is byte for byte the one it was.
 *   LINK_CAL_TWICE: AUTO held starts the oscilloscope's calibration, which rewrites stock's
 *     calibration tables in RAM, from where its settings saver takes them to the flash. The
 *     first such key is kept back; one more within CAL_TWICE_TICKS, in the same mode, goes.
 *     The first is not remembered across a restart: link_tick() forgets it while the tick
 *     count is under LINK_BOOT_HOLDOFF, because the state can outlive one (state_check).
 *   LINK_BOXES: SAVE, which does nothing in the multimeter, empties its MAX, MEAN and MIN
 *     boxes the way stock's own keys do when the function changes; so does a KEY request
 *     for no key with KEY_BOXES in its fourth byte. */
#if defined(LINK_CAL_TWICE) || defined(LINK_BOXES) || defined(LINK_TREND)
#ifndef LINK_KEYS
#error "LINK_CAL_TWICE, LINK_BOXES and LINK_TREND stand in the hook of the key orders: build with LINK_KEYS"
#endif
#define LINK_GATE
#endif
#ifdef LINK_CAL_TWICE
#define LINK_FEATURE2_CAL    0x01u                         /* INFO, byte 47: bit 0                 */
#else
#define LINK_FEATURE2_CAL    0u
#endif
#ifdef LINK_BOXES
#define LINK_FEATURE2_BOXES  0x02u                         /* ... bit 1                            */
#else
#define LINK_FEATURE2_BOXES  0u
#endif
#ifdef LINK_KEY_PANELS
#ifndef LINK_KEYS
#error "LINK_KEY_PANELS is more of the key orders' list: build with LINK_KEYS"
#endif
#define LINK_FEATURE2_PANELS 0x04u                         /* ... bit 2: the second list of keys   */
#else
#define LINK_FEATURE2_PANELS 0u
#endif
#ifdef LINK_KEY_MENU
#ifndef LINK_KEY_PANELS
#error "LINK_KEY_MENU is more of the second list of keys: build with LINK_KEY_PANELS"
#endif
#define LINK_FEATURE2_MENU   0x08u                         /* ... bit 3: the third list of keys    */
#else
#define LINK_FEATURE2_MENU   0u
#endif
/* The window of LINK_CAL_TWICE in seconds, 3 unless the builder says otherwise. INFO has it in
 * the high nibble of byte 47 when it is not 3, so that an image built before it was a choice
 * reads as it did. */
#ifndef LINK_CAL_WINDOW
#define LINK_CAL_WINDOW      3u
#endif
#if LINK_CAL_WINDOW < 3 || LINK_CAL_WINDOW > 9
#error "LINK_CAL_WINDOW is 3 to 9 seconds"
#endif
#if defined(LINK_CAL_TWICE) && LINK_CAL_WINDOW != 3
#define LINK_FEATURE2_WINDOW ((uint32_t)LINK_CAL_WINDOW << 4)
#else
#define LINK_FEATURE2_WINDOW 0u
#endif
#define LINK_FEATURES2       (LINK_FEATURE2_CAL | LINK_FEATURE2_BOXES | LINK_FEATURE2_PANELS | LINK_FEATURE2_MENU | LINK_FEATURE2_WINDOW)
#define KEY_SAVE             9u
#define KEY_AUTO_HELD        16u
/* Two more things an image with the key orders can be built with, each on request; an image
 * without them is byte for byte the one it was.
 *   LINK_KEY_WATCH: the keys stock's scan finds on the keyboard are counted by code, in the
 *     link's state, which a restart does not clear: what was pressed, and when nobody is
 *     sure that anything was. And a host can ask that the keyboard's keys be dropped while
 *     it works (KEY_LOCK), all but the power key. The lock ends by itself LOCK_TICKS after
 *     the host's last request, at a restart, and whenever the link does not have the bus,
 *     so a host that goes away cannot leave the instrument without its keys.
 *   LINK_GEN_OFF: nothing in this file but its bit in INFO; the image restores the
 *     generator's output as off at power-on (boot.S, build_link_image.py). */
#ifdef LINK_KEY_WATCH
#ifndef LINK_KEYS
#error "LINK_KEY_WATCH stands in the hook of the key orders: build with LINK_KEYS"
#endif
#define LINK_FEATURE3_WATCH  0x01u                         /* INFO, byte 52: bit 0                 */
#define WATCH_BYTES          0x20u
#else
#define LINK_FEATURE3_WATCH  0u
#define WATCH_BYTES          0u
#endif
#ifdef LINK_GEN_OFF
#define LINK_FEATURE3_GEN_OFF 0x02u                        /* ... bit 1                            */
#else
#define LINK_FEATURE3_GEN_OFF 0u
#endif
/* And one more on the gate of LINK_CAL_TWICE, on request; an image without it is byte for
 * byte the one it was.
 *   LINK_RESET_TWICE: in Settings, the blue key on the first option of Factory Reset is
 *     the one key that makes stock write its defaults over the settings in use, save them
 *     with the mark of a first start and switch the instrument off (the call of
 *     0x080293BC with 0 at 0x0800CB4A). The first such key is kept back; the same key
 *     again, the next one of the keyboard and within CAL_TWICE_TICKS, goes. Any other key
 *     in between and it starts over. */
#ifdef LINK_RESET_TWICE
#ifndef LINK_CAL_TWICE
#error "LINK_RESET_TWICE stands on the gate of LINK_CAL_TWICE: build with it"
#endif
#define LINK_FEATURE3_RESET  0x04u                         /* ... bit 2                            */
#define MODE_SETTINGS        4u
#define SETTINGS_LEVEL       STOCK_STATE(0xF69u)           /* 1 with the cursor among the options  */
#define SETTINGS_WHICH       STOCK_STATE(0xF6Au)           /* the low four bits: the setting       */
#define SETTINGS_OPTION      STOCK_STATE(0xF6Bu)           /* the option the cursor is on, from 0  */
#define SETTINGS_RESET       6u                            /* Factory Reset, the seventh setting   */
#define RESET_WAITS          0x80u                         /* in cal_mode: no mode is this number  */
#else
#define LINK_FEATURE3_RESET  0u
#endif
/* And one on the multimeter's screen, on request; an image without it is byte for byte the
 * one it was.
 *   LINK_TREND: the last readings as a graph where stock draws its MAX, MEAN and MIN boxes.
 *     Up, which does nothing in stock's multimeter, puts the graph there, and again makes it
 *     slower (its 112 readings span 1, 5 or 15 minutes); down brings the boxes back. The readings are kept whichever is shown, as the counts on the screen
 *     (the number without its point), and start over when the function, the unit, the
 *     decimals or PRM's reference change: those are other counts. */
#ifdef LINK_TREND
#define LINK_FEATURE3_TREND  0x08u                         /* ... bit 3                            */
/* With PRM's reference on the decimals alone do not start the readings over: stock's number
 * is then the difference, in mV with 4 decimals under 10 mV and with 3 from there (on the
 * unit, 2026-12-12), and it goes from one to the other as it moves. The readings kept go to
 * the fewer decimals. Up and down are in the multimeter's list of keys for an order while
 * the byte stock's two handlers look at there is 0 (METER_SEQUENCE, below). */
#define LINK_FEATURE3_TREND_KEYS 0x10u                     /* ... bit 4: up and down by an order   */
#define TREND_SAMPLES        112u                          /* two columns of the screen each      */
#define TREND_BYTES          (16u + 2u * TREND_SAMPLES)
#define TREND_MAGIC          0x5254u                       /* "TR"                                */
#define TREND_SPEEDS         3u                            /* the graph spans 1, 5 or 15 minutes  */
#define TREND_NONE           0x8000                        /* not a count: nothing to keep        */
#define TREND_LEAST_SPAN     8                             /* counts from the bottom to the top, at least */
#define METER_MEASURING      (*(volatile uint8_t *)0x20001026u)   /* state[0xF2E]: the function  */
#define METER_UNIT           (*(volatile uint8_t *)0x20001030u)   /* state[0xF38]: the unit code */
#define METER_HOLD           (*(volatile uint8_t *)0x20001034u)   /* state[0xF3C]: 1 with HOLD   */
#define METER_REFERENCE      (*(volatile uint8_t *)0x20001035u)   /* state[0xF3D]: 1 after PRM   */
/* state[0xF5D]. Stock's handlers of up (0x0800A17A) and of down (0x0800A932) do one thing
 * in the multimeter: with this byte's high four bits at 0xB and the menu on its entry 5
 * they send the meter's task a command; with any other value they store 0 in it and leave.
 * With 0 here, then, the two keys change nothing of stock's. */
#define METER_SEQUENCE       (*(volatile uint8_t *)0x20001055u)
typedef struct {
    uint16_t x, y, w, h;
    uint16_t *pixels;
} band_t;
#define BAND                 ((const volatile band_t *)0x20008350u)   /* what the screen is painting */
typedef void (*boxes_fn)(void);
#define stock_boxes          ((boxes_fn)0x0801CAB1u)       /* the three boxes, as stock draws them */
#define FONT_16              ((const void *)0x200010E4u)   /* the 16 px font's descriptor         */
#define TREND_X              10u                           /* the boxes' place: stock fills       */
#define TREND_Y              184u                          /* (10, 184, 300, 52) for them         */
#define TREND_W              300u
#define TREND_H              52u
#define PLOT_X               14u                           /* the first reading's two columns     */
#define PLOT_TOP             190u                          /* the highest reading's row           */
#define PLOT_ROWS            42u                           /* ... and the lowest, 41 rows under   */
#define LABEL_X              242u                          /* the column of the numbers           */
#define LABEL_W              64u
#define TREND_FRAME          0x6BB0u                       /* the grey of stock's MAX, MEAN, MIN  */
#define TREND_LINE           0x055Fu                       /* the blue of a row under the cursor  */
#define TREND_TEXT           0xFFFFu
#else
#define LINK_FEATURE3_TREND  0u
#define LINK_FEATURE3_TREND_KEYS 0u
#define TREND_BYTES          0u
#endif
#define LINK_FEATURES3       (LINK_FEATURE3_WATCH | LINK_FEATURE3_GEN_OFF | LINK_FEATURE3_RESET | LINK_FEATURE3_TREND \
                              | LINK_FEATURE3_TREND_KEYS)
#define KEY_POWER            1u
#define KEY_COUNTS           24u                           /* codes 1 to 22 are stock's keys       */
#define KEY_LOCK             0x4Cu                         /* rq[3] of a KEY request for no key    */
#define KEY_UNLOCK           0x55u
#define LOCK_TICKS           3000u                         /* a lock lasts this long unasked       */
#define WATCH_MAGIC          0x574Bu
#define FLASH_SIZE_KB        (*(volatile uint16_t *)0x1FFFF7E0u)   /* the MCU's flash size register */
#define CAL_TWICE_TICKS      (1000u * LINK_CAL_WINDOW)     /* the second long press, within 3 s    */
#define KEY_BOXES            0x42u                         /* rq[3] of a KEY request for no key    */
#define METER_BOX(n)         (*(volatile uint32_t *)(0x20001040u + 4u * (n)))   /* state[0xF48..]: MAX, MEAN, MIN */
#define BOX_EMPTY            0x7FC00000u                   /* the NaN stock stores in an empty box */
#define AC_NOTE_HERTZ        1000u
#define AC_NOTE_COLOUR       0xFD20u                       /* RGB565 orange                    */
#define AC_NOTE_COUNTS       20u                           /* a reading under this is nothing  */
#define USER_WAVE_VALID      0xA5u
#define LINK_BOOT_HOLDOFF    3000u                         /* ticks after boot: hands off      */
#define LINK_SETTLE_TICKS    1000u                         /* bus must stay idle this long     */

#define EP_IN                0x81u
#define EP_OUT               0x01u
#define REPORT_LEN           64u
#define PAYLOAD_MAX          56u

#define CMD_INFO             0x01u
#define CMD_READ             0x02u
#define CMD_STREAM           0x03u
#define CMD_WAVE             0x04u
#define CMD_FREQ             0x05u
#define CMD_KEY              0x06u
#define KEY_WORD             0x3159454Bu                   /* "KEY1": the request's address
                                                              field has to carry it            */
/* How an order of KEY ended, or stands. */
#define KEY_NONE             0u                            /* none since the state was set up  */
#define KEY_WAITING          1u                            /* stored: the scan has not got to it */
#define KEY_SENT             2u                            /* handed to stock's scan, which sent it */
#define KEY_NOT_LISTED       3u                            /* not a key the list has for the mode */
#define KEY_BUSY             4u                            /* stock would not take a key now   */
#define KEY_VOLTAGE          5u                            /* the multimeter is on a voltage   */
#define KEY_EXPIRED          6u                            /* the keyboard was not left alone  */
#define KEY_PENDING          7u                            /* another order is waiting: not stored */
#define KEY_LOOK             8u                            /* the key would put the instrument's
                                                              source on the leads, and the
                                                              multimeter has not shown under 1 V
                                                              both in DC and in AC lately      */
#define KEY_CODES            23u                           /* stock's codes go from 1 to 23    */
#define KEY_AUTO             2u
#define KEY_MOVE             4u
#define KEY_SELECT           5u
#define KEY_MENU             10u
#define KEY_UP               11u
#define KEY_DOWN             12u
#define KEY_LEFT             13u
#define KEY_RIGHT            14u
#define KEY_OK               15u                           /* the blue key                     */
#define KEY_TO_METER         17u                           /* MOVE held                        */
#define KEY_TO_SCOPE         18u                           /* SELECT held                      */
#define KEY_TO_GENERATOR     19u                           /* TRIGGER held                     */
#define KEY_CH1              3u                            /* the second list (LINK_KEY_PANELS) */
#define KEY_TRIGGER          6u
#define KEY_CH2              8u
#define KEY_OK_HELD          23u                           /* the blue key held                */
#define KEY_PRM              7u                            /* the third list (LINK_KEY_MENU)   */
#define PANEL_LEVEL          STOCK_STATE(0xF69u)           /* 0 on the list of the oscilloscope's
                                                              menu, 1 inside a panel, 2 on the
                                                              grid of the measurements         */
#define PANEL_WHICH          STOCK_STATE(0xF6Au)           /* the low four bits: the entry of the
                                                              menu the cursor is on, and inside a
                                                              panel which one it is; the high
                                                              four, the first entry drawn      */
#define PANEL_ROW            STOCK_STATE(0xF6Bu)           /* the row the cursor is on, from 0 */
#define PANEL_DISPLAY        0u                            /* the menu's eight entries          */
#define PANEL_CURSORS        1u
#define PANEL_MEASURE        2u                            /* PRM's too                        */
#define PANEL_CH1            3u
#define PANEL_CH2            4u
#define PANEL_TRIGGER        5u
#define PANEL_PERSISTENCE    6u
#define PANEL_MATHEMATICS    7u
#define PANEL_CHANNEL_ROWS   3u                            /* a channel's last row: its FFT      */
#define PANEL_PERSISTENCE_ROWS 3u                          /* rows 1 to 3 are its three settings */
#define PANEL_MATHEMATICS_PLACES 8u                        /* state[0xF6B] 1 to 8: two columns   */
#define PANEL_GRID_CELLS     12u                           /* the high four bits of state[0xF6B] */
#define KEY_QUIET_SCANS      30u                           /* scans with no key before an order
                                                              goes: 300 ms                     */
#define KEY_TTL_TICKS        1000u                         /* an order not sent by then is dropped */
#define KEY_VOLTS_BITS       0x3F800000u                   /* 1.0f                             */
#define METER_ENTRY_VOLTAGE  1u                            /* entries of the multimeter's menu */
#define METER_ENTRY_RESISTANCE 3u
#define METER_ENTRY_TEMPERATURE 5u
#define METER_DC_VOLTS       1u                            /* what METER_MEASURED says         */
#define METER_RESISTANCE     5u
#define METER_LAST_ENTRY     7u
#define VOLTS_NOW_SCANS      20u                           /* 200 ms under 1 V: quiet now      */
#define VOLTS_LOOK_SCANS     150u                          /* 1.5 s under 1 V ...              */
#define VOLTS_LOOK_FRAMES    6u                            /* ... with six frames of the chip
                                                              in them (it sends six a second): a
                                                              look                             */
#define VOLTS_IDLE_SCANS     50u                           /* half a second without a frame:
                                                              the number is not a reading      */
#define VOLTS_VALID_SCANS    400u                          /* a look counts for 4 s            */
#define VOLTS_GAP_TICKS      100u                          /* scans come every 10 ticks: after
                                                              a gap of ten of them, or a reset,
                                                              what was seen before is nothing  */
#define WAVE_MAX_SAMPLES     (PAYLOAD_MAX / 2u)            /* 28 samples of 16 bits a request  */
#define EVT_METER            0x90u
#define EVT_SCOPE_HEADER     0xA0u
#define EVT_SCOPE_DATA       0xA1u
#define EVT_STATUS           0xB0u
#define ST_OK                0u
#define ST_BAD_CMD           1u
#define ST_BAD_RANGE         2u
#define ST_BAD_LEN           3u

#define STREAM_METER         0x01u
#define STREAM_SCOPE         0x02u
#define STREAM_STATUS        0x04u
#define STREAM_HOLD          0x08u                         /* not a stream: keep the link in
                                                              modes 0 and 5 (patch 7) and 9
                                                              (patch 8)                        */
#define STREAM_ALL           (STREAM_METER | STREAM_SCOPE | STREAM_STATUS | STREAM_HOLD)
#define STATUS_PERIOD_TICKS  100u                          /* one status block every 100 ms    */
#define STATUS_GENERATOR     1u                            /* 10 bytes of GENERATOR_STATE      */
#define STATUS_SCOPE_CH1     2u                            /* 48 bytes of measurements + run   */
#define STATUS_SCOPE_CH2     3u
#define STATUS_METER         4u                            /* meter state bytes 40..55         */
#define STATUS_KINDS         4u
#define STATUS_METER_OFFSET  40u
#define STATUS_METER_LEN     16u
#define MODE_METER           1u
#define MODE_SCOPE           2u
#define MODE_GENERATOR       3u
#define MODE_SCOPE_PANEL     9u                            /* a panel or the menu of the oscilloscope */
#define METER_KIND_DATA      1u                            /* 5A A5 ..., 12 bytes              */
#define METER_KIND_ECHO      2u                            /* AA 55 ..., 10 bytes              */
#define TX_NONE              0u
#define TX_RESPONSE          1u
#define TX_EVENT             2u
#define NO_CHANNEL           0xFFu
#define OFFSET_HEADER        0xFFFFu                       /* record header not sent yet       */

#ifndef LINK_USB_VID
#define LINK_USB_VID         0x1209u                       /* pid.codes                        */
#endif
#ifndef LINK_USB_PID
#define LINK_USB_PID         0x0001u                       /* pid.codes test PID (provisional) */
#endif

/* One oscilloscope record, shared between the `fpga` task (writer) and the USB interrupt
 * (reader). The task cannot preempt the interrupt, so the handshake only has to survive the
 * interrupt arriving anywhere inside the writer:
 *   writer:  valid = 0;  if (sending) { valid = 1; leave it alone }  else copy, seq++, valid = 1
 *   reader:  starts a transfer only if valid, then holds `sending` until the last chunk. */
typedef struct {
    volatile uint8_t  valid;
    volatile uint8_t  sending;
    volatile uint16_t seq;
    uint16_t sent_seq;
    uint16_t rsvd;
    uint32_t tick;
    uint8_t  hdr[SCOPE_HDR_LEN];
    uint8_t  data[SCOPE_RECORD_LEN];
} scope_record_t;

typedef struct {
    uint32_t magic;
    uint16_t settle;            /* ticks the bus has been idle in a measurement mode */
    uint8_t  tx_busy;
    uint8_t  tx_kind;           /* what the report in flight is */
    uint32_t n_links;           /* times the link was connected since the state was set up */
    uint32_t n_requests;
    uint32_t n_meter;           /* meter frames seen */
    uint32_t n_scope;           /* scope records captured */
    uint32_t n_scope_skipped;   /* records not captured because one was being sent */
    uint8_t  ctl[4];            /* one-byte control replies */
    volatile uint8_t stream;    /* STREAM_* subscription mask */
    uint8_t  resp_pending;
    uint8_t  meter_prev_index;
    uint8_t  meter_pending;     /* METER_KIND_* of the frame waiting to go out */
    uint8_t  meter_seq;
    uint8_t  cur_ch;            /* scope record being sent, or NO_CHANNEL */
    uint16_t cur_off;
    uint8_t  next_ch;
    uint8_t  status_pending;    /* STATUS_* waiting to go out, or 0 */
    uint8_t  status_last;       /* STATUS_* queued last: the round starts after it */
    uint8_t  status_seq;
    uint32_t status_due;        /* tick at which the next status block is queued */
    uint32_t meter_tick;
    uint8_t  meter_frame[METER_FRAME_LEN];
    uint8_t  rx[REPORT_LEN];
    uint8_t  tx[REPORT_LEN];
    uint8_t  resp[REPORT_LEN];
    scope_record_t rec[2];
    /* The waveform last received by WAVE, as sent (0..4094), for the menu's "USB" entry. It
     * counts only once all 100 samples have arrived in order: user_next is the position the
     * next request must start at, user_valid is USER_WAVE_VALID when the table is whole. */
    uint16_t user_wave[GENERATOR_POINTS];
    uint8_t  user_next;
    volatile uint8_t user_valid;
    /* An order of KEY. The USB interrupt stores one only while key_code is 0, and writes
     * key_code last; the scan's hook, in the timer task, is the only one that clears it, after
     * writing how it ended. key_check is the code's complement: both have to agree. */
    volatile uint8_t key_code;
    volatile uint8_t key_check;
    volatile uint8_t key_result;    /* KEY_*: of the order key_seq                              */
    uint8_t  key_seq;
    uint8_t  key_last;              /* the code of the order key_seq                            */
    uint8_t  key_quiet;             /* scans since a key was down or one was sent, up to 255    */
    volatile uint8_t key_boot;      /* set by link_tick while a boot is young, taken by the scan */
    uint8_t  key_rsvd;
    uint32_t key_tick;              /* xTickCount when the order was stored                     */
    uint32_t n_keys;                /* orders handed to the scan since the state was set up     */
    /* What the multimeter's screen has said of a voltage, kept by the scan (volts_watch). */
    uint16_t volts_dc;              /* scans left of the last look in DC volts, 0 for none      */
    uint16_t volts_ac;              /* ... and in AC volts                                      */
    uint8_t  volts_fn;              /* the voltage function being watched: 1 DC, 2 AC, 0 none   */
    uint8_t  volts_run;             /* scans in a row it has shown under 1 V, up to a look      */
    uint8_t  volts_frames;          /* data frames of the meter chip, counted by meter_poll     */
    uint8_t  volts_seen;            /* volts_frames at the scan before                          */
    uint8_t  volts_got;             /* data frames that came during the run, up to 255          */
    uint8_t  volts_idle;            /* scans since the last data frame, up to 255               */
    uint16_t volts_rsvd;
    uint32_t volts_tick;            /* xTickCount at the scan before                            */
#ifdef LINK_GATE
    uint32_t cal_tick;              /* xTickCount at the long press of AUTO that was kept back  */
    uint8_t  cal_mode;              /* the mode it came in; 0 when none is waiting for a second */
    uint8_t  n_cal_kept;            /* long presses of AUTO kept back, up to 255                */
    uint8_t  n_cal_let;             /* ... and let through                                      */
    uint8_t  n_boxes;               /* times the three boxes were emptied                       */
#endif
#ifdef LINK_KEY_WATCH
    uint16_t watch_magic;           /* WATCH_MAGIC once the fields below have been set up       */
    volatile uint8_t lock;          /* 1 while a host asks for the keyboard's keys to be dropped */
    uint8_t  n_locked;              /* keys dropped under it, up to 255                         */
    volatile uint32_t lock_tick;    /* xTickCount at the host's last request for it             */
    uint8_t  n_seen[KEY_COUNTS];    /* keys the scan found on the keyboard, by code, up to 255  */
#endif
#ifdef LINK_TREND
    uint16_t trend_magic;           /* TREND_MAGIC once the fields below have been set up       */
    volatile uint8_t trend_on;      /* 1 while the graph stands where the boxes are             */
    volatile uint8_t trend_speed;   /* 0, 1, 2: the graph spans 1, 5, 15 minutes                */
    uint32_t trend_kind;            /* function, unit, decimals and reference of what is kept   */
    uint8_t  trend_n;               /* readings kept, up to TREND_SAMPLES                       */
    uint8_t  trend_spare;
    uint16_t trend_paints;          /* paints of the boxes' place, modulo 65536                 */
    uint32_t trend_due;             /* xTickCount from which the next reading is kept           */
    int16_t  trend[TREND_SAMPLES];  /* the readings, oldest first, as the counts on the screen  */
#endif
} link_state_t;

_Static_assert(sizeof(link_state_t) % 4u == 0u, "state is cleared word by word");
/* The emulator tests set up an order's fields by these places. */
_Static_assert(__builtin_offsetof(link_state_t, key_code) == 0xA52u && __builtin_offsetof(link_state_t, key_check) == 0xA53u
               && __builtin_offsetof(link_state_t, key_result) == 0xA54u && __builtin_offsetof(link_state_t, key_seq) == 0xA55u
               && __builtin_offsetof(link_state_t, key_last) == 0xA56u && __builtin_offsetof(link_state_t, key_quiet) == 0xA57u
               && __builtin_offsetof(link_state_t, key_tick) == 0xA5Cu && __builtin_offsetof(link_state_t, n_keys) == 0xA60u
               && __builtin_offsetof(link_state_t, volts_dc) == 0xA64u && __builtin_offsetof(link_state_t, volts_ac) == 0xA66u
               && __builtin_offsetof(link_state_t, volts_fn) == 0xA68u && __builtin_offsetof(link_state_t, volts_run) == 0xA69u
               && __builtin_offsetof(link_state_t, volts_frames) == 0xA6Au && __builtin_offsetof(link_state_t, volts_seen) == 0xA6Bu
               && __builtin_offsetof(link_state_t, volts_got) == 0xA6Cu && __builtin_offsetof(link_state_t, volts_idle) == 0xA6Du
               && __builtin_offsetof(link_state_t, volts_tick) == 0xA70u
#ifdef LINK_GATE
               && __builtin_offsetof(link_state_t, cal_tick) == 0xA74u && __builtin_offsetof(link_state_t, cal_mode) == 0xA78u
               && __builtin_offsetof(link_state_t, n_cal_kept) == 0xA79u && __builtin_offsetof(link_state_t, n_cal_let) == 0xA7Au
               && __builtin_offsetof(link_state_t, n_boxes) == 0xA7Bu && sizeof(link_state_t) == 0xA7Cu + WATCH_BYTES + TREND_BYTES,
#else
               && sizeof(link_state_t) == 0xA74u + WATCH_BYTES,
#endif
               "test/test_link_emu.py knows where an order's fields are");
_Static_assert(LINK_RAM + sizeof(link_state_t) <= LINK_RAM_LIMIT, "state must end below the IAP RAM magic");

#ifdef LINK_TREND
_Static_assert(__builtin_offsetof(link_state_t, trend_magic) == 0xA7Cu + WATCH_BYTES
               && __builtin_offsetof(link_state_t, trend) == 0xA7Cu + WATCH_BYTES + 16u,
               "fnlink.py and the tests know where the graph's readings are");
#endif

#define S ((link_state_t *)LINK_RAM)

/* ---- descriptors ------------------------------------------------------------------------- */

typedef struct {
    uint16_t length;
    const uint8_t *descriptor;
} usbd_desc_t;

#define DESC_ALIGN __attribute__((aligned(4)))    /* the core copies with 16-bit loads */

static const uint8_t report_desc[] DESC_ALIGN = {
    0x06, 0x00, 0xFF,       /* Usage Page (Vendor 0xFF00) */
    0x09, 0x01,             /* Usage (1) */
    0xA1, 0x01,             /* Collection (Application) */
    0x15, 0x00,             /*   Logical Minimum (0) */
    0x26, 0xFF, 0x00,       /*   Logical Maximum (255) */
    0x75, 0x08,             /*   Report Size (8) */
    0x95, REPORT_LEN,       /*   Report Count (64) */
    0x09, 0x01,             /*   Usage (1) */
    0x81, 0x02,             /*   Input (Data,Var,Abs) */
    0x95, REPORT_LEN,       /*   Report Count (64) */
    0x09, 0x01,             /*   Usage (1) */
    0x91, 0x02,             /*   Output (Data,Var,Abs) */
    0xC0                    /* End Collection */
};

static const uint8_t device_desc[18] DESC_ALIGN = {
    18, 0x01, 0x00, 0x02, 0x00, 0x00, 0x00, 64,
    (uint8_t)LINK_USB_VID, (uint8_t)(LINK_USB_VID >> 8),
    (uint8_t)LINK_USB_PID, (uint8_t)(LINK_USB_PID >> 8),
    (uint8_t)LINK_PATCH_VERSION, 0x00,      /* bcdDevice */
    1, 2, 3, 1
};

#define CONFIG_TOTAL 41
#define HID_DESC_OFFSET 18
static const uint8_t config_desc[CONFIG_TOTAL] DESC_ALIGN = {
    9, 0x02, CONFIG_TOTAL, 0, 1, 1, 0, 0xC0, 0x32,
    9, 0x04, 0, 0, 2, 0x03, 0x00, 0x00, 0,                  /* interface: HID, no boot */
    9, 0x21, 0x11, 0x01, 0x00, 1, 0x22, sizeof(report_desc), 0,
    7, 0x05, EP_IN, 0x03, REPORT_LEN, 0, 1,                 /* interrupt IN, 1 ms */
    7, 0x05, EP_OUT, 0x03, REPORT_LEN, 0, 1                 /* interrupt OUT, 1 ms */
};

static const uint8_t lang_desc[4] DESC_ALIGN = { 4, 0x03, 0x09, 0x04 };

#define USTR(name, ...) static const uint8_t name[] DESC_ALIGN = { 2 + sizeof((uint8_t[]){__VA_ARGS__}), 0x03, __VA_ARGS__ }
#define C(c) (c), 0
USTR(manufacturer_desc, C('F'), C('N'), C('I'), C('R'), C('S'), C('I'));
USTR(product_desc, C('2'), C('C'), C('5'), C('3'), C('T'), C(' '), C('s'), C('t'), C('o'), C('c'), C('k'),
     C('-'), C('l'), C('i'), C('n'), C('k'));

static const usbd_desc_t d_device = { sizeof(device_desc), device_desc };
static const usbd_desc_t d_config = { sizeof(config_desc), config_desc };
static const usbd_desc_t d_lang = { sizeof(lang_desc), lang_desc };
static const usbd_desc_t d_manufacturer = { sizeof(manufacturer_desc), manufacturer_desc };
static const usbd_desc_t d_product = { sizeof(product_desc), product_desc };

static const usbd_desc_t *get_device(void) { return &d_device; }
static const usbd_desc_t *get_config(void) { return &d_config; }
static const usbd_desc_t *get_lang(void) { return &d_lang; }
static const usbd_desc_t *get_manufacturer(void) { return &d_manufacturer; }
static const usbd_desc_t *get_product(void) { return &d_product; }
static const usbd_desc_t *get_none(void) { return 0; }

/* Same slot order as stock's table at 0x20000058. The serial slot reuses stock's own function
 * so the link reports the same serial number as the mass-storage drive. */
static const uint32_t link_desc_table[10] = {
    (uint32_t)get_device,           /* device */
    (uint32_t)get_none,             /* device qualifier */
    (uint32_t)get_config,           /* configuration */
    (uint32_t)get_none,             /* other speed */
    (uint32_t)get_lang,             /* lang id */
    (uint32_t)get_manufacturer,     /* manufacturer string */
    (uint32_t)get_product,          /* product string */
    STOCK_SERIAL_STRING,            /* serial string */
    (uint32_t)get_product,          /* interface string */
    (uint32_t)get_product           /* configuration string */
};

static const uint32_t link_class_table[10];

/* ---- small helpers ----------------------------------------------------------------------- */

static uint32_t irq_save(void) {
    uint32_t m;
    __asm volatile("mrs %0, primask\n\tcpsid i" : "=r"(m));
    return m;
}

static void irq_restore(uint32_t m) {
    __asm volatile("msr primask, %0" : : "r"(m));
}

/* The state is set up when its first word is not the magic, and at no other time: not at
 * every boot. On the unit the RAM kept its contents through a power-off (2026-12-09: the
 * counts and the records' numbers went on where they were, the tick count started again),
 * so nothing here may be read as "since power-on", and what must not outlive a restart
 * has to be cleared by the code that owns it. */
#ifdef LINK_KEY_WATCH
/* The fields of LINK_KEY_WATCH have a mark of their own: the state can be one that an image
 * without them left in the RAM, with its magic right and anything at all where they are. */
static void watch_setup(void) {
    uint32_t i;

    if (S->watch_magic != WATCH_MAGIC) {
        S->lock = 0u;
        S->n_locked = 0u;
        S->lock_tick = 0u;
        for (i = 0; i < KEY_COUNTS; ++i) {
            S->n_seen[i] = 0u;
        }
        S->watch_magic = WATCH_MAGIC;
    }
}
#endif

static void state_check(void) {
    if (S->magic != LINK_MAGIC) {
        volatile uint32_t *p = (volatile uint32_t *)LINK_RAM;
        uint32_t i;
        for (i = 0; i < sizeof(link_state_t) / 4u; ++i) {
            p[i] = 0u;
        }
        S->cur_ch = NO_CHANNEL;
        S->magic = LINK_MAGIC;
    }
#ifdef LINK_KEY_WATCH
    watch_setup();
#endif
}

static void put32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static uint32_t get32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void copy_bytes(uint8_t *dst, const volatile uint8_t *src, uint32_t n) {
    uint32_t i;
    for (i = 0; i < n; ++i) {
        dst[i] = src[i];
    }
}

static void clear_report(uint8_t *p) {
    uint32_t i;
    for (i = 0; i < REPORT_LEN; ++i) {
        p[i] = 0u;
    }
}

/* Set the subscription and forget everything captured so far, sent or not: only what is
 * measured after this point goes out. */
static void stream_reset(uint32_t mask) {
    S->stream = (uint8_t)mask;
    S->meter_pending = 0u;
    S->status_pending = 0u;
    S->status_last = 0u;
    S->status_due = X_TICK_COUNT;
    S->cur_ch = NO_CHANNEL;
    S->rec[0].sending = 0u;
    S->rec[1].sending = 0u;
    S->rec[0].sent_seq = S->rec[0].seq;
    S->rec[1].sent_seq = S->rec[1].seq;
}

/* STAT_RX <- VALID on the OUT endpoint, the way the stock class arms its own (0x08030DEA). */
static void arm_rx(void) {
    uint32_t n = U8(OUT1_EPTN);
    U32(OUT1_TRANS_BUF) = (uint32_t)S->rx;
    U16(OUT1_TOTAL_LEN) = 0u;
    U16(OUT1_TRANS_LEN) = 0u;
    USB_EPR(n) = (USB_EPR(n) & 0x3F0Fu) ^ 0xB080u;
}

/* usbd_ctrl_send(), inlined in stock (0x0803109C): data stage on endpoint 0. */
static void ctrl_send(const uint8_t *buf, uint32_t len, uint32_t wlength) {
    if (len > wlength) {
        len = wlength;
    }
    U16(IN0_REM0_LEN) = (uint16_t)len;
    U16(IN0_EPT0_SLEN) = (uint16_t)len;
    U8(EPT0_STS) = EPT0_STS_DATA_IN;
    stock_ept_send(UDEV, 0u, buf, len);
}

/* usbd_ctrl_unsupport(), inlined in stock (0x08031126): STALL both directions of endpoint 0. */
static void ctrl_stall(void) {
    uint32_t n = U8(OUT0_EPTN);
    USB_EPR(n) = (USB_EPR(n) & 0x3F0Fu) ^ 0x9080u;
    U8(OUT0_STALL) = 1u;
    n = U8(IN0_EPTN);
    USB_EPR(n) = (USB_EPR(n) & 0x0F3Fu) ^ 0x8090u;
    U8(IN0_STALL) = 1u;
}

/* ---- requests ---------------------------------------------------------------------------- */

static uint32_t readable(uint32_t addr, uint32_t len) {
    uint32_t end = addr + len;
    if (end < addr) {
        return 0u;
    }
    if (addr >= 0x08000000u && end <= 0x08100000u) {
        return 1u;                                  /* MCU flash, 1 MB */
    }
    if (addr >= 0x20000000u && end <= 0x20038000u) {
        return 1u;                                  /* SRAM, 224 KB */
    }
    return 0u;
}

static uint16_t wave_scaled(uint32_t sample, uint32_t ampl) {
    if (sample > GENERATOR_SAMPLE_MAX) {
        sample = GENERATOR_SAMPLE_MAX;
    }
    return (uint16_t)(sample * ampl / GENERATOR_DIVISOR + GENERATOR_FLOOR);
}

static uint32_t wave_amplitude(void) {
    uint32_t ampl = GENERATOR_AMPLITUDE;
    return ampl > GENERATOR_AMPL_MAX ? GENERATOR_AMPL_MAX : ampl;
}

/* The two numbers stock's 0x08029D40 gives TMR7 for a frequency: the updates come at a hundred
 * times it, one for each sample of the table. Stock divides the clock by 200 x hertz with
 * the period register at 1, or by 2000 x hertz with it at 19 under 20 Hz, in single
 * precision, takes one off and truncates; for whole hertz up to 50000 that is this integer
 * division (the quotient is never within a rounding of a whole number without being one).
 * At 1 Hz the quotient is 120000 and stock stores 119999 in a register of 16 bits, which
 * keeps 54463: 2.2 Hz. Here the divider is halved and the period doubled until it fits.
 * Returns 0, storing nothing, if the clock reads as too slow for the frequency. */
static uint32_t generator_timer(uint32_t hertz, uint32_t *divider, uint32_t *period) {
    uint32_t clocks[5];
    uint32_t per = 200u * hertz;
    uint32_t pr = 1u;
    uint32_t div;

    stock_clocks_get(clocks);
    if (per < 4000u) {
        per = per * 10u;
        pr = 19u;
    }
    div = clocks[0] / per;
    while (div > TMR7_DIV_LIMIT) {
        div = div >> 1;
        pr = 2u * (pr + 1u) - 1u;
    }
    if (div == 0u) {
        return 0u;
    }
    *divider = div - 1u;
    *period = pr;
    return 1u;
}

/* ---- key orders (patch 9, optional) -------------------------------------------------------- */

#ifdef LINK_KEYS
/* The keys an order may be, by the mode the instrument is in: bit n is stock's key code n.
 * The list is short on purpose. It has the keys whose every effect was seen on the unit or
 * read in stock's handlers and run in emulation, and that stay within the multimeter, the
 * oscilloscope and the generator. It does not have, in any mode: 1 (power: stock saves its
 * settings and switches off), 9 and 21 (SAVE: a file is written), 16 (AUTO held: the
 * oscilloscope calibrates itself with whatever is at its inputs), 22 (MENU held: the screen
 * of the modes, from which Settings, with its factory reset and USB Sharing, is one key
 * away), 20 and 23, or any code stock does not have. From a panel of the oscilloscope the
 * only key is MENU, which closes it; the keys that open panels are not here either. In any
 * other mode there is no key at all.
 *
 * LINK_KEY_PANELS adds a second list, each key of it pressed on the unit with the bytes it
 * changes logged (2026-12-04) and its handler run in emulation on RAM of the unit:
 *   - in the oscilloscope CH1, CH2 and TRIGGER, which put up the panel of a channel or of
 *     the trigger (mode 9, state[0xF69] 1, state[0xF6A] 3, 4 or 5);
 *   - inside one of those three panels, and nowhere else in mode 9, up and down, which move
 *     its cursor (state[0xF6B]), and the blue key where the row it would change is the
 *     channel on or off (row 0 of a channel's panel) or any row of the trigger's (mode,
 *     edge, channel). Not on the other rows of a channel's panel: the probe's factor, with
 *     which the screen and the link's volts would read ten times off what the tip has, the
 *     coupling and the FFT;
 *   - in the generator the blue key held, which stops the output and starts it again
 *     (state[0xE58]).
 * The keys that open a panel are not taken while one is up: they would change the panel
 * and leave the cursor on the row it was on. PRM's panel and the oscilloscope's own menu,
 * which are mode 9 too, keep MENU alone.
 *
 * LINK_KEY_MENU adds a third list, the rest of the oscilloscope's menu, each key of it
 * pressed on the unit in the same way (2026-12-04 for CH1's rows, 2026-12-10 for the rest)
 * and its handler run in emulation; no key in a place where it was not pressed:
 *   - in the oscilloscope MENU, which puts up the list of the menu's eight entries (mode 9,
 *     state[0xF69] 0), and PRM, which puts up the panel of the measurements (state[0xF6A]
 *     2);
 *   - on the list, up, down and the blue key, which goes into the entry the cursor is on
 *     (the low four bits of state[0xF6A]);
 *   - inside a channel's panel, the blue key on its four rows: the probe's factor, the
 *     coupling and the FFT too. A host that sets the probe's factor has to know what it has
 *     done: stock's volts, and the link's, are the tip's times that factor;
 *   - inside the panels of the display's mode and the cursors, down and the blue key on
 *     their two rows; in the one of the persistence, down, and the blue key on rows 1 to 3;
 *     in the one of the mathematics, down and right, and the blue key on its places 1 to 8;
 *     in the one of the measurements, down and the blue key on its two rows, which goes to
 *     the grid (state[0xF69] 2), and there down, right and the blue key on its twelve cells;
 *   - in the multimeter PRM, the reading relative to the one it had (state[0xF3D]), in DC
 *     volts and in resistance, where it was pressed (2026-12-04), and in no other function:
 *     in AC volts stock's handler also writes the function's byte (emulation), which the
 *     unit has not been seen to do. The looks are not made on a relative reading
 *     (volts_watch), so with the reference on nothing leaves the voltage entry.
 * Not every place was pressed: of the mathematics' eight, 1 and 5; of the grid's twelve
 * cells, 0, 4 and 5 for CH1 and 0 for CH2. The rest are the same handler with another
 * number, run in emulation place by place (test/test_link_emu.py).
 * Stock's handlers go by the low four bits of state[0xF6A] inside a panel (emulation; the
 * unit entered the persistence with 0x16 there and the mathematics with 0x27), and so does
 * this. MENU from a panel that the list led to goes back to the list, and from one that a
 * key put up closes it (state[0x355]); it is taken in both. Stock's own keys leave the
 * cursor inside the rows named above (it puts state[0xF6B] to 0 on the way into the menu,
 * into a panel by its key and back to the list); with the cursor anywhere else, as a
 * handler would take a number that is not a setting from it, nothing but MENU goes. */
#define KEY_BIT(code)        (1u << (code))
static uint32_t key_list(uint32_t mode) {
    switch (mode) {
    case MODE_METER:
        return KEY_BIT(KEY_AUTO) | KEY_BIT(KEY_MOVE) | KEY_BIT(KEY_LEFT) | KEY_BIT(KEY_RIGHT) | KEY_BIT(KEY_OK)
             | KEY_BIT(KEY_TO_SCOPE) | KEY_BIT(KEY_TO_GENERATOR)
#ifdef LINK_KEY_MENU
             | (((METER_POSITION == METER_ENTRY_VOLTAGE && METER_MEASURED == METER_DC_VOLTS)
                 || (METER_POSITION == METER_ENTRY_RESISTANCE && METER_MEASURED == METER_RESISTANCE)) ? KEY_BIT(KEY_PRM) : 0u)
#endif
#ifdef LINK_TREND
             /* the graph's two keys, where stock's handlers of them do nothing             */
             | (METER_SEQUENCE == 0u ? KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) : 0u)
#endif
             ;
    case MODE_SCOPE:
        return KEY_BIT(KEY_AUTO) | KEY_BIT(KEY_MOVE) | KEY_BIT(KEY_SELECT) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN)
             | KEY_BIT(KEY_LEFT) | KEY_BIT(KEY_RIGHT) | KEY_BIT(KEY_OK) | KEY_BIT(KEY_TO_METER) | KEY_BIT(KEY_TO_GENERATOR)
#ifdef LINK_KEY_PANELS
             | KEY_BIT(KEY_CH1) | KEY_BIT(KEY_CH2) | KEY_BIT(KEY_TRIGGER)
#endif
#ifdef LINK_KEY_MENU
             | KEY_BIT(KEY_MENU) | KEY_BIT(KEY_PRM)
#endif
             ;
    case MODE_GENERATOR:
        return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_LEFT) | KEY_BIT(KEY_RIGHT)
             | KEY_BIT(KEY_OK) | KEY_BIT(KEY_TO_METER) | KEY_BIT(KEY_TO_SCOPE)
#ifdef LINK_KEY_PANELS
             | KEY_BIT(KEY_OK_HELD)
#endif
             ;
    case MODE_SCOPE_PANEL:
#ifdef LINK_KEY_MENU
        {
            uint32_t level = PANEL_LEVEL;
            uint32_t panel = PANEL_WHICH & 0x0Fu;
            uint32_t row = PANEL_ROW;
            if (level == 0u && panel <= PANEL_MATHEMATICS) {
                return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_OK);
            }
            if (level == 1u) {
                if (panel == PANEL_CH1 || panel == PANEL_CH2) {
                    return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) | (row <= PANEL_CHANNEL_ROWS ? KEY_BIT(KEY_OK) : 0u);
                }
                if (panel == PANEL_TRIGGER) {
                    return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_OK);
                }
                if (panel == PANEL_MATHEMATICS && row <= PANEL_MATHEMATICS_PLACES) {
                    return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_RIGHT) | (row != 0u ? KEY_BIT(KEY_OK) : 0u);
                }
                if (panel == PANEL_PERSISTENCE && row <= PANEL_PERSISTENCE_ROWS) {
                    return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_DOWN) | (row != 0u ? KEY_BIT(KEY_OK) : 0u);
                }
                if ((panel == PANEL_DISPLAY || panel == PANEL_CURSORS || panel == PANEL_MEASURE) && row <= 1u) {
                    return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_OK);
                }
            }
            if (level == 2u && panel == PANEL_MEASURE && (row & 0x0Fu) <= 1u && (row >> 4) < PANEL_GRID_CELLS) {
                return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_RIGHT) | KEY_BIT(KEY_OK);
            }
            return KEY_BIT(KEY_MENU);
        }
#elif defined(LINK_KEY_PANELS)
        if (PANEL_LEVEL == 1u) {
            uint32_t which = PANEL_WHICH;
            if (which == PANEL_TRIGGER) {
                return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) | KEY_BIT(KEY_OK);
            }
            if (which == PANEL_CH1 || which == PANEL_CH2) {
                return KEY_BIT(KEY_MENU) | KEY_BIT(KEY_UP) | KEY_BIT(KEY_DOWN) | (PANEL_ROW == 0u ? KEY_BIT(KEY_OK) : 0u);
            }
        }
#endif
        return KEY_BIT(KEY_MENU);
    default:
        return 0u;
    }
}

/* What the multimeter's screen says of a voltage, looked at in every scan (10 ms).
 *
 * In its voltage entry the multimeter measures DC or AC, and each is blind to the other: the
 * mains on the leads read as nothing in DC volts, and a battery as nothing in AC volts. So
 * one reading under 1 V does not say the leads are on nothing. A "look" is a second and a
 * half in a row (VOLTS_LOOK_SCANS) of one of the two functions showing a number under 1 V,
 * in volts, not held and not relative, with at least VOLTS_LOOK_FRAMES frames of the meter
 * chip arriving in that time; it counts for four seconds (VOLTS_VALID_SCANS), and both looks are wanted
 * before a key takes the multimeter out of the voltage entry (key_refusal). MOVE goes
 * between the two functions and is never refused there, so a host makes the second look
 * with it.
 *
 * Not relative: after PRM stock shows the reading less the one it had when the key was
 * pressed, and 9.199 V on the leads are 0.000 on the screen (its frame handler run on RAM
 * of the unit). Not held: stock's USART handler drops the frames while HOLD is on.
 *
 * The frames, because the number is only a reading while the chip keeps sending them:
 * after MOVE it is still the reading of the function before, until the chip's first frame
 * of the new one has been worked out, and a chip that stopped answering would leave the
 * last number where it was. Half a second without one (VOLTS_IDLE_SCANS; they come every
 * 166 ms) and the count starts again.
 *
 * A second and a half, because the chip gives a new reading every two or three frames, so
 * that a look has at least three of them, and because the float is not the screen at every
 * instant: while stock works a frame out it holds the count before the decimal point is put
 * in (15.1 mV is 151.0 for that while). In the states sent with each frame on the unit, taken
 * within a millisecond of the frame's last byte, that was so in 18 444 of 32 413. A sample
 * that is not quiet starts the count again and takes nothing else away; out of the voltage
 * entry, or out of the multimeter, both looks go.
 *
 * Everything here is counted in scans, so the scans have to be coming: one that is more than
 * VOLTS_GAP_TICKS after the one before (or before it: the block of RAM outlives a reset, and
 * the tick count starts again) finds nothing kept. Nor does the first scan of a boot
 * (`boot`, from link_key_scan), whatever the two tick counts are. */
static void volts_watch(uint32_t boot) {
    uint32_t measured = METER_MEASURED;
    uint32_t frames = S->volts_frames;
    uint32_t fresh = (frames - S->volts_seen) & 0xFFu;
    uint32_t now = X_TICK_COUNT;

    if (boot != 0u || (uint32_t)(now - S->volts_tick) > VOLTS_GAP_TICKS) {
        S->volts_dc = 0u;
        S->volts_ac = 0u;
        S->volts_fn = 0u;
        S->volts_run = 0u;
        S->volts_got = 0u;
        S->volts_idle = 0xFFu;
    }
    S->volts_tick = now;
    S->volts_seen = (uint8_t)frames;
    if (fresh != 0u) {
        S->volts_idle = 0u;
    } else if (S->volts_idle < 0xFFu) {
        S->volts_idle = (uint8_t)(S->volts_idle + 1u);
    }
    if (S->volts_dc != 0u) {
        S->volts_dc = (uint16_t)(S->volts_dc - 1u);
    }
    if (S->volts_ac != 0u) {
        S->volts_ac = (uint16_t)(S->volts_ac - 1u);
    }
    if (SYSTEM_MODE != MODE_METER || METER_POSITION != METER_ENTRY_VOLTAGE || (measured != 1u && measured != 2u)) {
        S->volts_dc = 0u;
        S->volts_ac = 0u;
        S->volts_fn = 0u;
        S->volts_run = 0u;
        S->volts_got = 0u;
        return;
    }
    if (measured != S->volts_fn) {
        S->volts_fn = (uint8_t)measured;
        S->volts_run = 0u;
        S->volts_got = 0u;
    }
    if (METER_SHOWN_SPECIAL != 0u || METER_HOLD != 0u || METER_RELATIVE != 0u || METER_UNIT != 1u
        || (METER_SHOWN_VALUE & 0x7FFFFFFFu) >= KEY_VOLTS_BITS || S->volts_idle > VOLTS_IDLE_SCANS) {
        S->volts_run = 0u;
        S->volts_got = 0u;
        return;
    }
    if (S->volts_run != 0u) {                       /* the frames of a run come after its start */
        fresh += S->volts_got;
        S->volts_got = (uint8_t)(fresh > 0xFFu ? 0xFFu : fresh);
    }
    if (S->volts_run < VOLTS_LOOK_SCANS) {
        S->volts_run = (uint8_t)(S->volts_run + 1u);
    }
    if (S->volts_run >= VOLTS_LOOK_SCANS && S->volts_got >= VOLTS_LOOK_FRAMES) {
        if (measured == 1u) {
            S->volts_dc = VOLTS_VALID_SCANS;
        } else {
            S->volts_ac = VOLTS_VALID_SCANS;
        }
    }
}

/* Why `code` is not to be sent now: a KEY_* result, KEY_WAITING for "not yet", or 0 when it
 * may go. Called when the order arrives (USB interrupt) and again when the scan is about to
 * hand it over (timer task): what counts is the second, with the mode and the readings of
 * that moment.
 *
 * KEY_BUSY is what stock's key task itself goes by: it throws a key away while any of four
 * flags is up (the AUTO sequence, the calibration, the change into the multimeter...) or a
 * capture is being saved. An order is refused then, not lost without a word.
 *
 * The multimeter. Three of its functions put the instrument's own source on the leads:
 * continuity and diode (entry 2 of its menu), resistance (3) and capacitance (4). Left and
 * right go round the menu one entry at a time, 0 Automatic, 1 voltage ... 7 amperes, and AUTO
 * goes to Automatic from anywhere (each handler run from each entry: test/test_link_emu.py).
 * So there are two ways into the three from outside them, and one more key that is treated
 * as a third:
 *   - right in the voltage entry, to continuity. It goes only with a look in DC and a look
 *     in AC both still counting (volts_watch; KEY_LOOK if not) and the function it is on
 *     quiet for the last 200 ms with a frame of the chip in them. Until those 200 ms are
 *     there the answer is "not yet", and an order that runs out of time waiting for them
 *     ends as KEY_VOLTAGE;
 *   - left in the temperature entry (5), to capacitance. Nothing can be known of a voltage
 *     there, so it is always refused (KEY_LOOK): the way to capacitance is round by the
 *     voltage entry;
 *   - left and AUTO in the voltage entry, to Automatic, where it is the meter chip that
 *     decides what to do with the leads. Stock itself starts the multimeter in Automatic
 *     whatever is on them; from the voltage entry the looks are there to be had, and are
 *     asked for all the same.
 * Everything else leaves the leads as they are or takes the source off them, and goes. With
 * an entry beyond the eight (the chip's calibration screen writes 8) nothing does.
 * This is what the screen says, looked at twice. It is not a protection of the input, which
 * stays what stock's hardware is, and it says nothing of a voltage the meter does not show:
 * above its band in AC, or on leads that were moved after the look. */
static uint32_t key_refusal(uint32_t code) {
    uint32_t mode = SYSTEM_MODE;
    uint32_t position;

    if (code == 0u || code > KEY_CODES || ((key_list(mode) >> code) & 1u) == 0u) {
        return KEY_NOT_LISTED;
    }
    if ((STOCK_STATE(0x2Fu) | STOCK_STATE(0x30u) | STOCK_STATE(0x33u) | STOCK_STATE(0xF2Cu) | STOCK_STATE(0xE10u)) != 0u) {
        return KEY_BUSY;
    }
    if (mode == MODE_METER) {
        position = METER_POSITION;
        if (position > METER_LAST_ENTRY) {
            return KEY_BUSY;
        }
        if (position == METER_ENTRY_TEMPERATURE && code == KEY_LEFT) {
            return KEY_LOOK;
        }
        if (position == METER_ENTRY_VOLTAGE && (code == KEY_AUTO || code == KEY_LEFT || code == KEY_RIGHT)) {
            if (S->volts_dc == 0u || S->volts_ac == 0u) {
                return KEY_LOOK;
            }
            if (S->volts_fn != METER_MEASURED || S->volts_run < VOLTS_NOW_SCANS || S->volts_got == 0u) {
                return KEY_WAITING;
            }
        }
    }
    return 0u;
}

/* Called from link_stub_key, which stands in stock's key scan (the callback of its 10 ms
 * timer, 0x080400B8) where the scan loads the key it has found, just before it sends it to
 * the queue of the key task. `physical` is that key, 0 for none; what is returned is what
 * the scan goes on with: the same, or an order's code when there is no key. The scan then
 * sends it with its own call, exactly as it sends a key of the keyboard.
 *
 * An order goes only when all of this holds:
 *   - the link's state is the link's (the magic), the order's code and its complement agree,
 *     and the bus is the link's: a block of RAM left over from before a reset sends nothing;
 *   - key_refusal() has nothing against it now. What it refuses ends the order at once;
 *   - it is of this boot (below);
 *   - it is not older than KEY_TTL_TICKS. One that is, is dropped (KEY_EXPIRED, or
 *     KEY_VOLTAGE if a voltage was what it waited for): an order acts within a second or
 *     never;
 *   - the scan found no key and none is down, and that has been so, with no order sent
 *     either, for KEY_QUIET_SCANS scans: nothing comes between the two halves of a press
 *     of the keyboard, and stock has had 300 ms for the key before;
 *   - the queue is empty and the key task is waiting on it. Both tasks have the same
 *     priority and every other task a lower one, so the next thing to run after the scan
 *     is the handler of this key, in the mode checked here.
 * A scan in which stock finds two events at once sends nothing and does not come here.
 * Every scan that does also keeps volts_watch() going, order or no order. */
#ifdef LINK_BOXES
static void boxes_empty(void) {
    METER_BOX(0) = BOX_EMPTY;
    METER_BOX(1) = BOX_EMPTY;
    METER_BOX(2) = BOX_EMPTY;
    if (S->magic == LINK_MAGIC && S->n_boxes < 0xFFu) {
        S->n_boxes = (uint8_t)(S->n_boxes + 1u);
    }
}
#endif

#ifdef LINK_TREND
/* The graph's fields have a mark of their own, as the keyboard's counts have: the state can be
 * one that an image without them left in the RAM. */
static void trend_setup(void) {
    if (S->trend_magic != TREND_MAGIC) {
        S->trend_on = 0u;
        S->trend_speed = 0u;
        S->trend_kind = 0u;
        S->trend_n = 0u;
        S->trend_spare = 0u;
        S->trend_paints = 0u;
        S->trend_due = 0u;
        S->trend_magic = TREND_MAGIC;
    }
}
#endif

#ifdef LINK_GATE

/* Called from link_stub_key after link_key_scan(), with what that returned: what stock's
 * scan is to send in its place, the key it found or an order's. The code, or 0 for nothing.
 * A function of its own, called from the stub, so that link_key_scan() is the one an image
 * without this has, and so that the two frames are never on the stack together. */
uint32_t link_key_gate(uint32_t code);

uint32_t link_key_gate(uint32_t code) {
#ifdef LINK_CAL_TWICE
#ifdef LINK_RESET_TWICE
    /* The two keys that are asked for twice go through the one gate below. What cal_mode
     * holds says which of them waits for its second: the mode for a long press of AUTO,
     * RESET_WAITS for the blue key on Factory Reset's first option, so that neither is taken
     * for the other's second. Where the cursor will be when stock's key task gets to this
     * key is known only if that task is waiting with nothing in its queue: with a key still
     * on its way, the blue key in Settings is held to be that one. */
    uint32_t asked = 0u, mark = SYSTEM_MODE;

    if (KEY_AUTO_HELD == code) {
        asked = 1u;
    } else if (code == KEY_OK && mark == MODE_SETTINGS) {
        uint32_t queue = KEY_QUEUE;
        if (QUEUE_MESSAGES(queue) != 0u || QUEUE_RECEIVERS(queue) != 1u
            || (SETTINGS_LEVEL == 1u && (SETTINGS_WHICH & 0x0Fu) == SETTINGS_RESET && SETTINGS_OPTION == 0u)) {
            asked = 1u;
            mark = RESET_WAITS;
        }
    }
    if (asked != 0u) {
        uint32_t now = X_TICK_COUNT, mode = mark;   /* "mode" below: the mode, or RESET_WAITS   */
#else
    if (code == KEY_AUTO_HELD) {
        uint32_t now = X_TICK_COUNT, mode = SYSTEM_MODE;
#endif
        if (S->magic != LINK_MAGIC) {
            return 0u;                              /* nowhere to remember the first: none goes */
        }
        if (S->cal_mode != 0u && S->cal_mode == mode && (uint32_t)(now - S->cal_tick) <= CAL_TWICE_TICKS) {
            S->cal_mode = 0u;                       /* the second: a third starts over          */
            if (S->n_cal_let < 0xFFu) {
                S->n_cal_let = (uint8_t)(S->n_cal_let + 1u);
            }
            return code;
        }
        S->cal_tick = now;
        S->cal_mode = (uint8_t)mode;
        if (S->n_cal_kept < 0xFFu) {
            S->n_cal_kept = (uint8_t)(S->n_cal_kept + 1u);
        }
        return 0u;
    }
#ifdef LINK_RESET_TWICE
    if (code != 0u && S->cal_mode == RESET_WAITS) {
        S->cal_mode = 0u;                           /* another key: the confirmation starts over.
                                                       (With no state yet this byte is nobody's:
                                                       state_check() clears it with the rest.)  */
    }
#endif
#endif
#ifdef LINK_BOXES
    if (code == KEY_SAVE && SYSTEM_MODE == MODE_METER) {
        boxes_empty();                              /* and the key goes on: stock's handler does
                                                       nothing with it there                    */
    }
#endif
#ifdef LINK_TREND
    if ((code == KEY_UP || code == KEY_DOWN) && SYSTEM_MODE == MODE_METER && S->magic == LINK_MAGIC) {
        trend_setup();                              /* and the key goes on too: stock's handlers
                                                       of the two do nothing in the multimeter  */
        if (code == KEY_DOWN) {
            S->trend_on = 0u;
        } else if (S->trend_on == 0u) {
            S->trend_on = 1u;
        } else {
            S->trend_speed = (uint8_t)(S->trend_speed + 1u < TREND_SPEEDS ? S->trend_speed + 1u : 0u);
            S->trend_n = 0u;                        /* readings at another pace: a graph of both
                                                       would have two scales of time            */
        }
    }
#endif
    return code;
}

#endif

#ifdef LINK_KEY_WATCH
/* What the scan found on the keyboard, counted, and dropped while a host's lock stands. The
 * fields are set up where the state is (state_check), which is before any request, and here
 * too, for a scan that comes first. The power key is never dropped, and neither is anything
 * once the host has gone LOCK_TICKS without asking, the instrument has restarted or the
 * link has lost the bus. The interrupt writes lock_tick and then lock; the scan only ever
 * clears lock, so a request that comes as a lock runs out is at worst asked again. */
static uint32_t key_watch(uint32_t physical, uint32_t boot) {
    watch_setup();
    if (boot != 0u) {
        S->lock = 0u;
    }
    if (physical == 0u) {
        return 0u;
    }
    if (physical < KEY_COUNTS && S->n_seen[physical] < 0xFFu) {
        S->n_seen[physical] = (uint8_t)(S->n_seen[physical] + 1u);
    }
    if (S->lock != 0u && physical != KEY_POWER) {
        if ((uint32_t)(X_TICK_COUNT - S->lock_tick) <= LOCK_TICKS && UDEV_CLASS == (uint32_t)link_class_table) {
            if (S->n_locked < 0xFFu) {
                S->n_locked = (uint8_t)(S->n_locked + 1u);
            }
            return 0u;
        }
        S->lock = 0u;
    }
    return physical;
}
#endif

uint32_t link_key_scan(uint32_t physical) {
    uint32_t code, queue, reason, boot;

    if (S->magic != LINK_MAGIC) {
        return physical;
    }
    /* A restart. The state can be the one of the boot before (state_check) and the tick count
     * has started again, so an order and the two looks, which are ended by comparing ticks,
     * would stand if this boot's first scan came at a tick count at or just past the one
     * they were stored at. link_tick, which sees every tick of a boot from the first, says
     * that the boot is young; the first scan to find it said forgets what the scans keep:
     * the looks with the run they came from, and an order, which ends as expired. No order
     * can have come in this boot by then: the link does not take the bus before the same
     * LINK_BOOT_HOLDOFF is over. (It is so too for those ticks after the count wraps, every
     * 49.7 days: an order given in them expires.) */
    boot = S->key_boot;
    S->key_boot = 0u;
    volts_watch(boot);
    if (physical != 0u || KEY_BITMAP != 0u) {
        S->key_quiet = 0u;
    } else if (S->key_quiet < 0xFFu) {
        S->key_quiet = (uint8_t)(S->key_quiet + 1u);
    }
#ifdef LINK_KEY_WATCH
    physical = key_watch(physical, boot);
#endif
    code = S->key_code;
    if (code == 0u) {
        return physical;
    }
    if (boot != 0u || ((code ^ S->key_check) & 0xFFu) != 0xFFu || UDEV_CLASS != (uint32_t)link_class_table) {
        reason = KEY_EXPIRED;
    } else {
        reason = key_refusal(code);
        if ((uint32_t)(X_TICK_COUNT - S->key_tick) > KEY_TTL_TICKS) {
            reason = (reason == KEY_WAITING) ? KEY_VOLTAGE : KEY_EXPIRED;
        } else if (reason == 0u || reason == KEY_WAITING) {
            queue = KEY_QUEUE;
            if (reason != 0u || physical != 0u || S->key_quiet < KEY_QUIET_SCANS
                || QUEUE_MESSAGES(queue) != 0u || QUEUE_RECEIVERS(queue) != 1u) {
                return physical;                    /* not yet: it waits, and ages */
            }
        }
    }
    if (reason == 0u) {
        reason = KEY_SENT;
        physical = code;
        S->key_quiet = 0u;
        S->n_keys = S->n_keys + 1u;
    }
    S->key_result = (uint8_t)reason;                /* before the code: the interrupt stores */
    S->key_check = 0u;                              /* a new order only once the code is 0   */
    S->key_code = 0u;
    return physical;
}
#endif

static void handle_request(uint32_t rx_len) {
    const uint8_t *rq = S->rx;
    uint8_t *rs = S->resp;
    uint32_t i, n = 0u, status = ST_OK;
    uint32_t addr = get32(rq + 4);

    clear_report(rs);
    rs[0] = (uint8_t)(rq[0] | 0x80u);
    rs[1] = rq[1];
    put32(rs + 4, addr);

    if (rx_len < 8u) {
        status = ST_BAD_LEN;
    } else if (rq[0] == CMD_INFO) {
        static const uint8_t tag[8] = { '2', 'C', '5', '3', 'L', 'I', 'N', 'K' };
        for (i = 0; i < 8u; ++i) {
            rs[8u + i] = tag[i];
        }
        rs[16] = LINK_PROTO_VERSION;
        rs[17] = LINK_PATCH_VERSION;
        rs[18] = SYSTEM_MODE;
        rs[19] = S->stream;
        put32(rs + 20, X_TICK_COUNT);
        put32(rs + 24, S->n_links);
        put32(rs + 28, S->n_requests);
        put32(rs + 32, S->n_meter);
        put32(rs + 36, S->n_scope);
        put32(rs + 40, S->n_scope_skipped);
        rs[44] = LINK_FEATURES;
        rs[45] = MENU_EXTRA;                        /* entries added after stock's thirteen     */
        rs[46] = MENU_USB_INDEX;                    /* the entry that plays what WAVE sent, or 0 */
#if defined(LINK_GATE) || defined(LINK_KEY_PANELS)
        rs[47] = LINK_FEATURES2;                    /* the calibration asked twice, SAVE and the boxes */
#endif
#ifdef LINK_MENU
        put32(rs + 48, (uint32_t)menu_wave_name);   /* MENU_EXTRA pointers to their names       */
#endif
        n = 44u;
#if LINK_FEATURES3 != 0u
        rs[52] = LINK_FEATURES3;                    /* the keys counted and locked, the generator off at power-on... */
        rs[54] = (uint8_t)FLASH_SIZE_KB;            /* the flash, in KB, as the MCU's register has it */
        rs[55] = (uint8_t)(FLASH_SIZE_KB >> 8);
        n = 48u;
#endif
    } else if (rq[0] == CMD_READ) {
        n = rq[2];
        if (n == 0u || n > PAYLOAD_MAX) {
            status = ST_BAD_LEN;
            n = 0u;
        } else if (!readable(addr, n)) {
            status = ST_BAD_RANGE;
            n = 0u;
        } else {
            copy_bytes(rs + 8, (const volatile uint8_t *)addr, n);
        }
    } else if (rq[0] == CMD_STREAM) {
        if (rq[2] & ~STREAM_ALL) {
            status = ST_BAD_LEN;
        } else {
            stream_reset(rq[2]);
            rs[8] = S->stream;
            n = 1u;
        }
    } else if (rq[0] == CMD_WAVE) {
        /* rq[2] samples of 16 bits from rq[8], for positions addr.. of the table. Both are
         * checked against the table's 100 points before anything is stored, and every value
         * is brought into stock's own range: the request cannot reach another byte of SRAM
         * nor make the DAC leave the span stock drives it over. */
        uint32_t count = rq[2];
        if (count == 0u || count > WAVE_MAX_SAMPLES || rx_len < 8u + 2u * count) {
            status = ST_BAD_LEN;
        } else if (addr >= GENERATOR_POINTS || count > GENERATOR_POINTS - addr) {
            status = ST_BAD_RANGE;
        } else {
            uint32_t ampl = wave_amplitude();
            /* With a "USB" entry in the menu (patch 6) the table that is playing is only
             * touched while that entry is the one selected: sending a waveform no longer
             * replaces, say, the square the instrument says it is playing. Without such an
             * entry the table is the only place the samples can go, as in patch 4. */
            uint32_t play = (MENU_USB_INDEX == 0u) || (GENERATOR_WAVEFORM == MENU_USB_INDEX);
            /* The copy for the menu is being rewritten: it is not whole again until a run
             * of requests has covered positions 0 to 99 in order. */
            S->user_valid = 0u;
            if (addr == 0u) {
                S->user_next = 0u;
            }
            for (i = 0; i < count; ++i) {
                uint32_t v = (uint32_t)rq[8u + 2u * i] | ((uint32_t)rq[9u + 2u * i] << 8);
                if (v > GENERATOR_SAMPLE_MAX) {
                    v = GENERATOR_SAMPLE_MAX;
                }
                S->user_wave[addr + i] = (uint16_t)v;
                if (play) {
                    GENERATOR_TABLE[addr + i] = wave_scaled(v, ampl);
                }
            }
            if (addr == S->user_next) {
                S->user_next = (uint8_t)(addr + count);
                if (S->user_next == GENERATOR_POINTS) {
                    S->user_valid = USER_WAVE_VALID;
                }
            } else {
                S->user_next = 0xFFu;               /* out of order: wait for a run from 0      */
            }
            rs[8] = (uint8_t)ampl;                  /* the amplitude the samples were scaled by */
            rs[9] = GENERATOR_WAVEFORM;             /* the waveform stock will go back to       */
            n = 2u;
        }
    } else if (rq[0] == CMD_FREQ) {
        /* addr is the frequency in hertz. Stock's own keys keep it between 0 and 50000 and
         * stop the output at 0; here 0 is refused, so the request cannot switch anything off.
         * The word is the one stock saves with its settings at power-off, as after a key.
         * With the output off only the word is stored: stock programs the timer from it when
         * the output is switched on. The screen keeps the number it drew last. */
        uint32_t divider = 0u, period = 0u, on = GENERATOR_ON;
        if (addr < 1u || addr > GENERATOR_FREQ_MAX) {
            status = ST_BAD_RANGE;
        } else if (!generator_timer(addr, &divider, &period)) {
            status = ST_BAD_RANGE;
        } else {
            GENERATOR_FREQUENCY = addr;
            if (on) {                               /* the order of stock's own five writes */
                TMR7_CTRL1 = TMR7_CTRL1 & ~1u;
                TMR7_PR = period;
                TMR7_DIV = divider;
                TMR7_SWEVT = TMR7_SWEVT | 1u;
                TMR7_CTRL1 = TMR7_CTRL1 | 1u;
            }
            put32(rs + 8, divider);
            rs[12] = (uint8_t)period;
            rs[13] = (uint8_t)(on ? 1u : 0u);
            n = 6u;
        }
#ifdef LINK_KEYS
    } else if (rq[0] == CMD_KEY) {
        /* rq[2] is one of stock's key codes, or 0 to ask how the last order ended; addr has to
         * be KEY_WORD. Nothing is sent from here: an order that key_refusal() lets through is
         * stored, and the hook in stock's own key scan hands it over, or drops it, within
         * KEY_TTL_TICKS (link_key_scan). One order at a time. */
        uint32_t code = rq[2], result;
        if (addr != KEY_WORD) {
            status = ST_BAD_RANGE;
        } else {
            if (code == 0u) {
                result = S->key_result;
#ifdef LINK_BOXES
                if (rq[3] == KEY_BOXES && SYSTEM_MODE == MODE_METER) {
                    boxes_empty();
                }
#endif
#ifdef LINK_KEY_WATCH
                if (rq[3] == KEY_LOCK) {
                    S->lock_tick = X_TICK_COUNT;
                    S->lock = 1u;                   /* last: the scan goes by it */
                } else if (rq[3] == KEY_UNLOCK) {
                    S->lock = 0u;
                }
#endif
            } else if (S->key_code != 0u) {
                result = KEY_PENDING;               /* the one waiting is left as it is */
            } else {
                result = key_refusal(code);
                S->key_seq = (uint8_t)(S->key_seq + 1u);
                S->key_last = (uint8_t)code;
                if (result == 0u || result == KEY_WAITING) {
                    result = KEY_WAITING;
                    S->key_tick = X_TICK_COUNT;
                    S->key_result = KEY_WAITING;
                    S->key_check = (uint8_t)~code;
                    S->key_code = (uint8_t)code;    /* last: this is what the scan looks at */
                } else {
                    S->key_result = (uint8_t)result;
                }
            }
            rs[8] = S->key_seq;
            rs[9] = (uint8_t)result;
            rs[10] = S->key_last;
            rs[11] = SYSTEM_MODE;
            put32(rs + 12, S->n_keys);
            rs[16] = (uint8_t)S->volts_dc;          /* the two looks, in scans left of each */
            rs[17] = (uint8_t)(S->volts_dc >> 8);
            rs[18] = (uint8_t)S->volts_ac;
            rs[19] = (uint8_t)(S->volts_ac >> 8);
            rs[20] = S->volts_fn;
            rs[21] = S->volts_run;
            rs[22] = S->volts_got;
            rs[23] = S->volts_idle;
            n = 16u;
#ifdef LINK_GATE
            rs[24] = (uint8_t)((S->cal_mode != 0u && (uint32_t)(X_TICK_COUNT - S->cal_tick) <= CAL_TWICE_TICKS) ? S->cal_mode : 0u);
            rs[25] = S->n_cal_kept;
            rs[26] = S->n_cal_let;
            rs[27] = S->n_boxes;
            n = 20u;
#endif
#ifdef LINK_KEY_WATCH
            if (S->watch_magic == WATCH_MAGIC) {
                rs[28] = (uint8_t)(S->lock != 0u && (uint32_t)(X_TICK_COUNT - S->lock_tick) <= LOCK_TICKS);
                rs[29] = S->n_locked;
                for (i = 0; i < KEY_COUNTS; ++i) {
                    rs[30u + i] = S->n_seen[i];
                }
            }
            n = 46u;
#endif
        }
#endif
    } else {
        status = ST_BAD_CMD;
    }
    rs[2] = (uint8_t)status;
    rs[3] = (uint8_t)n;
    S->n_requests = S->n_requests + 1u;
}

/* ---- the generator's menu (patch 5) ------------------------------------------------------- */

#ifdef LINK_MENU
/* Called from link_stub_wave, which stands at the entry of stock's table builder (0x08029E14).
 * For an added entry it fills the table and returns 1, and the stub returns to the builder's
 * caller; for anything else it returns 0 and stock's builder runs as if nothing had happened.
 * Runs wherever stock builds the table: the key task, and start-up, when the link's own state
 * may not be initialised yet -- hence the check of the magic before the copy is trusted. */
uint32_t link_wave_build(void) {
    uint32_t index = GENERATOR_WAVEFORM;
    uint32_t i, ampl;
    const uint16_t *src;

    if (index < STOCK_WAVEFORMS || index >= STOCK_WAVEFORMS + MENU_EXTRA) {
        return 0u;
    }
#if MENU_BAKED > 0
    if (index - STOCK_WAVEFORMS < MENU_BAKED) {
        src = menu_wave_data[index - STOCK_WAVEFORMS];
    } else
#endif
    if (S->magic == LINK_MAGIC && S->user_valid == USER_WAVE_VALID) {
        src = S->user_wave;
    } else {
        src = STOCK_SINE_TABLE;                     /* nothing received yet: stock's own sine   */
    }
    ampl = wave_amplitude();
    for (i = 0; i < GENERATOR_POINTS; ++i) {
        GENERATOR_TABLE[i] = wave_scaled(src[i], ampl);
    }
    return 1u;
}

/* Stands for the `ldr r0, [r0, #-0x34]` with which stock's list (0x0801579C) loads the name of
 * a row: `at` is what stock had in r0, names + 52 * language + 4 * row. Rows past stock's
 * thirteen get the added entry's name, the same in every language; any other row gets what
 * stock would have loaded. */
uint32_t link_wave_name(uint32_t at) {
    uint32_t language = LANGUAGE;
    uint32_t first = STOCK_WAVE_NAMES + STOCK_NAMES_STRIDE * language + STOCK_NAMES_STRIDE;

    if (language >= 1u && language <= 8u && at >= first && at < first + 4u * MENU_EXTRA && ((at - first) & 3u) == 0u) {
#ifdef MENU_TRANSLATED
        /* a name of its own in this language (build_link_image.py --menu-names), or the label */
        const char *own = menu_wave_name_in[language - 1u][(at - first) / 4u];

        if (own != 0) {
            return (uint32_t)own;
        }
#endif
        return (uint32_t)menu_wave_name[(at - first) / 4u];
    }
    return *(const uint32_t *)(at - STOCK_NAMES_STRIDE);
}

/* Stands for the three loads of the waveform's index that pick its picture (stock has thirteen
 * of each kind on its drive): an added entry borrows the picture of the stock waveform the
 * builder was told, and any other index is returned as it is. */
uint32_t link_wave_icon(void) {
    uint32_t index = GENERATOR_WAVEFORM;

    if (index >= STOCK_WAVEFORMS && index < STOCK_WAVEFORMS + MENU_EXTRA) {
        return menu_wave_icon[index - STOCK_WAVEFORMS];
    }
    return index;
}
#endif

/* ---- what two of stock's screens print (optional) ------------------------------------------ */

#if defined(LINK_GEN_SHOWN) || defined(LINK_TREND)
static char *put_number(char *p, uint32_t value, uint32_t least_digits) {
    char reversed[10];
    uint32_t n = 0u;

    do {
        reversed[n] = (char)('0' + value % 10u);
        value = value / 10u;
        n = n + 1u;
    } while (value != 0u || n < least_digits);
    while (n != 0u) {
        n = n - 1u;
        *p++ = reversed[n];
    }
    return p;
}
#endif

#ifdef LINK_GEN_SHOWN
/* The frequency the timer plays, in millihertz, or 0 where stock's text is to stay whatever
 * it is. Apart, and never inlined, so that the frame with the clocks is gone before stock's
 * sprintf is entered: the row then never has more on the stack than stock had there. */
static __attribute__((noinline)) uint32_t generator_played_millihertz(void) {
    uint32_t clocks[5];
    uint32_t set = GENERATOR_FREQUENCY;
    uint32_t divider = TMR7_DIV & 0xFFFFu;
    uint32_t period = TMR7_PR & 0xFFFFu;

    if ((GENERATOR_LEVEL == 2u && (GENERATOR_CURSOR & 0x0Fu) == 0u)
        || GENERATOR_ON == 0u || set == 0u || set > GENERATOR_FREQ_MAX
        || (TMR7_CTRL1 & 1u) == 0u || period > 63u) {
        return 0u;
    }
    stock_clocks_get(clocks);
    if (clocks[0] > 400000000u) {                           /* x 10 has to fit in 32 bits */
        return 0u;
    }
    return clocks[0] * 10u / ((divider + 1u) * (period + 1u));
}

/* Called in place of the sprintf of the generator screen's first row (0x08015AF4):
 *     sprintf(0x20008360, "%02d %03d", hertz / 1000, hertz % 1000)
 * whose text stock then draws next to "Hz". Stock prints the frequency that was set. What the
 * output plays is the timer's: TMR7 makes its updates at clock / ((divider + 1) x (period + 1))
 * and a period of the wave takes a hundred of them, and the divider is a whole number, so
 * 4116 Hz set is 4123.7 Hz played.
 *
 * This prints the played one, from the two registers as they are: to the tenth of a hertz
 * under 1 kHz and to the hertz from there up, without stock's leading zeros ("697.3",
 * "4 124", "35 294"), which is how it is told from the one set. That is four or five
 * figures, and what a second meter has confirmed of the timer's arithmetic is four
 * (docs/hardware_results_2026-12-02.md). Stock's own text is left alone
 *   - while the digits of the frequency are being set (level 2 on row 0): the keys change the
 *     number that was set, and stock marks one of its digits;
 *   - with the output off or the timer stopped, when nothing is played;
 *   - whenever the played frequency, rounded to what would be printed, is the one set.
 * It reads registers and writes the text where stock's sprintf would have: nothing else. */
__attribute__((section(".text.screens")))    /* called from stock only: kept by cave.ld */
uint32_t link_gen_freq_text(char *buf, const char *format, uint32_t thousands, uint32_t rest) {
    uint32_t millihertz = generator_played_millihertz();
    uint32_t set = GENERATOR_FREQUENCY;
    uint32_t tenths = (millihertz + 50u) / 100u;
    uint32_t whole = (millihertz + 500u) / 1000u;
    char *p = buf;

    if (millihertz != 0u && tenths < 10000u && tenths != set * 10u) {       /* under 1 kHz: "697.3" */
        p = put_number(p, tenths / 10u, 1u);
        *p++ = '.';
        *p++ = (char)('0' + tenths % 10u);
    } else if (millihertz != 0u && tenths >= 10000u && whole != set) {      /* "4 124", "35 294" */
        p = put_number(p, whole / 1000u, 1u);
        *p++ = ' ';
        p = put_number(p, whole % 1000u, 3u);
    } else {
        return (uint32_t)stock_sprintf(buf, format, thousands, rest);
    }
    *p = '\0';
    return (uint32_t)(p - buf);
}
#endif

#ifdef LINK_AC_NOTE
/* Called in place of the text routine for the frequency of the AC V screen (0x080162F2), with
 * the arguments stock had ready for it: the box (130, 68, 60, 16), the text its sprintf made
 * of "%d Hz", the 16 px font, white, centred.
 *
 * Stock prints the frequency its meter chip sends, and the chip sends 0 when it has none:
 * in the sweeps of 2026-12-02 every frame of 0.9505 V or less had 0 and every one of
 * 1.0108 V or more had a frequency (docs/stock_v120_notes.md, "Multimeter"). The AC V
 * reading itself, against a second meter on a sine of 1.05 V on one unit, was within 0.14 %
 * from 49 to 697 Hz, 0.62 % low at 1087 Hz, 2.19 % low at 1694 Hz and 8.57 % low at 2640 Hz
 * (docs/hardware_results_2026-12-02.md).
 *
 * Two things change, and only in what is drawn:
 *   - a frequency of AC_NOTE_HERTZ or more is drawn in orange: from there up the reading
 *     falls off;
 *   - "0 Hz" beside a number of AC_NOTE_COUNTS counts or more is drawn as "? Hz": there is
 *     a signal, its frequency is not known, and so neither is how far the reading is off.
 *     Beside one of stock's texts (".OL", the blank...) the "0 Hz" stays.
 * The reading on screen is a float and its decimals a byte; twenty counts are compared as
 * the bits of the float they make, which keeps this in integers. */
__attribute__((section(".text.screens")))    /* called from stock only: kept by cave.ld */
uint32_t link_meter_hz_draw(uint32_t x, uint32_t y, uint32_t w, uint32_t h,
                            const char *text, const void *font, uint32_t colour, uint32_t align) {
    static const uint32_t counts_as_float[5] = {
        0x41A00000u, 0x40000000u, 0x3E4CCCCDu, 0x3CA3D70Au, 0x3B03126Fu     /* 20, 2, 0.2, 0.02, 0.002 */
    };
    static const char unknown[] = "? Hz";
    uint32_t hertz = METER_SHOWN_HERTZ;
    uint32_t value = METER_SHOWN_VALUE & 0x7FFFFFFFu;
    uint32_t decimals = METER_SHOWN_DECIMALS;

    if (hertz >= AC_NOTE_HERTZ) {
        colour = AC_NOTE_COLOUR;
    } else if (hertz == 0u && METER_SHOWN_SPECIAL == 0u && decimals < 5u
               && value < 0x7F800000u && value >= counts_as_float[decimals]) {
        text = unknown;
    }
    return stock_text(x, y, w, h, text, font, colour, align);
}
#endif

#ifdef LINK_TREND
/* The reading on screen as the counts it shows: the float times ten to the decimals, rounded.
 * In integers, as everything here: m * 2^(e - 150) with m of 24 bits, times ten to the
 * decimals. Up to two decimals the product fits 32 bits. With three or four it is taken in
 * two halves of the mantissa, 12 bits each, which costs 12 bits of the way down: a reading
 * that has not that many to go is over 32767 counts anyway. Either way one bit is left for
 * the rounding. TREND_NONE for what is no number, and for more than 32767 counts, which
 * stock's screen does not show. */
static const uint16_t ten_to[5] = { 1u, 10u, 100u, 1000u, 10000u };

static int32_t trend_counts(uint32_t bits, uint32_t decimals) {
    uint32_t exponent = (bits >> 23) & 0xFFu;
    uint32_t mantissa = (bits & 0x7FFFFFu) | 0x800000u;
    uint32_t down, q;

    if (exponent == 0u) {
        return 0;
    }
    if (exponent >= 150u) {                         /* 2^23 and over, the infinities and the NaNs */
        return TREND_NONE;
    }
    down = 149u - exponent;                         /* the way down, less the bit of the rounding */
    if (decimals <= 2u) {
        q = mantissa * ten_to[decimals];
    } else {
        if (down < 12u) {
            return TREND_NONE;
        }
        down = down - 12u;
        q = (mantissa >> 12) * ten_to[decimals] + (((mantissa & 0xFFFu) * ten_to[decimals]) >> 12);
    }
    if (down > 31u) {
        return 0;
    }
    q = ((q >> down) + 1u) >> 1;
    if (q > 32767u) {
        return TREND_NONE;
    }
    return (bits >> 31) != 0u ? -(int32_t)q : (int32_t)q;
}

/* One more paint of the boxes' place: the reading on screen is kept, if it is a number and
 * its time has come. The times are a tick count that goes on by the pace's period at every
 * reading kept, not by when the paint came, so that the readings are that period apart on
 * average however often the screen paints, and 112 of them span the minute, the five or the
 * fifteen that the graph says. After a time with nothing to keep (another mode, HOLD, no
 * number on the screen) the count starts from the paint. HOLD's reading is not kept again:
 * the graph stands still with it. */
static const uint16_t trend_period[TREND_SPEEDS] = { 536u, 2679u, 8036u };     /* ticks: 60, 300 and 900 s over 112 */

/* The readings kept, at `fewer` decimals less: each a tenth, a hundredth... of its count,
 * to the nearest. */
static void trend_coarser(uint32_t fewer) {
    int32_t by = 1, v;
    uint32_t i;

    while (fewer-- != 0u) {
        by *= 10;
    }
    for (i = 0u; i < S->trend_n; ++i) {
        v = S->trend[i];
        S->trend[i] = (int16_t)(v < 0 ? -((by / 2 - v) / by) : (v + by / 2) / by);
    }
}

static void trend_sample(void) {
    uint32_t decimals = METER_SHOWN_DECIMALS, reference = METER_REFERENCE;
    uint32_t kind = METER_MEASURING | ((uint32_t)METER_UNIT << 8) | (decimals << 16) | (reference << 24);
    uint32_t now = X_TICK_COUNT, period, late, n, i, kept, scale;
    int32_t counts;

    trend_setup();
    S->trend_paints = (uint16_t)(S->trend_paints + 1u);
    /* With PRM on and readings kept, other decimals of the same function and unit are the
     * same readings still: see below. */
    if (kind != S->trend_kind
        && !(reference != 0u && S->trend_n != 0u && ((kind ^ S->trend_kind) & 0xFF00FFFFu) == 0u)) {
        S->trend_kind = kind;
        S->trend_n = 0u;
    }
    if (METER_SHOWN_SPECIAL != 0u || METER_HOLD != 0u || decimals > 4u) {
        return;
    }
    kept = (S->trend_kind >> 16) & 0xFFu;           /* the decimals of the readings kept        */
    scale = decimals < kept ? decimals : kept;      /* ... and of this one among them           */
    counts = trend_counts(METER_SHOWN_VALUE, scale);
    while (reference != 0u && counts == TREND_NONE && scale != 0u) {
        counts = trend_counts(METER_SHOWN_VALUE, --scale);     /* too many counts for 16 bits   */
    }
    if (counts == TREND_NONE) {
        return;
    }
    period = trend_period[S->trend_speed < TREND_SPEEDS ? S->trend_speed : 0u];
    n = S->trend_n;
    late = now - S->trend_due;                      /* modulo 2^32: the tick count wraps        */
    if (n != 0u && late >= 0x80000000u) {
        return;                                     /* not yet                                  */
    }
    if (scale < kept) {
        trend_coarser(kept - scale);                /* only with PRM on: without it the         */
        S->trend_kind = (S->trend_kind & 0xFF00FFFFu) | (scale << 16);   /* decimals are the kind's */
    }
    S->trend_due = (n == 0u || late >= period) ? now + period : S->trend_due + period;
    if (n >= TREND_SAMPLES) {
        for (i = 1u; i < TREND_SAMPLES; ++i) {
            S->trend[i - 1u] = S->trend[i];
        }
        n = TREND_SAMPLES - 1u;
    }
    S->trend[n] = (int16_t)counts;
    S->trend_n = (uint8_t)(n + 1u);
}

/* Every pixel of a rectangle that falls inside the band the screen is painting. */
static void band_fill(uint32_t x, uint32_t y, uint32_t w, uint32_t h, uint32_t colour) {
    uint32_t bx = BAND->x, by = BAND->y, bw = BAND->w, bh = BAND->h;
    uint16_t *pixels = BAND->pixels;
    uint32_t x1 = x + w, y1 = y + h, row, column;

    if (x < bx) {
        x = bx;
    }
    if (y < by) {
        y = by;
    }
    if (x1 > bx + bw) {
        x1 = bx + bw;
    }
    if (y1 > by + bh) {
        y1 = by + bh;
    }
    for (row = y; row < y1; ++row) {
        for (column = x; column < x1; ++column) {
            pixels[(row - by) * bw + (column - bx)] = (uint16_t)colour;
        }
    }
}

/* A count as the screen writes it: the sign, the digits and the point. */
static void trend_number(uint32_t y, int32_t counts, uint32_t decimals) {
    char text[12];
    char *p = text;
    uint32_t value = (uint32_t)(counts < 0 ? -counts : counts);

    if (counts < 0) {
        *p++ = '-';
    }
    p = put_number(p, value / ten_to[decimals], 1u);
    if (decimals != 0u) {
        *p++ = '.';
        p = put_number(p, value % ten_to[decimals], decimals);
    }
    *p = 0;
    stock_text(LABEL_X, y, LABEL_W, 16u, text, FONT_16, TREND_TEXT, 1u);
}

static __attribute__((noinline)) void trend_draw(void) {
    static const char pace[TREND_SPEEDS][6] = { "1min", "5min", "15min" };
    uint32_t n = S->trend_n, decimals = (S->trend_kind >> 16) & 0xFFu, i, row, before = 0u;
    int32_t low = 0, high = 0, span;

    if (n > TREND_SAMPLES) {
        n = TREND_SAMPLES;
    }
    for (i = 0u; i < n; ++i) {
        int32_t v = S->trend[i];
        if (i == 0u || v < low) {
            low = v;
        }
        if (i == 0u || v > high) {
            high = v;
        }
    }
    span = high - low;
    if (span < TREND_LEAST_SPAN) {                  /* a steady reading is a line, not its last digit's noise */
        low = low - (TREND_LEAST_SPAN - span) / 2;
        span = TREND_LEAST_SPAN;
        high = low + span;
    }
    band_fill(TREND_X, TREND_Y, TREND_W, TREND_H, 0u);
    band_fill(TREND_X, TREND_Y + 2u, TREND_W, 1u, TREND_FRAME);
    band_fill(TREND_X, TREND_Y + TREND_H - 1u, TREND_W, 1u, TREND_FRAME);
    band_fill(TREND_X, TREND_Y + 2u, 1u, TREND_H - 2u, TREND_FRAME);
    band_fill(TREND_X + TREND_W - 1u, TREND_Y + 2u, 1u, TREND_H - 2u, TREND_FRAME);
    for (i = 0u; i < n; ++i) {
        row = PLOT_TOP + (uint32_t)((high - S->trend[i]) * (int32_t)(PLOT_ROWS - 1u) / span);
        if (i == 0u) {
            before = row;
        }
        /* The reading is its row in its two columns, and it is joined to the one before, up
         * or down, in the first of them only: two columns wide, the joins of a reading that
         * jumps about made a solid band of the graph (on the unit, 2026-12-12). */
        if (row < before) {
            band_fill(PLOT_X + 2u * i, row, 1u, before - row + 1u, TREND_LINE);
        } else {
            band_fill(PLOT_X + 2u * i, before, 1u, row - before + 1u, TREND_LINE);
        }
        band_fill(PLOT_X + 2u * i + 1u, row, 1u, 1u, TREND_LINE);
        before = row;
    }
    if (decimals <= 4u && n != 0u) {
        trend_number(TREND_Y + 5u, high, decimals);
        trend_number(TREND_Y + TREND_H - 19u, low, decimals);
    }
    stock_text(LABEL_X, TREND_Y + 19u, LABEL_W, 16u, pace[S->trend_speed < TREND_SPEEDS ? S->trend_speed : 0u],
               FONT_16, TREND_FRAME, 1u);
}

/* Called in place of stock's routine of the three boxes (0x08010F0A, its one call), which
 * the display task runs with the band cleared. Stock's routine does the painting unless the
 * graph is on. */
__attribute__((section(".text.screens")))    /* called from stock only: kept by cave.ld */
void link_meter_boxes(void);

void link_meter_boxes(void) {
    if (S->magic == LINK_MAGIC) {
        trend_sample();
        if (S->trend_on != 0u) {
            trend_draw();
            return;
        }
    }
    stock_boxes();
}
#endif

/* ---- events ------------------------------------------------------------------------------ */

/* Called every millisecond. Bytes arrive every 1.04 ms, so the index is seen at (nearly)
 * every value; a wrap back towards zero with the right header in place means the interrupt
 * handler has just stored the last byte of a frame. A 5A A5 frame only ever restarts at 12
 * bytes, an AA 55 echo at 10. */
static void meter_poll(void) {
    uint32_t idx = METER_RX_INDEX;
    uint32_t prev = S->meter_prev_index;
    uint32_t kind = 0u;

    S->meter_prev_index = (uint8_t)idx;
    if (idx >= prev) {
        return;
    }
    if (prev >= 10u && METER_RX_BUF[0] == 0x5Au && METER_RX_BUF[1] == 0xA5u) {
        kind = METER_KIND_DATA;
    } else if (prev >= 8u && METER_RX_BUF[0] == 0xAAu && METER_RX_BUF[1] == 0x55u) {
        kind = METER_KIND_ECHO;
    }
    if (kind == 0u) {
        return;
    }
    S->n_meter = S->n_meter + 1u;
#ifdef LINK_KEYS
    if (kind == METER_KIND_DATA) {
        S->volts_frames = (uint8_t)(S->volts_frames + 1u);  /* volts_watch: the number is a reading */
    }
#endif
    if (S->stream & STREAM_METER) {
        copy_bytes(S->meter_frame, METER_RX_BUF, METER_FRAME_LEN);
        S->meter_tick = X_TICK_COUNT;
        S->meter_seq = (uint8_t)(S->meter_seq + 1u);
        S->meter_pending = (uint8_t)kind;          /* a newer frame replaces an unsent one */
    }
}

/* Which status blocks mean something in which mode. Stock only keeps a block up to date in
 * its own mode: the scope's measurements are zeros elsewhere, the meter's state is stale. */
static uint32_t status_applies(uint32_t kind, uint32_t mode) {
    if (kind == STATUS_GENERATOR) {
        return mode == MODE_SCOPE || mode == MODE_GENERATOR;
    }
    if (kind == STATUS_METER) {
        return mode == MODE_METER;
    }
    return mode == MODE_SCOPE;                      /* STATUS_SCOPE_CH1, STATUS_SCOPE_CH2 */
}

/* Called every millisecond. When the period is up and the last status block has gone out,
 * queues the next kind that applies, round robin. The data is copied when the report is built. */
static void status_poll(void) {
    uint32_t now = X_TICK_COUNT;
    uint32_t mode = SYSTEM_MODE;
    uint32_t i, kind;

    if (!(S->stream & STREAM_STATUS) || S->status_pending) {
        return;
    }
    if ((uint32_t)(now - S->status_due) >= 0x80000000u) {
        return;                                     /* not due yet (wrap-safe) */
    }
    S->status_due = now + STATUS_PERIOD_TICKS;
    kind = S->status_last;
    for (i = 0; i < STATUS_KINDS; ++i) {
        kind = (kind >= STATUS_KINDS) ? 1u : kind + 1u;
        if (status_applies(kind, mode)) {
            S->status_last = (uint8_t)kind;
            S->status_pending = (uint8_t)kind;
            return;
        }
    }
}

static void build_status_event(uint8_t *rs) {
    uint32_t kind = S->status_pending;
    uint32_t n;

    clear_report(rs);
    S->status_seq = (uint8_t)(S->status_seq + 1u);
    rs[0] = EVT_STATUS;
    rs[1] = S->status_seq;
    rs[2] = (uint8_t)kind;
    put32(rs + 4, X_TICK_COUNT);
    if (kind == STATUS_GENERATOR) {
        n = GENERATOR_STATE_LEN;
        copy_bytes(rs + 8, GENERATOR_STATE, n);
    } else if (kind == STATUS_METER) {
        n = STATUS_METER_LEN;
        copy_bytes(rs + 8, METER_STATE + STATUS_METER_OFFSET, n);
    } else {
        n = SCOPE_MEASURED_LEN;
        copy_bytes(rs + 8, SCOPE_MEASURED + (kind == STATUS_SCOPE_CH2 ? SCOPE_MEASURED_LEN : 0u), n);
        rs[8u + n] = SCOPE_RUN_FLAG;
        n += 1u;
    }
    rs[3] = (uint8_t)n;
}

static void build_meter_event(uint8_t *rs) {
    clear_report(rs);
    rs[0] = EVT_METER;
    rs[1] = S->meter_seq;
    rs[2] = S->meter_pending;
    rs[3] = (uint8_t)PAYLOAD_MAX;
    put32(rs + 4, S->meter_tick);
    copy_bytes(rs + 8, S->meter_frame, METER_FRAME_LEN);
    rs[20] = METER_TX_FUNCTION;
    rs[21] = SYSTEM_MODE;
    copy_bytes(rs + 24, METER_STATE, METER_STATE_LEN);
}

/* Next report of the scope stream into rs; 0 if there is nothing to send. */
static uint32_t build_scope_event(uint8_t *rs) {
    scope_record_t *r;
    uint32_t i, ch, off, n;

    if (S->cur_ch == NO_CHANNEL) {
        for (i = 0; i < 2u; ++i) {
            ch = (S->next_ch + i) & 1u;
            r = &S->rec[ch];
            if (r->valid && r->seq != r->sent_seq) {
                r->sending = 1u;
                S->cur_ch = (uint8_t)ch;
                S->cur_off = OFFSET_HEADER;
                S->next_ch = (uint8_t)(ch ^ 1u);
                break;
            }
        }
        if (S->cur_ch == NO_CHANNEL) {
            return 0u;
        }
    }
    r = &S->rec[S->cur_ch];
    clear_report(rs);
    rs[1] = (uint8_t)r->seq;
    rs[2] = S->cur_ch;
    if (S->cur_off == OFFSET_HEADER) {
        rs[0] = EVT_SCOPE_HEADER;
        rs[3] = (uint8_t)SCOPE_HDR_LEN;
        put32(rs + 4, r->tick);
        copy_bytes(rs + 8, r->hdr, SCOPE_HDR_LEN);
        S->cur_off = 0u;
        return 1u;
    }
    off = S->cur_off;
    n = SCOPE_RECORD_LEN - off;
    if (n > PAYLOAD_MAX) {
        n = PAYLOAD_MAX;
    }
    rs[0] = EVT_SCOPE_DATA;
    rs[3] = (uint8_t)n;
    put32(rs + 4, off);
    copy_bytes(rs + 8, r->data + off, n);
    off += n;
    if (off >= SCOPE_RECORD_LEN) {
        r->sent_seq = r->seq;
        r->sending = 0u;
        S->cur_ch = NO_CHANNEL;
    } else {
        S->cur_off = (uint16_t)off;
    }
    return 1u;
}

/* Send the next report if the IN endpoint is free: responses first, then the meter and the
 * status blocks (small and rare), then scope chunks. */
static void pump(void *udev) {
    const uint8_t *buf = S->tx;
    uint32_t kind = TX_EVENT;

    if (S->tx_busy) {
        return;
    }
    if (S->resp_pending) {
        S->resp_pending = 0u;
        buf = S->resp;
        kind = TX_RESPONSE;
    } else if ((S->stream & STREAM_METER) && S->meter_pending) {
        build_meter_event(S->tx);
        S->meter_pending = 0u;
    } else if ((S->stream & STREAM_STATUS) && S->status_pending) {
        build_status_event(S->tx);
        S->status_pending = 0u;
    } else if (!(S->stream & STREAM_SCOPE) || !build_scope_event(S->tx)) {
        return;
    }
    S->tx_busy = 1u;
    S->tx_kind = (uint8_t)kind;
    stock_ept_send(udev, EP_IN, buf, REPORT_LEN);
}

/* ---- usbd class handler ------------------------------------------------------------------ */

static uint32_t link_init(void *udev) {
    state_check();
    stock_ept_open(udev, EP_IN, EPT_TYPE_INT);
    stock_ept_open(udev, EP_OUT, EPT_TYPE_INT);
    S->tx_busy = 0u;
    S->tx_kind = TX_NONE;
    S->resp_pending = 0u;
    S->meter_prev_index = 0u;
    stream_reset(0u);                               /* every session starts unsubscribed */
    arm_rx();
    return 0u;
}

static uint32_t link_clear(void *udev) {
    stock_ept_close(udev, EP_IN);
    stock_ept_close(udev, EP_OUT);
    return 0u;
}

static uint32_t link_setup(void *udev, const uint8_t *setup) {
    uint32_t type = setup[0] & 0x60u;
    uint32_t request = setup[1];
    uint32_t desc_type = setup[3];
    uint32_t wlength = (uint32_t)setup[6] | ((uint32_t)setup[7] << 8);
    (void)udev;
    state_check();

    if (type == 0x00u) {                            /* standard, interface recipient */
        if (request == 0x06u) {                     /* GET_DESCRIPTOR */
            if (desc_type == 0x22u) {
                ctrl_send(report_desc, sizeof(report_desc), wlength);
            } else if (desc_type == 0x21u) {
                ctrl_send(config_desc + HID_DESC_OFFSET, 9u, wlength);
            } else {
                ctrl_stall();
            }
        } else if (request == 0x0Au) {              /* GET_INTERFACE */
            S->ctl[0] = 0u;
            ctrl_send(S->ctl, 1u, wlength);
        } else if (request != 0x0Bu) {              /* SET_INTERFACE needs nothing */
            ctrl_stall();
        }
    } else if (type == 0x20u) {                     /* HID class */
        if (request == 0x02u) {                     /* GET_IDLE */
            S->ctl[0] = 0u;
            ctrl_send(S->ctl, 1u, wlength);
        } else if (request == 0x03u) {              /* GET_PROTOCOL: report protocol */
            S->ctl[0] = 1u;
            ctrl_send(S->ctl, 1u, wlength);
        } else if (request != 0x0Au && request != 0x0Bu) {
            ctrl_stall();                           /* SET_IDLE / SET_PROTOCOL accepted */
        }
    } else {
        ctrl_stall();
    }
    return 0u;
}

static uint32_t link_ept0(void *udev) {
    (void)udev;
    return 0u;
}

/* A report has gone out. After a response the host may send the next request. */
static uint32_t link_in(void *udev, uint32_t ept_num) {
    (void)ept_num;
    S->tx_busy = 0u;
    if (S->tx_kind == TX_RESPONSE) {
        arm_rx();
    }
    S->tx_kind = TX_NONE;
    pump(udev);
    return 0u;
}

/* Request received. The OUT endpoint stays NAK until its response has gone out, so requests
 * and responses pair up strictly; events may be interleaved before the response. */
static uint32_t link_out(void *udev, uint32_t ept_num) {
    (void)ept_num;
    handle_request(U16(OUT1_TRANS_LEN));
    S->resp_pending = 1u;
    pump(udev);
    return 0u;
}

/* Start of frame: once per millisecond while a host is attached. */
static uint32_t link_sof(void *udev) {
    if (S->magic != LINK_MAGIC) {
        return 0u;
    }
    meter_poll();
    status_poll();
    pump(udev);
    return 0u;
}

/* usbd_class_handler, same layout as stock's table at 0x20000030. */
static const uint32_t link_class_table[10] = {
    (uint32_t)link_init,
    (uint32_t)link_clear,
    (uint32_t)link_setup,
    (uint32_t)link_ept0,            /* ept0 tx */
    (uint32_t)link_ept0,            /* ept0 rx */
    (uint32_t)link_in,
    (uint32_t)link_out,
    (uint32_t)link_sof,
    0u,                             /* event: unused (the core checks for null) */
    LINK_RAM
};

/* ---- scope capture: called from the `fpga` task after each SPI3 command ------------------ */

void link_fpga_tail(uint32_t opcode) {
    scope_record_t *r;
    const volatile uint8_t *src;

    if (S->magic != LINK_MAGIC || !(S->stream & STREAM_SCOPE)) {
        return;                                     /* the usual case: two loads and out */
    }
    if (opcode == FPGA_OP_READ_CH1) {
        r = &S->rec[0];
        src = SCOPE_CH1_BUF;
    } else if (opcode == FPGA_OP_READ_CH2) {
        r = &S->rec[1];
        src = SCOPE_CH2_BUF;
    } else {
        return;
    }
    r->valid = 0u;
    if (r->sending) {
        r->valid = 1u;                              /* still going out: keep it intact */
        S->n_scope_skipped = S->n_scope_skipped + 1u;
        return;
    }
    copy_bytes(r->hdr, (const volatile uint8_t *)STATE_BASE, SCOPE_HDR_LEN);
    copy_bytes(r->data, src, SCOPE_RECORD_LEN);
    r->tick = X_TICK_COUNT;
    r->seq = (uint16_t)(r->seq + 1u);
    S->n_scope = S->n_scope + 1u;
    r->valid = 1u;
}

/* ---- supervisor: called from the SysTick hook, every tick -------------------------------- */

static uint32_t usb_connected(void) {
    return !(USB_CTRL & USB_CTRL_DISUSB) && !(USB_CFG & USB_CFG_PUO);
}

static void usb_disconnect(void) {                  /* same two writes as stock (0x0800E336) */
    USB_CTRL = USB_CTRL | USB_CTRL_DISUSB;
    USB_CFG = USB_CFG | USB_CFG_PUO;
}

static void usb_connect(void) {                     /* same two writes as stock (0x080106B6) */
    USB_CTRL = USB_CTRL & ~USB_CTRL_DISUSB;
    USB_CFG = USB_CFG & ~USB_CFG_PUO;
}

/* The modes in which the link holds the bus: 1 to 3, the multimeter, the oscilloscope and the
 * generator, and, for a host that asked with STREAM's bit 3, 0, 5 and 9.
 * 0 is the screen where a mode is chosen: its OK key stores the row plus one as the mode
 * (0x0800BD90). Read on the unit with patch 7: the link stayed there and answered 0.
 * 5 is what one key handler makes of mode 2 (0x0800E638, entry 20 of the key table at
 * 0x08046548), and the routines that enter modes 1 to 3 come back from 5. No key pressed on
 * the unit so far has shown it: it is not MENU, which gives 9.
 * 9 is the oscilloscope with a panel or its menu up. Four key handlers (entries 2, 5, 6 and 7
 * of that table) store the word 0x000N0109 at the mode, N being 3, 5, 2 and 4, which makes
 * the mode 9, the byte after it 1 and the next one N (0x0800D03C, 0x0800D456, 0x0800D580,
 * 0x0800D728), and a fifth place stores the byte alone (0x0800A01E, in entry 9's handler).
 * On the unit patch 7, which held the bus in 0 and 5, lost the link when CH1 was pressed in
 * the oscilloscope, and that is why 9 is here from patch 8. With patch 8 the link stayed and
 * the four bytes at the mode read 09 01 03 00 after CH1, 09 01 04 00 after CH2, 09 01 05 00
 * after TRIGGER, 09 01 02 00 after PRM and 09 00 00 00 after MENU with no panel up, and
 * 02 00 00 00 again each time MENU closed what was up (2026-12-03).
 * Stock connects the bus in one place, in mode 7 (0x080106B6), and disconnects it on entering
 * mode 4, on entering 1 to 3 from 7, and before it writes its settings at power-off. The one
 * store of 7 is the fifth row of the settings screen (0x0800C56C), in mode 4. So in 0, 5 and
 * 9 the bus is as free as in 1 to 3. Every other value keeps the old rule: 4 (settings), 6,
 * 7 (USB Sharing), 8 (first start), 10, 11, 12, and any mode with bit 7 set (0x08009EA6).
 * It is something a host asks for because a host written for patch 6 learns the mode when
 * the device enumerates, which every change of mode used to make it do. The bit goes with
 * the rest of the mask: a new session starts without it. */
static uint32_t link_mode(uint32_t mode) {
    if (mode >= 1u && mode <= 3u) {
        return 1u;
    }
    return (mode == 0u || mode == 5u || mode == 9u) && S->magic == LINK_MAGIC && (S->stream & STREAM_HOLD);
}

void link_tick(void) {
    uint32_t mode = SYSTEM_MODE;
    uint32_t ours = (UDEV_CLASS == (uint32_t)link_class_table);
    uint32_t m;

    state_check();

#ifdef LINK_KEYS
    /* What must not outlive a restart, in any mode: the state can be the one of the boot
     * before (state_check), and the tick count has started again. For the first ticks of
     * every boot (and of every wrap of the count, 49.7 days) the scan is told so, and
     * forgets an order and the multimeter's looks itself: they are the scan's, which counts
     * them down, and are not written from here. */
    if (X_TICK_COUNT < LINK_BOOT_HOLDOFF) {
        S->key_boot = 1u;
#ifdef LINK_CAL_TWICE
        /* A long press of AUTO waiting for its second must not wait across a restart. With
         * the first press's tick a time of the boot before, one press alone at that same
         * time after power-on would be let through as a second. So for these ticks none is
         * remembered. */
        S->cal_mode = 0u;
#endif
    }
#endif

    if (!link_mode(mode)) {
        /* Not one of the link's modes: USB belongs to stock. Hand it back within one tick, well before
         * stock's own connect in USB Sharing (which first decodes a full-screen JPEG). */
        S->settle = 0u;
        if (ours) {
            m = irq_save();
            usb_disconnect();
            /* Drop anything still pending from the link session, so stock's class never
             * sees a transfer that was addressed to ours: writing 0 clears the two
             * transfer-complete bits of an endpoint register and leaves the rest alone. */
            USB_EPR(0) = USB_EPR(0) & 0x0F0Fu;
            USB_EPR(1) = USB_EPR(1) & 0x0F0Fu;
            USB_INTSTS = 0u;
            UDEV_CLASS = STOCK_CLASS_TABLE;
            UDEV_DESC = STOCK_DESC_TABLE;
            stream_reset(0u);                       /* and stop copying scope records */
            irq_restore(m);
        }
        return;
    }

    if (X_TICK_COUNT < LINK_BOOT_HOLDOFF) {
        S->settle = 0u;
        return;
    }

    if (usb_connected()) {
        /* Either our link is up, or stock is using the bus: nothing to do either way. */
        S->settle = 0u;
        return;
    }

    /* Measurement mode and the bus is disconnected. Stock disconnects on every mode change
     * and before it rewrites its settings page, so wait for the bus to stay idle before
     * taking it (again). Nobody is listening meanwhile. */
    if (S->stream) {
        m = irq_save();
        stream_reset(0u);
        irq_restore(m);
    }
    if (S->settle < LINK_SETTLE_TICKS) {
        S->settle = (uint16_t)(S->settle + 1u);
        return;
    }
    S->settle = 0u;

    m = irq_save();
    if (!usb_connected()) {
        UDEV_CLASS = (uint32_t)link_class_table;
        UDEV_DESC = (uint32_t)link_desc_table;
        S->tx_busy = 0u;
        S->n_links = S->n_links + 1u;
        usb_connect();
    }
    irq_restore(m);
}
