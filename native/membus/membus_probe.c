/*
 * CloudFall memory-bus co-residency probe (SAME_HOST tier).
 *
 *   ./membus_probe sender   [duration_ms] [buffer_kb]
 *   ./membus_probe receiver [duration_ms] [buffer_kb]
 *
 * Technique (Wu et al., "Whispers in the Hyper-space", USENIX Security 2012;
 * reused as a co-residency handshake by Varadarajan et al. 2015):
 *
 *   The SENDER issues a `lock`-prefixed read-modify-write on an 8-byte value
 *   that straddles a 64-byte cache-line boundary. On x86 a split lock escalates
 *   to a *bus lock*, stalling memory traffic for every core on the same socket
 *   (historically the whole host). The RECEIVER pointer-chases a DRAM-resident
 *   buffer and reports nanoseconds-per-access. If the two processes are on the
 *   same physical host, the receiver's latency rises sharply while the sender
 *   runs — independent of core/socket sharing.
 *
 * The receiver prints one CSV line (ns/op) per measurement window to stdout;
 * comments start with '#'. The Python wrapper compares a quiescent baseline to
 * a contended run via the dual mean+median test in verify/stats.py.
 *
 * CAVEAT (read native/membus/README.md): modern Intel/AMD parts ship split-lock
 * / bus-lock detection that can SIGBUS or rate-limit the sender. The sender
 * installs a SIGBUS handler and exits cleanly with a note if trapped; in that
 * case the SAME_HOST verdict should be treated as inconclusive, not negative.
 * The bus-lock escalation is x86-only; on other ISAs the sender falls back to a
 * plain aligned atomic (a much weaker, often host-local-only signal).
 *
 * Own-account use only. This is a self-contention probe between resources you
 * control; it does not touch anyone else's memory.
 */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <signal.h>
#include <unistd.h>

/* SPLIT_OFFSET is chosen per operand width so the locked RMW genuinely straddles
 * the 64-byte cache-line boundary (the condition that escalates to a bus lock):
 *   - x86_64: 8-byte op at offset 60 touches bytes 60..67 -> crosses into line 1.
 *   - i386:   4-byte op at offset 62 touches bytes 62..65 -> crosses into line 1.
 *             (offset 60 + 4 bytes would stay inside line 0 and NOT split.)
 */
#if defined(__x86_64__)
#define HAMMER() __asm__ __volatile__("lock; addq $1, %0" : "+m"(*target) : : "memory", "cc")
#define HAVE_BUSLOCK 1
#define SPLIT_OFFSET 60
#elif defined(__i386__)
#define HAMMER() \
    __asm__ __volatile__("lock; addl $1, %0" : "+m"(*(volatile uint32_t *)target) : : "memory", "cc")
#define HAVE_BUSLOCK 1
#define SPLIT_OFFSET 62
#else
#define HAMMER() __atomic_fetch_add(target, 1, __ATOMIC_SEQ_CST)
#define HAVE_BUSLOCK 0
#define SPLIT_OFFSET 0
#endif

static double now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e9 + (double)ts.tv_nsec;
}

static uint64_t g_rng = 0x9e3779b97f4a7c15ull;
static uint64_t xorshift(void) {
    g_rng ^= g_rng << 13;
    g_rng ^= g_rng >> 7;
    g_rng ^= g_rng << 17;
    return g_rng;
}

static const char SIGBUS_MSG[] =
    "# sender: SIGBUS (split-lock trapped); host-wide bus-lock unavailable here\n";
static void on_sigbus(int sig) {
    (void)sig;
    ssize_t r = write(2, SIGBUS_MSG, sizeof(SIGBUS_MSG) - 1);
    (void)r;
    _exit(0);
}

static int run_sender(int duration_ms) {
    signal(SIGBUS, on_sigbus);
    void *raw = NULL;
    if (posix_memalign(&raw, 64, 128) != 0) {
        perror("posix_memalign");
        return 1;
    }
    memset(raw, 0, 128);
#if !HAVE_BUSLOCK
    fprintf(stderr,
            "# sender: bus-lock split trick is x86-only; using aligned atomic "
            "(weaker, often host-local signal)\n");
#endif
    size_t off = SPLIT_OFFSET;
    volatile uint64_t *target = (volatile uint64_t *)((unsigned char *)raw + off);
    double end = now_ns() + (double)duration_ms * 1e6;
    uint64_t i = 0;
    for (;;) {
        HAMMER();
        if (((++i) & 0xFFF) == 0 && now_ns() >= end) break;
    }
    free(raw);
    return 0;
}

static int run_receiver(int duration_ms, size_t buffer_kb) {
    size_t bytes = buffer_kb * 1024;
    size_t lines = bytes / 64; /* one node per cache line */
    if (lines < 2) {
        fprintf(stderr, "buffer too small\n");
        return 1;
    }
    void *raw = NULL;
    if (posix_memalign(&raw, 64, bytes) != 0) {
        perror("posix_memalign");
        return 1;
    }
    uint64_t *arr = (uint64_t *)raw;

    /* Build one random Hamiltonian cycle over the cache lines so the access
     * pattern defeats the hardware prefetcher and reliably misses to DRAM. Each
     * line's first uint64 holds the uint64-index of the next line in the cycle. */
    size_t *perm = malloc(lines * sizeof(size_t));
    if (!perm) {
        perror("malloc");
        free(raw);
        return 1;
    }
    for (size_t k = 0; k < lines; k++) perm[k] = k;
    for (size_t k = lines - 1; k > 0; k--) {
        size_t j = (size_t)(xorshift() % (k + 1));
        size_t t = perm[k];
        perm[k] = perm[j];
        perm[j] = t;
    }
    for (size_t k = 0; k < lines; k++) {
        size_t cur = perm[k] * 8;          /* uint64 index of this line */
        size_t nxt = perm[(k + 1) % lines] * 8;
        arr[cur] = (uint64_t)nxt;
    }
    free(perm);

    printf("# ns_per_op (memory-bus receiver; buffer=%zuKB lines=%zu buslock=%d)\n",
           buffer_kb, lines, HAVE_BUSLOCK);

    const uint64_t OPS = 200000;
    double end = now_ns() + (double)duration_ms * 1e6;
    uint64_t idx = 0;
    int emitted = 0;
    for (uint64_t w = 0; w < lines; w++) idx = arr[idx]; /* warm up */
    while (now_ns() < end && emitted < 5000) {
        double t0 = now_ns();
        uint64_t local = idx;
        for (uint64_t o = 0; o < OPS; o++) local = arr[local];
        double t1 = now_ns();
        idx = local; /* carry dependency forward; prevents dead-code elimination */
        printf("%.3f\n", (t1 - t0) / (double)OPS);
        emitted++;
    }
    if (idx == 0xdeadbeefULL) fprintf(stderr, "%llu", (unsigned long long)idx); /* keep live */
    free(raw);
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s sender|receiver [duration_ms] [buffer_kb]\n", argv[0]);
        return 2;
    }
    int duration_ms = (argc >= 3) ? atoi(argv[2]) : 2000;
    size_t buffer_kb = (argc >= 4) ? (size_t)strtoull(argv[3], NULL, 10) : 16384;
    if (duration_ms <= 0) duration_ms = 2000;
    if (buffer_kb < 64) buffer_kb = 64;
    /* Upper clamp: avoid size_t overflow in buffer_kb*1024 and absurd allocations. */
    const size_t MAX_KB = (size_t)4 * 1024 * 1024; /* 4 GiB working set */
    if (buffer_kb > MAX_KB) buffer_kb = MAX_KB;

    if (strcmp(argv[1], "sender") == 0) return run_sender(duration_ms);
    if (strcmp(argv[1], "receiver") == 0) return run_receiver(duration_ms, buffer_kb);
    fprintf(stderr, "unknown mode '%s'\n", argv[1]);
    return 2;
}
