# Fixed-50 mm head mass and magnetic-retention limits

2026-12-20

Scope note: the decision-relevant comparison in this report is the current 58 g coupling (`magnet_force_scale=1.0`, `magnet_lateral_force_scale=1.0`) against the same mechanism with only lateral restoring force raised to 1.3x (`magnet_force_scale=1.0`, `magnet_lateral_force_scale=1.3`).  Actual millimeter-level dimension changes and independent normal-attraction design studies are outside this report.  Broader mass/magnet screen and static-force artifacts are kept as context and reproducibility evidence, not as purchase or dimensioning instructions.

## Verdict

The current 58 g head with the nominal φ15×3 magnetic coupling is not robustly retained by the fixed 50 mm mechanism.  In the validated CPU-bead model it is retained in only 12/36 trials across three contact cases, two braking laws, two directions, and three sensor-noise seeds.  Raising only the lateral restoring-force scale to 1.3, with head mass and normal-force scale unchanged, changes the same-condition result to 36/36 retained.  The worst lateral excursion falls from 154.4 mm to 11.2 mm, below the 20.625 mm detachment threshold.  This is the decision-relevant comparison.

The dominant limit is lateral magnetic restoring force, not static gravity.  The broader sensitivity screen is consistent with that direct result: head mass sets how much lateral restoring force is required, and 95-100 g heads require much stronger shear than the current-mass head.  That broader screen is context only and does not change the direct 58 g comparison.

## Evidence in one table

| case | validated result | interpretation |
|---|---:|---|
| current 58 g, scale 1.0/1.0, CPU beads | 12/36 retained | not acceptable as the operating point |
| same 58 g, only lateral scale 1.3, CPU beads | 36/36 retained, worst 11.2 mm | decisive same-condition improvement |
| current 58 g, scale 1.0/1.0, T4 smooth high rolling | 4/4 retained, 12.3-16.6 mm peak lateral | retained there but with limited margin to 20.625 mm |
| same 58 g, only lateral scale 1.3, T4 smooth high rolling | 4/4 retained, 11.2-11.4 mm peak lateral | smooth-model margin improves without a retention failure |
| CAD-informed coupled scale 1.308/1.0 reference, CPU beads | 36/36 retained, worst 11.4 mm | reference consistency check only, not a design change |
| 58.3 g, scale 1.045/2.162 supplemental reference | 36/36 CPU beads and 4/4 T4 smooth | robust high-shear reference, worst 4.9 mm |
| 95.2 g, scale 1.849/2.337 supplemental reference | 36/36 CPU beads and 4/4 T4 smooth | heavy head is possible only with very strong shear in the model |
| 95.6 g, scale 0.931/2.306 supplemental reference | 12/36 CPU beads | shear near 2.15x effective product is not enough at 95 g |

## Method

The mechanism is fixed at the current 50 mm differential contact spacing.  The control design is frozen to the candidate-19 control-only parameters already used by the closed-loop braking comparison.  This study changes only head mass, normal magnetic-force scale, and lateral magnetic-force scale.

The screen varies:

- head mass: 25-100 g,
- normal magnetic-force scale: 0.5-2.5,
- lateral magnetic-force correction scale: 0.4-2.5.

The first screen evaluates 42 initial mechanisms plus 14 random-forest active-learning selections.  Each mechanism runs six fixed-time CPU-bead trials: three contact conditions times forward/reverse.  The screen therefore contains 336 trials and 56 mechanism designs.  The practical retention metric aggregates nominal contact and high rolling resistance.  Hard narrow contact is kept as a separate startup stress case.

The committed screen artifact predates a correction to the active-learning acquisition ordering.  Because that first implementation reversed the ordering, its 14 active selections were low-priority candidates and all 14 failed the practical cases.  The surrogate-based boundary below is therefore treated as coarse context only; the decision comparison does not depend on that active round because the final mechanisms were enumerated and rerun directly.  The acquisition ordering is corrected in the current script.

The validation sweep uses three sensor-noise seeds, both fixed-time braking and the frozen distance-speed braking law, both directions, and all three contact conditions.  It contains 216 CPU-bead trials over six selected mechanisms plus a separate 36-trial direct comparison at lateral scale 1.3.  T4/MJX smooth-inner-surface validation uses the high-rolling condition, one seed, both braking laws, and both directions: four trials for each selected robust mechanism, four baseline trials, and four direct lateral-1.3 trials.

Static magnetic forces use Magpylib surface-charge cylinder calculations with N35 remanence 1.17 T.  Resin and acrylic are treated as nonmagnetic.  The two magnet pairs are summed.  Mesh refinement from `(8,2,2)` to `(24,4,3)` changes centered φ15×3 attraction only from 1.0101 N to 1.0036 N.

## Screen result

![Head-retention screen scatter](head-retention-limit-screen-2026-12-20.png)

The random-forest surrogate assigns the largest practical-retention feature importance to the lateral-force correction scale.  Its permutation importances are 0.253 for lateral scale, 0.096 for normal scale, and 0.081 for head mass.  For the continuous retention-rate regressor the raw feature importances are 0.770 lateral scale, 0.121 head mass, and 0.109 normal scale.  These are model-relative importances, not physical constants, because normal scale also multiplies lateral shear in the runtime.

The observed boundary is not a single mass number.  It is a mass-dependent shear requirement:

| head-mass band | observed practical result | observed interpretation |
|---|---:|---|
| 25-40 g | 11/13 designs pass; lowest passing effective shear product 1.09 | light heads are feasible with modest shear margin |
| 40-55 g | 2/3 pass; lowest passing product 2.04 | sparse but consistent with a rising requirement |
| 55-70 g | 7/9 pass; lowest passing product 1.25 | current-mass heads can be fixed with roughly 1.25-2.3x effective shear |
| 70-85 g | 1/15 pass; first pass at product 2.01 | margin becomes difficult |
| 85-100 g | 4/16 practical passes; first practical pass at 2.76, first all-case pass at 4.32 | heavy heads require very strong shear |

Here the effective shear product is `magnet_force_scale × magnet_lateral_force_scale`.  It is a dimensionless sensitivity measure relative to the present φ15×3 lateral curve.  These are observed discrete boundaries, not exact continuous thresholds.

## Direct 1.0x versus 1.3x comparison

The isolated 1.3x lateral-force case changes `magnet_lateral_force_scale` only.  Head mass stays 58 g and normal magnetic-force scale stays 1.0.  Every condition below uses three sensor-noise seeds in the CPU-bead model.

| contact condition | braking | direction | current retained | 1.3x retained | current worst lateral [mm] | 1.3x worst lateral [mm] |
|---|---|---|---:|---:|---:|---:|
| hard narrow | distance-speed | forward | 0/3 | 3/3 | 103.0 | 7.7 |
| hard narrow | distance-speed | reverse | 0/3 | 3/3 | 102.2 | 10.0 |
| hard narrow | fixed time | forward | 0/3 | 3/3 | 102.9 | 5.8 |
| hard narrow | fixed time | reverse | 0/3 | 3/3 | 102.2 | 6.1 |
| high rolling | distance-speed | forward | 3/3 | 3/3 | 12.4 | 8.4 |
| high rolling | distance-speed | reverse | 0/3 | 3/3 | 131.3 | 8.4 |
| high rolling | fixed time | forward | 3/3 | 3/3 | 5.8 | 5.0 |
| high rolling | fixed time | reverse | 3/3 | 3/3 | 7.6 | 5.2 |
| nominal | distance-speed | forward | 0/3 | 3/3 | 154.4 | 11.2 |
| nominal | distance-speed | reverse | 0/3 | 3/3 | 123.3 | 9.9 |
| nominal | fixed time | forward | 0/3 | 3/3 | 147.4 | 6.6 |
| nominal | fixed time | reverse | 3/3 | 3/3 | 17.3 | 6.8 |

The same-condition CPU-bead totals are 12/36 retained for the current coupling and 36/36 for lateral scale 1.3.  The largest lateral excursion falls from 154.4 mm to 11.2 mm.  In every individual condition the 1.3x case either preserves an already passing result or converts a failing result to 3/3 retention.  In the T4/MJX smooth high-rolling comparison both cases retain 4/4, but the worst lateral excursion improves from 16.6 mm at current scale to 11.4 mm at lateral scale 1.3.

## CAD-informed coupled-scale reference

A separate CAD input says that only the mast-side magnet pocket depth could change the opposed-face spacing from 18.014 mm to 16.014 mm, with ideal-magnet scaling of normal attraction to 1.308x and lateral restoring force to 1.362x at 5 mm offset and 1.285x at 10 mm offset.  That is not the same as the isolated lateral-1.3 comparison above, and it is not a purchase or design-change decision.

The runtime cannot represent the measured offset-dependent 1.362/1.285 ratio exactly.  The closest tested reference is `magnet_force_scale=1.308` with `magnet_lateral_force_scale=1.0`, which makes normal attraction and uniform effective lateral shear both 1.308x.  This reference retains the head in 36/36 CPU-bead trials, with worst lateral displacement 11.36 mm.  A nearly identical coupled scale-1.300 reference retains 4/4 T4/MJX smooth high-rolling trials, with worst lateral displacement 12.60 mm.  These are consistency checks against existing tests only.

## Validation result

The dense CPU-bead validation confirms the screen at the selected points:

| mechanism mass / normal / lateral | CPU-bead retention | worst lateral [mm] | conclusion |
|---|---:|---:|---|
| 58.0 g / 1.00 / 1.00 | 12/36 | 154.4 | current baseline fails |
| 58.0 g / 0.50 / 2.50 | 36/36 | 9.4 | passes when effective shear is 1.25x |
| 58.3 g / 1.04 / 2.16 | 36/36 | 4.4 | robust current-mass reference |
| 38.4 g / 1.97 / 0.55 | 36/36 | 14.3 | light head can pass even with low extra lateral correction when normal/shear coupling is strong |
| 95.2 g / 1.85 / 2.34 | 36/36 | 5.9 | heavy reference passes only with strong shear |
| 95.6 g / 0.93 / 2.31 | 12/36 | 195.1 | heavy point near 2.15x effective shear fails startup in nominal contact |

The high-shear 58.3 g and 95.2 g references also pass their T4/MJX smooth high-rolling checks, 4/4 each, with worst lateral displacements of 4.9 mm and 4.3 mm.  The baseline passes the same smooth high-rolling check 4/4 but reaches 16.6 mm lateral displacement, much closer to the 20.625 mm detachment threshold.

## Static magnetic-coupling result

![Static magnetic coupling curves](magnetic-head-coupling-curves-2026-12-20.png)

The static calculation reproduces the documented φ15×3 centered attraction: 1.007 N calculated versus 1.01 N in the existing model.  This validates the baseline force scale used by the dynamic model.  Normal-load tradeoffs and alternative magnet sizing are intentionally not decided here.

The static curves are strongly directional.  At 15 mm offset, same-polarity φ15×3 attraction is 0.578 N along the magnet row but only 0.116 N across the row.  The current MuJoCo runtime applies the along-row lateral curve isotropically and does not decay lateral shear with magnetic gap.  The dynamic scale sweeps are therefore sensitivity evidence, not hardware-exact magnet substitution predictions.

Static gravity is not the main limit.  Even a 100 g head has a calculated static restoring-force margin of 1.37 at 20 mm along-row offset.  The observed failures are dynamic startup, centering, braking, and oscillation failures.

## Scale interpretation

The isolated dynamic comparison uses `magnet_lateral_force_scale=1.3`, so normal attraction remains at the current scale.  This is the correct sensitivity case for the requested restoring-force comparison.  It is not a claim that any particular millimeter-level geometry change produces exactly this curve.  Static Magpylib gap rows are retained in the raw artifact only as context for whoever owns the separate dimensioning study.

## Limits and missing measurements

1. The runtime lateral-force curve is isotropic, but the static force field is directional.  Cross-row normal force falls much faster than along-row normal force.
2. Runtime lateral shear does not depend on magnetic gap, while Magpylib predicts a strong gap dependence.
3. Head mass is scaled in a fixed cylinder geometry.  A real heavier head may change geometry, center of mass, and inertia as well as mass.
4. Sensor-noise seeds do not represent manufacturing variation.  Startup and fixed-time dynamics are mostly deterministic once contact parameters are fixed.
5. Hard narrow contact loses weak couplings during the first second of startup.  It is a useful stress test but should not be interpreted as normal driving.
6. The smooth validation covers high rolling resistance only.  It confirms contact-model consistency for the strong references but does not map the full smooth boundary.

## Design implication

Do not increase the head toward 95-100 g for the current 50 mm mechanism on the evidence of the broader sensitivity screen.  For the current 50-60 g head, use the direct 1.0x versus 1.3x lateral-force comparison in this report as the retention input.  Actual gap, spacer, magnet-layout, and normal-attraction decisions belong to their separate owners and should use measured x/y-offset and gap-dependent force matrices before ordering or printing parts.

## Artifacts and reproduction

Machine-readable and generated artifacts:

- `docs/head-retention-limit-screen-2026-12-20.json`
- `docs/head-retention-limit-validation-beads-2026-12-20.json`
- `docs/head-retention-limit-validation-smooth-2026-12-20.json`
- `docs/head-retention-baseline-validation-smooth-2026-12-20.json`
- `docs/head-retention-lateral13-validation-beads-2026-12-20.json`
- `docs/head-retention-lateral13-validation-smooth-2026-12-20.json`
- `docs/head-retention-coupled1308-validation-beads-2026-12-20.json`
- `docs/head-retention-coupled130-validation-smooth-2026-12-20.json`
- `docs/magnetic-head-coupling-static-2026-12-20.json`

Regenerate the main screen:

```bash
.venv/bin/python scripts/screen_head_retention_limits.py \
  --output-dir /tmp/aida-head-screen \
  --jobs 4 --initial-candidates 42 --active-rounds 1 \
  --active-batch-size 14 --surrogate-pool-size 4096
```

Regenerate the validation shape used here with `scripts/validate_head_retention_limits.py`.  Regenerate statics with `scripts/analyze_magnetic_head_coupling.py` and plots with `scripts/plot_head_retention_limits.py`.
