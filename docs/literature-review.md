# Co-Residency, Placement, and the One-Hop Attack Surface in Multi-Tenant Clouds
## A Literature Review and Technical Brief for an OpenTofu-Based Placement/Reachability Research Tool

> Generated 2026-06-19 from a 7-topic web survey (62 papers) with per-citation web verification.
> Verification posture: every paper in the canon verified `exists=true, confidence=high`. The four ⚠️ marks are metadata corrections, not existence doubts.

---

## 1. Executive Summary

Multi-tenant public clouds consolidate many customers onto shared physical hardware, and the assignment of a tenant's resource to a specific host, socket, core, and network segment — its **placement** — is not random from an adversary's point of view: it is a controllable, partially-observable function of region, availability zone, instance type, launch timing, and scheduler-visible hints. The foundational result (Ristenpart et al., CCS 2009) established the still-canonical kill-chain: **cartography** (locate where a target lives) → **launch strategy** (place your own resource adjacent to it) → **co-residency verification** (confirm you landed on the same host) → **exploitation** (cross-VM side/covert channel). Once co-residency is achieved, the *payoff* depends on how tightly you are co-located: same host/DRAM enables memory-bus and DRAM row-buffer channels; same socket/LLC enables Prime+Probe last-level-cache attacks; same physical core enables L1 and L1TF/Foreshadow leakage; the same SMT sibling thread enables MDS-class (ZombieLoad/RIDL) in-flight-buffer sampling — i.e., **finer required granularity is harder to place into but historically yields a higher-value payoff**, up to full cryptographic key extraction. Crucially, a weaker but broader threat model exists *short of* host co-residency: **one-hop network adjacency** (same L2 segment / subnet / VPC / AZ), where link-scoped protocols (IPv6 Neighbor Discovery, Router Advertisements, mDNS/LLMNR) and fragmentation/extension-header parsing bugs in host and network-gear TCP/IP stacks become reachable that an Internet-distant attacker simply cannot touch. Modern evidence (Zhao et al., ASPLOS 2024) confirms co-location plus cross-tenant key extraction remains practical *today* on production FaaS (Google Cloud Run) despite sandboxing — and prompted vendor responses from Google and AWS. For the tool being built, the practical levers are exactly the dimensions cloud APIs expose (region × AZ-ID × instance/resource type × placement-group/affinity × launch timing), the fan-out machinery to enumerate them (OpenTofu/Terraform provider aliases, `for_each`, and OpenTofu 1.9 `provider for_each`), and a verification harness that can *measure* which granularity of co-residency was actually achieved. This brief maps the canon, the signals, the one-hop surface, the current-state "does it still work," and the concrete tooling implications — with hard guardrails: **own-account targets only, never third parties.**

---

## 2. The Canon (Annotated Bibliography)

All citations below carry an explicit verification verdict from the upstream surveys. Every paper in this canon verified as **exists=true, confidence=high**. Where a survey flagged a metadata defect (wrong/placeholder author, mislabeled RFC category, truncated title, imprecise venue), I correct it inline and mark it **⚠️**. No paper here failed existence verification; the ⚠️ marks are citation-hygiene fixes, not "this paper may be fabricated" warnings.

### 2.1 Foundational placement & co-residency (2009–2016)

- **Hey, You, Get Off of My Cloud: Exploring Information Leakage in Third-Party Compute Clouds** — Ristenpart, Tromer, Shacham, Savage (2009, ACM CCS). The seminal paper: cloud cartography on EC2, targeted instance flooding to ~40% co-residency against a chosen victim, and network + cache + disk co-residency tests. *Why it matters for the tool:* defines the map → launch → confirm pipeline the tool automates, and the placement locality (same zone/type, launch-time correlation) the fan-out matrix exploits. (CCS 2019 Test-of-Time Award.)

- **A Placement Vulnerability Study in Multi-Tenant Public Clouds** — Varadarajan, Zhang, Ristenpart, Swift (2015, USENIX Security). First post-VPC, cross-provider (EC2/GCE/Azure) re-measurement; new launch strategies ~10× more successful and up to $114 cheaper than a secure reference policy; memory-bus-locking as a hardware-agnostic co-residency test. *Why it matters:* the canonical "launch-strategy matrix" (count × timing × AZ × type) and the rigorous false-positive methodology (dual mean+median threshold, per-hardware tuning) the verification harness should copy.

- **A Measurement Study on Co-residence Threat inside the Cloud** — Zhang Xu, Haining Wang, Zhenyu Wu (2015, USENIX Security). Large-scale EC2 re-measurement; co-residency still achievable but now costs ~hundreds of instances per target; a /24 internal-IP pre-filter screens ~99% of non-co-resident pairs; traceroute inference defeats VPC address-hiding. *Why it matters:* tells you which axes (AZ, instance type) actually move placement, and that AZ-**ID** (physical), not AZ-name, is the meaningful axis. (Distinct from the *Yunjing* Xu 2011 L2 paper below — different authors.)

- **An Exploration of L2 Cache Covert Channels in Virtualized Environments** — Yunjing Xu, Bailey, Jahanian, Joshi, Hiltunen, Schlichting (2011, ACM CCSW). Bounds real-world L2 covert-channel capacity: high in the lab, much noisier/lower on production EC2. *Why it matters:* calibrates expectations — a working cache channel both *confirms* co-residency and *bounds* exfiltration, but production noise is severe.

- **Co-location Detection on the Cloud** — Inci, Gulmezoglu, Eisenbarth, Sunar (2016, COSADE; IACR ePrint 2016/284). Head-to-head of three detection methods (cooperative LLC, non-cooperative LLC profiling, memory-bus locking) across EC2/GCE/Azure. *Why it matters:* a decision guide for which verification signal to deploy depending on whether you control one or both endpoints. (Survey notes exact COSADE timing/accuracy figures are *unconfirmed* — treat per-method numbers cautiously.)

- **Seriously, Get Off My Cloud! / Cache Attacks Enable Bulk Key Recovery on the Cloud** — Inci, Gulmezoglu, Irazoqui, Eisenbarth, Sunar (2015 IACR ePrint 2015/898; peer-reviewed as CHES 2016, LNCS 9813, pp. 368–388). Full end-to-end cross-VM 2048-bit RSA key recovery on real EC2, including reverse-engineering the undocumented LLC slice-selection hash. *Why it matters:* proves the payoff is total key compromise, and that LLC-slice reverse engineering is a concrete placement-adjacent primitive. *Note:* these are **one work under two titles** — cite the CHES 2016 version as the peer-reviewed record.

### 2.2 Modern / serverless / container (2016–2025)

- **ContainerLeaks: Emerging Security Threats of Information Leakages in Container Clouds** — Gao, Gu, Kayaalp, Pendarakis, Wang (2017, IEEE/IFIP DSN). Non-namespaced `/proc` and `/sys` leak host-global state, enabling cheap co-residence verification and power attacks from inside a container. *Why it matters:* shared-kernel containers offer an in-band co-residency signal with no microarchitectural probing — relevant when the tool places ECS/EKS/container resources.

- **Peeking Behind the Curtains of Serverless Platforms** — Wang, Li, Zhang, Ristenpart, Swift (2018, USENIX ATC). 50,000+ invocations reverse-engineer Lambda/Azure Functions/GCF lifecycle, placement, tenancy, reuse; same-account multi-tenant functions routinely share a VM. *Why it matters:* foundational FaaS co-residency; placement lever is invocation/config, not an AZ parameter.

- **Co-residency Attacks on Containers are Real** — Shringarputale, McDaniel, Butler, La Porta (2020, ACM CCSW). >90% co-residency-detection success on commercial AWS and Azure container-on-VM stacks. *Why it matters:* the container abstraction does not break co-residency reasoning; the same region/AZ fan-out applies to container workloads.

- **⚠️ Repttack: Exploiting Cloud Schedulers to Guide Co-Location Attacks** — corrected authors: **Chongzhou Fang, Han Wang, Najmeh Nazari, Behnam Omidi, Avesta Sasan, Khaled N. Khasawneh, Setareh Rafatirad, Houman Homayoun** (2022, NDSS; DOI 10.14722/ndss.2022.23149; arXiv 2110.00846). Craft scheduler-visible requirements (resource requests, affinity, node features) so the scheduler co-locates you: ~50% with 1 instance, ~80% with 5. *⚠️ Verification flag:* the upstream citation contained a spurious placeholder author and one survey wrongly inserted "Hosein Mohammadi Makrani" — **neither is an author of this paper.** Use the corrected list above. *Why it matters:* placement *hints* (placement groups, affinity, node selectors) are themselves a control surface to template in IaC — fewer instances than blind flooding.

- **Everywhere All at Once: Co-Location Attacks on Public Cloud FaaS** — Zhao, Morrison, Fletcher, Torrellas (2024, ACM ASPLOS; DOI 10.1145/3617232.3624867). On Google Cloud Run: ~100% probability of co-locating with ≥1 victim instance, 61–100% of all victim instances across three datacenters, via cheap large-scale fingerprinting + mass-spawning. *Why it matters:* the clearest modern demonstration of "blanket the footprint to guarantee one-hop reach"; for managed/serverless the lever is scaling/concurrency/config, not explicit AZ choice. (2025 IEEE Micro Top Pick.)

- **Bit of a Close Talker: A Practical Guide to Serverless Cloud Co-Location Attacks** — Shao, Nazari, Omidi, Rafatirad, Khasawneh, Homayoun, Fang (2025 preprint, arXiv 2512.10361; **NDSS 2026** proceedings). Reverse-engineers serverless schedulers; achieves co-location on open-source serverless and on **Azure Functions**; proposes a "Double-Dip scheduler" defense. *Why it matters:* extends scheduler-guided placement to serverless and explicitly to Azure, broadening the evidence base beyond GCP. (Very recent; abstract does *not* claim AWS Lambda co-location.)

### 2.3 Microarchitectural side channels — the exploitation payoff

(Listed roughly by *required placement granularity*, loosest → tightest. This ordering is the load-bearing insight for the tool's verification harness.)

- **Whispers in the Hyper-space: High-speed Covert Channel Attacks in the Cloud** — Wu, Xu, Wang (2012, USENIX Security). Memory-bus-locking via unaligned atomics (locks the DRAM bus host-wide). *Granularity:* **same host** (works across cores and sockets). The workhorse co-residency handshake reused by Varadarajan'15 and Inci'16.

- **DRAMA: Exploiting DRAM Addressing for Cross-CPU Attacks** — Pessl, Gruss, Maurice, Schwarz, Mangard (2016, USENIX Security). Row-buffer hit/miss timing; reverse-engineered DRAM addressing; covert channel up to ~2 Mbps. *Granularity:* **same DRAM / same host**, cross-socket, no shared cache or pages.

- **One Bit Flips, One Cloud Flops: Cross-VM Row Hammer Attacks and Privilege Escalation** — Xiao, Zhang, Zhang, Teodorescu (2016, USENIX Security). Cross-VM Rowhammer bit flips in a victim's memory (PTEs, RSA keys); an *integrity* attack. *Granularity:* **same host DRAM + physical-row adjacency**, bootstrapped via memory deduplication.

- **Last-Level Cache Side-Channel Attacks are Practical** — Liu, Yarom, Ge, Heiser, Lee (2015, IEEE S&P). LLC Prime+Probe with algorithmic eviction-set construction; no shared memory, no same-core requirement. *Granularity:* **shared LLC / same socket.** The most cloud-realistic cache attack.

- **FLUSH+RELOAD: A High Resolution, Low Noise, L3 Cache Side-Channel Attack** — Yarom, Falkner (2014, USENIX Security). High-resolution shared-line attack. *Granularity:* **shared LLC + shared physical pages** (memory dedup/KSM). The shared-page requirement is exactly why clouds disable cross-tenant dedup, making LLC Prime+Probe (above) the cloud-relevant successor.

- **Cross-VM Side Channels and Their Use to Extract Private Keys** — Zhang, Juels, Reiter, Ristenpart (2012, ACM CCS). First practical access-driven cross-VM L1 attack extracting an ElGamal key on Xen SMP. *Granularity:* **same physical core** (per-core L1).

- **Foreshadow: Extracting the Keys to the Intel SGX Kingdom with Transient Out-of-Order Execution** — Van Bulck, Minkin, Weisse, Genkin, Kasikci, Piessens, Silberstein, Wenisch, Yarom, Strackx (2018, USENIX Security). L1TF; Foreshadow-NG (CVE-2018-3646) reads other VMs/hypervisor from L1D. *Granularity:* **same physical core / SMT sibling** (data must be in L1D). Mitigations: L1D flush on VM entry + disable HT.

- **ZombieLoad: Cross-Privilege-Boundary Data Sampling** — Schwarz, Lipp, Moghimi, Van Bulck, Stecklina, Prescher, Gruss (2019, ACM CCS). MDS sampling from line-fill buffers/load ports across the hyperthread sibling. *Granularity:* **same SMT sibling thread.** Mitigation: buffer overwrite on context switch + core scheduling.

- **RIDL: Rogue In-Flight Data Load** — van Schaik, Milburn, Österlund, Frigo, Maisuradze, Razavi, Bos, Giuffrida (2019, IEEE S&P). The flagship MDS companion; leaks in-flight data with no address/page-table assumptions, even from JavaScript. *Granularity:* **same physical core / SMT sibling.**

### 2.4 Detection signals (verifying you placed correctly)

- **HomeAlone: Co-Residency Detection in the Cloud via Side-Channel Analysis** — Zhang, Juels, Oprea, Reiter (2011, IEEE S&P). Inverts the cache channel into a *defensive* detector: friendly VMs silence an L2 region, classify residual activity as a foe. *Why it matters:* rigorous classifier-based methodology with explicit FP/FN; the template for a confidence-quantified verification harness.

- **Detecting Co-Residency with Active Traffic Analysis Techniques** — Bates, Mood, Pletcher, Pruse, Valafar, Butler (2012, ACM CCSW; journal version IJIS 13(2):171–189, 2014). Network-flow watermarking: a co-resident VM stamps a timing watermark on a victim's outbound traffic; ~4 bps, confirmation in <10 s. *Why it matters:* a network-layer co-residency signal needing no shared address space — usable when only a public service is exposed. (Journal version retitled "On detecting co-resident cloud instances using network flow watermarking techniques.")

- **Microarchitectural Minefields: 4K-Aliasing Covert Channel and Multi-Tenant Detection in IaaS Clouds** — Sullivan, Arias, Meade, Jin (2018, NDSS). SMT/same-core detection via the Memory Order Buffer (4K-aliasing); 1.28 Mbps on EC2, 1.49 Mbps on GCE; reliable tenancy detection with 12–14 instance pairs. *Why it matters:* covers the same-core/SMT regime that LLC/bus tests miss, and gives a concrete deployment budget.

### 2.5 One-hop / network-adjacency

- **⚠️ RFC 7113 — Implementation Advice for IPv6 Router Advertisement Guard (RA-Guard)** — Fernando Gont (Feb 2014, IETF, **Informational**, **Updates RFC 6105**). RA-Guard can be evaded by fragmenting/extension-header-stacking forged RAs. **Companion: RFC 6980 — Security Implications of IPv6 Fragmentation with IPv6 Neighbor Discovery**, Gont (Aug 2013, **Standards Track**, **Updates RFC 4861**), which forbids fragmented ND as the fix. *⚠️ Verification flag:* the upstream citation mislabeled RFC 7113 as "Standards-track update to RFC 4861" — that description belongs to **RFC 6980**, not 7113. Corrected above. *Why it matters:* pure same-L2-segment MITM; shows what one switch-hop buys without any host compromise.

- **OpenBSD's IPv6 mbufs Remote Kernel Buffer Overflow (CORE-2007-0219 / CVE-2007-1365 / VU#986425)** — Alfredo Ortega, Core Security (2007). Fragmented ICMPv6 → kernel RCE/panic in `kern/uipc_mbuf2.c`. *Why it matters:* concrete BSD network-stack IPv6-fragmentation RCE; ND/ICMPv6 is on-link, so a one-hop attacker delivers the trigger. (CVSS 10.0.)

- **Analysis of a Windows IPv6 Fragmentation Vulnerability: CVE-2021-24086** — Francisco Falcon, Quarkslab (2021). NULL-deref DoS in `Ipv6pReassembleDatagram` via nested fragments + oversized routing headers; patched Feb 2021. *Why it matters:* the canonical statement that **link-local-only hosts are reachable *only* from the local network** — the cleanest articulation of why one-hop is a strictly larger surface than the Internet-facing one. (Vendor research blog, not peer-reviewed — but accurate primary technical analysis.)

- **Ripple20 — 19 Vulnerabilities in the Treck TCP/IP Stack (CVE-2020-11896/11897/11898/11901; CERT VU#257161)** — Kol, Oberman, Schön, JSOF (2020). RCE/DoS in an embedded stack in hundreds of millions of IoT/ICS/medical/network devices; flagship CVE-2020-11896 is RCE via fragmented IP-in-IP. *Why it matters:* exotic/tunneled/fragmented packets are filtered at boundaries but pass on-segment — proximity converts a "theoretically remote" bug into a practical one against network gear.

- **AMNESIA:33 — 33 Vulnerabilities in Four Open-Source Embedded TCP/IP Stacks (Project Memoria; CERT VU#815128)** — dos Santos, Dashevskyi, Wetzels, Amri, Forescout (2020). Memory-corruption across uIP/picoTCP/FNET/Nut-Net spanning IPv6/ICMP/DNS/mDNS/LLMNR. *Why it matters:* several vectors (mDNS/LLMNR/ND) are link-scoped multicast — exploitable *specifically* one hop away.

- **Route to Bugs: Analyzing the Security of BGP Message Parsing (FRRouting CVE-2022-40302/40318/43681)** — dos Santos, Guiot, Forescout Vedere Labs (2023; Black Hat USA / DEF CON). Malformed BGP OPEN/UPDATE crashes `bgpd`. *Why it matters:* BGP sessions are one-hop with directly connected neighbors; an adjacent/spoofed peer crashes the router control plane.

- **⚠️ Protocol-Aware Firmware Rehosting for Effective Fuzzing of Embedded Network Stacks** — Bley, Scharnowski, Wörner, Schloegel, Holz (2025, **ACM CCS 2025**, DOI 10.1145/3719027.3765125; extended version arXiv 2509.13740; system "Pemu"). Rehosting + protocol-aware fuzzing to find data-plane-reachable parser bugs without hardware. *⚠️ Verification flag:* upstream listed venue as "arXiv preprint" only — it is **peer-reviewed at CCS 2025**; arXiv is the extended version. *Why it matters:* the discovery engine for the one-hop network-gear bug class the tool's threat model targets.

### 2.6 Defenses

- **Eliminating the Hypervisor Attack Surface for a More Secure Cloud (NoHype)** — Szefer, Keller, Lee, Rexford (2011, ACM CCS). Pre-allocate dedicated cores/memory, remove the runtime VMM from the data path. *Relevance:* the "no shared mediator" design later operationalized by AWS Nitro.

- **STEALTHMEM: System-Level Protection Against Cache-Based Side Channel Attacks in the Cloud** — Kim, Peinado, Mainar-Ruiz (2012, USENIX Security). Page-coloring / stealth-line locking so protected data has no observable cache contention. *Relevance:* "live with co-residency, deny the channel."

- **CATalyst: Defeating Last-Level Cache Side Channel Attacks in Cloud Computing** — Liu, Ge, Yarom, McKeen, Rozas, Heiser, Lee (2016, IEEE HPCA). Repurposes Intel CAT way-partitioning into LLC pseudo-locking. *Relevance:* hardware-assisted LLC partitioning; limitation (few ways) feeds the scalability debate.

- **Düppel: Retrofitting Commodity Operating Systems to Mitigate Cache Side Channels in the Cloud** — Zhang, Reiter (2013, ACM CCS). Tenant-side periodic cache cleansing of time-shared L1/L2. *Relevance:* needs no provider cooperation; explicitly does *not* cover SMT/concurrent LLC — pushing attackers toward those channels.

- **Scheduler-based Defenses against Cross-VM Side-channels** — Varadarajan, Ristenpart, Swift (2014, USENIX Security). Minimum-Run-Time (MRT) scheduling collapses Prime+Probe sampling resolution ("soft isolation"). *Relevance:* devalues same-core co-location by denying fine interleaving.

- **Nomad: Mitigating Arbitrary Cloud Side Channels via Provider-Assisted Migration** — Moon, Sekar, Reiter (2015, ACM CCS; NSA Best Scientific Cybersecurity Paper 2016). Treats co-residency *duration* as a leakage budget; migrates VMs before the budget is spent. *Relevance:* a vector-agnostic defense that caps the value of any single placement success.

- **Co-Location-Resistant Clouds** — Azar, Kamara, Menache, Raykova, Shepherd (2014, ACM CCSW; IACR ePrint 2014/713). Formalizes secure placement as online vector-bin-packing under a co-location-probability bound. *Relevance:* the provider-side knob trading packing efficiency for co-location resistance.

- **Last-Level Cache Side-Channel Attacks Are Feasible in the Modern Public Cloud** — Zhao, Morrison, Fletcher, Torrellas (2024, ACM ASPLOS; DOI 10.1145/3620665.3640403). Companion to "Everywhere All at Once": on Cloud Run, after co-location, extracts a median 81% of an ECDSA nonce in ~19 s despite noise and FaaS time limits. Retrospective: **⚠️ "From Colocation to Exfiltration: Practical Cache Side-Channel Attacks in the Modern Public Cloud"** (IEEE Micro 45(4):95–102, 2025, DOI 10.1109/MM.2025.3574715) — upstream truncated this title. *Relevance:* the decisive "co-residency still works in 2024" data point; prompted a Google critical bug and an AWS EC2 Security Design white-paper update (Feb 2024).

**Not in the canon but on-topic (cite if you add slots):** *Breaking Isolation: Last-Level Cache Side-Channel Attacks on AWS Nitro Enclaves* — Rammouz & Do Le Quoc (SysTEX ~2025/26, DOI 10.1145/3805690.3805729): a parent EC2 VM and its Nitro Enclave **share the LLC** — the most direct "does it still work on Nitro" point. *Firecracker* — Agache et al. (NSDI 2020) for microVM isolation. *CEASER* — Qureshi (MICRO 2018) for cache randomization (later iteratively broken/strengthened — durability open). The **Capital One / IMDSv1 SSRF** case (2019) is the canonical real-world link-local (169.254.169.254) example, documented via DOJ/AWS sources, not an academic paper.

---

## 3. Co-Residency Signals & How Placement Maps to Them

The core mapping the tool's verification harness is built around. **Tighter granularity = harder to place into, higher payoff.**

| Placement granularity (what you achieved) | Attack(s) it enables | Confirming detection signal | Required preconditions / notes |
|---|---|---|---|
| **Same region / AZ only** (network-adjacent, *not* same host) | One-hop network attacks (§4); cross-VM side channels *not yet* available | Low inter-VM RTT vs cross-AZ; internal-IP/topology proximity; traceroute hop inference (defeats VPC hiding); network-flow watermarking (Bates'12) | The **one-hop** tier — see §4. Confirms proximity, *not* host sharing. |
| **Same host / DRAM / memory bus** | Memory-bus covert channel (Whispers'12); DRAM row-buffer channel (DRAMA'16, ~2 Mbps); cross-VM Rowhammer bit-flips (Xiao'16, *integrity*) | **Memory-bus locking** (unaligned atomics → host-wide DRAM stall): the hardware-agnostic gold-standard handshake (Varadarajan'15). DRAM row-buffer conflict timing. ContainerLeaks non-namespaced procfs/sysfs (containers). | Works across cores *and* sockets; no shared cache/pages needed. Rowhammer additionally needs row adjacency + (historically) dedup. |
| **Same socket / shared LLC** | LLC Prime+Probe (Liu'15); bulk RSA/ECDSA key recovery (CHES'16, ASPLOS'24); FLUSH+RELOAD *if* pages shared | LLC Prime+Probe contention as activity detector; cooperative LLC covert channel; non-cooperative LLC profiling (Inci'16). HomeAlone cooperative cache-silencing (defender side). | No shared memory, no same-core needed. FLUSH+RELOAD additionally needs shared physical pages (dedup) — usually disabled cross-tenant. Requires eviction-set construction (reverse-engineered slice hash). |
| **Same physical core** | L1/L1-i Prime+Probe (Zhang'12); Foreshadow/L1TF reading other VMs from L1D (2018) | L1 Prime+Probe with frequent preemption; co-scheduling on same core. | Attacker VCPU must be scheduled on the victim's core; defeated by MRT scheduling (Varadarajan'14) and L1D flush on VM entry. |
| **Same SMT sibling thread** | MDS: ZombieLoad (CCS'19), RIDL (S&P'19) — in-flight buffer (LFB/load-port) sampling; finest, highest-value | 4K-aliasing / Memory-Order-Buffer timing (Sullivan'18, 1.28–1.49 Mbps); SMT-sibling co-scheduling confirmation | Buffers shared per physical core across hyperthreads. Defeated by disabling SMT or "core scheduling." |

**Harness implication:** a single boolean "are we co-resident?" is insufficient. The tool should report a **granularity vector** — `{same_az, same_host, same_socket, same_core, same_smt_sibling}` — because each unlocks a different attack class, and the memory-bus test (same-host) is the robust floor while the MOB/4K-aliasing test (same-SMT) is the ceiling.

---

## 4. The One-Hop Threat Model

**Why network-adjacency matters even without host co-residency.** Three structural reasons make "one hop away on the same L2 segment / subnet / VPC / AZ" a meaningfully larger attack surface than the Internet-facing surface:

1. **Many critical protocols are link-scoped by design.** IPv6 Neighbor Discovery, Router Advertisements, link-local `fe80::` traffic, mDNS, LLMNR, and ARP are reachable *only* from the same L2 segment. An attacker one hop away sees an attack surface an Internet-distant attacker cannot reach at all. CVE-2021-24086's analysis states this explicitly: hosts with only link-local IPv6 are reachable **only from the local network**.

2. **Exotic / fragmented / tunneled packets pass on-segment but are filtered at boundaries.** The triggers for embedded-stack memory corruption (Ripple20's fragmented IP-in-IP, AMNESIA:33's malformed IPv6/ICMP, the OpenBSD fragmented-ICMPv6 mbuf overflow) are routinely dropped by border filtering, uRPF, and fragment policies — but flow freely on the local link. **Proximity converts a theoretically-remote bug into a practically-exploitable one.**

3. **Adjacency buys interception + delivery + confirmation.** A one-hop position grants traffic MITM (rogue RA / NDP / ARP spoofing — the IPv6 analogue of ARP poisoning, RFC 7113/6980 territory), direct malformed-packet delivery to a host or appliance NIC, routing/peering adjacency to crash router daemons (FRRouting BGP CVEs), and the network-level co-residency signals (RTT, internal-IP proximity, hop count) that *confirm* proximity — all without first compromising the target or sharing its core.

**Concrete examples with verified CVEs:**

- **IPv6 fragmentation / extension-header evasion of L2 protection** — RFC 7113 (RA-Guard bypass via fragmentation/EH chaining); RFC 6980 forbids fragmented ND as the countermeasure. *On-link MITM, no host compromise.*
- **OpenBSD BSD network stack RCE** — CVE-2007-1365 (CORE-2007-0219, VU#986425): fragmented ICMPv6 → kernel mbuf overflow → code execution/panic. *Network-adjacent, full RCE.*
- **Windows IPv6 stack DoS** — CVE-2021-24086: nested IPv6 fragments + oversized routing header → NULL-deref BSoD; link-local-only hosts attackable *only* from the local segment.
- **Embedded / network-gear stacks** — Ripple20 (CVE-2020-11896 et al., Treck stack, IP-in-IP RCE); AMNESIA:33 (uIP/picoTCP/FNET/Nut-Net; link-scoped mDNS/LLMNR/ND vectors).
- **Router control plane** — FRRouting CVE-2022-40302 / -40318 / -43681: malformed BGP OPEN/UPDATE from an adjacent peer crashes `bgpd`.

**For the tool:** the one-hop model means the placement matrix should enumerate not just *same-host* targets but *same-subnet/same-AZ* placements, and the reachability harness should test L2/link-local reachability (ND, RA, mDNS, link-local services) between own-account instances — because that is the surface where the BSD/IPv6/network-gear bug class lives. The firmware-rehosting/fuzzing line (Bley et al., CCS 2025, "Pemu") is the upstream discovery engine for new bugs in this class.

---

## 5. Does It Still Work? (Current-State Assessment)

Honest summary: **yes, but the cost and the granularity you can reliably achieve have shifted, and the strongest 2023–2025 evidence is on FaaS/containers, not freshly on Nitro/Azure IaaS.**

- **AWS Nitro (EC2):** Nitro offloads virtualization to dedicated cards and shrinks the hypervisor attack surface, but does **not** eliminate shared-LLC leakage once co-located. The AWS Nitro white paper concedes some instance sizes share LLC lines non-simultaneously; after ASPLOS 2024 AWS updated its EC2 Security Design white paper (Feb 2024) on LLC side channels. Tenant-selectable hard isolation (**Dedicated Hosts/Instances, full-socket/metal sizes, Nitro Enclaves**) removes sharing; tenant-selectable *proximity* features (cluster placement groups, capacity reservations, AZ pinning) can *shrink the attacker's search space*. The Nitro Enclave SysTEX result shows a parent VM and its enclave share the LLC — confidential computing ≠ side-channel-free. **A rigorous 2023–2025 open re-measurement of co-residency on Nitro EC2 is thin** — treat "still works on current IaaS" as plausible-by-extrapolation, not freshly demonstrated.
- **Azure:** Hyper-V / Azure Boost narrow the hypervisor surface similarly; logical-zone-to-physical mapping is randomized per subscription. "Bit of a Close Talker" (NDSS 2026) demonstrates **Azure Functions** co-location, the freshest Azure-specific datapoint.
- **GCP:** The strongest modern result — "Everywhere All at Once" + the LLC ASPLOS paper — is on **Google Cloud Run**: ~100% co-location with ≥1 victim, 61–100% fleet coverage, ~81% ECDSA nonce bits in ~19 s. **It still works, at scale, cheaply, on current-gen serverless.**
- **Containers (EKS/AKS/ECS-on-VM):** "Co-residency Attacks on Containers are Real" (2020) reported >90% detection; ContainerLeaks shows shared-kernel containers leak host state via non-namespaced procfs/sysfs. Shared-kernel isolation is weaker for the *confirm* step than VM isolation.
- **Serverless / FaaS:** The most active modern frontier (Cloud Run, Azure Functions, open-source). Placement is an emergent function of scaling/concurrency/config — version-dependent and not contractually stable, so any specific strategy can decay after an autoscaler change.

**Defenses that changed the game:** disabling cross-tenant **memory deduplication** (killed FLUSH+RELOAD's shared-page requirement and easy cross-VM Rowhammer); **L1D flush on VM entry + disabling SMT / core scheduling** (neutralized cross-VM Foreshadow and MDS); **VPC + opaque internal addressing** (killed classic cartography); **MRT/soft-isolation scheduling** (Varadarajan'14) and **migration budgets** (Nomad). **What they did *not* close:** shared-LLC Prime+Probe once co-located (no shared memory needed), DRAM/memory-bus channels (same-host suffices), and newer interconnect/branch-predictor channels — e.g. the 2025 **VMScape** Spectre-BTI cross-VM class (CVE-2025-40300) shows cross-VM transient-execution leakage is *not* closed even with current defenses.

---

## 6. Tooling Implications (OpenTofu Placement Tool)

### 6.1 The placement matrix to enumerate

The systematic fan-out loop across all three clouds:

1. **Enumerate regions** including opt-in regions. AWS: `aws ec2 describe-regions --all-regions`. Azure: `az account list-locations`. GCP: `gcloud compute regions list`.
2. **Per region, enumerate AZs by physical ID.** The single most important correctness point: **AWS maps AZ *names* (`us-east-1a`) randomly to physical AZs *per account*; only the AZ *ID* (`use1-az1`) is stable and identical across accounts.** Use `aws ec2 describe-availability-zones [--all-availability-zones]` → `ZoneName`, `ZoneId`, `ZoneType` (standard / `local-zone` / `wavelength-zone`), `OptInStatus`, `NetworkBorderGroup`. Azure: recover the per-subscription logical→physical mapping via the ARM `physicalZone` field. GCP: `gcloud compute zones list` (no per-account name randomization).
3. **Per (AZ × instance/resource type), enumerate offerings and quota:** `aws ec2 describe-instance-type-offerings --location-type availability-zone-id` (note: by AZ-ID), plus `describe-instance-types` for capabilities.
4. **Consult capacity signals** (§6.3).
5. **Enumerate finer placement knobs:** placement groups (cluster / spread / partition — spread max 7 instances per AZ; up to 7 partitions per AZ), capacity reservations (per-AZ), Dedicated Hosts/Instances (the *inverse* of co-residency — single-tenant). Caveats: capacity reservations do *not* reserve capacity inside a partition placement group; partition groups are unsupported on Dedicated Hosts. GCP: sole-tenant nodes, compute placement policies (compact/spread), reservations.

So the matrix is **region × AZ-ID × instance/resource-type × placement-group/affinity × launch-timing**, and the meaningful AZ axis is the **physical ID**, not the name. Subnets bind 1:1 to a single AZ, so **subnet-to-AZ-ID binding is the actual placement lever** in a VPC.

### 6.2 Terraform / OpenTofu fan-out patterns and their hard limitations

- **Provider aliases (canonical multi-region):** one region-scoped aliased provider per region; point resources/modules at them via `provider`/`providers`. You must declare **every alias statically**.
- **The hard limitation (stock Terraform):** providers are configured at **plan time, before any computed value is known**, so you **cannot generate provider blocks from a computed `for_each`**. A module containing its own provider block "is not compatible with `for_each`, `count`, and `depends_on`" — it raises *"Module cannot be used with count because it contains a nested provider configuration."* This is the central constraint the tool must design around.
- **OpenTofu 1.9 (Jan 2025) `provider for_each`:** breaks part of this — a provider block can `for_each` over a **static (plan-time-known)** map to mint one instance per region/account, referenced as `aws.by_region[each.key]`, with resources using a `providers` map. **Constraints:** the provider `for_each` value must be plan-time-known (still *not* a computed resource attribute), the provider must be aliased, and the resource's `for_each` must not be the *exact same expression* as the provider's (so instances outlive resources on destroy). **This is the single biggest recent practitioner change for true region/AZ fan-out and is not in stock Terraform** — a strong reason to standardize the tool on OpenTofu ≥ 1.9.
- **Within a static provider, fan out over the AZ × type matrix:** `data.aws_availability_zones` (with `state=available` and an opt-in-status filter to drop Local/Wavelength zones) discovers AZs at plan time; build `setproduct(azs, instance_types)` and `for_each` resources over it.
- **The escape hatch for the fully dynamic / many-account case (works in stock Terraform):** **codegen** — a wrapper script loops regions/accounts and emits one static provider block + module call per combination, then runs `tofu`. Or use **CloudFormation StackSets** (service-managed via Organizations) to fan a stack across many accounts/regions natively. Plan for the tool to *generate HCL*, not rely solely on runtime iteration.

### 6.3 Where official APIs under-expose placement (and what to recover)

- **Capacity is a black box.** The closest programmatic capacity probe is **AWS Spot Placement Score** (`aws ec2 get-spot-placement-scores`): a 1–10 score per Region, or per AZ keyed by `AvailabilityZoneId` when `SingleAvailabilityZone=true`; requires ≥3 instance types (or attribute-based selection) or the score is artificially low. Otherwise capacity is revealed only **reactively** via `InsufficientInstanceCapacity` on launch and Spot interruption/rebalance signals. There is *no* first-class "is on-demand capacity for type X in AZ-ID Y available right now" API.
- **AZ-ID placement was historically a *derived* signal.** EC2 APIs let you manage resources by AZ *name* only; you had to call `describe-availability-zones` and translate name→ID yourself. AWS only added native AZ-ID parameters across EC2 APIs (instances, volumes, subnets, fleets, capacity reservations) on **2025-12-18** — before that, physical-AZ placement was a recovered/derived signal, and **legacy IaC/state may still be name-based and physically inconsistent across accounts.** The tool should normalize everything to AZ-ID.
- **Physical placement state the SDK won't tell you is recovered from the hardware.** Cartography (Ristenpart'09) inferred AZ/type from internal-IP topology; VPC closed that, after which researchers recover co-residency via **microarchitectural side channels** (LLC contention, memory-bus locking) instead of API/network signals. For managed/serverless resources there is **no AZ/host placement parameter at all** — placement is an emergent function of concurrency/memory/burst config (Cloud Run; "Everywhere All at Once").

### 6.4 What a co-residency *verification* harness needs to measure

Emit a **granularity vector** (§3), not a boolean, using a layered battery of own-account-only probes:

- **Same-host floor (most robust):** memory-bus-locking test (unaligned-atomic sender; bandwidth/latency-measuring receiver). Works regardless of shared core/socket/LLC and survives VPC and multi-package hosts — make it the baseline.
- **Same-socket/LLC:** LLC Prime+Probe contention (cooperative covert channel when you control both endpoints; profiling otherwise). Requires eviction-set construction against the (often undocumented) slice-selection hash for the actual host CPU.
- **Same-core / SMT sibling:** 4K-aliasing / Memory-Order-Buffer timing (Sullivan'18) for the SMT regime that LLC/bus tests miss.
- **Network/one-hop tier:** RTT correlation (discard the first "warm-up" probe; median of many), internal-IP/Dom0 proximity where applicable, traceroute hop inference; flow-watermarking when only a public service is exposed.
- **Statistical rigor (copy Varadarajan'15 / HomeAlone):** take many samples (≥10 per measurement); **alternate signal-on vs. baseline-off**; require **both mean *and* median** slowdown ratios to exceed a **per-hardware-tuned** threshold (their tuned values: ~2× for EC2/GCE, ~1.5× for Intel Azure/AMD); validate one channel against an independent ground-truth channel; **report explicit FP/FN rates.** Note pairwise testing is **O(n²)** across launched instances — design for parallel tests with controlled cross-test interference.

---

## 7. Open Problems & Risks

**Research gaps:**
- **Fresh IaaS re-measurement.** The strongest 2023–2025 results target FaaS/containers; a rigorous open re-measurement of co-residency on **Nitro EC2 / Azure Hyper-V/Boost / GCE VMs** is thin. The tool could *produce* this data on own accounts.
- **Placement opacity & churn.** Providers silently retune placement/scheduling; any single launch strategy decays, so reproducibility and longevity are unclear.
- **Granularity verification under randomized placement, live migration, and large socket counts** — distinguishing same-SMT vs same-core vs same-LLC vs same-DRAM reliably remains hard; most tests confirm only "shares *some* resource."
- **Capacity remains a coarse black box** (Spot score 1–10, reactive `InsufficientInstanceCapacity`).
- **IaC dynamism gap:** stock Terraform can't iterate providers from computed values; OpenTofu 1.9 only partially solves it (plan-time-known + aliased). Truly data-driven cross-account fan-out still needs codegen/StackSets.
- **Defense durability:** confidential-computing TEEs (SEV-SNP, TDX, Nitro Enclaves) protect from the operator but **do not close microarchitectural side channels**; cache randomization (CEASER→CEASER-S) was iteratively broken; new channels (interconnect, DRAM row-buffer, VMScape Spectre-BTI / CVE-2025-40300) keep outrunning point defenses.
- **One-hop measurement in overlay clouds:** classic L2 ARP/NDP spoofing is generally suppressed in public-cloud underlays, but RTT/topology signals and shared underlay may persist — under-measured; whether link-local/metadata threats generalize to genuinely network-adjacent (vs on-host SSRF) attackers is open.

**Ethical / operational guardrails (non-negotiable):**
- **Own-account, own-tenant targets only.** Every co-residency, side-channel, and one-hop reachability probe must run between resources the operator owns and controls. **Never target third-party tenants, victims, or accounts you do not own** — that is the line between research and unauthorized access (and crosses CFAA-equivalent statutes worldwide; recall the Capital One case as the real-world cautionary anchor).
- **No exfiltration of real secrets.** Validate channels with synthetic, operator-planted markers (the disk/cache/bus "ground-truth" pattern), not live keys belonging to anyone — including other tenants who happen to be co-resident.
- **Respect provider terms and disclose responsibly.** The ASPLOS 2024 work prompted vendor responses (Google critical bug, AWS white-paper update) precisely because it was disclosed responsibly. If the tool incidentally surfaces a provider-side placement or isolation flaw, route it through coordinated disclosure.
- **Cost and blast-radius controls.** Mass instance fan-out across all regions/AZs/types can be expensive and can trip provider abuse heuristics; rate-limit, budget-cap, and tear down (honoring the OpenTofu `provider for_each` destroy-ordering constraint so providers outlive their resources).
- **Containment.** Keep the network-gear/IPv6 one-hop fuzzing (Pemu-style) in isolated own-account labs; malformed-packet and ND/RA-spoofing tests must not leak onto shared segments where another tenant could be affected.
