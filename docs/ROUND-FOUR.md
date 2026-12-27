# Round-four v4.22.0 publication optimisation campaign

Date: 26–27 December 2026 UTC. Officially published Nift v4.22.0 binary; controlled v4.21.0 baseline on the same host and snapshot; Nift core unchanged.

## Provenance and environment

- Official GitHub release: <https://github.com/nift-dev/nift/releases/tag/v4.22.0> (published 2026-12-26T18:11:56Z).
- Annotated tag object `82a30bb34a7873063f24adfdeca061bfe9a7ff97` -> release commit `fb45607e4e402bb405615f393f30b00a02fb6f27`; v4.21 baseline tag object `51c1ae1d108e765f7e4622263d8e318dabd32517` -> `adce4c27ecf288fc12db2bd703cef23657564d91`.
- Official v4.22 Linux archive SHA-256 `5b64df15db4c0ba75e2159349fb581966c45512a4269b7f85fb9d371146c0968`; extracted executable SHA-256 `3e890ff16455873af590fdd774615d02642ab04fb7233887c93ab103f69d8f47`, reports `Nift v4.22.0`. v4.21 executable SHA-256 `38185e851a7f775480e900e30ec528f750cece7f89e18b3ad62635ae338a9795`, reports `Nift v4.21.0`.
- Distribution: GitHub release assets were checksum-verified; package-manager (Chocolatey/Homebrew/Snap) propagation was not evaluated or verified in this campaign.
- Host: fresh Sydney Linode `g6-standard-6`, 6 vCPU / 16 GiB / 315 GiB ext4 (20,775,168 inodes), Ubuntu 24.04.5, kernel 6.8.0-155-generic; Python 3.12.3, Go 1.22.2, SQLite 3.45.1. `build-threads: 4`; Go prepare `--workers 6`; raw snapshot archive SHA-256 `d48dee823f2a58874751fe8c3e4a29f18207ff6544b9419479df384ef86e40db` (7,204,791 records; 7,204,807 tracked pages).
- All full-corpus measurements are on the same 7.2M snapshot and host; historical round-three numbers from v4.21 on the earlier Linode are referenced only as context. v4.21 and v4.22 full builds were both rebuilt and measured here on both migrations; v4.22 global/targeted/complete/add-delete workloads were measured on both migrations here, while v4.21 global/complete/add-delete controls were rerun for agent only (faithful v4.21 controls are limited to the same-host full build and cold phases; complete/global/add-delete were not rerun after the stage adopted v4.22 batch-tracking metadata).

## Controlled full builds and template VM

| Build | Agent wall | Agent max RSS | Agent cgroup anon peak | Faithful wall | Faithful max RSS | Faithful cgroup anon peak |
|---|---:|---:|---:|---:|---:|---:|
| v4.21.0 legacy | 32.54 min | 4.62 GiB | 4.61 GiB | 44.01 min | 8.55 GiB | 8.53 GiB |
| v4.22.0 legacy | 32.28 min | 4.68 GiB | 4.66 GiB | 41.30 min | 7.93 GiB | 7.91 GiB |
| v4.22.0 VM require | 21.88 min | 4.34 GiB | 4.33 GiB | 27.69 min | 7.93 GiB | 7.92 GiB |

VM full-build time reduction vs v4.21 legacy: **32.8% agent / 37.1% faithful** (1.49× / 1.59× throughput), while agent v4.22 legacy is within 0.8% of v4.21 (faithful legacy is 6.2% faster). `NIFT_VM_TEMPLATES=require` succeeded on the complete 7,204,807-page projects, proving full admission; all three full output manifests are byte-identical within each migration (7,204,956 files; SHA-256 `b0431fae1d961f8a5aa20f4a1d32cc8330b922e053ab5dc1ba33f14282b94626` agent, `b1343f8b56a48da6725b5385e637a768080075084337927575ed1a6b1e00adb9` faithful).

### Full publication phases (cold staging; same host/snapshot)

| Phase | Agent wall | Agent max RSS | Faithful wall | Faithful max RSS |
|---|---:|---:|---:|---:|
| Go prepare (7.2M contexts/tracked/routes/search JSONL) | 12.28 min | 1.16 GiB | 8.87 min | 1.10 GiB |
| Search SQLite/FTS build | 6.15 min | 240.8 MiB | 6.50 min | 245.6 MiB |
| Sitemap generation | 24.9 s | 21.8 MiB | 35.4 s | 24.6 MiB |
| Sum: prepare + search + sitemap + Nift full | 40.72 min | — | 43.65 min | — |
| Sum with v4.21 legacy Nift full (historical control) | 51.38 min | — | 59.97 min | — |

The sum is a stage accounting of the cold pipeline, not a single wall-clock run; prepare metadata includes context JSON, tracked/routes/search-source writing, while Nift generation is measured separately. Search index construction and Go preparation remain the largest non-Nift stages.

### Renderer × incremental-mode screening (50,000 genuine records, each migration)

| Config | Agent full | Agent first/settled/status/dirty1 | Agent targeted | Faithful full | Faithful first/settled/status/dirty1 | Faithful targeted | Output equal |
|---|---:|---:|---:|---:|---:|---:|---|
| legacy + modified | 8.94 s | 0.139 s / 0.089 s / 0.086 s / 0.129 s | 7.6 ms | 13.4 s | 0.232 s / 2.54 s / 0.143 s / 0.232 s | 10.8 ms | PASS |
| legacy + hash | 15.0 s | 3.42 s / 3.63 s / 4.71 s / 3.18 s | 32.1 ms | 19.9 s | 3.27 s / 2.98 s / 3.06 s / 2.91 s | 7.6 ms | PASS |
| legacy + hybrid | 16.0 s | 3.22 s / 2.95 s / 2.88 s / 2.99 s | 36.5 ms | 19.1 s | 3.54 s / 3.77 s / 3.06 s / 3.25 s | 8.0 ms | PASS |
| legacy + hybrid-exp | 14.9 s | 2.99 s / 0.738 s / 0.575 s / 0.735 s | 30.3 ms | 22.8 s | 0.872 s / 0.802 s / 0.748 s / 0.768 s | 8.3 ms | PASS |
| vm + modified | 6.18 s | 0.241 s / 0.131 s / 0.105 s / 0.188 s | 10.8 ms | 7.24 s | 0.135 s / 0.111 s / 0.088 s / 0.125 s | 9.8 ms | PASS |
| vm + hash | 11.5 s | 2.94 s / 2.83 s / 2.85 s / 2.88 s | 32.0 ms | 12.8 s | 3.56 s / 3.47 s / 3.82 s / 3.97 s | 10.9 ms | PASS |
| vm + hybrid | 11.9 s | 3.35 s / 3.02 s / 2.88 s / 3.13 s | 31.0 ms | 13.5 s | 3.31 s / 3.48 s / 3.32 s / 3.35 s | 10.6 ms | PASS |
| vm + hybrid-exp | 15.7 s | 0.983 s / 0.930 s / 0.706 s / 0.946 s | 31.2 ms | 13.2 s | 0.933 s / 0.767 s / 0.738 s / 0.810 s | 13.3 ms | PASS |

Mode conclusions from screening: `modified` is usually fastest for clean local no-op/single-page work but is timestamp-based (it missed a same-size timestamp-preserving edit in feature tests); `hash` and `hybrid` validate content but pay per-page hashing in no-op/dirty checks; `hybrid-exp` reconciles metadata stamps with hashes across timestamp/path changes and in some configurations beat `modified` on settled checks (e.g. faithful legacy hybrid-exp 0.802 s vs modified 2.544 s), while adding metadata; agent legacy hybrid was also faster than hash in this screening, so neither is universally dominated. VM improves full builds and multi-page batches; legacy remains slightly faster for single targeted commands because VM template compilation is paid per process. Output bytes were identical across all eight configurations per migration.

### Thread screening (50,000 genuine records, both migrations)

Agent Go prepare workers (all rc=0): 1=11.8 s, 2=5.23 s, 4=3.63 s, 6=4.43 s.
Agent full build threads — legacy (all rc=0): 1=34.2 s, 2=17.1 s, 4=9.19 s, 6=6.82 s, 8=6.84 s.
Agent full build threads — vm (all rc=0): 1=20.5 s, 2=10.2 s, 4=5.71 s, 6=4.18 s, 8=4.04 s.
Faithful Go prepare workers (all rc=0): 1=10.9 s, 2=4.97 s, 4=3.84 s, 6=4.75 s.
Faithful full build threads — legacy (all rc=0): 1=42.8 s, 2=23.8 s, 4=12.1 s, 6=8.47 s, 8=8.62 s.
Faithful full build threads — vm (all rc=0): 1=24.7 s, 2=12.3 s, 4=6.71 s, 6=4.99 s, 8=4.97 s.
Controlled full-corpus builds used `build-threads: 4`; on the valid 50k screening 6–8 threads was faster for full builds (4 workers was fastest for Go prepare in both modes), so `build-threads: 6` is a reasonable production candidate while 4 remains the conservative controlled default.

## Global incremental operations on the complete 7.2M-page agent corpus

| Operation | v4.21 legacy | v4.22 legacy | v4.22 VM |
|---|---:|---:|---:|
| First incremental after full | 41.8 s | 50.9 s | 11.8 s |
| Second incremental | 42.9 s | 26.0 s | 12.4 s |
| Settled no-op (median of 3) | 28.7 s | 11.7 s | 11.7 s |
| Status | 22.0 s | 10.7 s | 11.3 s |
| 1 dirty page | 35.4 s | 29.1 s | 28.2 s |
| 10 dirty pages | 39.7 s | 19.2 s | 21.5 s |
| 100 dirty pages | 30.9 s | 19.4 s | 20.0 s |
| 1,000 dirty pages | 32.5 s | 23.9 s | 19.3 s |
| Limited template (8 pages) | 23.7 s | 17.8 s | 18.1 s |
| Status after operations | 15.1 s | 23.2 s | 13.3 s |

Faithful full-corpus incremental: v421: not rerun on this host; v422_legacy: first 73.6 s, settled 69.5 s, status 61.6 s, dirty1 70.7 s, dirty1k 84.3 s; v422_vm: first 51.4 s, settled 60.6 s, status 54.1 s, dirty1 77.2 s, dirty1k 78.8 s.

Full invalidation (globally shared head template, 7.2M pages, VM require): agent **25.57 min** vs full VM 21.88 min (**+16.9% timing difference**), output marker present in checked pages, fs_outputs 97217408 vs full build 96555104; faithful **25.82 min** vs full VM 27.69 min (**-6.7% timing difference**), output marker present in checked pages, fs_outputs 136868088 vs full build 136753936. The incremental invalidation path did real full-tree rewriting in both migrations, not a silent no-op; faithful recorded all 7,204,807 files rebuilt, while the agent measurement log omitted the rebuilt count and retained rc=0, marker checks and increased fs_outputs. Its timing relative to `--all` is retained as a remaining core/reconciliation cost.

## Targeted builds (native Nift command, clean process measurement)

| Target | Agent v4.22 legacy | Agent v4.22 VM | Faithful v4.22 legacy | Faithful v4.22 VM |
|---|---:|---:|---:|---:|
| Specimen record | 21.3 ms | 22.5 ms | 6.3 ms | 7.8 ms |
| Index-lot record | 20.0 ms | 22.4 ms | 5.9 ms | 7.3 ms |
| Artefact record | 20.6 ms | 20.4 ms | 6.0 ms | 8.0 ms |
| Complex record | 20.7 ms | 21.5 ms | 6.4 ms | 8.5 ms |
| Index page | 21.0 ms | 21.4 ms | 5.9 ms | 8.3 ms |
Agent clean targeted probes (20 reps; process startup, project open, validation and output included): `/` rc 1 (`not tracking`, because the root page is tracked as `index`, not `/`), `index` 21.0 ms, specimen 21.3 ms, multi-target invocation 30 ms, 10 sequential invocations 0.205 s, cold metadata probe 33 ms vs warm 19 ms, after context edit 21 ms (marker True); VM corresponding specimen 22.5 ms / multi 40 ms.
Faithful clean targeted probes (20 reps; process startup, project open, validation and output included): `/` rc 1 (`not tracking`, because the root page is tracked as `index`, not `/`), `index` 5.9 ms, specimen 6.3 ms, multi-target invocation 33 ms, 10 sequential invocations 0.067 s, cold metadata probe 19 ms vs warm 9 ms, after context edit 8 ms (marker True); VM corresponding specimen 7.8 ms / multi 25 ms.
The Nift-only single-target stage inside complete publication is 9 ms agent / 10 ms faithful legacy (VM 13 ms / 20 ms). The clean standalone targeted command wall adds process startup, project open, validation and output and is 21.3 ms agent / 6.3 ms faithful legacy (VM 22.5 ms / 7.8 ms); the 10–15 ms aspiration is met in the Nift-only stage but not consistently at the standalone command boundary. Standalone command wall is sensitive to host page-cache state (faithful probes ran hot after full-tree manifest validation; agent probes followed session churn), and its remainder is Nift process startup/project open/validation/output rather than migration orchestration or search (the wrapper measured only direct `nift build` subprocesses).

## Complete local publication (5 measured warm repetitions; agent and faithful in table)

| Workload | Agent v4.21 | Agent v4.22 legacy | Agent v4.22 VM | Faithful v4.21 | Faithful v4.22 legacy | Faithful v4.22 VM |
|---|---:|---:|---:|---:|---:|---:|
| Single edit | 0.196 s | 0.074 s | 0.087 s | — | 0.085 s | 0.090 s |
| 10 edits | 0.217 s | 0.090 s | 0.099 s | — | 0.099 s | 0.101 s |
| 100 edits | 0.344 s | 0.227 s | 0.209 s | — | 0.258 s | 0.219 s |
| 1,000 contiguous | 1.45 s | 1.33 s | 1.09 s | — | 1.62 s | 1.20 s |
| 1,000 random | 1.96 s | 1.80 s | 1.49 s | — | 2.15 s | 1.62 s |
| Single revert | 0.187 s | 0.076 s | 0.079 s | — | 0.085 s | 0.091 s |
| 100 batch revert | 0.313 s | 0.213 s | 0.184 s | — | 0.247 s | 0.206 s |
| Search-affecting edit | 0.186 s | 0.080 s | 0.080 s | — | 0.092 s | 0.095 s |

Agent complete single-record publication drops from 0.196 s to 0.074 s (legacy) / 0.087 s (VM); faithful v4.22 is 0.085 s legacy / 0.090 s VM (faithful v4.21 complete publication was not rerun on this host). Ten-record publication is 0.099 s agent / 0.101 s faithful VM; 1,000 contiguous 1.09 s / 1.20 s; 1,000 random 1.49 s / 1.62 s. v4.22 VM wins on 100/1,000/random batches; legacy remains slightly faster for single/10 because VM template compilation is paid per process (Nift-only single-target stage 0.009 s agent legacy vs 0.013 s VM), while VM substantially reduces 100/1,000/random batch build time. Peak process RSS stays ~19.5–20.8 MiB for small edits and ~30 MiB for 1,000 contiguous; random 1,000 ~40–41 MiB (v4.22 index layout).

## Additions and deletions (complete pipeline, all sizes)

| Operation/size | Agent v4.21 baseline | Agent v4.22 baseline scripts | Agent v4.22 integrated legacy | Agent v4.22 integrated VM | Faithful v4.22 integrated legacy | Faithful v4.22 integrated VM |
|---|---:|---:|---:|---:|---:|---:|
| Add 1 | 44.5 s | 49.2 s | 0.196 s | 0.234 s | 0.227 s | 0.218 s |
| Delete 1 | 89.0 s | 84.5 s | 6.14 s | 5.92 s | 9.94 s | 9.77 s |
| Add 10 | — | — | 0.195 s | 0.252 s | 0.208 s | 0.235 s |
| Delete 10 | — | — | 5.95 s | 6.59 s | 10.4 s | 10.3 s |
| Add 100 | — | — | 0.454 s | 0.438 s | 0.471 s | 0.377 s |
| Delete 100 | — | — | 5.70 s | 6.18 s | 11.2 s | 11.9 s |
| Add 1000 | — | — | 2.58 s | 2.24 s | 2.69 s | 2.50 s |
| Delete 1000 | — | — | 6.40 s | 7.43 s | 10.7 s | 11.3 s |

Core v4.22 without migration changes did not remove the old registry/prepare fallbacks (agent v4.22 baseline scripts one-record addition/deletion 49.2 s / 84.5 s; faithful v4.22 baseline 69.4 s / 135.8 s; v4.21 baseline agent 44.5 s / 89.0 s). Baseline rows are one-record runs (n=1–2), so larger sizes are shown as — rather than repeating them. The migration integration applies `nift track --batch` (`ensure`/`remove`), refreshes derived base pages, removes content placeholders and empty content roots, and defers the route-inventory rewrite to one pass plus a batched sitemap updater. Result: agent additions are 0.196 s (one), 0.195 s (10), 0.454 s (100) and 2.58 s (1,000); faithful additions 0.227 s / 2.69 s. Agent deletions range 5.70 s–6.40 s and faithful 9.94 s–11.2 s, largely independent of count: the agent residual is prepare route rewrite 1.93 s plus sitemap scan 3.96 s (faithful 3.77 s + 6.07 s), with tracking/Nift/search sub-second. The expensive Nift full fallback is gone; the residual is migration-side bookkeeping, not Nift. `nift track` alone leaves content placeholders and output artifacts behind; the migration explicitly removes them. Cleanup after 1,000-record mutations took up to 66.2 s agent / 78.7 s faithful across legacy and VM integrated runs (legacy-only maxima 59.0 s agent / 78.7 s faithful), including an observed overlay/cache rebuild spike; steady-state track operations are milliseconds.

## Tracking batch comparison and cross-machine portability

Full registry (7.2M entries) on agent: batch add 100 **26.7 s** (first post-churn cache rebuild spike, 2345168 KiB RSS), batch remove 100 0.052 s, individual 100 adds summed 1.48 s, individual 100 untracks 1.51 s; single batch add/remove 0.016 s/0.015 s. Batch removal leaves content placeholders; migration cleanup handles them.

Full registry (7.2M entries) on faithful: batch add 100 **39.4 s** (first post-churn cache rebuild spike, 4175960 KiB RSS), batch remove 100 0.049 s, individual 100 adds summed 1.50 s, individual 100 untracks 1.57 s; single batch add/remove 0.014 s/0.015 s. Batch removal leaves content placeholders; migration cleanup handles them.

Cross-machine tests used the temporary second Linode (`g6-standard-6`, Sydney): VM projects for all four incremental modes on both migrations (50,000 genuine records) were tar/zstd transferred to a different checkout path. Transfer sizes 31.7–37.0 MB compressed (383–644 MB uncompressed), compression 3–39 s, transfer+extraction 17–43 s. On the receiver: first build after relocation rebuilt 0 pages for all modes with identical output; touch-identical timestamps rebuilt 0 pages for hash/hybrid-exp (and faithful hybrid), 1 page for agent hybrid, and at most 1 page for modified (timestamp sensitivity), with identical outputs; an actual content edit rebuilt 1 page with the marker present for all modes; add/delete through the migration pipeline passed the test script's recorded checks (synthetic output, content-placeholder and FTS removal) for all modes, and retained-project inspection found no content root; the test JSON does not separately encode a sitemap-count assertion. The public-tree digest after add+delete differed from the pre-add baseline by 246 bytes (same file count; rewritten base/sitemap maintenance output), so byte-identical add+delete restoration is not claimed. The corrupted tracked-cache probe used `nift build --all` rather than an incremental/status path (a weaker probe) and reproduced the pre-corruption digest exactly for all modes (`digest_after_corrupt_recovery` equals `digest_after_add_delete`; the raw `corrupt_recovery_equal` flag compares against the older pre-add baseline); the test JSON does not record the receiver hostname, which is documented by campaign state/transfer logs; 50k global-template invalidation rebuilt all 50,016 pages in 6.27 s agent / 7.04 s faithful. `hybrid-exp` retained its metadata-reconciliation advantage across machine/path/timestamp changes while hash and hybrid stayed conservative content-hash modes.

## Memory and storage

Full build peak process RSS: agent v4.21 4.62 GiB, v4.22 legacy 4.68 GiB, v4.22 VM 4.34 GiB; faithful 8.55 GiB → 7.93 GiB → 7.93 GiB. Cgroup anon peaks are retained in evidence; cgroup total peaks include page cache and are reported separately. Project state: 17.7 GB contexts agent / 18.9 GB faithful, search source 4.2 GB / 5.2 GB; tracked registry baseline 540.6 MB agent / 1131.4 MB faithful (add/delete evidence); full public tree 7.2M files. Consolidated host page-cache sizes and screening metadata-growth deltas are not retained as round-four summary metrics and are not claimed here; exact metadata sizes for the mode matrix remain in the raw matrix evidence.

## Correctness and verification

- Full manifests for v4.21 legacy, v4.22 legacy and v4.22 VM are byte-identical on both migrations (7,204,956 public files; same manifest digest per migration).
- Feature/fixture tests passed on both modes: VM require/fallback semantics (unadmitted template refused by `require`, falls back in `fallback`, admitted pages run VM), same-size timestamp-preserving edits detected by hash/hybrid/hybrid-exp (modified misses, documented), template changes, relocation, timestamp churn, corrupt tracked-cache recovery in all modes and corrupt page-info recovery where page-info files existed (hash/hybrid/hybrid-exp), content-root cleanup, external tracked-registry detection, migration add/delete. The agent session suite was rerun with semantic structural comparison after registry compaction; both the original structural failure on tracked.json bytes and the semantic rerun are retained in evidence.
- Interrupted build (50k fixture SIGKILL) and interrupted tracking batch (20k adds killed mid-flight, rollback) recovered to consistent PASS state with baseline digest restored on both modes.
- Full-corpus verification passed on both migrations: incremental verification, fast (routes/tracked/search integrity), parity (75 records, zero missing fields), streaming (7,204,791 routes/search records, 14,409,582 file checks, zero mismatches) — see `investigation/evidence/round-four.json`.
- Cross-machine first-build, touch-identical and edit/restore digests matched in both migrations and all four modes; add/delete pipeline checks passed, but the post-add/delete public-tree digest differed from the pre-add baseline by 246 bytes from rewritten base/sitemap maintenance output (byte-identical add/delete restoration is not claimed); corrupted tracked-cache recovery matched the pre-corruption digest exactly in every mode.

## Remaining bottlenecks and recommended configurations

- **Full publication:** use v4.22 VM (`NIFT_VM_TEMPLATES=require`) with `build-threads: 6` where full-build time dominates (valid 50k screening favoured 6–8 threads; 4 remains the conservative controlled default); VM cuts Nift full build substantially (see full-build table), with lower agent RSS while faithful VM RSS is roughly equal to faithful legacy. Use legacy for single-page targeted commands if lowest latency matters; VM for multi-page/large batches and full builds.
- **Incremental:** modified is usually fastest for clean local iteration but timestamp-based; hash is the conservative correctness default when content hashing is affordable; hybrid-exp is the best experimental cross-machine/relocated option, and hybrid/hash both pay per-page hashing (screening showed hybrid beating hash in several agent/faithful checks rather than being uniformly dominated). Keep cloud/external writes in mind: modified can miss timestamp-preserving edits, and untrusted external context writes still require periodic/full reconciliation; agent default `--max-targeted 1000` (faithful default 20) retains the 1 h age bound and still falls back on shared/config/template changes or external tracked-registry writes.
- **Additions/deletions:** migration pipeline now targets both and avoids Nift full fallback; remaining deletion cost is migration route-inventory + sitemap scanning (6.14 s agent / 9.94 s faithful). Next migration work: incremental route/sitemap indexes or deferred reconciliation; Nift core still shows occasional overlay/cache-rebuild spikes on large tracking mutations and tracking batch overlay effects on subsequent status/targeted opens; document and reproduce before v4.23 changes.
- **Production pilot:** the static read-only migration is now credible for a scoped NHM pilot: complete single-record edits 74 ms agent / 85 ms faithful, 1.09 s / 1.20 s 1,000-record batches, additions 0.196 s agent / 0.227 s faithful, deletions 6.14 s / 9.94 s, full VM builds 32.8% agent / 37.1% faithful faster than v4.21, and verified parity. Still out of scope: live CKAN/Mongo/Elasticsearch replacement, authenticated editing/IIIF/version history, media binaries, deployment/CDN propagation, and long-duration operational monitoring. Do not claim replacement of upstream; recommend a static public mirror + isolated search service with atomic publication and upstream-authoritative data.

## Evidence

- Raw observations, logs, manifests digests, fixtures and verification are retained under `nhm-v422-work/evidence/`; each migration repo carries `docs/ROUND-FOUR.md` and `investigation/evidence/round-four.json`.
- Nift v4.22.0 binary SHA-256 `3e890ff1…`; v4.21.0 `38185e85…`; raw snapshot SHA-256 `d48dee82…`. Nift core was not modified.
