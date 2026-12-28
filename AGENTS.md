<!-- nift:migration:start -->
## Nift migration

This project is being migrated to Nift.

Read MIGRATION.md for the method, investigation/STATUS.md for where the
migration is, and HANDOVER.md for current state.
The initial Nift scaffold is placeholder; the baseline must be frozen before
any content translation.
Preserve the source baseline until parity verification is complete.
Follow migration checkpoints. Framework islands are valid Nift architecture;
Nift generation composes with independently prepared browser-side bundles.
Prove parity, then profile/optimize, revalidate full parity, and benchmark.
Maintain route/content/behaviour parity unless divergence is explicitly approved.
Record and classify known divergences (investigation/KNOWN-DIVERGENCES.md).
Do not modify Nift core to solve source-project compatibility gaps without
stopping and reporting the requirement.
Prefer compatibility adapters/stages over rewriting source semantics solely for
cleanliness.
Run the required parity/build checks before checkpoint commits.
Update HANDOVER.md and investigation/STATUS.md after meaningful checkpoints.
Do not declare completion without clean-checkout verification.
<!-- nift:migration:end -->


## Round-four v4.22 operation notes (NHM London)

Read `docs/ROUND-FOUR.md`, `HANDOVER.md`, `MIGRATION.md` and
`investigation/STATUS.md` before changing build or publication behaviour.

- **Ordinary edit workflow:** apply a genuine change event through
  `python3 scripts/incremental.py --event <event.json>` (or the event batch).
  It runs Go preparation, `nift track --batch` when tracking changes, the
  appropriate Nift build, in-process SQLite search update, and sitemap
  maintenance. Do not edit `.nift/tracked.json` directly; an external registry
  write intentionally forces full reconciliation. Do not use a custom shortcut
  in place of a genuine native Nift targeted build.
- **Choose the Nift command deliberately:** `nift build --all` for clean/full
  publication; `nift build` for global incremental validation (shared templates,
  config, untrusted external writers or periodic reconciliation); `nift build
  <tracked-name>` for targeted rebuilds after contexts/templates changed;
  `nift status` to inspect staleness. `/` is not a tracked name in these
  migrations: the root page is `index`.
- **Renderer:** legacy remains the default. For certified full builds and large
  batches, `NIFT_VM_TEMPLATES=require nift build --all` uses the v4.22 bytecode
  template VM and fails loudly if a template is not admitted; use `fallback`
  only when compatibility requires it and track fallback counts. Legacy is
  slightly faster for single targeted commands; keep templates readable rather
  than restructuring the faithful migration solely for the VM.
- **Incremental modes:** `modified` is the local default and is fastest, but is
  timestamp-based (it can miss a same-size edit with preserved mtime); `hash`
  conservatively hashes content; `hybrid-exp` is experimental and reconciles
  metadata stamps with content hashes, making it the best candidate for
  relocated/cross-machine checkouts. Changing `incremental-mode` requires a
  rebuild of mode-specific metadata. Do not enable experimental settings by
  default.
- **Add/delete contract:** `nift track`/`untrack` updates only the registry and
  can leave content placeholders/output behind. The migration pipeline
  explicitly removes contexts, outputs, content placeholders and empty content
  directories, refreshes derived base pages, updates search/sitemaps and
  verifies restoration. Never leave an empty `content/` root in these
  optional-content projects: its existence invalidates every page.
- **Trust and reconciliation:** untrusted external context edits are only
  bounded by periodic full reconciliation; shared template/config changes and
  external tracked-registry writes force full builds. Agent uses a 1,000-op
  targeted bound default; faithful keeps the conservative 20-op default; both
  retain the 1 h age bound. Pass `--max-targeted 20` when arbitrary external
  writers are in scope.
- **Verify before declaring completion:** run the relevant fixture tests and
  full verification scripts, check `nift status`, and inspect generated output
  when templates/context/routes changed. Preserve `investigation/evidence/` and
  never commit raw snapshots or generated multi-million-page output.

## Round-five v4.23 operation notes (NHM London)

- Project-level `template-engine: "vm-strict"` records the certified VM default; override with `NIFT_VM_TEMPLATES=0` for legacy recovery/comparison. Template admission must remain verified.
- Use `incremental-mode: "hybrid"` for cross-machine/agent caches (with `hybrid-exp` as alias), `modified` for trusted local checkouts, `hash` where unconditional content hashing is required.
- Route removals are recorded in `generated/routes-overlay.jsonl`; sitemaps are range-partitioned with `generated/sitemap-parts.json` and updated only for affected files. Do not edit route/sitemap manifests by hand; use `scripts/route_inventory.py` compaction deliberately if needed.
- `NIFT_TRACKING_OVERLAY_MAX_OPS`/`NIFT_TRACKING_OVERLAY_MAX_BYTES` are explicit maintenance-compaction controls (ignored below 8 ops / 4 KiB); do not compact after every small change.
- Run round-five fixture/feature tests and all four full-corpus verification scripts after changes; never commit raw snapshots or generated multi-million-page output.


## Round-six v4.24 operation notes (NHM London)

- Use the official v4.24.0 binary; `nift build <tracked-name>` is back to millisecond scale on the complete projects. `nift build /` remains `not tracking`; the root page is `index`.
- `nift build --all` handles SIGINT/SIGTERM gracefully: completed pages/metadata are preserved, exit code 143, and ordinary `nift build` resumes exactly the pending set. Do not clear `.nift/public` manually after graceful cancellation; for full-scale experiments also budget metadata growth and resume peak memory (~6 GiB at 7.2M).
- Incremental sitemap updates write deterministic gzip with `mtime=0`, parallelise affected parts and coalesce adjacent parts on deletion; keep 50k partition semantics. Route overlay iteration preserves base order for delete+restore entries; after genuine delete/restore churn, streaming verification may use `--semantic-order` for tracked/search registry order while keeping exact route sequence and membership checks.
- Filesystem inode capacity is a first-class constraint at 7.2M pages (~14.4M inodes for contexts+outputs): do not place two full prepared migrations or a duplicate full output tree on the same filesystem.
