# Round-three end-to-end publication campaign

Date: 2026-12-25/26 UTC. Official released Nift v4.21.0 binary; Nift core unchanged.

## Release provenance

- GitHub release: <https://github.com/nift-dev/nift/releases/tag/v4.21.0> (published 2026-12-25T09:14:32Z).
- Annotated tag object: `51c1ae1d108e765f7e4622263d8e318dabd32517` -> release commit `adce4c27ecf288fc12db2bd703cef23657564d91`.
- Official Linux archive SHA-256: `c47bad888549c7c5426ff3e7c97455b6ea32b823be4b1d331d2308b3331bc5e0` (verified against published `SHA256SUMS`, SHA-256 `5af27f23cc4db89aa824a5829b93289da46945046462c8335d8085463b6a03a7`).
- Official Linux executable SHA-256: `38185e851a7f775480e900e30ec528f750cece7f89e18b3ad62635ae338a9795`; reports `Nift v4.21.0`.
- Preserved v4.20.0 baseline binary SHA-256: `5ad21fd3eb4346be7e91ab160e75ee284c76de317036e3c7f96da50ee91a0d31`.
- Distribution status: GitHub release binary assets published and checksum-verified; Chocolatey submitted and pending automated review (not approved/publicly installable); Homebrew and Snap propagation not verified in this campaign.

## Environment and complete project state

- Fresh Sydney Linode `g6-standard-6`: 6 vCPU / 16 GiB / 315 GiB ext4 (20,775,168 inodes), Ubuntu 24.04.5, kernel 6.8.0-155-generic; Python 3.12.3, Go 1.22.2, SQLite 3.45.1.
- Snapshot archive `nhm-raw-r2.tar.zst` SHA-256 `d48dee823f2a58874751fe8c3e4a29f18207ff6544b9419479df384ef86e40db`, 7,204,791 records (6,343,174 specimens / 861,584 index lots / 33 artefacts), zero duplicate IDs.
- Both migrations staged with complete tracked metadata, generated contexts, published output, consolidated page cache, V5 tracked cache and SQLite FTS5 search index. Nift v4.21.0 was released after the exact-final candidate certification; round three downloaded and checksum-verified the published Linux binary and re-verified the same raw archive on the benchmark host.

## Historical v4.20.0 complete baseline staging

| Stage | Agent | Faithful |
|---|---:|---:|
| Preparation (Go, workers=6) | 9.06 min / 1.21 GiB | 7.71 min / 1.13 GiB |
| Released v4.20.0 full build `--all` | 33.00 min / 4.61 GiB | 40.37 min / 8.54 GiB |
| Search index build | 6.44 min | 6.35 min |
| Full sitemap regeneration | 32.82 s | 39.97 s |
| Public files / context files | 7204956 / 7204808 | 7204956 / 7204808 |

Round three did not repeat the full-search/serving/partition suite; only complete publication state and targeted/fallback end-to-end publication were measured.

## Complete local publication workload results

Each workload used genuine record changes and 10 measured warm repetitions per migration (addition/deletion also 10). Restoration after each repetition used an exact snapshot of mutable project state; restoration time is excluded from measured timing. Complete pipeline = Go preparation + exact affected names + Nift build + SQLite/FTS search update + required sitemap maintenance + Python/orchestration. Nift-only timings are separate.

| Workload | Agent median (min–max) | Faithful median (min–max) | Agent peak RSS | Faithful peak RSS | Agent Nift stage | Faithful Nift stage |
|---|---:|---:|---:|---:|---:|---:|
| Single-record edit | 0.186 s (0.176 s–0.518 s) | 0.238 s (0.230 s–0.296 s) | 19.6 MiB | 19.5 MiB | 94 ms | 158 ms |
| 10-record edit | 0.234 s (0.213 s–0.251 s) | 0.258 s (0.254 s–0.277 s) | 19.9 MiB | 19.8 MiB | 114 ms | 170 ms |
| 100-record edit | 0.389 s (0.360 s–0.731 s) | 0.422 s (0.402 s–0.519 s) | 20.9 MiB | 20.9 MiB | 194 ms | 268 ms |
| 1,000-record edit | 1.61 s (1.54 s–1.80 s) | 1.79 s (1.73 s–2.09 s) | 30.7 MiB | 30.3 MiB | 872 ms | 1142 ms |
| 1,000 randomly distributed edits | 2.22 s (2.14 s–4.00 s) | 2.30 s (2.15 s–3.23 s) | 197.9 MiB | 207.5 MiB | 1006 ms | 1218 ms |
| No-change event | 0.175 s (0.169 s–0.202 s) | 0.227 s (0.221 s–0.242 s) | 19.5 MiB | 19.5 MiB | 91 ms | 150 ms |
| Single-record revert | 0.199 s (0.194 s–0.209 s) | 0.242 s (0.234 s–0.255 s) | 19.6 MiB | 19.5 MiB | 106 ms | 168 ms |
| 100-record batch revert | 0.356 s (0.339 s–0.436 s) | 0.401 s (0.390 s–0.811 s) | 20.6 MiB | 20.6 MiB | 191 ms | 260 ms |
| Search-affecting metadata edit | 0.194 s (0.178 s–0.207 s) | 0.244 s (0.232 s–0.255 s) | 19.6 MiB | 19.5 MiB | 100 ms | 158 ms |
| Record addition | 40.40 s (37.52 s–56.04 s) | 61.77 s (57.88 s–69.67 s) | 3.11 GiB | 5.36 GiB | 39978 ms | 61250 ms |
| Record deletion | 79.69 s (75.80 s–85.40 s) | 121.77 s (119.91 s–127.60 s) | 2.88 GiB | 5.57 GiB | 74346 ms | 109922 ms |

All four aspirational latency median targets are met on both migrations: single 0.186 s / 0.238 s (<250 ms), 10 0.234 s / 0.258 s (<500 ms), 100 0.389 s / 0.422 s (<1 s), 1,000 1.61 s / 1.79 s (<2 s); zero correctness regressions and zero Nift core changes.


Peak RSS is GNU time maximum resident set size for the peak individual process/phase across the complete pipeline invocation; sampled process-tree RSS is retained in the raw JSON and is higher for concurrent children. Full tables with min/max/stdev/exploratory p95 are in `investigation/evidence/round-three.json`.

## Stage breakdown (medians)

| Workload | Mode | Go prepare | Nift | Search update | Sitemap update | Orchestration remainder |
|---|---|---:|---:|---:|---:|---:|
| Single-record edit | Agent | 5 ms | 94 ms | 8 ms | — | 77 ms |
| 10-record edit | Agent | 12 ms | 114 ms | 13 ms | — | 94 ms |
| 100-record edit | Agent | 68 ms | 194 ms | 24 ms | — | 92 ms |
| 1,000-record edit | Agent | 488 ms | 872 ms | 128 ms | — | 107 ms |
| 1,000 randomly distributed edits | Agent | 554 ms | 1006 ms | 542 ms | — | 118 ms |
| No-change event | Agent | 5 ms | 91 ms | 8 ms | — | 72 ms |
| Single-record revert | Agent | 5 ms | 106 ms | 8 ms | — | 81 ms |
| 100-record batch revert | Agent | 58 ms | 191 ms | 22 ms | — | 88 ms |
| Search-affecting metadata edit | Agent | 6 ms | 100 ms | 8 ms | — | 80 ms |
| Record addition | Agent | 252 ms | 39978 ms | 10 ms | 76 ms | 82 ms |
| Record deletion | Agent | 4047 ms | 74346 ms | 9 ms | 1135 ms | 76 ms |
| Single-record edit | Faithful | 4 ms | 158 ms | 6 ms | — | 68 ms |
| 10-record edit | Faithful | 9 ms | 170 ms | 9 ms | — | 71 ms |
| 100-record edit | Faithful | 58 ms | 268 ms | 20 ms | — | 74 ms |
| 1,000-record edit | Faithful | 438 ms | 1142 ms | 122 ms | — | 89 ms |
| 1,000 randomly distributed edits | Faithful | 496 ms | 1218 ms | 458 ms | — | 108 ms |
| No-change event | Faithful | 4 ms | 150 ms | 6 ms | — | 65 ms |
| Single-record revert | Faithful | 4 ms | 168 ms | 6 ms | — | 65 ms |
| 100-record batch revert | Faithful | 51 ms | 260 ms | 19 ms | — | 72 ms |
| Search-affecting metadata edit | Faithful | 4 ms | 158 ms | 6 ms | — | 71 ms |
| Record addition | Faithful | 365 ms | 61250 ms | 8 ms | 74 ms | 69 ms |
| Record deletion | Faithful | 9445 ms | 109922 ms | 17 ms | 2290 ms | 88 ms |

## Paired historical v4.20.0 comparison (agent, same host/snapshot)

| Workload | Historical v4.20.0 complete median (3 reps) | Round-three v4.21.0 complete median (10 reps) | Speed-up |
|---|---:|---:|---:|
| No-change event | 13.81 s | 0.175 s | 78.9× |
| Single-record edit | 22.28 s | 0.186 s | 119.6× |
| 10-record edit | 14.34 s | 0.234 s | 61.2× |
| 100-record edit | 14.56 s | 0.389 s | 37.4× |
| 1,000-record edit | 15.23 s | 1.61 s | 9.5× |

Paired faithful v4.20.0 medians: no-change 18.49 s, single 17.35 s, 10 18.67 s, 100 17.37 s, 1,000 20.32 s.


The v4.20.0 paired runs used the preserved v4.20.0 binary and original integration scripts; v4.21.0 includes the released targeted path plus migration-level orchestration/search/sitemap optimisations.

## Sustained editing sessions

| Session | Mode | Events / records | Total wall | Median event | p95 exploratory | Max event | Targeted events | Full fallbacks | Periodic reconciliations | Full-fallback time | Final restore |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| A · Content editing (100 single edits) | Agent | 100 events | 125.85 s | 0.168 s | 0.189 s | 39.18 s | 96 | 4 | 4 | 109.49 s | PASS |
| A · Content editing (100 single edits) | Faithful | 100 events | 4.20 min | 0.228 s | 0.543 s | 58.83 s | 96 | 4 | 4 | 3.82 min | PASS |
| B · Batch editorial (10 batches, 10–100 records) | Agent | 10 events / 550 records | 3.61 s | 0.358 s | 0.522 s | 0.539 s | 10 | 0 | 0 | 0.000 s | PASS |
| B · Batch editorial (10 batches, 10–100 records) | Faithful | 10 events / 550 records | 5.25 s | 0.500 s | 0.827 s | 0.885 s | 10 | 0 | 0 | 0.000 s | PASS |
| C · Mixed maintenance (edits/add/delete/batches) | Agent | 35 events | 3.18 min | 0.173 s | 29.74 s | 73.31 s | 33 | 2 | 1 | 96.06 s | PASS |
| C · Mixed maintenance (edits/add/delete/batches) | Faithful | 35 events | 4.98 min | 0.245 s | 61.28 s | 102.62 s | 33 | 2 | 1 | 159.60 s | PASS |

Batch session per-record median wall time: agent 0.013 s, faithful 0.019 s. Small-n p95 values are exploratory.

## Reconciliation policy comparison (100-event sessions)

| Variant | Mode | Total incl. explicit | Median event | p95 event | Max event | Periodic reconciliations | Full fallbacks | Restored |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Default 20 ops / 3,600 s | Agent | 136.43 s | 0.166 s | 0.615 s | 49.81 s | 4 | 4 | PASS |
| Default 20 ops / 3,600 s | Faithful | 4.57 min | 0.244 s | 0.755 s | 63.60 s | 4 | 4 | PASS |
| Bounded 1,000 ops / 3,600 s | Agent | 17.05 s | 0.161 s | 0.179 s | 0.507 s | 0 | 0 | PASS |
| Bounded 1,000 ops / 3,600 s | Faithful | 25.43 s | 0.243 s | 0.332 s | 0.467 s | 0 | 0 | PASS |
| Time-based 10 s / large op bound | Agent | 39.15 s | 0.164 s | 0.175 s | 22.49 s | 1 | 1 | PASS |
| Time-based 10 s / large op bound | Faithful | 143.40 s | 0.239 s | 0.427 s | 60.97 s | 2 | 2 | PASS |
| No periodic auto + explicit full before publication | Agent | 61.65 s | 0.164 s | 0.172 s | 0.176 s | 0 | 1 | PASS |
| No periodic auto + explicit full before publication | Faithful | 149.33 s | 0.242 s | 0.458 s | 0.623 s | 0 | 1 | PASS |

The conservative 20-operation default remains the baseline. Alternative policies are not declared production-safe: they widen the untrusted-writer inconsistency window. External context edits are missed by targeted auto until forced bounded/full reconciliation (verified in fixture tests). Any production policy must document detection method, trust assumptions, max inconsistency window, crash/recovery and verification boundaries.

## Fallback behaviour and profiling findings

- **Addition remains metadata-scaling fallback:** agent median 40.40 s (37.52 s–56.04 s); Nift stage 39.98 s, peak RSS 3.11 GiB; the new tracked count invalidates the indexed V5 metadata cache, so targeted open falls back to complete metadata loading. Faithful median 61.77 s at 5.36 GiB.
- **Deletion remains full reconciliation:** agent median 79.69 s (75.80 s–85.40 s); Nift full fallback 74.35 s, Go prepare/rewrite 4.05 s, peak RSS 2.88 GiB. Faithful median 121.77 s at 5.57 GiB.
- **Complete-path global controls:** agent status 14.10 s, global no-op 13.24 s, complete incremental edit with fallback 21.73 s; faithful 37.31 s / 37.45 s / 58.78 s.
- **Random index behaviour:** agent 1,000 random targets 2.22 s vs 1.61 s contiguous and 197.9 MiB vs 30.7 MiB peak RSS; faithful 2.30 s vs 1.79 s and 207.5 MiB vs 30.3 MiB. Search update also rises (542 ms vs 128 ms agent; 458 ms vs 122 ms faithful).
- **Startup/orchestration probes:** agent Python startup 25 ms, Go prepare help 3 ms, one-event Python wrapper 42 ms vs direct Go 5 ms; forced Nift target warm 90 ms at 14.9 MiB, cold-cache 0.253 s. Faithful forced target warm 157 ms at 14.8 MiB, cold-cache 0.419 s.
- **Go/search phase profile:** `profile_phases` retains per-stage Go timers (parse, old-context read, build record, context write, finalize) and search timers (connect, read changes, apply rows, facet updates/commit, close). Agent 1,000-record batch: prepare 0.61 s (write contexts 0.375 s, read old contexts 0.086 s), Nift 0.831 s, search 0.232 s (apply rows 0.134 s, facet/commit 0.090 s). Faithful 1,000-record batch: prepare 0.588 s, Nift 1.124 s, but the post-session single-run profile cases showed search commit 5.709 s initially and 1.559 s on rerun versus 0.122 s median search stage in the 10-rep workload; retained as FTS/checkpoint state variance evidence, not substituted for medians.

## Migration-level changes (Nift core unchanged)

- `scripts/incremental.py`: direct compiled Go engine invocation when current (Python wrapper fallback retained), in-process search update, incremental sitemap updater invocation with full fallback, added prompt/phase reporting.
- `scripts/update_search.py`: aggregated facet deltas (net-zero facet changes skipped), unchanged-row fast path, optional phase timers.
- `scripts/update_sitemaps.py`: incremental single-file sitemap additions/deletions with report count validation and automatic canonical full regeneration fallback. Full 7.2M-route sitemap regeneration was ~32.8 s; incremental addition stage median ~0.076 s and deletion scan ~1.1 s on agent.
- `scripts/prepare_go/main.go`: addition names and search-change accounting, optional phase timing instrumentation.
- `scripts/round3_bench.py`, `scripts/round3_fixture_tests.py`, `scripts/round3_interruption_test.py`: reproducible complete-pipeline harness, fixture correctness/negative controls, and interrupted-publication recovery test.

## Correctness and verification

- **Agent:** incremental-verification=PASS, verify-fast=PASS, verify-parity=PASS, verify-streaming=PASS; fixture tests PASS (including targeted update/revert, template/config fallback, addition/deletion, corrupted-metadata recovery, untrusted external writer, licence/media checks and negative controls detecting missing output, stale content, stale search and deleted-record republishing).
- **Faithful:** incremental-verification=PASS, verify-fast=PASS, verify-parity=PASS, verify-streaming=PASS; fixture tests PASS (including targeted update/revert, template/config fallback, addition/deletion, corrupted-metadata recovery, untrusted external writer, licence/media checks and negative controls detecting missing output, stale content, stale search and deleted-record republishing).
- **Interrupted-publication recovery (50,000-record fixture):** both modes observed the unfinished marker and killed Nift mid-build (SIGKILL). Agent recovery 10.23 s / faithful 10.89 s, recovery exit 0 / 0, recovered output marker True / True, status PASS and baseline hash restored True / True.

Verification covers exact route/tracked sequence, context/output membership, sampled raw-field/HTML parity, licence/notice/no-media rules and complete search membership (all 7,204,791 search records compared in streaming verification with zero mismatches). Round-three fixture tests passed on both migrations; full-corpus verification results are in `investigation/evidence/round-three.json`. Shared-template full 7.2M-page regeneration was not executed and remains explicitly unmeasured.

## Reconciliation with earlier targeted-only results and the 10 ms question

Earlier v4.21 reporting included both ~10 ms single-target observations (an earlier development candidate/workload) and exact-final single-run values of 0.192 s agent / 0.397 s faithful. Round three resolves this by measuring 10 warm repetitions of the published binary in a complete pipeline: agent Nift-only forced target median is 90 ms at 14.9 MiB process RSS, while complete single-record publication median is 0.186 s at 19.6 MiB process RSS (faithful 0.238 s / 19.5 MiB). Cold-cache forced-target probe: 0.253 s agent. Differences arise from warm vs cold filesystem cache, full source digest/index validation, forced rebuild vs genuine edit, workload size/locality, and inclusion of preparation/search/orchestration in complete timings. The published report keeps these measurements separate and labels historical values.

## Boundaries

- Single fresh 6-vCPU / 16 GiB host; host I/O/cache variance visible, outliers retained; p95 exploratory for 10–100 observations.
- Complete pipeline excludes external procurement/API acquisition, deployment/network propagation, CDN/service latency and live CKAN/MongoDB/Elasticsearch.
- Monolithic projects only for round three; partitioned projects not rebenchmarked. Addition/deletion use synthetic specimen record with exact snapshot restoration outside measured time.
- Nift core unchanged; v4.22 handover in `docs/V4.22-HANDOVER.md` records targeted add/delete, global scan/reconciliation, index locality and remaining target-open opportunities.
