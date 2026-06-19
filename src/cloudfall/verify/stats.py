"""Co-residency decision statistics.

Method follows Varadarajan et al. 2015 / HomeAlone (Zhang et al. 2011): don't
trust a single measurement. Compare a *contended* sample (probe running against
a candidate co-resident) to a *baseline* sample, and require BOTH the mean and
median ratio to clear a per-hardware-tuned threshold. Requiring both guards
against a few outliers dragging the mean.

Everything here is pure and dependency-free (stdlib statistics) so it is trivial
to unit-test and reason about. Higher = more contention is the convention:
metrics should be latencies / slowdowns, not throughputs (invert throughput
before calling).
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass


@dataclass
class Summary:
    n: int
    mean: float
    median: float
    stdev: float
    pmin: float
    pmax: float

    def to_dict(self) -> dict:
        return {
            "n": self.n,
            "mean": self.mean,
            "median": self.median,
            "stdev": self.stdev,
            "min": self.pmin,
            "max": self.pmax,
        }


def summarize(samples: list[float]) -> Summary:
    if not samples:
        raise ValueError("cannot summarize empty sample")
    return Summary(
        n=len(samples),
        mean=statistics.fmean(samples),
        median=statistics.median(samples),
        stdev=statistics.pstdev(samples) if len(samples) > 1 else 0.0,
        pmin=min(samples),
        pmax=max(samples),
    )


@dataclass
class Decision:
    coresident: bool
    confidence: float  # 0..1, heuristic
    mean_ratio: float
    median_ratio: float
    threshold: float
    baseline: Summary
    contended: Summary

    def to_dict(self) -> dict:
        return {
            "coresident": self.coresident,
            "confidence": round(self.confidence, 3),
            "mean_ratio": round(self.mean_ratio, 4),
            "median_ratio": round(self.median_ratio, 4),
            "threshold": self.threshold,
            "baseline": self.baseline.to_dict(),
            "contended": self.contended.to_dict(),
        }


def decide(
    baseline: list[float],
    contended: list[float],
    *,
    threshold: float = 2.0,
    min_samples: int = 10,
) -> Decision:
    """Decide co-residency from baseline vs contended latency samples.

    ``threshold`` is the slowdown ratio (contended/baseline) that both the mean
    and median must exceed. Tuned values from Varadarajan et al.: ~2.0 for
    EC2/GCE, ~1.5 for Intel Azure / AMD. Tune per target hardware.
    """
    b = summarize(baseline)
    c = summarize(contended)
    # Guard against divide-by-zero on degenerate baselines.
    mean_ratio = c.mean / b.mean if b.mean else float("inf")
    median_ratio = c.median / b.median if b.median else float("inf")

    both_clear = mean_ratio >= threshold and median_ratio >= threshold
    enough = b.n >= min_samples and c.n >= min_samples

    coresident = bool(both_clear and enough)
    # Confidence: how far past threshold the weaker of the two ratios sits,
    # squashed to 0..1, penalized if undersampled.
    margin = (min(mean_ratio, median_ratio) - threshold) / threshold
    confidence = max(0.0, min(1.0, 0.5 + margin))
    if not enough:
        confidence *= 0.5
    if not coresident:
        confidence = min(confidence, 0.49)

    return Decision(
        coresident=coresident,
        confidence=confidence,
        mean_ratio=mean_ratio,
        median_ratio=median_ratio,
        threshold=threshold,
        baseline=b,
        contended=c,
    )
