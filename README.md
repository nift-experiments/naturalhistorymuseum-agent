# Natural History Museum London Data Portal — agent-optimised migration experiment

Unofficial Nift Labs migration of public collection metadata from the [Natural History Museum London Data Portal](https://data.nhm.ac.uk/) into static pages. The round-two baseline used released **Nift v4.20.0**, round three measured complete publication with officially published **Nift v4.21.0**, round four measured **Nift v4.22.0**, and round five measured **Nift v4.23.0**, and round six measures the officially published **Nift v4.24.0** binary (restored millisecond targeted builds, full-build/recovery memory, graceful cancellation and hardware/thread scaling; see [docs/ROUND-SIX.md](docs/ROUND-SIX.md)). Not affiliated with or endorsed by the Natural History Museum, London.

## Scope

- Pinned public API snapshot of the three collection-object datasets:
  - Collection specimens — 6,343,174 records, CC0 1.0 Universal (resource `05ff2255-c38a-40c9-b657-4ccb55ab2feb`).
  - Index Lot collection — 861,584 records, Creative Commons Attribution (resource `bb909597-dedf-427d-8c04-4c02b3a24db3`).
  - Artefacts — 33 records, Creative Commons Attribution (resource `ec61d82a-748d-4b53-8e99-3e708e76bc4d`).
- Total collection objects in scope: **7,204,791**; snapshot generated 7204791 records in this migration.
- Public metadata fields are preserved in full: identifiers, scientific names, taxonomy, collection membership, locality and stratigraphy, dates, media metadata and rights statements. Media binaries are **never** downloaded, stored, re-hosted or hotlinked; only metadata is shown for attribution and rights review.
- Search is isolated in a small SQLite FTS5 service behind `/api/search`; static record pages remain directly browsable without JavaScript.

## Architecture

```
public CKAN API / queued download (pinned pages + manifest, outside Git)
        │
        ▼
native Go preparation engine (scripts/prepare_go)
  full and staged import / incremental change sets
  ├─ generated/data/routes/<name>.json      per-record contexts
  ├─ generated/search/<family>.jsonl        search source
  ├─ .nift/tracked.json                     Nift route registry
  ├─ generated/routes.jsonl                 route audit inventory
  └─ generated/changes.jsonl                incremental search change feed
        │
        ├─ Nift v4.20.0 / v4.21.0 / v4.22.0 → public/ static HTML + assets + sitemaps
        └─ build_search.py → generated/search.sqlite (FTS5 + facets)
                               └─ search_server.py → /api/search
```

- Record routes are compact: `/specimens/<id>`, `/indexlots/<id>`, `/artefacts/<id>`. Contexts carry compact scalar metadata plus preformatted labelled fact text rendered by one self-contained record template; every non-empty source field is retained.
- No per-record content placeholder files (`optional-content: true`); one shared context directory topology.
- Incremental update/add/delete events update only affected contexts, tracked/routes entries, Nift output and SQLite rows/facets. No-op builds do not rewrite unchanged files.

## Reproduce

Requirements: Go ≥ 1.22, Python ≥ 3.11, Linux, Nift v4.20.0/v4.21.0 for historical baselines and officially published Nift v4.22.0 for round-four measurements (official binaries). v4.22 template VM support is enabled with `NIFT_VM_TEMPLATES=require` (certified templates) or `fallback`; the experimental incremental mode is `"hybrid-exp"` in `.nift/config.json`. Raw snapshot is kept outside version control at `/root/data/nhm` (override with `--raw` / `NHM_DATA_ROOT`).

```sh
python3 scripts/fetch_data.py --root /root/data/nhm
python3 scripts/fetch_data.py --root /root/data/nhm --validate-only

# Full cold prepared build
NIFT_BIN=/root/bin/nift python3 scripts/build.py --cold --raw /root/data/nhm/raw

# Or stage by stage
python3 scripts/prepare.py --raw /root/data/nhm/raw --workers 4 --limit 1000000
/root/bin/nift build --all
python3 scripts/build_search.py
python3 scripts/build_sitemaps.py

# Verification
python3 scripts/verify.py --raw /root/data/nhm/raw --sample 40
python3 scripts/verify_parity.py --raw /root/data/nhm/raw --per-family 25
NIFT_BIN=/root/bin/nift python3 scripts/incremental.py --event events/example.json
NIFT_BIN=/root/bin/nift python3 scripts/verify_incremental.py --raw /root/data/nhm/raw
```

Raw multi-gigabyte snapshots and generated output are not committed to Git. The acquisition script stores page shards gzip-compressed with a manifest of counts, hashes and unique IDs.

## Licensing

Source code in this repository is the experiment implementation. Upstream metadata belongs to the Natural History Museum, London: specimens CC0 1.0 Universal; index lots and artefacts Creative Commons Attribution. Individual media licences vary and are preserved as metadata only; no media binaries are redistributed. Always consult the [official Data Portal](https://data.nhm.ac.uk/) for authoritative records and terms. See [docs/DATA-AND-RIGHTS.md](docs/DATA-AND-RIGHTS.md).

## Measured results

See [investigation/BENCHMARKS.md](investigation/BENCHMARKS.md), [docs/ROUND-THREE.md](docs/ROUND-THREE.md), [docs/ROUND-FOUR.md](docs/ROUND-FOUR.md), [docs/V4.22-HANDOVER.md](docs/V4.22-HANDOVER.md) and [investigation/evidence/](investigation/evidence/). Full published report: https://lab.nift.dev/sites/naturalhistorymuseum/

## Round-four v4.22 workflow and configuration

- **Full publication:** `python3 scripts/prepare.py --raw /root/data/nhm/raw --workers 6`, then `python3 scripts/build_search.py`, `python3 scripts/build_sitemaps.py`, then `NIFT_VM_TEMPLATES=require /root/bin/nift-v4.22.0 build --all` for certified templates (legacy default remains `nift build --all`). Keep `optional-content: true`; do not leave an empty `content/` directory in the project.
- **Ordinary/global incremental:** use `python3 scripts/incremental.py --event <event.json>` for complete publication (Go prepare → `nift track --batch` when tracking changes → Nift build → search → required sitemaps), or `nift build` for a global incremental validation/fallback and `nift status` to inspect staleness. Shared template/config changes, missing trust, periodic bounds and external tracked-registry writes force full reconciliation. The agent migration keeps the prior 1,000-operation targeted bound as a trusted-pipeline default; faithful retains the conservative 20-operation default. Pass `--max-targeted 20` when arbitrary external writers are possible.
- **Targeted development:** edit genuine source/context data and run `/root/bin/nift-v4.22.0 build <tracked-name>` (the root page is tracked as `index`, not `/`). Legacy is slightly faster for one targeted page; VM wins on full builds and large batches. Do not label a custom application shortcut as a native targeted build.
- **Incremental mode selection:** `"modified"` is the local default (timestamp-based; can miss same-size mtime-preserving edits); `"hash"` is conservative content hashing; `"hybrid-exp"` is experimental opt-in metadata-stamp/hash reconciliation, useful for cross-machine/relocated projects after reading its limits. Switching mode requires rebuilding mode-specific metadata.
- **Add/delete cleanup:** `nift track --batch` mutates only the registry; the migration pipeline removes contexts, outputs, content placeholders and empty content dirs, refreshes base pages and updates search/sitemaps. Direct `nift untrack` does not clean those artifacts.
- **Verification:** run fixture and full-corpus verification (`verify_incremental.py`, `verify_fast.py`, `verify_parity.py`, `verify_streaming.py`) before committing; see `docs/ROUND-FOUR.md` for measured results, limitations and recommended production settings.

## Round-five v4.23.0 workflow and configuration

- **Renderer:** project config sets `template-engine: "vm-strict"` after full fairness/admission tests; `NIFT_VM_TEMPLATES=0` remains the explicit legacy override for recovery/comparison. VM completed full builds on both migrations; v4.23 modified-mode targeted builds regress to seconds and about 1-2 GiB RSS (see `docs/ROUND-FIVE.md`) before choosing a renderer/mode for production.
- **Incremental modes:** `modified` stays the trusted persistent-local default only after accounting for the v4.23 targeted-build regression; trial `hybrid` (the mature metadata-filtered mode, `hybrid-exp` alias) with a full rebuild for cross-machine/agent/CI caches, and use `hash` for unconditional content hashing.
- **Incremental route/sitemap maintenance:** additions/removals update `generated/routes-overlay.jsonl`; sitemaps are sorted range partitions with `generated/sitemap-parts.json` so updates rewrite only affected files. Explicit route-inventory compaction: `python3 scripts/route_inventory.py` is available through `route_inventory.compact()`; tracking overlay compaction is opt-in via `NIFT_TRACKING_OVERLAY_MAX_OPS`/`NIFT_TRACKING_OVERLAY_MAX_BYTES` (thresholds below 8 ops or 4 KiB are ignored) and should be scheduled deliberately.
- **Verification:** `round5_feature_tests.py`, `round3_fixture_tests.py`, `v422_feature_tests.py`, `round5_matrix.py`, `round5_scaling.py`, `round5_compaction.py`, plus `verify_incremental.py`, `verify_fast.py`, `verify_parity.py`, `verify_streaming.py`. See `docs/ROUND-FIVE.md` and `investigation/evidence/round-five.json`.


## Round-six v4.24.0 workflow and configuration

- **Official binary:** v4.24.0 archive SHA-256 `704d397f…`, executable `43f8c776…`; installation and checksum verification recorded in `docs/ROUND-SIX.md` and `investigation/evidence/round-six.json`.
- **Targeted builds:** restored to millisecond scale on the complete 7.2M-page projects (`nift build <tracked-name>`; root is `index`, `/` returns `not tracking`). Keep `template-engine: "vm-strict"` for full/large builds; legacy `NIFT_VM_TEMPLATES=0` remains an equivalent fallback with identical sampled output hashes.
- **Incremental mode:** `modified` remains the trusted local default; `hash` for unconditional hashing; `hybrid` for portable caches. Full-corpus `modified` is the measured default; cross-machine/agent caches should use `hybrid` or `hash` after full rebaseline.
- **Cancellation/resume:** graceful SIGTERM on `nift build --all` preserves completed pages and metadata; ordinary `nift build` resumes exactly remaining work (0 unnecessary rebuilds in controlled full-agent and 100k subset tests). SIGKILL/OOM/power loss retains conservative `.unfinished`/`--repair` recovery. On 7.2M projects, budget metadata growth and signal-to-exit time.
- **Additions/deletions:** deterministic sitemap gzip (`mtime=0`), parallel affected-part sitemap updates and canonical 50k-part coalescing restore byte-identical sitemap manifests after add/delete cycles; route-overlay iteration preserves original order for delete/restore. Genuine deletion/restoration checks verified output/search/facet/sitemap parity.
- **Infrastructure:** a prepared 7.2M project occupies ~7.2M context inodes plus ~7.2M output inodes; ensure filesystems have adequate inode capacity and avoid keeping duplicate full output trees. See `docs/ROUND-SIX.md` for measured hosts, costs and plan limits.
