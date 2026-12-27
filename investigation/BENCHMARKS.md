# Benchmarks — mode `agent`

Generated from campaign evidence ({"hostname": "localhost", "os": "Linux-6.8.0-155-generic-x86_64-with-glibc2.39", "ncpu": 6, "region": "ap-southeast", "region_label": "Sydney", "plan": "g6-standard-6", "vcpu": 6, "ram_gib": 16, "disk_gb": 320, "price_hour": 0.144}).

| Stage | Preparation s | Nift full s | Search s | Warm no-op median s | Nift peak RSS MiB |
|---|---:|---:|---:|---:|---:|
| 7204791 | 499.37 | 1967.97 | 319.79 | 42.84 | 4792.957 |

Raw evidence JSON is in `investigation/evidence/`. Full report: https://lab.nift.dev/sites/naturalhistorymuseum/
## Round-four v4.22.0

| Workload | Result (agent) |
|---|---:|
| Full build v4.21 legacy | 32.54 min · 4842516 KiB peak RSS |
| Full build v4.22 legacy | 32.28 min · 4908304 KiB |
| Full build v4.22 VM require | 21.88 min · 4548924 KiB |
| Global settled no-op (v4.22 legacy) | 11.7 s |
| Global status (v4.22 legacy) | 10.7 s |
| Complete single-record edit (v4.22 legacy) | 0.074 s |
| Complete 1,000 contiguous edits (v4.22 VM) | 1.09 s |
| Complete 1,000 random edits (v4.22 VM) | 1.49 s |
| Complete add 1 record (integrated legacy) | 0.196 s |
| Complete add 1,000 records (integrated legacy) | 2.58 s |
| Complete delete 1 record (integrated legacy) | 6.14 s |
| Complete delete 1,000 records (integrated legacy) | 6.40 s |
| Clean targeted specimen command wall median | 0.021 s |

Standalone targeted command wall values are sensitive to host page-cache state; the Nift-only target stage inside complete publication is ~0.009 s legacy / 0.013 s VM. Raw bench JSON and logs are retained externally under `nhm-v422-work/evidence/`; compact raw evidence is in `investigation/evidence/round-four.json`. Known limitations and v4.23 handover: `docs/ROUND-FOUR.md`. Full report: https://lab.nift.dev/sites/naturalhistorymuseum/.

## Round-five v4.23.0

| Workload | Result (agent) |
|---|---:|
| Full build VM v4.23 (4 threads) | 23.82 min · 4.69 GiB peak RSS |
| Full build legacy v4.23 | 56.00 min · 4.68 GiB |
| Global settled no-op | 67.5 s |
| Global status | 40.6 s |
| Complete single-record edit | 1.41 s |
| Complete 1,000 contiguous edits | 2.40 s |
| Complete 1,000 random edits | 3.56 s |
| Complete add 1 / 1,000 records | 1.78 s / 3.62 s |
| Complete delete 1 / 1,000 records | 1.78 s / 2.03 s |
| Clean targeted specimen command median | 2314.3 ms |

Raw evidence: `nhm-v423-campaign/evidence/` and `investigation/evidence/round-five.json`; full report: https://lab.nift.dev/sites/naturalhistorymuseum/.
