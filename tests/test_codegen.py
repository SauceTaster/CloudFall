import pytest

from cloudfall.enumerate.aws import load_fixture
from cloudfall.model import Cloud
from cloudfall.place import codegen


def test_provider_foreach_emits_expected_files(tmp_path):
    matrix = load_fixture()
    written = codegen.generate(matrix, tmp_path, mode="provider_foreach")
    names = {p.name for p in written}
    assert {"versions.tf", "providers.tf", "main.tf", "cloudfall.auto.tfvars", "README.md"} <= names

    providers = (tmp_path / "providers.tf").read_text()
    assert "for_each = var.regions" in providers
    assert 'alias    = "by_region"' in providers

    main = (tmp_path / "main.tf").read_text()
    # placement must be by physical az_id, not az name
    assert "availability_zone_id = each.value.az_id" in main
    assert "use1-az1" in main

    tfvars = (tmp_path / "cloudfall.auto.tfvars").read_text()
    assert "us-east-1" in tfvars


def test_codegen_mode_emits_one_file_per_region(tmp_path):
    matrix = load_fixture()
    written = codegen.generate(matrix, tmp_path, mode="codegen")
    region_files = [p for p in written if p.name.startswith("region_")]
    regions = matrix.regions_for(Cloud.AWS)
    assert len(region_files) == len(regions)
    # static aliased provider, no provider for_each
    sample = region_files[0].read_text()
    assert "provider \"aws\"" in sample
    assert "availability_zone_id" in sample
    assert "for_each = var.regions" not in sample


def test_placement_groups_emitted_foreach(tmp_path):
    codegen.generate(load_fixture(), tmp_path, mode="provider_foreach")
    main = (tmp_path / "main.tf").read_text()
    assert 'resource "aws_placement_group" "pg"' in main
    assert 'strategy        = each.value.strategy' in main
    assert "aws_placement_group.pg[each.value.pg_key].name" in main
    assert "tenancy         = each.value.tenancy" in main
    # the fixture carries cluster/spread/partition + a dedicated cell
    assert '"cluster"' in main and '"spread"' in main and '"partition"' in main
    assert '"dedicated"' in main


def test_placement_groups_emitted_codegen(tmp_path):
    codegen.generate(load_fixture(), tmp_path, mode="codegen")
    use1 = (tmp_path / "region_us_east_1.tf").read_text()
    assert 'resource "aws_placement_group"' in use1
    assert 'strategy        = "cluster"' in use1
    assert "partition_count = 3" in use1
    assert 'tenancy         = "dedicated"' in use1
    assert "placement_group = aws_placement_group." in use1


def test_sanitized_name_collision_raises(tmp_path):
    from cloudfall.model import PlacementCell, PlacementMatrix

    m = PlacementMatrix()
    # distinct raw keys (. vs -) that collapse to the same sanitized HCL name
    m.add(PlacementCell(Cloud.AWS, "us-east-1", "ec2:t3.micro", az_id="use1-az1"))
    m.add(PlacementCell(Cloud.AWS, "us-east-1", "ec2:t3-micro", az_id="use1-az1"))
    with pytest.raises(ValueError, match="same HCL identifier"):
        codegen.generate(m, tmp_path, mode="codegen")


def test_duplicate_cell_key_raises(tmp_path):
    from cloudfall.model import PlacementCell, PlacementMatrix

    m = PlacementMatrix()
    # two cells with identical (cloud, region, az_id, type, placement) => same key
    m.add(PlacementCell(Cloud.AWS, "us-east-1", "ec2:t3.micro", az_id="use1-az1"))
    m.add(PlacementCell(Cloud.AWS, "us-east-1", "ec2:t3.micro", az_id="use1-az1"))
    with pytest.raises(ValueError, match="duplicate placement-cell key"):
        codegen.generate(m, tmp_path, mode="codegen")


def test_unknown_mode_raises(tmp_path):
    with pytest.raises(ValueError):
        codegen.generate(load_fixture(), tmp_path, mode="nope")


def test_non_aws_cloud_not_implemented(tmp_path):
    with pytest.raises(NotImplementedError):
        codegen.generate(load_fixture(), tmp_path, cloud=Cloud.AZURE)
