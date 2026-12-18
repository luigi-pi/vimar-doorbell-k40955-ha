/*
 * Host-side test of vimaraudio's talk-back path against a SIMULATED AO driver (not the real GK7101S driver).
 * It includes vimaraudio.c (main renamed), replaces ioctl() with a fake driver and checks: first slot at seq 0 after
 * AO_ENABLE, slots that fail, a lost engine, structural header errors, and the talk-back source lock.
 *
 *   cd on-device/vimaraudio
 *   gcc -std=gnu11 -O1 -g -fsanitize=address,undefined -Wall -Wextra test_talkback.c -o /tmp/t_talkback && /tmp/t_talkback
 *
 * Takes about 20 s (it waits for the real retry timers). Last line must read "0 check(s) failed".
 * The fake driver encodes assumptions, so a pass proves the retry/drop/recover/lock logic, not the hardware.
 */
#define _GNU_SOURCE
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifndef SRC
#define SRC "vimaraudio.c"
#endif
#ifndef OLD
#define NEW 1
#endif
#define main va_main
#include SRC
#undef main

#ifdef NEW
#define LABEL "NEW"
#else
#define LABEL "OLD"
#endif

/* ------------------------------------------------------------------ fake AO driver */
static struct {
    int enables, disables, get_slots;
    long enable_ms;
    long seq0_ms;          /* slot seq stays 0 this long after each AO_ENABLE; -1 = forever */
    long slow_first_ms;    /* if > 0: the FIRST enable uses this seq0 time, later enables use seq0_ms */
    int slot_fail;         /* the next N AO_GET_SLOT calls fail with EAGAIN */
    int bad_mode;          /* slot header mode differs from AO_GET_ATTR */
    uint32_t seq;
} fk;

int ioctl(int fd, unsigned long req, ...)
{
    va_list ap;
    void *arg;
    (void)fd;
    va_start(ap, req);
    arg = va_arg(ap, void *);
    va_end(ap);
    switch (req) {
    case AO_ENABLE:
        fk.enables++;
        fk.enable_ms = mono_ms();
        return 0;
    case AO_DISABLE:
        fk.disables++;
        return 0;
    case AO_GET_SLOT: {
        struct { void *out; int block; int zero; } *rq = arg;
        unsigned char *h = rq->out;
        uint32_t bits = 16, mode = fk.bad_mode ? 4U : 3U, seq = 0, kva;
        long lim = (fk.slow_first_ms > 0 && fk.enables == 1) ? fk.slow_first_ms : fk.seq0_ms;
        fk.get_slots++;
        if (fk.slot_fail > 0) { fk.slot_fail--; errno = EAGAIN; return -1; }
        kva = 0x1000U + 0x500U * (uint32_t)fk.get_slots;
        if (lim >= 0 && mono_ms() - fk.enable_ms >= lim)
            seq = ++fk.seq;
        memcpy(h, &bits, 4); memcpy(h + 4, &mode, 4);
        memcpy(h + 0x0c, &kva, 4); memcpy(h + 0x18, &seq, 4);
        return 0;
    }
    }
    errno = ENOTTY;
    return -1;
}

/* ------------------------------------------------------------------ helpers */
static int fails;
static void check(const char *what, int ok)
{
    printf("    %-62s %s\n", what, ok ? "ok" : "FAIL");
    if (!ok) fails++;
}

#define ACTIVE() (hw.ao_started && !hw.ao_fault && ao_is_primed())
#ifdef NEW
static int ao_is_primed(void) { return hw.ao_primed; }
#else
static int ao_is_primed(void) { return 1; }     /* old code: started == primed (single shot) */
#endif

static void reset(void)
{
    if (hw.aomap != MAP_FAILED && hw.aomap != NULL)    /* initial value is MAP_FAILED, not NULL */
        free(hw.aomap);
    memset(&fk, 0, sizeof fk);
    memset(&hw, 0, sizeof hw);
    hw.ai = -1; hw.aimap = MAP_FAILED;
    hw.ao = 99;
    hw.aoattr[0] = 16000; hw.aoattr[1] = 16; hw.aoattr[2] = 3; hw.aoattr[3] = 640; hw.aoattr[4] = 30;
    hw.ao_slot_len = 1280;
    hw.aomap_len = 1280U * 30U;
    hw.aomap = calloc(1, hw.aomap_len);
    hw.ao_ready = 1;
    bc_locked = 0; bc_ssrc = 0;
    st_ao_slots = st_bc_bytes = st_ssrc_drop = 0;
#ifdef NEW
    st_ao_err = 0;
#endif
}

/* what serve_client does on every pass (10 ms poll) while hw_on && setup1 */
static long run_prime(long max_ms)
{
    long t0 = mono_ms();
    while (mono_ms() - t0 < max_ms) {
#ifdef NEW
        if (hw.ao_ready && !hw.ao_primed && !hw.ao_fault)
#else
        if (hw.ao_ready && !hw.ao_started && !hw.ao_fault)
#endif
            (void)ao_enable_and_prime();
        if (ACTIVE())
            return mono_ms() - t0;
        usleep(10000);
    }
    return -1;
}

static void feed_chunks(int n)           /* n talk-back chunks (one AO slot of input each) into the drain */
{
    static int16_t in[MAX_INPUT_SAMPLES];
    size_t used;
    for (int i = 0; i < n; i++) {
        used = hw.ao_input_samples;
        drain_ao_input(in, &used);
    }
}

static unsigned char pkt[12 + 160];
static void send_rtp(uint32_t ssrc, int voice)
{
    static int16_t in[MAX_INPUT_SAMPLES];
    static size_t used;
    unsigned char v = alaw_encode(5000), s = 0xD5;
    memset(pkt, 0, sizeof pkt);
    pkt[0] = 0x80; pkt[1] = RTP_PCMA_PT;
    put_be32(pkt + 8, ssrc);
    for (int i = 0; i < 160; i++) pkt[12 + i] = voice ? ((i & 1) ? v : s) : s;
    receive_backchannel(2, pkt, sizeof pkt, 2, in, &used);
}

static void age_lock(long ms)
{
#ifdef NEW
    bc_voice_ms -= ms;
#else
    bc_last_ms -= ms;
#endif
}

/* ------------------------------------------------------------------ tests */
int main(void)
{
    long t;
    printf("=== %s source ===\n", LABEL);

    printf("T1 first slot has seq 0 for 40 ms after AO_ENABLE (the logged failure: slot read 14 ms after enable)\n");
    reset(); fk.seq0_ms = 40;
    t = run_prime(2000);
    printf("    active after %ld ms, fault=%d, enables=%d\n", t, hw.ao_fault, fk.enables);
    check("talk-back becomes active", t >= 0 && !hw.ao_fault);

    printf("T2 seq 0 for 150 ms (slow, but inside the AO_PRIME_MS window)\n");
    reset(); fk.seq0_ms = 150;
    t = run_prime(2000);
    printf("    active after %ld ms, fault=%d, enables=%d\n", t, hw.ao_fault, fk.enables);
    check("talk-back becomes active", t >= 0 && !hw.ao_fault);

    printf("T3 first start-up never gets a slot, second start-up works at once (what the monitor did on 2026-12-18)\n");
    reset(); fk.slow_first_ms = 5000; fk.seq0_ms = 0;
    t = run_prime(5000);
    printf("    active after %ld ms, fault=%d, enables=%d, disables=%d\n", t, hw.ao_fault, fk.enables, fk.disables);
    check("recovers inside the same call", t >= 0 && !hw.ao_fault && fk.enables == 2 && fk.disables == 1);

    printf("T4 slot header with a different mode (structural error)\n");
    reset(); fk.seq0_ms = 0; fk.bad_mode = 1;
    t = run_prime(1000);
    printf("    active=%ld fault=%d enables=%d\n", t, hw.ao_fault, fk.enables);
    check("stops at once, no retry loop", t < 0 && hw.ao_fault && fk.enables == 1);

    printf("T5 engine never produces a slot (seq 0 forever)\n");
    reset(); fk.seq0_ms = -1;
    t = run_prime(9000);
    printf("    active=%ld fault=%d enables=%d disables=%d tries=%d\n", t, hw.ao_fault, fk.enables, fk.disables,
#ifdef NEW
           hw.ao_tries
#else
           0
#endif
           );
    check("gives up (bounded, enable/disable balanced)", t < 0 && hw.ao_fault && fk.enables == fk.disables);
#ifdef NEW
    check("tried AO_MAX_TRIES times, not forever", fk.enables == AO_MAX_TRIES);
#endif

    printf("T6 10 talk-back chunks find no slot (EAGAIN), then slots work again\n");
    reset(); fk.seq0_ms = 0;
    run_prime(1000);
    fk.slot_fail = 10;
    feed_chunks(10);
    printf("    after 10 failures: fault=%d active=%d\n", hw.ao_fault, ACTIVE());
    check("a short gap does not switch talk-back off", !hw.ao_fault && ACTIVE());
    feed_chunks(5);
    printf("    ao_slots written afterwards: %lu\n", st_ao_slots);
    check("audio flows again", st_ao_slots == 5);
#ifdef NEW
    check("the 10 drops were counted (ao_err)", st_ao_err == 10);
#endif

#ifdef NEW
    printf("T7 engine lost mid-call: slots fail for 30 chunks in a row, then recover\n");
    reset(); fk.seq0_ms = 0;
    run_prime(1000);
    fk.slot_fail = 100000;
    feed_chunks(30);
    printf("    fault=%d active=%d tries=%d\n", hw.ao_fault, ACTIVE(), hw.ao_tries);
    check("disabled for a retry, not latched", !hw.ao_fault && !ACTIVE() && hw.ao_tries == 1);
    fk.slot_fail = 0;
    t = run_prime(3000);
    printf("    active again after %ld ms, enables=%d\n", t, fk.enables);
    check("re-enabled after AO_RETRY_MS", t >= AO_RETRY_MS - 100 && t < AO_RETRY_MS + 300 && fk.enables == 2);
#endif

    printf("T8 talk-back source lock\n");
    reset(); fk.seq0_ms = 0; run_prime(1000);
    send_rtp(0xB, 0);
    check("a silent card does not take the lock", !bc_locked);
    send_rtp(0xA, 1);
    check("first speaker (A) takes the lock", bc_locked && bc_ssrc == 0xA);
    send_rtp(0xB, 1);
    check("B speaking right after A is ignored (no mixing)", bc_ssrc == 0xA && st_ssrc_drop >= 1);
    age_lock(2500);
    send_rtp(0xA, 0);                    /* A is still connected and only sends silence, as a WebRTC card does */
    send_rtp(0xB, 1);
    printf("    A silent for 2.5 s but still sending, B speaks: lock=%08x\n", (unsigned)bc_ssrc);
    check("B takes over from a card that only sends silence", bc_ssrc == 0xB);
    age_lock(2500);
    send_rtp(0xC, 1);
    check("new SSRC after a reconnect takes over", bc_ssrc == 0xC);

    printf("\n%s: %d check(s) failed\n", LABEL, fails);
    return 0;
}
