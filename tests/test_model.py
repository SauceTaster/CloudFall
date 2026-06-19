from cloudfall.model import (
    Cloud,
    CoResidencyResult,
    PlacementCell,
    PlacementGroup,
    PlacementMatrix,
    PlacementStrategy,
    Tier,
    TierVerdict,
)


def test_cell_key_uses_az_id_not_name():
    a = PlacementCell(Cloud.AWS, "us-east-1", "ec2:t3.micro", az_id="use1-az1", az_name="us-east-1a")
    b = PlacementCell(Cloud.AWS, "us-east-1", "ec2:t3.micro", az_id="use1-az1", az_name="us-east-1z")
    # Same physical zone, different per-account name => same identity.
    assert a.key == b.key
    assert "use1-az1" in a.key


def test_matrix_roundtrip(tmp_path):
    m = PlacementMatrix(account_fingerprint="acct_test")
    m.add(PlacementCell(Cloud.AWS, "us-east-1", "ec2:t3.micro", az_id="use1-az1"))
    m.add(
        PlacementCell(
            Cloud.AWS,
            "us-east-1",
            "ec2:m5.large",
            az_id="use1-az2",
            placement_group=PlacementGroup(PlacementStrategy.CLUSTER),
        )
    )
    p = tmp_path / "m.json"
    m.save(str(p))
    back = PlacementMatrix.load(str(p))
    assert len(back.cells) == 2
    assert back.account_fingerprint == "acct_test"
    assert back.cells[1].placement_group.strategy == PlacementStrategy.CLUSTER
    assert back.clouds == [Cloud.AWS]


def test_filter():
    m = PlacementMatrix()
    m.add(PlacementCell(Cloud.AWS, "us-east-1", "ec2:t3.micro", az_id="use1-az1"))
    m.add(PlacementCell(Cloud.AWS, "eu-west-1", "ec2:t3.micro", az_id="euw1-az1"))
    only = m.filter(regions=["us-east-1"])
    assert len(only.cells) == 1
    assert only.cells[0].region == "us-east-1"


def test_attacks_are_cumulative_to_tightest_tier():
    r = CoResidencyResult("a", "b")
    r.record(TierVerdict(Tier.SAME_AZ, decided=True, confidence=0.9))
    r.record(TierVerdict(Tier.SAME_HOST, decided=True, confidence=0.8))
    r.record(TierVerdict(Tier.SAME_SOCKET_LLC, decided=False, confidence=0.3))
    assert r.tightest() == Tier.SAME_HOST
    attacks = r.attacks_enabled()
    # both same_az and same_host classes present, nothing from the unconfirmed LLC tier
    assert any("one-hop" in a for a in attacks)
    assert any("memory-bus" in a for a in attacks)
    assert not any("Prime+Probe" in a for a in attacks)


def test_no_confirmed_tier_means_no_attacks():
    r = CoResidencyResult("a", "b")
    r.record(TierVerdict(Tier.SAME_AZ, decided=None))
    assert r.tightest() is None
    assert r.attacks_enabled() == []
