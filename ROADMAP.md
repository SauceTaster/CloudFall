# Roadmap

CloudFall is published as a foundation to grow over time. Rough trajectory —
order is a suggestion, not a commitment.

## Now (in the scaffold)
- [x] `PlacementMatrix` / `CoResidencyResult` contract + JSON schemas
- [x] AWS enumerator (AZ-ID-normalized, instance-type offerings, spot scores)
- [x] Placer: OpenTofu 1.9 `provider for_each` + stock-Terraform codegen fallback (both `tofu validate`-clean)
- [x] Verifier: `same_az` (TCP-RTT) and `same_host` (memory-bus) tiers + Varadarajan-style stats
- [x] Ethics gate + offline fixture pipeline

## Next
- [ ] **Azure & GCP enumerators** (physical-zone recovery; see CONTRIBUTING §1)
- [ ] **Cross-instance verification orchestrator** — run membus receiver on A /
      sender on B over SSH, feed both to `stats.decide`; matrix-wide pairwise
      sweep (mind the O(n²)).
- [ ] **Capacity-aware placement** — use Spot Placement Score + reactive
      `InsufficientInstanceCapacity` feedback to prioritize cells likely to land.
- [ ] **Multi-cloud codegen** (Azure subscriptions / GCP projects fan-out).
- [ ] **Teardown safety** — `cloudfall destroy` wrapper, budget guard, run-id GC.

## Later
- [ ] **Tighter verification tiers**: `same_socket_llc` (LLC Prime+Probe +
      eviction-set construction), `same_core` / `same_smt_sibling` (4K-aliasing /
      MOB test). Corroborating same-host channel (DRAM row-buffer) for hosts
      where split-lock is mitigated.
- [ ] **One-hop network harness** — link-local/ND/RA reachability probes between
      own-account instances; safe, lab-contained malformed-packet testing
      (Pemu-style rehosting) for the IPv6/BSD/network-gear bug class.
- [ ] **Containers & serverless** placement/verification (ECS/EKS, Lambda/Cloud
      Run) — where the modern co-residency results actually live.
- [ ] **Measurement datasets** — publish (own-account) co-residency success
      rates per provider/region as a reproducible re-measurement; the current
      IaaS literature is thin post-2022.

## Non-goals
See [ETHICS.md](ETHICS.md#not-in-scope). Nothing whose only purpose is attacking
third parties.
