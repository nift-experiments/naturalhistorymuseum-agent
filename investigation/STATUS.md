# Migration status

- Upstream pinned: CKAN 2.9.9.3; `ckanext-nhm` 7.8.7 (`151962a41d3895c36e70c2cd2eb87bdf0e1d4482`); `ckanext-versioned-datastore` 6.10.2 (`462c6b7b0478efcf512a5d3efcf065423e324f19`).
- Snapshot scope: 7,204,791 collection objects (6,343,174 specimens; 861,584 index lots; 33 artefacts). Generated in this run: 7204791 records.
- Nift v4.20.0 used. Full build, staged scaling, incremental scenarios, search, verification and serving evidence retained in `investigation/evidence/`.
- Report published at https://lab.nift.dev/sites/naturalhistorymuseum/.
- Round three: officially published Nift v4.21.0 complete end-to-end publication measured on both migrations (10 warm repetitions per workload, sessions, fallback/negative controls and full verification); results in `docs/ROUND-THREE.md` and `investigation/evidence/round-three.json`; Nift core unchanged. v4.22 handover in `docs/V4.22-HANDOVER.md`. Report: https://lab.nift.dev/sites/naturalhistorymuseum/
- Round four (v4.22.0): controlled v4.21 vs published v4.22 full builds, template VM, 8-config 50k matrix, full-corpus global/targeted/complete/add-delete workloads, cross-machine portability, fixtures, recovery and full verification completed; results in `docs/ROUND-FOUR.md` and `investigation/evidence/round-four.json`; report: https://lab.nift.dev/sites/naturalhistorymuseum/.
- Round five (v4.23.0): official v4.23 global incremental, net-delta tracking, VM config, 50k paired v4.22/v4.23, thread scaling, batch add/remove 1–10,000 and compaction cycles completed; full-corpus verification passed; results in `docs/ROUND-FIVE.md` and `investigation/evidence/round-five.json`; report updated at https://lab.nift.dev/sites/naturalhistorymuseum/.
