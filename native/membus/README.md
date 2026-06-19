# memory-bus probe (SAME_HOST tier)

The robust co-residency *floor*. A sender asserts a host-wide bus lock; a
receiver measures its own DRAM-access latency. Same physical host ⇒ the
receiver slows, regardless of core/socket/cache sharing.

Grounded in Wu et al., *Whispers in the Hyper-space* (USENIX Security 2012),
and used as the hardware-agnostic co-residency handshake by Varadarajan et al.
2015 and Inci et al. 2016. See `../../docs/literature-review.md` §3.

## Build

```sh
make            # produces ./membus_probe
```

## Run (local self-test — same machine, so trivially "same host")

```sh
# terminal 1
./membus_probe receiver 2000 16384      # 2s window, 16MB working set, prints ns/op
# terminal 2 (concurrently)
./membus_probe sender 2000
```

Or let the Python harness do both and run the stats:

```sh
cloudfall verify selftest
```

## Cross-instance (the real test)

Run `receiver` on host A and `sender` on host B at the same time, collect A's
ns/op as the *contended* sample, and compare to a *baseline* taken with no
sender running. Feed both to `cloudfall.verify.stats.decide`. Orchestrating the
two-host run (e.g. over SSH) is on the ROADMAP.

## Important caveats (do not skip)

- **Split-lock / bus-lock detection.** Modern Intel (Tremont+, many Xeon) and
  AMD parts detect split locks and bus locks. Depending on
  `split_lock_detect` / `bus_lock_detect` kernel policy the sender may be
  rate-limited or killed with SIGBUS. The sender catches SIGBUS, prints a note,
  and exits — a null/inconclusive SAME_HOST verdict means "this technique was
  mitigated on this host," **not** "not co-resident." Add an alternative
  same-host channel (DRAM row-buffer timing, DRAMA-style) to corroborate.
- **x86 only for the bus-lock escalation.** On arm64/other the sender falls back
  to a plain aligned atomic, which is a much weaker (often host-local) signal.
- **Noise.** Production hosts are noisy neighbors by nature; always take a fresh
  baseline on the same instances and require both mean and median to clear the
  threshold (the stats module does this).
- **Own-account only.** This contends a bus you share; only run it between
  instances you own.
