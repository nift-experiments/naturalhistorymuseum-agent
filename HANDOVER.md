# HANDOVER.md
v0.0.8

This is a living handover for working effectively in a Nift project.

Canonical version:

https://nift.dev/HANDOVER.md

Check the version at the top of this file against the canonical copy when the
project is old, unfamiliar, or behaving differently from the current Nift
documentation.

To replace this file with the latest canonical version:

```sh
curl -fsSL https://nift.dev/HANDOVER.md -o HANDOVER.md
```

If this project has project-specific additions, preserve or reapply them when
updating the canonical handover.

This project uses Nift as part of its website build process.

Nift is the project's build-time templating and dependency layer. It does not determine what the website is about or what other technologies the project should use.

Keep the existing project architecture and use the project's normal HTML, CSS, JavaScript, frameworks, backend, and other tooling where appropriate.

Do not introduce Nift-specific machinery where ordinary web tooling is the clearer solution.

## Start here

Before making substantial changes:

1. Inspect `.nift/config.json` and `.nift/tracked.json`.
2. Inspect the existing `content/`, `templates/`, and output structure.
3. Read this project's `README.md` and other project-specific documentation.
4. Run:

```sh
nift status
```

During normal development, build frequently:

```sh
nift build
```

Use this throughout a task, not only at the end. Rebuild after meaningful
changes so Nift can surface template, path, dependency, configuration, and
tracking errors while the cause is still obvious.

In particular, run `nift build` immediately after editing
`.nift/config.json` or `.nift/tracked.json`.

Use:

```sh
nift status
```

when you want to inspect what Nift considers stale and why.

Successful `nift build` output may include indented `↳ ...` lines explaining
why a page was considered stale and rebuilt, such as a missing generated output
or a changed dependency. These are rebuild reasons, not errors. Actual build
failures are reported as errors and cause the build to fail.

Do not delete or recreate `.nift/`.

## Nift's core template model

Most Nift websites need very little Nift-specific syntax.

The three primitives you will use most often are:

```text
@content
@input(...)
@path(...)
```

`@content` inserts the tracked page's content into its template.

```html
<main>
    @content
</main>
```

`@content` should execute exactly once across the rendered template/input graph
for a tracked page. It is normally placed in the page's template; the tracked
content file supplies the content inserted there.

Content files may still use other Nift syntax when needed. If page text needs
to display Nift syntax literally, prefix the active sigil with `\` rather than
leaving it as template syntax:

```html
<code>\@content</code>
<code>\@path('about')</code>
<code>\$[title]</code>
```

This applies whenever `@...`, `$[...]`, or other Nift syntax is intended as
literal output rather than something Nift should execute or resolve.

`@input(...)` inserts a reusable file and automatically makes it a dependency of the output using it.

```html
@input('templates/header.html')

<main>
    @content
</main>

@input('templates/footer.html')
```

### Structured JSON and markup sources

Use name-first `@json` when a template needs immutable structured data:

```text
@json(name, path)
@json(name, schema-path, path)
@json(name, schema-name, path)
@json(name){...}
@json(name, schema-path){...}
@json(name, schema-name){...}
```

Inline bodies are evaluated as Nift templates before JSON parsing. A schema
name refers to an earlier JSON binding. Data and schema files are automatic
dependencies and paths must stay inside the project.

Use `@markup(format){...}` or `@markup(format, path)` for Markdown (`md`),
AsciiDoc (`adoc`) or reStructuredText (`rst`). Nift evaluates template syntax in
the source first, Markup++ converts it once, and the resulting HTML is appended
without being parsed as Nift syntax again. File sources and host-resolved
AsciiDoc/RST includes are automatic dependencies.

`@path(...)` creates project-aware links to tracked pages and local assets.

Nift has additional features including metadata, JSON data, loops, conditionals, pagination, contracts, and explicit dependencies. Use them when the project actually needs them; do not use advanced features merely because they exist.

When writing expressions inside constructs such as `@if(...)`, refer to values directly rather than wrapping them in `$[...]`. For example:

```html
@if(name == 'about'){...}
```

Use `$[...]` when resolving or rendering a value into output, for example `$[title]`. Consult the expressions and control-flow documentation when using more advanced expression syntax.

## Internal links: use `@path`

Use `@path(...)` for internal links.

This applies to:

- links between pages;
- stylesheets;
- JavaScript;
- images and other local assets where Nift should know the relationship.

For pages, link to the **tracked page name**, not its generated file.

```html
<nav>
    <a href="@path('/')">Home</a>
    <a href="@path('about')">About</a>
    <a href="@path('docs')">Docs</a>
    <a href="@path('contact')">Contact</a>
</nav>
```

Do this:

```html
<a href="@path('about')">About</a>
```

Do not do this:

```html
<a href="@path('about.html')">About</a>
```

and do not hard-code the generated output path:

```html
<a href="about.html">About</a>
```

The tracked page name is the stable project identity. Its output filename or location may change independently.

CSS and JavaScript includes should also use `@path(...)`:

```html
<link rel="stylesheet" href="@path('public/assets/style.css')">
<script src="@path('public/assets/app.js')"></script>
```

Do not calculate relative paths such as:

```html
<link rel="stylesheet" href="../../assets/style.css">
```

Using `@path` lets Nift resolve the correct output-relative path and check the project relationship during the build.

## Project configuration

`.nift/config.json` contains project-level Nift configuration.

`.nift/tracked.json` describes tracked pages and their metadata, including things such as their content, template, and output relationships.

By default, ordinary CSS, JavaScript, images, fonts and other static assets live
directly in the configured output tree (normally `public/`) and do not have
entries in `.nift/tracked.json`. Edit those files in place. This keeps Nift's
tracked graph focused on content that Nift actually renders and avoids duplicate
source/output copies for files that need no build-time transformation.

Track an asset only when Nift genuinely needs to generate it from content,
templates or build-time data. Template-less tracked entries remain available for
that advanced case; they are not the default asset workflow.

These files are part of the project and should evolve with its structure.

If you add, remove, or reorganise pages, templates, outputs, deployment settings, or other Nift-managed structure, inspect the relevant `.nift` configuration and update it where necessary.

Do not treat `.nift/` as disposable generated state.

Do not invent `.nift/tracked.json` fields or assume arbitrary fields become
`$[...]` metadata. When you need tracking behaviour or metadata that is not
already demonstrated by the project, consult the tracked-files and metadata
documentation rather than guessing.

## Output directory

Do not assume the generated website always lives in `public/`.

A normal Nift project may use `public/`, but deployment targets can use a different output structure appropriate to the platform.

Inspect `.nift/config.json` before making assumptions about output paths.

Edit Nift-managed page sources rather than their generated output. Edit untracked
static assets directly in the configured output tree, unless the project
documents another tool or source directory as their owner.

## Pagination

Pagination has several related pieces across `.nift/tracked.json`, page
content, pagination templates, and generated page links. Do not infer its full
behaviour from this handover.

If working with pagination, read the dedicated documentation first:

https://nift.dev/docs/pagination.html

Preserve the project's existing pagination structure unless the task actually
requires changing it, and run `nift build` frequently while doing so.

## Other stacks and tools

Nift does not need to own the whole application.

A project may use Nift alongside tools such as Vite, React, Vue, Svelte, TypeScript, Go, Node, Python, PHP, serverless functions, or other systems.

Keep responsibilities separated:

- use Nift for build-time composition, tracked relationships, and dependencies;
- use the neighbouring tool for the job it is designed to do.

Do not replace an existing stack with Nift-specific code simply to make more of the project use Nift.

## Before finishing

Run:

```sh
nift build
nift status
```

The build should succeed and `nift status` should report the project up to date.
Spot-check generated output when changes affect paths, templates, tracked
relationships, or deployment structure.

## Documentation

Nift documentation:

https://nift.dev/docs.html

When unfamiliar with the project, prioritise:

1. Getting started — https://nift.dev/docs/getting-started.html
2. the three-primitives/template-language material;
3. paths and tracked files, especially `@path`;
4. project structure;
5. `.nift/config.json` and `.nift/tracked.json`;
6. incremental builds and CLI commands.

Then read feature documentation only when the task requires it, for example:

- JSON and control flow;
- pagination;
- contracts;
- minification;
- deployment targets;
- integration with other application stacks.

Prefer documented Nift behaviour and the existing project structure over guessing based on another website generator or framework.

## Campaign handover — Natural History Museum London (round six, v4.24.0)

- Official published Nift v4.24.0 Linux binary (archive SHA-256 `704d397f…`, executable `43f8c776…`), verified against GitHub `SHA256SUMS`; Nift core unchanged. Same pinned snapshot `d48dee82…` (7,204,791 records; 7,204,807 pages).
- Full builds (paired same-host, 8 threads): agent v4.23 VM 8.09 min / 4.46 GiB → v4.24 VM 8.52 min / 3.99 GiB; v4.24 legacy 12.62 min / 3.99 GiB. Memory reduction at 7.2M is real but modest (~8–11%), not the 44% synthetic-fixture figure.
- Targeted builds restored to milliseconds at full scale: specimen 6.83 ms VM / 6.16 ms legacy, 10 targets 9.35 ms, 100 targets 36.92 ms, RSS ~77.2 MiB; v4.23 paired target was 1014.67 ms. `/` is not tracked; root page is `index`.
- Global incremental: settled no-op 1.77 s, status 1.74 s, dirty 1/10/100/1,000 pages 7.91 s/7.78 s/7.78 s/7.85 s.
- Complete pipeline: update 1 0.101 s; add 1/1,000/10,000 0.228 s/0.858 s/9.95 s; delete 1/1,000/10,000 0.227 s/0.605 s/7.85 s; genuine deletions and restores matched original output hashes, search/facets and deterministic sitemap hashes.
- Cancellation/recovery: full 7.2M agent 50% SIGTERM preserved 3,603,727 completed pages, resumed exactly remaining 3,601,080 with 0 unnecessary rebuilds, restored all 100 sample hashes; signal-to-exit 14.4 s, resume peak RSS 6.08 GiB (higher than fresh full build 3.99 GiB). 100k subsets both migrations at 10/50/90% recovered with 0 unnecessary rebuilds; SIGKILL recovery test passed.
- Migration-owned fixes: deterministic mtime=0 incremental sitemap gzip, parallel affected sitemap part updates, canonical 50k part coalescing on deletion, route-overlay order preservation for delete-and-restore, semantic-order verification option after genuine restores. Host inode limit matters: one 7.2M project uses ~7.2M contexts + ~7.2M outputs; keep one full project per filesystem or allocate enough inodes.
- Hardware: 8-vCPU dedicated EPYC 9845/EPYC 7713 and shared EPYC 7713 measured; 4-vCPU/8 GiB and 4-vCPU/96 GiB highmem measured on 1M/2M subsets (96 GiB cache reduced 2M full build 392→305 s by avoiding ~19.8M filesystem inputs). Plans above 8 dedicated vCPUs remained blocked by account plan limits (g6-standard-16, g6-dedicated-16/32, g7-dedicated-32-16, g8-dedicated-32-16, g7-highmem-8 HTTP 400); exact responses in `hardware_probe.json`.
- Verification passed: incremental, fast, parity, semantic streaming after restore, basic, fixture/feature suites, matrix digests, 100k SIGKILL recovery, static accessibility checks (1,000 pages/mode). Preserve `investigation/evidence/`, never commit raw snapshots or generated output.
- Infrastructure: all campaign instances deleted and verified HTTP 404; 14.4886 instance-hours / $4.0242 (receipt in `investigation/evidence/round-six.json` and campaign evidence).


## Campaign handover — Natural History Museum London (round five, v4.23.0)

- Official published Nift v4.23.0 Linux binary (archive SHA-256 `48bc477c…`, executable `0cc22a83…`, release commit `5f36485`), verified against GitHub `SHA256SUMS`; v4.22 binary used for paired 50k comparison; Nift core unchanged.
- Controlled v4.23 baseline on the same pinned snapshot (`d48dee82…`, 7,204,791 records; 7,204,807 tracked pages) and both complete migrations: VM configured through project-level `template-engine: "vm-strict"`, `build-threads: 4`, Go prepare `--workers 6`; full build/search/sitemap phases retained separately. Legacy full builds measured with `NIFT_VM_TEMPLATES=0`.
- Current results (details and host qualifications in `docs/ROUND-FIVE.md` and `investigation/evidence/round-five.json`): complete single-record publication **1.41 s** agent / **2.62 s** faithful; 1,000 contiguous edits **2.40 s** / **3.56 s**; global settled no-op **67.5 s** / **6.31 s**; status **40.6 s** / **6.17 s**; full VM build **23.82 min** / **29.04 min**; complete add 1/1,000 **1.78 s**/3.62 s agent and **3.12 s**/10.5 s faithful; delete 1/1,000 **1.78 s**/2.03 s agent and **3.04 s**/3.70 s faithful. **Caveats:** v4.23 modified-mode targeted builds regress sharply (clean specimen target ~2.3 s agent / ~2.5 s faithful, ~1–2 GiB RSS versus v4.22 milliseconds) and dominate complete single-record edits; the agent global fast path regressed on the measured host (faithful settled no-op improved to ~6.3 s). Explicit full-state compaction at 7.2M is heavy (faithful 611 s / ~7 GiB RSS; agent attempt OOM-killed). See report limitations before changing production settings.
- Migration-owned optimisations committed: route inventory append-only overlay plus compaction helper (`scripts/route_inventory.py`), deterministic mtime=0 range-partitioned sitemaps with targeted range-locator updates (`scripts/build_sitemaps.py`, `scripts/update_sitemaps.py`), removal of the full-`tracked.json` scan on add in `scripts/prepare_go/main.go`, verification scripts updated for v4.23 overlay semantics, and round-five harnesses (`scripts/round5_*.py`).
- VM renderer is configured default (`template-engine: "vm-strict"`); legacy override remains available. Mode recommendation: `modified` for persistent local checkouts; `hash` for unconditional content hashing; mature `hybrid` (with `hybrid-exp` alias) for cross-machine/agent/CI caches. Tracking overlay compaction is deliberate/opt-in; ordinary updates leave the net-delta overlay in place.
- Infrastructure: only g6-standard-4/6 instances could be provisioned; captured probe attempts and create-watch logs returned the account active-service limit, so 8/16-thread, dedicated and newer-generation CPU comparisons remain unmeasured (this is an account boundary at campaign time, not evidence of plan-wide unavailability). Thread scaling on six available vCPUs and 50k over-subscription are documented; full 6-thread certification and paired 50k v4.22/v4.23 comparison are in the report. All four campaign instances were deleted and verified HTTP 404; 14.32 instance-hours cost about $2.06 at $0.144/h (receipt in `docs/ROUND-FIVE.md`, `investigation/evidence/round-five.json` and campaign evidence).
- Verification: full-corpus incremental/fast/parity/streaming suites passed on both migrations; fixtures, feature tests, interruption recovery, route/sitemap add/delete restoration and output digest matrix passed. Preserve `investigation/evidence/`, never commit raw snapshots or generated multi-million-page output.


## Campaign handover — Natural History Museum London (round four, v4.22.0 — historical)

- Mode: `agent`. Controlled baseline: Nift v4.21.0 (SHA-256 `38185e85…`); round four: officially published Nift v4.22.0 (SHA-256 `3e890ff1…`, release commit `fb45607e`); Nift core unchanged.
- Raw snapshot: `d48dee823f2a58874751fe8c3e4a29f18207ff6544b9419479df384ef86e40db` (7,204,791 records; 7,204,807 tracked pages).
- Entry points: `scripts/fetch_data.py`, `scripts/prepare.py` (Go engine in `scripts/prepare_go`), `scripts/build_search.py`, `scripts/build_sitemaps.py`, `scripts/incremental.py`, `scripts/update_search.py`, `scripts/update_sitemaps.py`, `scripts/verify.py`, `scripts/verify_parity.py`, `scripts/verify_incremental.py`, `scripts/verify_fast.py`, `scripts/verify_streaming.py`, and round-four harnesses/tests (`scripts/v422_bench.py`, `scripts/v422_feature_tests.py`, `scripts/stage_tests.py`, `scripts/screen_matrix.py`, `scripts/screen_threads.py`, `scripts/tracking_bench.py`, `scripts/tracking_interruption_test.py`, `scripts/targeted_clean.py`, `scripts/global_template_test.py`, `scripts/xmachine_test.py`, `scripts/round3_fixture_tests.py`, `scripts/round3_interruption_test.py`).
- Full Nift build (7,204,807 pages): v4.21 legacy 32.54 min at 4842516 KiB peak RSS; v4.22 legacy 32.28 min at 4908304 KiB; v4.22 VM require 21.88 min at 4548924 KiB. Outputs are byte-identical across all three within this migration (manifest digest matching across renderers).
- Global incremental (7.2M pages): v4.21 settled no-op 28.7 s, status 22.0 s; v4.22 legacy settled no-op 11.7 s, status 10.7 s, dirty 1/1,000 29.1 s/23.9 s.
- Complete publication: single edit 0.196 s v4.21 → 0.074 s v4.22 legacy / 0.087 s VM; 1,000 contiguous 1.33 s / 1.09 s; 1,000 random 1.80 s / 1.49 s.
- Native targeted command wall (clean): specimen 0.021 s, complex 0.021 s, VM spec 0.023 s (standalone wall is sensitive to host page-cache state; agent clean probes measured ~21–23 ms while faithful probes ran hot after full-tree manifest validation); Nift-only single-target stage inside complete publication 0.009 s legacy / 0.013 s VM; `/` is not tracking (root tracked as `index`).
- Complete additions: 44.5 s v4.21 → 0.196 s legacy / 0.234 s VM for one record; 2.58 s legacy for 1,000. Deletions: 89.0 s v4.21 → 6.14 s legacy / 5.92 s VM for one; 1,000 6.40 s. The residual deletion cost is migration route-inventory rewriting (1.93 s) + sitemap scanning (3.96 s), not Nift; cleanup after 1,000-record mutations took up to 66.2 s (across legacy and VM integrated runs; legacy-only 59.0 s).
- Migration integration: `generated/tracked-batch.jsonl` + `nift track --batch`, targeted delete, derived base-page refresh, explicit content placeholder/empty content-root cleanup, one-pass route rewrite and batched sitemap updates. Never edit `.nift/tracked.json` directly; external registry writes force full reconciliation. Agent sessions were rerun with semantic structural comparison after registry compaction; the original structural byte check and semantic rerun are both retained in evidence.
- Renderer/mode: VM is opt-in (`NIFT_VM_TEMPLATES=require` for certified builds); legacy default. Incremental modes: modified usually fastest locally but timestamp-based; hash conservative; hybrid-exp experimental cross-machine; hash/hybrid both pay hashing and screening did not show uniform domination (hybrid was faster than hash in several checks). Agent retains 1,000-op targeted default with 1 h age guard; faithful retains 20-op default. Details and limitations: `docs/ROUND-FOUR.md` and `investigation/evidence/round-four.json`.
- Report: https://lab.nift.dev/sites/naturalhistorymuseum/. Known divergences: `investigation/KNOWN-DIVERGENCES.md`. Do not commit raw snapshots or generated output.
