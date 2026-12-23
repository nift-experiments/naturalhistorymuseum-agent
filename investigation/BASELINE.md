# Upstream baseline

## Upstream source

- Portal: https://data.nhm.ac.uk/
- CKAN version reported by `status_show`: 2.9.9.3
- Enabled extensions reported upstream include `nhm`, `versioned_datastore`, `iiif`, `gallery`, `doi`, `dcat`, `versioned_tiledmap` and others.
- `ckanext-nhm` pinned at `151962a41d3895c36e70c2cd2eb87bdf0e1d4482` (version 7.8.7, 2026-11-23).
- `ckanext-versioned-datastore` pinned at `462c6b7b0478efcf512a5d3efcf065423e324f19` (version 6.10.2, 2026-12-07).

## Observed upstream architecture (from public source and live API)

- CKAN Python/Flask application with Jinja templates and CKAN actions.
- Versioned datastore extension built on Splitgill using MongoDB for versioned record documents and Elasticsearch for search/indexing; the live portal exposes `datastore_search` and versioned datastore actions.
- Record route shape: `/dataset/<package>/resource/<resource_id>/record/<record_id>` plus JSON/DwC variants and `/object/<uuid>` redirects resolved through occurrence IDs.
- Dataset catalogue (306 packages) served by CKAN; collection datasets:
  - `collection-specimens` — `05ff2255-c38a-40c9-b657-4ccb55ab2feb`, DWC, CC0-1.0, DOI 10.5519/0002965.
  - `collection-indexlots` — `bb909597-dedf-427d-8c04-4c02b3a24db3`, CSV, CC-BY, DOI 10.5519/0073880.
  - `collection-artefacts` — `ec61d82a-748d-4b53-8e99-3e708e76bc4d`, CSV, CC-BY.

## Reconstructed vs observed

Observed/verified: CKAN version, extension list, dataset/resource metadata, record schema, API behaviour, rate guidance, route semantics, published extension source.
Reconstructed for this experiment: the static Nift publications and local search service. Private deployment configuration (MongoDB/Elasticsearch topology, credentials, image storage, search infrastructure, museum-specific plugin settings) was not available and is not claimed to be reproduced.
