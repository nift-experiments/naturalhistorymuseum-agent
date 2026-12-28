# Round-six Nift v4.24.0 engineering campaign — agent migration

Date: 28–29 December 2026 UTC. Official published Nift v4.24.0 binary; paired v4.23/v4.24 full builds; Nift core unchanged. Raw snapshot unchanged at `d48dee82…` (7,204,791 records; 7,204,807 tracked pages).

## Provenance and hosts

- Official release: <https://github.com/nift-dev/nift/releases/tag/v4.24.0>; archive SHA-256 `704d397fd8b7c1a41c6f0eb39b211e19b94f6b0acac6b208bacb10f297f2e642`; executable SHA-256 `43f8c7767b05923360f1ea9abf7c6754eb75179188ad608fa379af79aa637b92`; `Nift v4.24.0`. v4.23 paired binary executable SHA-256 `0cc22a835dc22474f8b38bbfccf24e72a770856741715495fc9756d45088d2a9`.
- Hosts: Sydney `g6-dedicated-8` (8 dedicated vCPU / 16 GiB, AMD EPYC 7713, 315 GiB) for the faithful full project and v4.24 legacy/VM builds; US-SEA `g8-dedicated-32-8` (8 dedicated vCPU / 32 GiB, AMD EPYC 9845, 323 GiB) for the paired v4.23/v4.24 agent builds, targeted/global/add-delete/cancellation and full recovery; Sydney `g6-standard-8` (8 shared vCPU / 32 GiB, EPYC 7713) for 100k thread scaling and subset cancellation; Sydney `g6-dedicated-4` (4 dedicated vCPU / 8 GiB, EPYC 7642) for 100k matrix/fixtures and 2M RAM baseline; US-WEST `g7-highmem-4` (4 dedicated vCPU / 96 GiB, EPYC 7713) for 1M/2M RAM/cache scaling.
- Plan-limit boundary: larger plans (g6-standard-16, g6-dedicated-16/32, g7-dedicated-32-16, g8-dedicated-32-16, g7-highmem-8) returned HTTP 400 account plan limits; g7/g8 8-vCPU plans were available only in US regions. Exact plan/region/API responses are in `hardware_probe.json`; this is an account boundary, not evidence of universal plan unavailability.
- Measured hosts/filesystems: 7.2M-page projects consume ~7.2M context inodes plus ~7.2M output inodes; holding two prepared migrations or a full output copy on the same filesystem exhausted the ~21M inode allocation. Sequential one-project-per-host work and inode-freeing cancellation were used. This is an operational constraint for 7.2M-file static sites.

## Full builds, preparation and memory

| Stage | Wall | Peak process RSS |
|---|---:|---:|
| Preparation (Go prepare, 8 workers) | 3.77 min | 611.2 MiB |
| Search SQLite/FTS build | 3.48 min | 240.9 MiB |
| Sitemap generation | 17.2 s | 1.00 GiB |
| Nift full build v4.23 VM, 8 threads | 8.09 min | 4.46 GiB |
| Nift full build v4.24 VM, 8 threads | 8.52 min | 3.99 GiB |
| Nift full build v4.24 legacy, 8 threads | 12.62 min | 3.99 GiB |

v4.24 VM peak process RSS was 3.99 GiB vs v4.23 4.46 GiB (cgroup anon 3.94 GiB vs 4.23 GiB); wall changed from 8.09 min to 8.52 min. The v4.24 full-build memory saving is therefore material but far smaller at 7.2M than the ~44% synthetic 5M fixture result; it is not uniformly 44%. Legacy v4.24 produced 7204807 pages at 12.62 min and 3.99 GiB peak RSS (100/100 sample HTML hashes matched VM).

Complete local publication pipeline (prepare + search + sitemap + v4.24 VM build) summed to 16.05 min on this host; these are separate measured phases, not one wall-clock interval.

Hardware comparison (v4.24 VM, 8 threads) for the same migration: agent on g8-dedicated-32-8 (EPYC 9845) 511.2 s / 3.99 GiB versus faithful on g6-dedicated-8 (EPYC 7713) 1007.3 s / 7.39 GiB; earlier 6-shared-vCPU v4.23 baselines were 23.82 min agent / 29.04 min faithful. The newer dedicated CPU and 32 GiB RAM roughly halved agent wall time while the faithful project's larger metadata/templates remained heavier. 2M subset tests (agent, 4 threads) showed EPYC 7713 / 96 GiB holding the prepared working set in cache: 305.3 s full build with 1,112 filesystem inputs vs 392.2 s and 19.8M filesystem inputs on 8 GiB RAM / EPYC 7642; global no-op was 2.5 s vs 1.9 s and dirty builds 5.7–6.4 s vs 4.8–4.9 s, showing RAM-cache benefit for full generation but not for global validation whose working set is metadata-sized.

## Targeted builds (restored)

| Target (command wall median) | v4.24 VM | v4.24 legacy | RSS |
|---|---:|---:|---:|
| Specimen record | 6.83 ms | 6.16 ms | 77.2 MiB |
| Index-lot record | 6.63 ms | 6.07 ms | — |
| Artefact record | 6.76 ms | 6.06 ms | — |
| Complex record | 6.93 ms | 6.62 ms | — |
| Collection page | 6.51 ms | 6.07 ms | — |
| Department/taxonomy page | 6.42 ms | 5.99 ms | — |
| Dataset page | 6.40 ms | 6.01 ms | — |
| Index page (`index`; `/` is not tracked) | 6.59 ms | 6.28 ms | — |
| 10 explicit targets (one invocation) | 9.35 ms | 10.95 ms | — |
| 100 explicit targets (one invocation) | 36.92 ms | 58.48 ms | — |

`nift build /` returns rc=1 with `not tracking` because the root page is tracked as `index`; `nift build index` measured 6.59 ms. v4.24 restores millisecond targeted builds at full 7.2M scale: the paired v4.23 pre-fix agent specimen target measured 1014.67 ms at 988.4 MiB RSS. Source-change targeted rebuild marked and restored output hash identically. Targeted after global incremental, after add/delete and after full cancellation (3.5–3.9 ms) all remained millisecond-scale; metadata access stays partial (~77.2 MiB RSS) rather than materialising the 1.1 GB page-cache.

## Global incremental

| Global workload (7,204,807 pages) | Wall median | Peak process RSS (dirty; no-op) |
|---|---:|---:|
| Settled no-op | 1.77 s | 627.2 MiB |
| Status | 1.74 s | — |
| 1 dirty page | 7.91 s | 2.55 GiB |
| 10 dirty pages | 7.78 s | 2.55 GiB |
| 100 dirty pages | 7.78 s | 2.55 GiB |
| 1,000 dirty pages | 7.85 s | 2.55 GiB |

Settled no-op repetitions: 1.77 s, 1.77 s, 1.77 s. Global dirty builds rebuilt exactly the requested 1/10/100/1,000 pages with markers present. v4.23 historical same-tier comparison: agent no-op 67.5 s / status 40.6 s / dirty 41–46 s; faithful no-op 6.31 s / dirty 41–46 s (g6-standard-6). The v4.24 agent full project on 8 dedicated EPYC 9845 cores now behaves as a fast metadata validation path; faithful remains heavier due to its larger metadata/templates. After full-cancellation recovery, agent settled no-op was 1.87 s, status 1.87 s, dirty 1/10 7.80 s/7.87 s.

## Additions, deletions and snapshot reconciliation

| Complete pipeline operation | Wall median | Prepare | Nift build | Search update | Sitemap update |
|---|---:|---:|---:|---:|---:|
| Update 1 | 0.101 s | 0.003 s | 0.007 s | 0.003 s | — |
| Add 1 | 0.228 s | 0.005 s | 0.013 s | 0.004 s | 0.127 s |
| Delete 1 | 0.227 s | 0.004 s | 0.012 s | 0.004 s | 0.129 s |
| Update 10 | 0.101 s | 0.005 s | 0.009 s | 0.004 s | — |
| Add 10 | 0.252 s | 0.007 s | 0.017 s | 0.004 s | 0.131 s |
| Delete 10 | 0.227 s | 0.006 s | 0.012 s | 0.005 s | 0.129 s |
| Update 100 | 0.152 s | 0.032 s | 0.039 s | 0.010 s | — |
| Add 100 | 0.303 s | 0.025 s | 0.037 s | 0.007 s | 0.133 s |
| Delete 100 | 0.252 s | 0.013 s | 0.014 s | 0.007 s | 0.141 s |
| Update 1000 | 0.705 s | 0.249 s | 0.305 s | 0.056 s | — |
| Add 1000 | 0.858 s | 0.194 s | 0.206 s | 0.045 s | 0.191 s |
| Delete 1000 | 0.605 s | 0.077 s | 0.018 s | 0.029 s | 0.305 s |
| Update 10000 | 6.20 s | 2.56 s | 2.85 s | 0.654 s | — |
| Add 10000 | 9.95 s | 1.71 s | 1.79 s | 0.283 s | 4.75 s |
| Delete 10000 | 7.85 s | 0.660 s | 0.046 s | 0.216 s | 5.92 s |

Mixed snapshot batches passed with exact output-hash restoration and baseline sitemap/facet/meta equality; final baseline check was True. Deletions used genuine existing records and restoration verified output/context hashes, search rows and deterministic sitemap part hashes. Migration-side fixes in v4.24: deterministic mtime=0 gzip in incremental sitemap writes, parallel affected-part reads/writes, coalescing deleted/shrunk parts back into canonical 50k partitions (preserving pre-split filenames), and route-overlay iteration that preserves original order for delete-and-restore entries; the latter two are required for exact hash restoration after large/churned change sets.

## Cancellation and recovery

Full-corpus agent cancellation at ~50%: SIGTERM at 3603735/7204807 pages; 3603727 pages completed, 3601080 remaining; graceful exit 143 after 14.4 s signal-to-exit, cancel peak RSS 3.68 GiB. Resume `nift build` rebuilt 3601080 pages (exactly the remaining set, unnecessary rebuilds 0) in 4.97 min at 6.08 GiB peak RSS; recovered output 7204807/7204807 pages and all 100 sampled pre-cancel HTML hashes matched. Metadata bytes: 549.7 MB before → 1.79 GB after cancel → 2.04 GB after resume.

Subset cancellation (100k genuine records, h8s shared 8-vCPU): agent 10/50/90% signal-to-exit 120.6/245.2/370.6 ms, resume rebuilt exactly remaining pages with 0 unnecessary rebuilds and restored sample hashes; faithful 202.4/337.2/551.8 ms, 0 unnecessary, hashes restored. Metadata grew from 28.6→49.5 MB agent and 58.7→101.6 MB faithful. Abrupt SIGKILL (100k fixture) left `.nift/.unfinished`, recovered through ordinary rebuild, restored marker and baseline hash, and status reported up to date. Graceful SIGTERM preserves completed work and yields zero unnecessary recovery rebuilds; SIGKILL/OOM/power loss retain conservative recovery behavior.

## VM templating, modes and correctness

VM remains the configured project engine (`template-engine: vm-strict`); legacy override produced identical full output hash samples and completed full generation in 12.62 min at 3.99 GiB vs VM 8.52 min at 3.99 GiB. 100k thread scaling on 8 shared vCPUs: agent VM full 47.17 s (1 thread) → 6.73 s (8 threads, 7.0×), faithful VM 45.36 s → 8.25 s (5.5×); 12/16/24/32 threads gave no improvement over 8 (6.9–8.8 s), showing coordination/I/O saturation beyond 8 cores. Legacy scaled similarly but remained ~1.5–1.7× slower than VM on full builds. Incremental-mode matrix on 100k (both renderers × modified/hash/hybrid) produced identical output digests; modified remained fastest for local no-op/dirty (76–226 ms scale), hybrid middle, hash heaviest.

| Verification suite (7.2M pages) | Result | Errors |
|---|---:|---:|
| incremental | PASS |  |
| fast | PASS | 0 |
| parity | PASS | 0 |
| streaming | PASS | 0 |
| basic | PASS | 0 |

Route sequence/files/search membership checks passed; exact tracked/search registry row order changed only because genuine delete+restore appends restored entries, so post-churn streaming verification used a semantic-set membership mode (order mismatch count retained, membership 0 mismatches) after exact route-sequence and file membership checks. Fixture/feature suites, matrix output digest equivalence, 100k SIGKILL recovery and static accessibility checks (doctype, lang, main, single h1, skip link, aria navigation, viewport, no media elements on 1,000 sampled pages per migration) passed.

Explicit tracking compaction on full 7.2M agent state: 4.57 min at 4.40 GiB peak RSS, valid canonical JSON with 7204817 entries, tracked.json 540.6 MB, overlay None; overlay cycles raised subsequent global no-op to 20.8 s while targeted stayed 7.70 ms. Schedule compaction deliberately in maintenance windows.

## Infrastructure expenditure

Campaign instance compute: 14.4886 instance-hours / **$4.0242** at plan on-demand rates; all instances deleted and GET returned HTTP 404. Receipt: `investigation/evidence/round-six.json` and campaign `out/evidence/cost_receipt.json`.
