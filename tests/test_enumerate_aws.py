"""AWS enumerator tests via an injected fake session (no boto3, no network).

Exercises the logic the live path can't cover offline: AZ-ID keying, zone-type
mapping, opt-in flags, and the not-opted-in cell-emission behavior.
"""

from cloudfall.enumerate.aws import AwsEnumerator
from cloudfall.model import Cloud, ZoneType


class _FakePaginator:
    def __init__(self, pages):
        self._pages = pages

    def paginate(self, **_kw):
        return iter(self._pages)


class _FakeEc2:
    def describe_regions(self, **_kw):
        return {"Regions": [{"RegionName": "us-east-1"}, {"RegionName": "us-west-2"}]}

    def describe_availability_zones(self, **_kw):
        return {
            "AvailabilityZones": [
                {
                    "ZoneName": "us-east-1a",
                    "ZoneId": "use1-az1",
                    "ZoneType": "availability-zone",
                    "OptInStatus": "opt-in-not-required",
                    "NetworkBorderGroup": "us-east-1",
                    "GroupName": "us-east-1",
                },
                {
                    "ZoneName": "us-east-1-nyc-1a",
                    "ZoneId": "use1-nyc1-az1",
                    "ZoneType": "local-zone",
                    "OptInStatus": "not-opted-in",
                    "NetworkBorderGroup": "us-east-1-nyc-1",
                    "GroupName": "us-east-1-nyc-1",
                },
            ]
        }

    def get_paginator(self, _name):
        # Offerings exist only for the accessible zone; a not-opted-in zone
        # returns nothing from this API.
        return _FakePaginator(
            [
                {
                    "InstanceTypeOfferings": [
                        {"Location": "use1-az1", "InstanceType": "t3.micro"},
                        {"Location": "use1-az1", "InstanceType": "m5.large"},
                    ]
                }
            ]
        )


class _FakeSession:
    def client(self, _service, region_name=None):
        return _FakeEc2()


def _enumerate():
    enum = AwsEnumerator(session=_FakeSession())
    return enum.enumerate_cells(regions=["us-east-1"], resource_types=["t3.micro", "m5.large"])


def test_injected_session_drives_enumeration_without_boto3():
    cells = _enumerate()
    # 2 from the accessible AZ + 2 (per requested type) from the not-opted-in local zone
    assert len(cells) == 4


def test_az_id_and_zone_type_mapping():
    by_zone = {(c.az_id, c.resource_type): c for c in _enumerate()}
    std = by_zone[("use1-az1", "ec2:t3.micro")]
    assert std.az_name == "us-east-1a"
    assert std.zone_type == ZoneType.AVAILABILITY_ZONE
    assert std.opt_in_required is False
    assert std.capacity.kind == "reactive"
    assert std.cloud == Cloud.AWS


def test_not_opted_in_zone_is_surfaced_with_unknown_capacity():
    local_cells = [c for c in _enumerate() if c.az_id == "use1-nyc1-az1"]
    assert {c.resource_type for c in local_cells} == {"ec2:t3.micro", "ec2:m5.large"}
    for c in local_cells:
        assert c.zone_type == ZoneType.LOCAL_ZONE
        assert c.opt_in_required is True
        assert c.capacity.kind == "unknown"
