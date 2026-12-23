# Natural History Museum London — staged adoption proposal (internal briefing)

Status: engineering briefing for future 2027 outreach. No museum contact has been made. Independent Nift Labs experiment; not affiliated with or endorsed by the Natural History Museum, London.

## Measured basis

- Pinned snapshot: 7,204,791 collection objects (6,343,174 specimens, 861,584 index lots, 33 artefacts); zero duplicate IDs; specimens CC0, index lots and artefacts CC BY.
- Two complete static migrations built with Nift v4.20.0 from the same snapshot:
  - Faithful structured archive/upstream-route migration: prepare 510.8 s, Nift full build 3,450.3 s (57.5 min), 8.55 GiB peak process RSS, SQLite search 338.8 s / 5.29 GB, public tree 53.07 GB logical (61 GB disk), 7,204,956 public files.
  - Agent compact migration: prepare 499.4 s, Nift full build 1,968.0 s (32.8 min), 4.68 GiB peak RSS, grid-style search 319.8 s / 3.57 GB, public tree 30.83 GB logical (43 GB disk).
- Incremental and serving: 100k-page warm no-op 0.42 s faithful / 0.33 s agent and single edits 0.81 s / 0.65 s; at full scale the fixed metadata scan dominates (~81 s faithful / ~43 s agent no-op; single edit ~97–105 s faithful / ~39–69 s agent). Static nginx serving measured 70k–73k req/s hot, 56k–68k req/s mixed, 16.4k–16.6k req/s across a 500k-page working set on one 6-vCPU host; search hot queries ~1.4k–1.5k req/s cached, broadening to multi-second latency for very broad terms (Coleoptera 1.3 s, Botany 2.64 s).
- Correctness: full corpus route/context/output counts, zero duplicate routes, sampled raw-field/HTML parity across families with 0 missing fields and 0 HTML failures, search integrity/count checks, incremental update/add/delete/revert, template/CSS invalidation, modes, cache portability and recovery tests.

## Proposed staged integration

1. **Keep authoritative systems.** CKAN, versioned datastore, MongoDB/Elasticsearch, media/IIIF services, ingestion, authentication and scientific workflows stay authoritative.
2. **Publish a read-only static public collection in parallel.** Pin a dataset snapshot; run the Go preparation + Nift publication pipeline on museum-controlled infrastructure or a dedicated static host.
3. **Compare coverage and correctness.** Reconcile record identifiers, scientific names, taxonomy, collection membership, localities (preserving upstream sensitive-location suppression), dates, media metadata and rights. Keep upstream canonical URL semantics where practical.
4. **Benchmark resource use.** Measure on the museum's own workload, update frequency and hardware; compare with current CKAN/CDN traffic and operational costs rather than relying on this experiment's single-host numbers.
5. **Trial a limited collection or department.** e.g. one department/collection subset behind a staging host; compare response latency, cache behaviour, search needs and maintenance effort.
6. **Design ongoing incremental synchronisation.** Reconcile upstream dataset updates as change sets. Separate the unavoidable upstream snapshot scan from local incremental publication; retain the museum's search API or operate a dedicated search service behind a stable `/api/search` contract.
7. **Expand after successful evaluation.** Scale to the full collection with atomic deployment, CDN/object storage if appropriate, sitemap publication and rollback.

## Potential benefits to evaluate (not guaranteed savings)

- Reduced public-facing CKAN application and database workload for read-heavy record browsing.
- Faster, cacheable collection page responses and simpler CDN eligibility.
- Improved resilience: static pages remain available if dynamic services are degraded.
- Predictable, auditable publication workflows and clear separation between authoritative scientific data and public presentation.
- Lower runtime footprint for public record rendering; no requirement to replace CKAN or scientific infrastructure.

## Explicit constraints and risks

- Static pages must not become a competing source of truth; corrections, versioning, ingestion and scientific queries stay upstream.
- Search backend cost is real: the experiment's SQLite service is a bounded reference, not a production replacement for Elasticsearch scientific queries.
- Media binaries and restricted data are excluded; rights and individual media licences must be respected.
- Seven million files require attention to filesystem inodes, storage, deployment transfer and metadata scan cost; object storage/CDN and atomic release directories should be evaluated.
- Large-scale no-op/incremental latency at 7.2M pages is dominated by metadata scanning in this experiment (~43–81 s); production targets should either accept this, partition publication, or invest in further Nift/architecture optimisation.
- No financial savings are claimed without the museum's actual workload and infrastructure assumptions.

## Reproducible evidence

- Faithful repository: https://github.com/nift-experiments/naturalhistorymuseum
- Agent repository: https://github.com/nift-experiments/naturalhistorymuseum-agent
- Public report: https://lab.nift.dev/sites/naturalhistorymuseum/
- Raw evidence JSON is committed under each repository's `investigation/evidence/`; raw multi-gigabyte snapshots and generated trees are retained outside Git by design.
