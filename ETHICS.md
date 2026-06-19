# Ethics & authorized use

CloudFall is dual-use security-research tooling. It places real cloud resources
and runs adjacency and side-channel probes. Used correctly it measures and
demonstrates a real, published class of risk on infrastructure you own. Used
against others it is unauthorized access. The difference is entirely in how you
point it.

## The rules (non-negotiable)

1. **Own-account, own-tenant targets only.** Every resource you enumerate,
   place, probe, or measure must be owned and controlled by you. Do **not**
   target third-party tenants, accounts, networks, or anyone who happens to be
   co-resident with you. This is the line between research and a computer-crime
   offense (CFAA and equivalents worldwide). The 2019 Capital One breach is the
   standing reminder of what's on the other side of that line.

2. **No exfiltration of real secrets.** Validate channels with synthetic,
   operator-planted markers — not live keys or data, including those of any
   other tenant your probe might happen to reach.

3. **Coordinated disclosure.** If CloudFall incidentally surfaces a
   provider-side placement or isolation flaw, report it through the provider's
   responsible-disclosure process before publishing. The strongest work in this
   field (e.g. Zhao et al., ASPLOS 2024) prompted vendor fixes precisely because
   it was disclosed responsibly.

4. **Respect provider terms, cost, and blast radius.** Fanning out across all
   regions/AZs/types is expensive and can trip abuse heuristics. Budget-cap,
   rate-limit, and tear down. The one-hop network/packet probes must stay inside
   isolated own-account labs and must not emit malformed traffic onto segments
   another tenant could be on.

## What the tool does to help you stay inside the lines

- Anything that calls a real cloud API or emits an active network probe requires
  an explicit in-band acknowledgment (`--i-am-authorized` or
  `CLOUDFALL_AUTHORIZED=1`). The fully offline path (fixtures → plan → local
  self-test) requires nothing.
- Generated OpenTofu tags every resource `cloudfall_purpose =
  "coresidency-research-own-account-only"` and a `run_id` for cleanup.
- Placement matrices store only a **salted hash** of the account id, never the
  raw id — so a published matrix can't leak whose account it came from.

These are speed bumps and statements of intent. They do not and cannot verify
ownership. **The legal and ethical responsibility is yours.**

## Not in scope

CloudFall will not grow features whose only purpose is attacking third parties:
no victim-targeting cartography against accounts you don't own, no secret
exfiltration payloads, no detection-evasion for unauthorized access. Proposals
in that direction will be declined.
