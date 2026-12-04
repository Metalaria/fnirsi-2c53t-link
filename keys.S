/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Entry stub of the key orders (build_link_image.py --key-orders), linked in only on request.
 *
 * The hook is in stock V1.2.0's key scan, the callback of its 10 ms timer (0x080400B8), at
 * the point where it has counted the events of this scan and, with none or one, loads the
 * key's code to send it to the key task:
 *     080404e6: 2801        cmp   r0, #1
 *     080404ec: d80c        bhi   0x08040508          (two events or more: nothing is sent)
 *     080404ee: f89d 000a   ldrb.w r0, [sp, #10]      <- replaced by `b.w link_stub_key`
 *     080404f2: b148        cbz   r0, 0x08040508      <- execution resumes here
 *     080404f4: ...         r0 = the queue's handle; r1 = sp + 10; r2 = 0
 *     08040504: f001 fbf4   bl    0x08041cf0          (the send: queue, item, ticks)
 * Nothing branches to 0x080404F0, the middle of the instruction replaced.
 *
 * The stub replays the load and asks link_key_scan() what the scan is to go on with: the key
 * it found, or an order's when it found none. An order's code is written where the scan's own
 * is, [sp, #10] of its frame, and from there stock sends it with its own call.
 *
 * Every register comes back as it was but r0, which carries the code as it did. Six are
 * pushed, 24 bytes, so that the stack stays aligned to 8; the function called and the stub
 * are back before stock's send, which takes more of the stack than both.
 */
    .syntax unified
    .cpu cortex-m4
    .thumb

    .section .text.keys, "ax", %progbits

    .global link_stub_key
    .thumb_func
link_stub_key:
    ldrb.w  r0, [sp, #10]           /* the instruction this stands on */
    push    {r0, r1, r2, r3, r12, lr}
    bl      link_key_scan
#ifdef LINK_GATE
    bl      link_key_gate           /* --calibration-twice, --boxes-reset: what is sent in its place */
#endif
    strb.w  r0, [sp, #(10 + 24)]
    add     sp, #4
    pop     {r1, r2, r3, r12, lr}
    .global link_stub_key_resume
link_stub_key_resume:
    nop.w                           /* the builder writes `b.w 0x080404F2` here */
