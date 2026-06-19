from cloudfall.verify.stats import decide, summarize


def test_summarize_basic():
    s = summarize([1.0, 2.0, 3.0])
    assert s.n == 3
    assert s.median == 2.0
    assert abs(s.mean - 2.0) < 1e-9


def test_decide_coresident_when_contended_much_slower():
    baseline = [100.0] * 12
    contended = [260.0] * 12  # 2.6x slowdown, clears 2.0 threshold on mean and median
    d = decide(baseline, contended, threshold=2.0)
    assert d.coresident is True
    assert d.mean_ratio > 2.0
    assert d.confidence > 0.5


def test_decide_not_coresident_when_similar():
    baseline = [100.0] * 12
    contended = [105.0] * 12
    d = decide(baseline, contended, threshold=2.0)
    assert d.coresident is False
    assert d.confidence < 0.5


def test_decide_requires_both_mean_and_median():
    # Median stays low (most samples unchanged) but a few huge outliers pull the
    # mean past threshold. Requiring BOTH should reject this.
    baseline = [100.0] * 20
    contended = [100.0] * 18 + [5000.0, 5000.0]
    d = decide(baseline, contended, threshold=2.0)
    assert d.mean_ratio > 2.0
    assert d.median_ratio < 2.0
    assert d.coresident is False


def test_decide_undersampled_is_not_confident():
    d = decide([100.0, 100.0], [300.0, 300.0], threshold=2.0, min_samples=10)
    assert d.coresident is False  # too few samples
