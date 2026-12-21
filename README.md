# freecad-batch-pipeline

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![FreeCAD](https://img.shields.io/badge/FreeCAD-1.1.4%20headless-blue.svg)
![Scope](https://img.shields.io/badge/scope-parametric%20batch%20%2B%20STEP%20QA-informational.svg)

**CSV table → batch of parametric B-Rep solids (STEP / STL / FCStd) → deterministic STEP verification report.**

No GUI, no commercial CAD, no licence server. Two scripts run in headless FreeCAD (`freecadcmd`):

| Script | What it does |
|---|---|
| `batch_uret.py` | Reads `variants.csv`; builds one flange per row (raised face, flange disc, hub, weld-end stub, flange-hub fillet, bore with end chamfers, radial bolt-hole array); exports `cikti/step`, `cikti/stl`, `cikti/fcstd`; logs per-variant time to `cikti/batch_uret_log.json`. |
| `batch_dogrula.py` | Re-imports **every exported STEP from disk** and checks it against the same CSV; writes `cikti/batch_qa_report.json` and `cikti/batch_qa_summary.csv`. Exit code 1 if any variant fails. |

(`cikti` = "output" in Turkish; the folder name is kept as is.)

## Run

```powershell
# Windows example - adjust the path to your FreeCAD bin folder
$fc = "C:\path\to\FreeCAD\bin\freecadcmd.exe"
& $fc batch_uret.py       # generate
& $fc batch_dogrula.py    # verify
```

Linux/macOS: `freecadcmd batch_uret.py && freecadcmd batch_dogrula.py`. `freecadcmd` prints a lot of progress text; the script lines start with the variant code.

## What the verifier checks (per variant)

1. `isNull() == False`, `isValid() == True`, exactly 1 solid
2. Bounding box X/Y/Z within ±0.05 mm of the CSV spec (exact B-Rep extents)
3. Volume vs. a **closed-form analytic volume** (cylinders − bore − bolt holes + exact fillet ring by Pappus − exact chamfer rings; no CAD kernel involved), tolerance 0.02 %; steel mass from `rho_g_cm3`
4. `isInside` probes: every bolt hole open at 3 heights (expects `False`), flange ring between holes solid (`True`), bore open, hub/stub walls solid, raised face present and absent outside it, fillet corner filled, bore chamfers removed
5. A **negative control**: one real STEP is re-checked against a deliberately wrong spec and must fail.

## Sample result (one run, one machine, FreeCAD 1.1.4)

| Variant | Checks | BBox max dev. [mm] | Volume STEP [mm³] | Volume analytic [mm³] | Δ volume [mm³] | Mass [kg] | Bolt holes open | Ring solid | Generated [s] |
|---|---|---|---|---|---|---|---|---|---|
| PF-25 | 8/8 | 0.0000 | 200363.405 | 200363.405 | 2e-09 | 1.5729 | 12/12 | 4/4 | 0.359 |
| PF-40 | 8/8 | 0.0000 | 340774.325 | 340774.325 | 3e-09 | 2.6751 | 12/12 | 4/4 | 0.103 |
| PF-50 | 8/8 | 0.0000 | 442456.466 | 442456.466 | 5e-09 | 3.4733 | 12/12 | 4/4 | 0.118 |
| PF-65 | 8/8 | 0.0000 | 568336.018 | 568336.018 | 7e-09 | 4.4614 | 12/12 | 4/4 | 0.122 |
| PF-80 | 8/8 | 0.0000 | 691860.195 | 691860.195 | 9e-09 | 5.4311 | 24/24 | 8/8 | 0.184 |

5/5 variants PASS, 40/40 checks, 72/72 bolt-hole probes open, 24/24 ring probes solid. Generation of all 5 variants incl. STEP + STL + FCStd export: 0.909 s wall; verification: 0.259 s wall. Single run, not averaged; the first variant is the slowest (cold start, not isolated).
Negative control (PF-50, wrong spec: bcd +24.0 mm, od +0.2 mm): 3/8 checks flagged FAIL, as intended.

## `variants.csv` columns (all mm, density in g/cm³)

`code, od, hub_od, stub_od, stub_len, bore_id, flange_t, total_h, rf_od, rf_h, bcd, bolt_n, bolt_d, bore_chamfer, fillet_r, rho_g_cm3`

Z is the flange axis, Z = 0 at the raised-face sealing surface; bolt holes straddle the axes (`angle_k = 360·k/n + 180/n`). `batch_uret.py` rejects rows whose features would collide (e.g. a bolt hole overlapping the raised face), so the analytic volume model stays valid. Add a row, re-run, done.

## Limits

- The five sample rows are **inspired by PN16 raised-face weld-neck flange families but simplified**: cylindrical hub (no taper), no weld bevel, no gasket groove. Weld-end diameters follow common pipe OD series; wall thicknesses are assumptions. This is **not a standards-compliant part** and not for manufacture without checking the applicable standard.
- Mass = exact volume × ρ; no tolerances, weld metal or coatings.
- Verified on Windows with FreeCAD 1.1.4 only.

## Licence

Scripts: MIT (see `LICENSE`). FreeCAD (LGPL-2.1+) and OpenCASCADE (LGPL-2.1) are used as external tools and are not redistributed here.

*Sample Deliverable — Personal Engineering Study, Not Client Work.*
