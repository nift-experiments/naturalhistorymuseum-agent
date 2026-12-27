# Round-five Nift v4.23.0 engineering campaign — agent migration

Date: 27–28 December 2026 UTC. Official published Nift v4.23.0 binary; paired v4.22/v4.23 50k comparison; Nift core unchanged.

## Provenance and environment

- Official GitHub release: <https://github.com/nift-dev/nift/releases/tag/v4.23.0> (published 2026-12-27T17:55:51Z).
- Official Linux archive `nift-4.23.0-linux-x86_64.tar.gz` SHA-256 `48bc477cf44857c3d6e801afb22d3f0665c19896a8bedc892df5c52f41b205c2`; extracted executable SHA-256 `0cc22a835dc22474f8b38bbfccf24e72a770856741715495fc9756d45088d2a9`; reports `Nift v4.23.0` (release commit `5f36485`). v4.22 paired binary SHA-256 `3e890ff1…`; v4.21 baseline `38185e85…`.
- Raw snapshot archive SHA-256 `d48dee823f2a58874751fe8c3e4a29f18207ff6544b9419479df384ef86e40db`; manifest SHA-256 `287f36aa27bc9f8ce52e78cec9975105ecd44bb7fe3ccd4cbe24579c8b2fbcf8`; 7,204,791 records / 7,204,807 tracked pages. Raw snapshot reused; not reacquired.
- Hosts: fresh Sydney Linode `g6-standard-6` (6 vCPU / 16 GiB / 315 GiB, AMD EPYC 7713 under KVM 2.0 GHz base, Ubuntu 24.04.5, Python 3.12.3, SQLite 3.45.1); project `build-threads: 4` for controlled baseline, Go prepare `--workers 6`, project-level `template-engine: "vm-strict"` for VM measurements; legacy full builds used explicit `NIFT_VM_TEMPLATES=0`; incremental-mode `modified` unless noted.
- Infrastructure boundary: API attempts to add larger shared, dedicated 4/8/16/32-vCPU and g7/g8 high-performance instances returned the account active-service limit (captured probes and create-watch logs; see `hardware_probe.json` in campaign evidence); only g6-standard-4/6 were provisioned. This is an account boundary at campaign time, not evidence of plan-wide unavailability; 8/16/dedicated/faster-generation hardware remains unmeasured. Cross-instance same-plan measurements carry host shared-CPU variance; paired ABBA 50k v4.22/v4.23 measurements isolate software deltas.

## Controlled full-corpus results

| Operation | v4.22 (historical same-plan) | v4.23 (measured) |
|---|---:|---:|
| Data preparation (Go prepare, 6 workers) | 12.28 min | 11.44 min |
| Full Nift build — legacy (4 threads) | 32.28 min | 56.00 min |
| Full Nift build — VM (vm-strict, 4 threads) | 21.88 min | 23.82 min |
| Complete publication pipeline (prepare + search + sitemap + VM full) | 40.72 min | 41.72 min |
| Global settled no-op | 11.7 s | 67.5 s |
| Global status | 11.3 s | 40.6 s |
| Global 1 dirty page | 28.2 s | 103.8 s |
| Global 10 dirty pages | 21.5 s | 80.1 s |
| Clean targeted specimen command | 22.5 ms | 2314.3 ms |
| Complete single-record edit | 0.074 s | 1.41 s |
| Complete 1,000 contiguous edits | — | 2.40 s |
| Complete 1,000 random edits | — | 3.56 s |
| Complete add 1 / 1,000 | 0.196 s / 2.58 s | 1.78 s / 3.62 s |
| Complete delete 1 / 1,000 | 6.14 s / 6.40 s | 1.78 s / 2.03 s |
| Full-build peak process RSS (VM) | 4.34 GiB | 4.69 GiB |
| Tracked registry baseline size | 540.6 MB | 551.5 MB |

Full publication phases on v4.23: prepare 11.44 min at 1.04 GiB process RSS; search SQLite/FTS 6.00 min; sitemaps 27.3 s; VM full build 23.82 min at 4.69 GiB peak RSS / cgroup anon peak 4.68 GiB; legacy full build 56.00 min at 4.68 GiB. Full-corpus verification passed; full page-manifest byte comparison is qualified by host/source timing (agent legacy/VM counts both 7,204,809 and sampled specimen bytes identical, but full hashes differ on non-record pages because the legacy host used an earlier prepare revision; faithful legacy manifest was overwritten by the VM6 build after a race) and is retained as counts/hashes/sample in evidence.

## Global incremental operations

Settled no-op repetitions (v4.23): 65.6 s, 72.1 s, 67.5 s. First/second incremental 133.4 s / 62.6 s; status 40.6 s; status after 35.6 s. Dirty workloads: 1 page 103.8 s, 10 80.1 s, 100 76.1 s, 1,000 147.8 s; limited shared template 108.5 s. Peak process RSS during global validation is retained per observation in summary JSON. The v4.23 fast path is host/project-dependent: faithful improved sharply (settled no-op 6.31 s vs historical 60.6 s; status 6.17 s vs 54.1 s), while the agent project on the measured host regressed (settled no-op 67.5 s vs 11.7 s historical; status 40.6 s vs 11.3 s); per-page absence/dependency checks remain visible in this optional-content project. Post-churn/post-cycle global runs also slowed; no universal speedup claim is made.

## Targeted and complete publication

Clean targeted medians: specimen 2314.3 ms, index-lot 2100.9 ms, artefact 2142.2 ms, complex 2121.0 ms, index 1598.5 ms. `/` is not tracked (root page name is `index`). These are a material regression from v4.22 millisecond targeted commands: modified-mode targets now load the full authoritative page-cache into memory (process RSS 991.0 MiB). On 50k, hybrid targeted RSS was ~11 MB vs ~25 MB modified; the full 7.2M project was not rebuilt in hybrid.

| Complete publication workload | Median wall | Peak process RSS |
|---|---:|---:|
| Single edit | 1.41 s | 989.4 MiB |
| 10 edits | 1.34 s | 989.3 MiB |
| 100 edits | 1.58 s | 989.9 MiB |
| 1,000 contiguous edits | 2.40 s | 991.0 MiB |
| 1,000 random edits | 3.56 s | 991.8 MiB |
| Search-affecting edit | 1.60 s | 989.4 MiB |
| Single revert | 1.53 s | 990.7 MiB |
| 100 batch revert | 1.51 s | 991.1 MiB |

## Batch additions and removals (complete pipeline)

Complete single-record edit here is 1.41 s with 989.4 MiB peak RSS; the Nift targeted-build load dominates the migration stages. Historic v4.22 single-edit values were 0.074 s agent / 0.085 s faithful.

| Operation | Complete wall | Prepare | Nift build | Search update | Sitemap update |
|---|---:|---:|---:|---:|---:|
| Add 1 | 1.78 s | 0.009 s | 1.55 s | 0.008 s | 0.141 s |
| Delete 1 | 1.78 s | 0.009 s | 1.54 s | 0.007 s | 0.129 s |
| Add 10 | 1.69 s | 0.014 s | 1.45 s | 0.008 s | 0.128 s |
| Delete 10 | 1.58 s | 0.011 s | 1.32 s | 0.006 s | 0.138 s |
| Add 100 | 1.86 s | 0.055 s | 1.50 s | 0.015 s | 0.140 s |
| Delete 100 | 1.78 s | 0.028 s | 1.43 s | 0.019 s | 0.173 s |
| Add 1000 | 3.62 s | 0.567 s | 2.13 s | 0.059 s | 0.191 s |
| Delete 1000 | 2.03 s | 0.194 s | 1.26 s | 0.045 s | 0.284 s |
| Add 10000 | 23.0 s | 5.66 s | 7.84 s | 0.435 s | 3.16 s |
| Delete 10000 | 9.87 s | 2.13 s | 1.52 s | 0.441 s | 4.17 s |

### Overlay growth and compaction

Baseline tracked.json 549.6 MB; overlay 0.1 KB; page-cache 1.10 GB; routes.jsonl 730.3 MB. After 5 add/remove cycles of 100 records plus cumulative net additions, cycle wall/stage and size observations are retained in `round-five.json`. Global no-op before/after cycles: 59.3 s → 51.2 s; targeted base before/after: 1.42 s → 2.15 s. Explicit compaction (`NIFT_TRACKING_OVERLAY_MAX_OPS=8` on a 10-entry batch): 6.78 min at 3.89 GiB peak RSS; canonical JSON valid=True, entries=7204807.

Compaction policy: leave the default net-delta overlay in place during ordinary edits; schedule explicit compaction deliberately (after large imports/churn or when canonical/overlay churn exceeds operational budget). Environment thresholds below 8 ops or 4 KiB fall back to built-in defaults. At 7.2M entries explicit compaction is heavy: faithful took 611 s / 6.88 GiB RSS and the agent attempt was OOM-killed after 407 s at 3.89 GiB RSS; budget maintenance windows and memory headroom.

## Incremental modes and template renderer

| Renderer + mode (50k genuine subset) | Full | Settled no-op | Status | Targeted median | Dirty 1 | Output digest |
|---|---:|---:|---:|---:|---:|---:|
| legacy_modified | 11.5 s | 0.096 s | 0.079 s | 26.0 ms | 0.164 s | PASS |
| legacy_hash | 18.9 s | 3.89 s | 3.76 s | 45.2 ms | 3.02 s | PASS |
| legacy_hybrid | 22.4 s | 0.974 s | 1.02 s | 49.9 ms | 1.08 s | PASS |
| vm_modified | 7.10 s | 0.074 s | 0.081 s | 29.6 ms | 0.187 s | PASS |
| vm_hash | 13.4 s | 2.22 s | 2.22 s | 33.6 ms | 2.53 s | PASS |
| vm_hybrid | 13.4 s | 1.000 s | 0.894 s | 41.5 ms | 1.00 s | PASS |

Recommendations: keep `modified` for trusted persistent local checkouts only after accounting for the v4.23 targeted-build page-cache regression; use `hash` where unconditional content hashing is required; trial `hybrid` (mature standard in v4.23; `hybrid-exp` alias) with a full rebuild for cross-machine/agent/CI caches because it reconciles timestamp-only changes without output rebuilds while detecting timestamp-preserving content edits (full 7.2M hybrid unmeasured). VM is project-configured `vm-strict` here; legacy remains a supported fallback for strict compatibility.

## Paired v4.22/v4.23 and hardware scaling


### Thread scaling — vm (50,016 genuine records, one 6-vCPU host)

| Threads | Full | Settled no-op | Single edit | Shared template | Batch add | Batch remove | Peak RSS | CPU util |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 22.6 s | 0.273 s | 0.363 s | 26.4 s | 0.473 s | 0.290 s | 60.1 MiB | 100% |
| 2 | 10.8 s | 0.156 s | 0.271 s | 12.4 s | 0.335 s | 0.362 s | 51.1 MiB | 190% |
| 4 | 6.94 s | 0.100 s | 0.241 s | 6.98 s | 0.404 s | 0.323 s | 47.1 MiB | 364% |
| 6 | 4.60 s | 0.073 s | 0.180 s | 4.67 s | 0.443 s | 0.303 s | 49.3 MiB | 503% |
| 8* | 5.29 s | 0.079 s | 0.234 s | 6.59 s | 0.779 s | 0.630 s | 48.1 MiB | 493% |
| 16* | 6.19 s | 0.081 s | 0.196 s | 7.80 s | 0.452 s | 0.312 s | 52.0 MiB | 475% |

`*` = oversubscribed beyond the six available vCPUs. Dedicated 8/16/32-vCPU and newer-generation CPU plans were not measured because the account active-service limit blocked additional instances (see hardware probe evidence); this is not evidence of general plan unavailability.


### Thread scaling — legacy (50,016 genuine records, one 6-vCPU host)

| Threads | Full | Settled no-op | Single edit | Shared template | Batch add | Batch remove | Peak RSS | CPU util |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 43.5 s | 0.258 s | 0.358 s | 50.7 s | 0.557 s | 0.338 s | 58.4 MiB | 100% |
| 2 | 24.5 s | 0.164 s | 0.281 s | 26.1 s | 0.538 s | 0.358 s | 49.4 MiB | 192% |
| 4 | 13.2 s | 0.097 s | 0.209 s | 13.5 s | 0.616 s | 0.368 s | 45.5 MiB | 373% |
| 6 | 9.26 s | 0.076 s | 0.189 s | 9.12 s | 0.454 s | 0.265 s | 46.1 MiB | 523% |
| 8* | 9.09 s | 0.086 s | 0.242 s | 9.79 s | 0.472 s | 0.333 s | 46.0 MiB | 532% |
| 16* | 8.94 s | 0.074 s | 0.171 s | 8.63 s | 0.596 s | 0.358 s | 50.4 MiB | 539% |

`*` = oversubscribed beyond the six available vCPUs. Dedicated 8/16/32-vCPU and newer-generation CPU plans were not measured because the account active-service limit blocked additional instances (see hardware probe evidence); this is not evidence of general plan unavailability.


## Infrastructure and cost receipt

Four on-demand g6-standard-6 instances (6 vCPU / 16 GiB) ran for 14.3215 instance-hours at $0.144/h = **$2.0623** of campaign instance compute (per-instance: host 3.9598 h / $0.5702, host2 3.9595 h / $0.5702, host3 3.2981 h / $0.4749, host4 3.1041 h / $0.447). Cost is computed from Linode create/delete timestamps at the plan on-demand rate; it excludes shared-account instances owned by other work, tax, storage/transfer overage and support. All four instances were deleted and GET /linode/instances/{id} returned HTTP 404 for each; receipt: `nhm-v423-campaign/out/evidence/cost_receipt.json` and `investigation/evidence/round-five.json`.


## Correctness and verification

| Full-corpus verification suite | Result |
|---|---:|
| incremental | True |
| fast | True |
| parity | True |
| streaming | True |

Fixtures and feature tests: `round5_feature_tests.py`, `round3_fixture_tests.py`, `v422_feature_tests.py` and 50k six-configuration matrix passed; tracking interruption test passed rollback/recovery; route-inventory overlay/sitemap targeted updates and compaction were verified on synthetic and genuine record deletions/re-adds. Raw evidence is retained in `nhm-v423-campaign/evidence/` and `investigation/evidence/round-five.json`.
