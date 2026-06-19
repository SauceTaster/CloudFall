"""Verification harness: orchestrate tier probes into a CoResidencyResult.

The harness deliberately emits a *granularity vector*, not a boolean: each tier
(same_az -> same_host -> same_socket_llc -> same_core -> same_smt_sibling)
unlocks a different attack class, so "are we co-resident?" is the wrong
question. See model.ATTACKS_BY_TIER.

Two tiers are wired up in this scaffold:
  * SAME_AZ via TCP-RTT proximity (network.py) — always safe to run.
  * SAME_HOST via the memory-bus probe (membus.py) — the robust floor.

The tighter tiers (LLC / core / SMT) are deliberately left as ``None``
(not-tested) with a documented extension point — implementing LLC Prime+Probe
eviction-set construction or the 4K-aliasing MOB test is a contribution, not a
stub to fake. See CONTRIBUTING.md.
"""

from __future__ import annotations

import platform

from ..model import CoResidencyResult, Tier, TierVerdict
from . import membus, network
from .stats import decide


def verify_same_az(
    result: CoResidencyResult,
    near_host: str,
    near_port: int,
    far_host: str,
    far_port: int,
    *,
    count: int = 30,
    threshold: float = 1.5,
) -> CoResidencyResult:
    """SAME_AZ tier: is near_host closer (lower RTT) than the far baseline?"""
    near = network.sample_rtt(near_host, near_port, count=count)
    far = network.sample_rtt(far_host, far_port, count=count)
    if not near or not far:
        result.record(
            TierVerdict(
                tier=Tier.SAME_AZ,
                decided=None,
                method="tcp-rtt",
                evidence={"error": "no successful connects to one endpoint"},
            )
        )
        return result
    d = network.decide_proximity(near, far, threshold=threshold)
    result.record(
        TierVerdict(
            tier=Tier.SAME_AZ,
            decided=d.coresident,
            confidence=d.confidence,
            method="tcp-rtt",
            evidence=d.to_dict(),
        )
    )
    return result


def verify_same_host_local(
    result: CoResidencyResult,
    *,
    duration_ms: int = 2000,
    threshold: float = 2.0,
) -> CoResidencyResult:
    """SAME_HOST tier via local self-test (validates probe + stats pipeline).

    For a true cross-instance test, run membus receiver on A and sender on B and
    pass those samples to ``decide`` directly (see ROADMAP for the SSH agent)."""
    try:
        baseline = membus.measure_baseline(duration_ms)
        contended = membus.measure_contended_local(duration_ms)
    except membus.ProbeUnavailable as e:
        result.record(
            TierVerdict(
                tier=Tier.SAME_HOST,
                decided=None,
                method="memory-bus-lock",
                evidence={"error": str(e)},
            )
        )
        return result
    d = decide(baseline, contended, threshold=threshold, min_samples=5)
    # On non-x86 the bus-lock technique is unavailable, so a negative result is
    # "couldn't demonstrate", not "not co-resident" — report it as inconclusive.
    decided: bool | None = d.coresident
    evidence = d.to_dict()
    if not d.coresident and not membus.buslock_supported():
        decided = None
        evidence["note"] = (
            f"bus-lock technique unavailable on {platform.machine()}; "
            "result inconclusive (x86 only). See native/membus/README.md."
        )
    result.record(
        TierVerdict(
            tier=Tier.SAME_HOST,
            decided=decided,
            confidence=d.confidence,
            method="memory-bus-lock (local self-test)",
            evidence=evidence,
        )
    )
    return result
