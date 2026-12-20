# Fixed-50 mm contact tolerance simulation

2026-12-20

This is a mechanism robustness screen for contact variation. Candidate-19 control settings are fixed inputs; control development and target-stop accuracy are outside scope.

Primary outcome `drive head retained` means the head stayed attached through the stop command. `Operational` additionally requires enough attached post-stop data for stopping evaluation. These are screening outcomes, not product acceptance criteria.

| surface/backend | trials | startup retained | drive head retained | operational | fully retained | legacy strict success |
|---|---:|---:|---:|---:|---:|---:|
| beads/mujoco-cpu | 264 | 47% | 46% | 45% | 38% | 17% |
| smooth/mjx-cuda | 14 | 86% | 79% | 71% | 64% | 57% |

## Mast-cap first-contact geometry audit

Analytical continuous-sphere first pitch contact angles for an illustrative ±0.2 mm cap/assembly tolerance. Positive top offset means the cap top moves outward toward the shell. This geometric audit does not replace the dynamic friction/compliance trials.

| geometry case | first pitch contact angle |
|---|---:|
| nominal | 4.87° |
| length +0.2 mm | 4.72° |
| length -0.2 mm | 5.01° |
| width +0.2 mm | 4.87° |
| width -0.2 mm | 4.87° |
| top +0.2 mm outward | 3.81° |
| top -0.2 mm inward | 5.85° |
| combined outward/larger | 3.66° |
| combined inward/smaller | 5.98° |

Nominal operation tilt in the dynamic trials is far above these first-contact angles, so ±0.2 mm geometry variation changes when the cap first touches but is not expected to avoid mast-cap contact during driving.

## One-at-a-time factor response

| surface | factor case | drive head retained | operational | earliest detach | mean final planar error |
|---|---|---:|---:|---:|---:|
| beads | `oat_cap_interfacefriction_0.02` | 100% | 100% | 14.76 s | 53.0 mm |
| beads | `oat_cap_interfacefriction_0.1` | 75% | 75% | 13.19 s | 51.2 mm |
| beads | `oat_cap_interfacefriction_0.2` | 100% | 100% | 14.85 s | 54.1 mm |
| beads | `oat_cap_interfacefriction_0.35` | 100% | 100% | 18.23 s | 48.6 mm |
| beads | `oat_contact_time_constant_0.01` | 100% | 100% | none | 36.4 mm |
| beads | `oat_contact_time_constant_0.05` | 0% | 0% | 0.67 s | n/a |
| beads | `oat_rollingfriction_0.0001` | 100% | 75% | 13.73 s | 55.3 mm |
| beads | `oat_rollingfriction_0.01` | 100% | 100% | none | 53.3 mm |
| beads | `oat_tire_compression_0.0001` | 100% | 100% | none | 45.4 mm |
| beads | `oat_tire_compression_0.0003` | 100% | 100% | none | 34.2 mm |
| beads | `oat_tire_compression_0.0005` | 100% | 100% | none | 26.9 mm |
| beads | `oat_tire_contact_half_width_0.0018` | 0% | 0% | 0.64 s | n/a |
| beads | `oat_tire_contact_half_width_0.0025` | 0% | 0% | 1.21 s | n/a |
| beads | `oat_wheelfriction_0.5` | 100% | 100% | none | 28.7 mm |
| beads | `oat_wheelfriction_0.8` | 100% | 100% | none | 37.2 mm |
| beads | `oat_wheelfriction_1.2` | 0% | 0% | 8.15 s | n/a |
| beads | `oat_wheelfriction_1.5` | 0% | 0% | 0.84 s | n/a |
| smooth | `oat_cap_interfacefriction_0.02` | 100% | 50% | 13.91 s | 18.9 mm |
| smooth | `oat_contact_time_constant_0.05` | 0% | 0% | 2.66 s | n/a |
| smooth | `oat_tire_compression_0.0005` | 100% | 100% | none | 19.3 mm |
| smooth | `oat_tire_contact_half_width_0.0018` | 50% | 50% | 13.34 s | 30.5 mm |
| smooth | `oat_wheelfriction_1.2` | 100% | 100% | none | 38.6 mm |

## Reference and randomized cases

`width` is tire contact half-width, `compression` is radial tire compression, and `tc` is the internal contact time constant. Rates are over forward/reverse and noise-seed replicates in that surface.

| surface | case | rolling | wheel friction | width [mm] | tc [s] | compression [mm] | cap friction | drive head | operational | earliest detach |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| beads | `bmc00` | 0.0002 | 1.25 | 1.87 | 0.016 | 0.28 | 0.14 | 0% | 0% | 0.73 s |
| beads | `bmc01` | 0.0008 | 0.95 | 2.41 | 0.022 | 0.23 | 0.42 | 0% | 0% | 9.28 s |
| beads | `bmc02` | 0.0027 | 1.43 | 2.45 | 0.042 | 0.10 | 0.21 | 0% | 0% | 0.99 s |
| beads | `bmc03` | 0.0062 | 0.60 | 2.96 | 0.011 | 0.38 | 0.03 | 100% | 100% | none |
| beads | `bmc04` | 0.0003 | 0.51 | 1.95 | 0.036 | 0.03 | 0.28 | 0% | 0% | 0.51 s |
| beads | `bmc05` | 0.0015 | 1.21 | 2.04 | 0.017 | 0.33 | 0.15 | 0% | 0% | 0.84 s |
| beads | `bmc06` | 0.0006 | 1.15 | 2.23 | 0.040 | 0.42 | 0.10 | 0% | 0% | 1.17 s |
| beads | `bmc07` | 0.0004 | 1.44 | 3.12 | 0.013 | 0.07 | 0.32 | 0% | 0% | 9.00 s |
| beads | `bmc08` | 0.0041 | 1.10 | 2.57 | 0.025 | 0.29 | 0.18 | 0% | 0% | 1.84 s |
| beads | `bmc09` | 0.0013 | 0.70 | 3.38 | 0.023 | 0.18 | 0.23 | 100% | 100% | none |
| beads | `bmc10` | 0.0045 | 0.86 | 2.99 | 0.014 | 0.45 | 0.32 | 100% | 100% | none |
| beads | `bmc11` | 0.0001 | 0.77 | 2.76 | 0.020 | 0.21 | 0.44 | 100% | 100% | 14.04 s |
| beads | `bmc12` | 0.0087 | 1.33 | 2.18 | 0.030 | 0.02 | 0.38 | 0% | 0% | 1.89 s |
| beads | `bmc13` | 0.0019 | 0.90 | 2.68 | 0.011 | 0.14 | 0.49 | 100% | 100% | none |
| beads | `bmc14` | 0.0002 | 0.67 | 3.41 | 0.031 | 0.47 | 0.05 | 100% | 100% | none |
| beads | `bmc15` | 0.0003 | 1.05 | 3.18 | 0.049 | 0.36 | 0.36 | 0% | 0% | 0.62 s |
| beads | `cmc00` | 0.0053 | 0.76 | 3.38 | 0.018 | 0.46 | 0.31 | 100% | 100% | none |
| beads | `cmc01` | 0.0002 | 1.10 | 2.24 | 0.010 | 0.01 | 0.12 | 0% | 0% | 3.87 s |
| beads | `cmc02` | 0.0009 | 1.41 | 2.06 | 0.042 | 0.31 | 0.21 | 0% | 0% | 1.45 s |
| beads | `cmc03` | 0.0001 | 1.37 | 2.80 | 0.049 | 0.18 | 0.43 | 0% | 0% | 0.69 s |
| beads | `cmc04` | 0.0007 | 0.92 | 3.00 | 0.040 | 0.07 | 0.05 | 0% | 0% | 0.64 s |
| beads | `cmc05` | 0.0003 | 1.06 | 2.21 | 0.036 | 0.28 | 0.41 | 0% | 0% | 1.02 s |
| beads | `cmc06` | 0.0027 | 0.55 | 2.35 | 0.012 | 0.22 | 0.09 | 100% | 100% | none |
| beads | `cmc07` | 0.0033 | 0.66 | 2.93 | 0.022 | 0.13 | 0.19 | 100% | 100% | none |
| beads | `cmc08` | 0.0002 | 0.59 | 2.74 | 0.032 | 0.44 | 0.15 | 100% | 100% | none |
| beads | `cmc09` | 0.0014 | 1.49 | 2.58 | 0.027 | 0.10 | 0.37 | 0% | 0% | 0.58 s |
| beads | `cmc10` | 0.0022 | 0.82 | 1.99 | 0.023 | 0.48 | 0.03 | 50% | 25% | 8.87 s |
| beads | `cmc11` | 0.0100 | 1.00 | 3.11 | 0.017 | 0.26 | 0.46 | 100% | 100% | none |
| beads | `cmc12` | 0.0004 | 0.72 | 3.22 | 0.012 | 0.39 | 0.34 | 100% | 100% | none |
| beads | `cmc13` | 0.0011 | 1.13 | 2.46 | 0.016 | 0.04 | 0.49 | 0% | 0% | 1.74 s |
| beads | `cmc14` | 0.0005 | 1.23 | 3.48 | 0.028 | 0.21 | 0.27 | 0% | 0% | 1.04 s |
| beads | `cmc15` | 0.0057 | 1.28 | 1.85 | 0.014 | 0.37 | 0.25 | 0% | 0% | 3.22 s |
| beads | `mc00` | 0.0005 | 0.53 | 2.40 | 0.015 | 0.23 | 0.26 | 100% | 100% | none |
| beads | `mc01` | 0.0021 | 0.89 | 3.00 | 0.023 | 0.15 | 0.11 | 100% | 75% | 13.92 s |
| beads | `mc02` | 0.0006 | 0.68 | 3.48 | 0.012 | 0.11 | 0.28 | 100% | 100% | none |
| beads | `mc03` | 0.0002 | 0.80 | 2.27 | 0.022 | 0.19 | 0.16 | 0% | 0% | 1.40 s |
| beads | `mc04` | 0.0016 | 1.01 | 3.09 | 0.042 | 0.03 | 0.42 | 0% | 0% | 0.61 s |
| beads | `mc05` | 0.0097 | 1.27 | 3.18 | 0.025 | 0.19 | 0.49 | 0% | 0% | 2.09 s |
| beads | `mc06` | 0.0044 | 1.20 | 2.00 | 0.016 | 0.38 | 0.23 | 0% | 0% | 5.91 s |
| beads | `mc07` | 0.0004 | 0.86 | 2.11 | 0.019 | 0.06 | 0.31 | 0% | 0% | 0.78 s |
| beads | `mc08` | 0.0002 | 1.13 | 2.14 | 0.018 | 0.03 | 0.34 | 0% | 0% | 0.70 s |
| beads | `mc09` | 0.0008 | 1.37 | 2.96 | 0.050 | 0.31 | 0.36 | 0% | 0% | 0.72 s |
| beads | `mc10` | 0.0011 | 0.98 | 2.45 | 0.030 | 0.35 | 0.05 | 0% | 0% | 1.41 s |
| beads | `mc11` | 0.0003 | 1.43 | 3.36 | 0.032 | 0.34 | 0.46 | 0% | 0% | 0.65 s |
| beads | `mc12` | 0.0001 | 1.08 | 2.80 | 0.039 | 0.25 | 0.17 | 0% | 0% | 0.57 s |
| beads | `mc13` | 0.0040 | 0.71 | 1.82 | 0.013 | 0.46 | 0.40 | 100% | 100% | none |
| beads | `mc14` | 0.0025 | 1.47 | 2.62 | 0.037 | 0.42 | 0.10 | 0% | 0% | 0.74 s |
| beads | `mc15` | 0.0056 | 0.60 | 2.72 | 0.011 | 0.47 | 0.05 | 100% | 100% | none |
| beads | `nominal_reference` | 0.0010 | 1.00 | 3.50 | 0.020 | 0.00 | 0.50 | 100% | 100% | 14.10 s |
| smooth | `mc13` | 0.0040 | 0.71 | 1.82 | 0.013 | 0.46 | 0.40 | 100% | 100% | none |
| smooth | `nominal_reference` | 0.0010 | 1.00 | 3.50 | 0.020 | 0.00 | 0.50 | 100% | 100% | none |

## Failure timing

- beads: 140/143 drive-head-retention failures already failed during startup; 111/143 failures with a detach time detached before 2.0 s.
- smooth: 2/3 drive-head-retention failures already failed during startup; 0/3 failures with a detach time detached before 2.0 s.

## Randomized factor importance

- beads: wheel_friction 0.46, contact_time_constant_s 0.15, tire_compression_m 0.15, tire_contact_half_width_m 0.15, rolling_friction 0.06, cap_interface_friction 0.03. This is an inferred screening sensitivity, not a causal measurement.
- smooth: not estimable because the randomized outcomes did not contain both classes.

## Cross-surface interpretation

- Smooth nominal and high wheel-friction probes fully retained the head in both directions, so the CPU bead high-friction startup failures should not be read as physical acceptance failures.
- The 1.8 mm tire contact half-width remains a mechanism risk in smooth contact: both directions detached around the stop command, one early enough to fail drive retention.
- The 0.05 s internal contact time constant is the clearest cross-surface failure, detaching during startup even with smooth contact.
- Maximum tire compression and the narrow-but-compressed `mc13` interaction case fully retained the head in smooth contact, making effective preload/contact-patch measurement the highest-value physical measurement.
- Low mast-cap friction was secondary in these probes: drive retention survived, but one smooth low-friction trial detached shortly after the stop command.

## Limits

- Overall rates are screening fractions over deliberately extreme one-at-a-time and random cases, not tolerance-weighted production failure probabilities.
- The contact ranges are uncertainty envelopes from prior sensitivity work, not measured production tolerances.
- CPU bead results include discrete inner-surface artifacts; smooth MJX results are the higher-fidelity contact check but fewer trials fit the time budget.
- Fixed-time stop accuracy is reported for context only because closed-loop control is owned separately.
