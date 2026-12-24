# Round-two optimisation campaign

Date: 2026-12-24. Scope: same public collection-object snapshot for the Natural History Museum London migration (`naturalhistorymuseum` faithful / `naturalhistorymuseum-agent`), released Nift v4.20.0, no Nift core release.

## Snapshot

The original round-one raw snapshot was **not retained** after host teardown. Round two reacquired the public API snapshot with lexical paging under a global <4 requests/s throttle and validated it independently:

- 7,204,791 records: 6,343,174 specimens / 861,584 index lots / 33 artefacts
- 0 duplicate IDs; 7,268 API pages; validation PASS
- Durable local archive: `nhm-raw-r2.tar.zst` (949 MB), SHA-256 `d48dee823f2a58874751fe8c3e4a29f18207ff6544b9419479df384ef86e40db`

Round-one figures remain historical and are superseded for current claims.

## Results

| Stage | Faithful baseline | Agent baseline | Faithful partitioned K=64 | Agent partitioned K=64 |
|---|---:|---:|---:|---:|
| Prepare | 685 s | 527 s | 544 s | 413 s |
| Nift full build | 67.4 min, 8.54 GiB RSS | 29.1 min, 4.68 GiB RSS | 34.9 min, 1.04 GiB aggregate RSS | 22.4 min, 636 MiB aggregate RSS |
| Search build | 6.5 min | 5.0 min | 6.4 min | 5.2 min |
| Warm no-op median | 92.0 s | 42.7 s | 65.4 s | 36.4 s |
| Single-record edit pipeline | 115.7 s | 39.2 s | 9.1 s targeted (3.5 s revert) | 3.9 s targeted (3.3 s revert) |
| Verify fast / streaming | PASS | PASS | PASS 323.7 s / 350.9 s | PASS 172.4 s / 253.2 s |

Partitioning stores partition metadata equal to the monolithic `.nift` plus a duplicated root `tracked.json` (~29% extra metadata). It is not a constant-time no-op architecture: 64 process starts and shared-output contention add overhead.

Native `nift build <names…>` was tested directly on both monolithic 7.2M-page roots. Named targets are forced builds, not change detection; they avoid the all-page reason scan but still load full tracking state and full project open. Clean warm single-target builds took ~17.1 s faithful (3.12 GiB RSS) and ~10.3 s agent (1.94 GiB RSS); one invocation of 1,000 targets took 21.2 s / 11.4 s versus ~17–18 s / 10 s for ten separate invocations. The root test project lacked a monolithic consolidated page cache, so page-cache load is omitted from those timings and they are lower bounds on full-metadata open work. Shared template changes require a complete incremental fallback.

Search now avoids BM25 work in count queries and joins only the results page; sequential cold 10-query totals improved from 39.4 s → 8.4 s (faithful) and 24.1 s → 6.1 s (agent) with identical result totals and verified search parity. Warm cached mixed throughput was unchanged within noise (~2–4%).

## Incremental targeted integration

`scripts/prepare_go` now reports exact `affected_names`, `deleted_names` and `needs_full_fallback`. `scripts/incremental.py` supports `auto` (default), `targeted` and `full` strategies:

- Uses native targeted builds only for exact update/add targets from preparation.
- Falls back to complete incremental `nift build` for deletes, shared template/config changes, missing/untrusted state, target-count mismatches and periodic reconciliation.
- Updates search on every change; rebuilds sitemaps on add/delete.
- Fixture suite (Nift v4.20.0): add/update/delete/revert, search, sitemaps, template invalidation and fallback all PASS. A direct context edit outside preparation is acknowledged as not cheaply enumerable; auto enforces bounded full reconciliation and untrusted writers should use `full`.
- Monolithic agent root: 10-record update pipeline 13.7 s (exact 10 targets, 10/10 markers), revert 10.7 s (10/10 restored).

## Core boundary and recommendation

No Nift core change produced a meaningful speedup and no release was initiated. The main core opportunity identified is a lighter targeted-open path (load only targeted metadata instead of the complete tracking database/page cache). For publication, prefer one project plus guarded native targeted builds with full fallback unless full-build memory/time or shard isolation justifies the 64-partition operational cost.

## Files added/changed

- `scripts/partition_build.py`, `scripts/partition_incremental.py`, `scripts/verify_streaming.py`
- `scripts/prepare_go/main.go` (precomputed sections in faithful, exact affected names, conditional delete metadata, faster tracked append/routes rewrite)
- `scripts/incremental.py` (guarded targeted/full strategy and sitemap handling)
- `scripts/search_server.py` (FTS count/top-N result-page optimisation)
- `templates/partials/record.html` + `public/assets/nhm.css` (faithful preformatted sections rendering)
- `scripts/prepare.py` (`-buildvcs=false`)

Round-one baseline source is preserved on the `round1-baseline` branch.
