# Architecture

CloudFall is three decoupled layers joined by one serializable contract. The
decoupling is the point: each layer is independently useful, testable, and
extendable, and the contract is what lets the project grow over time without a
rewrite.

```
  ┌─────────────┐    PlacementMatrix     ┌─────────┐   OpenTofu   ┌───────┐
  │ enumerate/  │ ─────────────────────► │ place/  │ ───────────►│ cloud │
  │  (per cloud)│      (schemas/)        │ codegen │   tofu apply └───┬───┘
  └─────────────┘                        └─────────┘                  │
        ▲                                                             probes
        │                                                              ▼
   cloud SDKs                                                    ┌──────────┐
                                CoResidencyResult  ◄──────────── │ verify/  │
                                   (schemas/)                    │  tiers   │
                                                                 └──────────┘
```

## The contract (`src/cloudfall/model.py`, `schemas/`)

Two artifacts, both JSON-serializable and schema-validated:

- **`PlacementMatrix`** — a flat list of `PlacementCell`s, each one addressable
  place to put one resource: `cloud × region × az_id × resource_type ×
  placement_group`. Enumerator output, placer input.
- **`CoResidencyResult`** — for one ordered pair of deployed resources, a
  per-`Tier` `TierVerdict` map. Verifier output.

### Why `az_id`, not `az_name` — the load-bearing decision
`PlacementCell.key` and all placement is keyed on the **physical AZ-ID**
(`use1-az1`). AWS maps AZ *names* (`us-east-1a`) to physical zones **randomly per
account**; only the ID is stable and comparable across accounts. A matrix or IaC
keyed on names is silently wrong the moment a second account is involved — the
single most common way this kind of tooling breaks (Xu et al. 2015; Varadarajan
et al. 2015). Azure has the same hazard (logical vs physical zone, per
subscription); GCP does not.

### Why a granularity *vector*, not a co-residency boolean
"Are we co-resident?" is the wrong question. Each tier
(`same_az → same_host → same_socket_llc → same_core → same_smt_sibling`) is
harder to place into and unlocks a strictly different attack class
(`model.ATTACKS_BY_TIER`). The verifier reports what it could *prove*, per tier,
with a confidence — and `attacks_enabled()` derives the unlocked classes from
the tightest confirmed tier.

## Language choice: Python core + a native probe

The orchestration (enumeration, codegen, stats, CLI) is Python: the multi-cloud
SDKs and the statistics are strongest there and the contribution barrier is
lowest. The one thing Python is bad at — precise microarchitectural timing —
is delegated to small native probes (`native/membus/`, C) with a clean
subprocess interface. New tiers add a native probe + a thin Python wrapper; a
future timing-heavy verifier could equally be Rust without disturbing the
contract.

## Layer notes

### `enumerate/`
`CloudEnumerator` ABC → `PlacementMatrix`. AWS is the reference implementation
and demonstrates the two correctness rules: resolve `ZoneId`, and enumerate
instance-type offerings *by AZ-ID*. Capacity is treated as a black box (best
signal: Spot Placement Score, which needs ≥3 instance types or it lies). Falls
back to a bundled fixture so the rest of the pipeline runs offline.

### `place/`
`codegen.py` renders Jinja templates into OpenTofu. Two modes:
- **`provider_foreach`** (OpenTofu ≥1.9): one `aws` provider instance per region
  via provider-level `for_each` over the (plan-time-known) region set, resources
  fanned over the cell map. This is the only way to do data-driven multi-region
  fan-out *without* code generation — and it does not exist in stock Terraform.
- **`codegen`**: one static aliased provider + resources per region, emitted as
  `region_*.tf`. Works on stock Terraform <1.9 and is the escape hatch for the
  fully dynamic / many-account case.

Both place instances by `az_id` via `aws_subnet.availability_zone_id`, in a
self-contained VPC per region, so output is account-portable. Cell keys are
verified unique at generation time (a collision would silently drop cells in
`for_each` or fail `apply` in codegen). The scaffold's CIDR scheme caps at
256 regions × 256 cells/region and raises past that rather than colliding.

### `verify/`
`harness.py` orchestrates tier probes into a `CoResidencyResult`.
- `same_az`: TCP-connect RTT (`network.py`) — safe, no root, no malformed
  packets; the entry to the one-hop threat model.
- `same_host`: the memory-bus probe (`membus.py` → `native/membus`) — the robust
  floor (works across cores/sockets). Honest about split-lock mitigation and
  non-x86 fallback: a negative there is reported as *inconclusive*, not negative.
- `stats.py`: the Varadarajan/HomeAlone dual mean+median threshold test, pure
  and unit-tested.
Tighter tiers are intentionally unimplemented stubs (see CONTRIBUTING) rather
than faked.
