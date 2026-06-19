# Contributing to CloudFall

CloudFall is a scaffold meant to be built on. The most valuable contributions
fill in the stubbed layers — and they share one norm:

> **Ground it in the literature.** This project exists to faithfully reproduce a
> body of published research. New capabilities should cite the paper/technique
> they implement (add it to `docs/literature-review.md` if it's not there), and
> be honest about what they actually measure vs. assume. A plausible-looking
> probe that doesn't reflect a real result is worse than no probe.

## Dev setup

```sh
pip install -e ".[dev]"      # or ".[all]" for the cloud SDKs too
pytest
make -C native/membus
```

## High-value contributions (in rough priority order)

### 1. Azure & GCP enumerators (`src/cloudfall/enumerate/`)
The interface is `CloudEnumerator` in `base.py`; AWS in `aws.py` is the
reference. The one rule that matters: recover and key on the **canonical
physical zone**.
- **Azure** (`azure.py`): logical zones (`1/2/3`) map to physical zones *per
  subscription*. Recover the mapping from the ARM `availabilityZoneMappings`
  `physicalZone` field and use that as `az_id`.
- **GCP** (`gcp.py`): zone names aren't shuffled, so `az_id == az_name` is fine.
  Model sole-tenant nodes / placement policies as `placement_group`.

### 2. Multi-cloud codegen (`src/cloudfall/place/`)
`codegen.py` only emits AWS today. Azure (`provider` for_each over
subscriptions) and GCP (over projects) are structurally identical. Keep
placement keyed on the physical zone.

### 3. Tighter verification tiers (`src/cloudfall/verify/`)
These are deliberately left as `None`/not-tested rather than faked:
- **`same_socket_llc`** — LLC Prime+Probe (Liu et al. 2015). Needs eviction-set
  construction against the host CPU's (often undocumented) slice hash.
- **`same_core` / `same_smt_sibling`** — e.g. the 4K-aliasing / Memory-Order-
  Buffer test (Sullivan et al., NDSS 2018).
- A native probe goes in `native/<name>/` with a `Makefile` and README; wrap it
  in `verify/` and add a `TierVerdict`. Reuse `verify/stats.py` for the decision.

### 4. Cross-instance orchestration
The memory-bus tier currently runs as a local self-test. A real test runs the
receiver on host A and sender on host B (e.g. over SSH) and feeds both sample
sets to `stats.decide`. See ROADMAP.

## Conventions

- Python ≥3.10, `ruff` clean (`ruff check .`), `line-length = 100`.
- Anything touching a real cloud or emitting an active probe must call
  `ethics.require_authorization(...)`. Offline paths must not.
- Never put a raw account id in a matrix — only `fingerprint_account(...)`.
- Add a test. The contract types, codegen, and stats are all unit-tested; match
  that bar.
