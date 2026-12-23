# Known divergences and scope boundaries

1. **Dynamic upstream services are not replaced.** CKAN dataset editing, versioning, authentication, administrative workflows, data ingestion, queued downloads, DOI registration, map/IIIF viewers, image viewers and specialist scientific tools remain upstream responsibilities.
2. **`/object/<uuid>` aliases are not duplicated as static redirect files.** Upstream resolves occurrence UUIDs dynamically to record URLs. Static pages use the canonical record route and display the occurrence ID and authoritative record link.
3. **Versioned record routes are not generated for every historical version.** The pinned snapshot publishes the current version of each record. Upstream `/record/<id>/<version>` and JSON/DwC/RDF variants remain dynamic.
4. **Search is isolated.** Full-text search and facets use a separate local SQLite FTS5 service behind `/api/search`; upstream Elasticsearch query capabilities (arbitrary scientific queries, geo polygons, complex boolean/faceted searches) are broader.
5. **Media binaries are never downloaded, stored, re-hosted or hotlinked.** Media metadata and rights statements are shown; images are not.
6. **Taxonomic hierarchy pages are not manufactured for every scientific name.** Discovery is via record pages, search and department/collection browse pages. Dataset-level and departmental overview pages are included.
7. **Research datasets (347+ packages outside the three collection object datasets) are out of scope**, as are substantial private deployment configurations and images.
8. **Route `.json`, `.dwc`, RDF serializations and versioned downloads remain upstream.**
