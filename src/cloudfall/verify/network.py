"""Network tier probe (the SAME_AZ / one-hop signal).

Measures TCP handshake RTT to a host:port many times. No root, no raw sockets,
nothing malformed — just `connect()` timing — so it is safe to run by default.

This tier confirms *proximity* (same AZ / one network hop), NOT host sharing.
It is the entry point to the one-hop threat model (§4 of the literature review):
once two own-account resources are confirmed network-adjacent, that is the
position from which link-scoped IPv6/ND and network-gear bugs become reachable.

Decision is comparative: a candidate-adjacent RTT distribution is compared to a
known-far baseline (e.g. cross-AZ or cross-region) via stats.decide with the
ratio inverted (far/near latency). Lower RTT than the far baseline => closer.
"""

from __future__ import annotations

import socket
import time

from .stats import Decision, decide


def sample_rtt(host: str, port: int, *, count: int = 30, timeout: float = 2.0) -> list[float]:
    """Return ``count`` TCP-connect RTTs in milliseconds. Failed connects are
    skipped (they carry no timing signal). The first sample is discarded as a
    warm-up, per the network co-residency literature."""
    samples: list[float] = []
    for i in range(count + 1):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        t0 = time.perf_counter()
        try:
            s.connect((host, port))
            dt = (time.perf_counter() - t0) * 1000.0
            if i > 0:  # discard warm-up
                samples.append(dt)
        except OSError:
            pass
        finally:
            s.close()
    return samples


def decide_proximity(
    near_rtt: list[float],
    far_rtt: list[float],
    *,
    threshold: float = 1.5,
) -> Decision:
    """Is ``near_rtt`` meaningfully closer than the ``far_rtt`` baseline?

    We feed (baseline=near, contended=far) so the ratio is far/near; a ratio
    above threshold means the candidate really is closer than the far baseline,
    i.e. plausibly same-AZ / one hop.
    """
    return decide(near_rtt, far_rtt, threshold=threshold, min_samples=10)
